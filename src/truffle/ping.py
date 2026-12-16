"""ping: the selected device, or the marked ones at once, into the PING column.  There is
no live ping window any more (review 2026-12-06: it popped up when nobody wanted it)."""

import os
import re
import subprocess
import sys
import threading
import time

from .results import CHECKED_STATES, PING_DOWN, PING_UP, WAIT
from .terminal import which

PING_TIMEOUT = 1             # seconds for a ping reply

# Only "time=" proves an echo reply - an ICMP error also prints "bytes from" (D32).
REPLY_RE = re.compile(r"\btime[=<]\s*[0-9]", re.IGNORECASE)

# The exit code of a ping that ran fine and heard nothing back.  Linux (iputils): 1 = no
# reply, 2 = an error.  macOS: 2 = no reply, anything else non-zero = an error.
NO_REPLY_EXIT = 2 if sys.platform == "darwin" else 1
# LC_ALL=C because the reply line is parsed - on a German server the translated output
# broke the old " bytes from " test and every device showed "down" (D17).
PING_ENV = dict(os.environ, LC_ALL="C")


def ping_argv(host, count, timeout):
    wait = timeout * 1000 if sys.platform == "darwin" else timeout   # Linux: -W in s, macOS: in ms
    return [which("ping") or "ping", "-n", "-c", str(count), "-W", str(wait), host]


def ping_replied(text):
    """True when ping's output contains a real echo reply."""
    return REPLY_RE.search(text or "") is not None


def ping_verdict(replied, returncode, killed=False):
    """PING_UP, PING_DOWN, or None = no verdict, keep what was known (D32, D44).
    A reply is "up" whatever the exit code.  "down" only for a ping that ran to its end
    and heard nothing (macOS exits 0 on "Net Unreachable") - not one we killed (ESC) or
    one that could not run at all.  returncode None = still running."""
    if replied:
        return PING_UP
    if not killed and returncode in (0, NO_REPLY_EXIT):
        return PING_DOWN
    return None


def ping_once(host, timeout):
    """One ping -> PING_UP, PING_DOWN or None (no verdict)."""
    try:
        proc = subprocess.run(ping_argv(host, 1, timeout), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=timeout + 5, env=PING_ENV)
    except (OSError, subprocess.SubprocessError):
        return None
    return ping_verdict(ping_replied(proc.stdout.decode("utf-8", "replace")), proc.returncode)


class BatchPing(object):
    """Pings the marked devices at once, straight into `results` - a handful, or the whole
    inventory after Ctrl-A (D50; more than PING_CONFIRM asks first)."""

    MAX_THREADS = 16

    def __init__(self, hosts, timeout, results):
        self.hosts, self.timeout, self.results = hosts, timeout, results
        self.counts = {}               # PING_UP / PING_DOWN / None -> how many
        self.cancelled = self.reported = False
        self.previous = {}             # results from before, restored on cancel
        self._next = 0
        self._lock = threading.Lock()
        states = results.states["ping"]
        for host in hosts:
            if states.get(host) in CHECKED_STATES:
                self.previous[host] = states[host]
            states[host] = WAIT
        self.threads = [threading.Thread(target=self._work, daemon=True)
                        for _ in range(min(len(hosts), self.MAX_THREADS))]
        for t in self.threads:
            t.start()

    def _work(self):
        while True:
            with self._lock:
                if self.cancelled or self._next >= len(self.hosts):
                    return
                host = self.hosts[self._next]
                self._next += 1
            verdict = ping_once(host, self.timeout)
            with self._lock:
                self.counts[verdict] = self.counts.get(verdict, 0) + 1
                if self.cancelled or verdict is None:      # nobody asked any more / proves nothing
                    self._restore(host)
                else:
                    self.results.set("ping", host, verdict, time.time())

    @property
    def running(self):
        return any(t.is_alive() for t in self.threads)

    @property
    def percent(self):
        return 100 * sum(self.counts.values()) // max(1, len(self.hosts))

    def summary(self):
        text = "%d up, %d down" % (self.counts.get(PING_UP, 0), self.counts.get(PING_DOWN, 0))
        if self.counts.get(None):
            text += ", %d could not be pinged (ping failed - try one with live output)" % self.counts[None]
        return text

    def single_text(self):
        """The outcome of a one-device ping, as one word or a short reason."""
        if self.counts.get(PING_UP):
            return "up"
        if self.counts.get(PING_DOWN):
            return "down"
        return "could not be pinged - the PING column is unchanged"

    def _restore(self, host):
        states = self.results.states["ping"]
        if states.get(host) == WAIT:
            if host in self.previous:
                states[host] = self.previous[host]
            else:
                del states[host]

    def cancel(self):
        with self._lock:
            self.cancelled = True
            for host in self.hosts[self._next:]:
                self._restore(host)
