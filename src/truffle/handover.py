"""Handing the login to tmux panes without a command line ever carrying it: each pane gets
a one-time ticket and fetches the login over a Unix socket in a 0700 directory, answered
only for our uid and the exact process tmux started (TMUX-SECURITY.md, D23)."""

import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

from . import RUNTIME_PREFIX

MAX_CLIENTS = 11
# Seconds a ticket stays good.  A pane fetches its login at once, but nine cold Python
# starts on a loaded jump host (truffle in a shared NFS folder) need more than a moment -
# and a pane that misses its window asks for the password itself.
TICKET_LIFETIME = 30
# The answer to a ticket whose pane TRuffle has not bound yet.  The pane RETRIES on it
# (pane.fetch_login), so the two sides share the constant instead of matching a string.
ERR_UNBOUND = "ERR unbound ticket"


def pane_alive(pid):
    """Is the process tmux started for this pane still running?  An unbound ticket (pid
    None) counts as alive - TRuffle has not reported the pane yet.  Signal 0 only asks the
    kernel; pid 0 would ask about our whole process group, so it never gets that far."""
    if not pid:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass                     # EPERM: it is there, just not ours any more
    return True


def peer_identity(conn):
    """(uid, pid) of the other end of a Unix socket, from the kernel.  Linux: SO_PEERCRED,
    macOS: LOCAL_PEERCRED + LOCAL_PEERPID.  (None, None) elsewhere - the caller refuses."""
    try:
        if sys.platform.startswith("linux"):
            pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                              struct.calcsize("3i")))
            return uid, pid
        if sys.platform == "darwin":
            sol_local, peercred, peerpid = 0, 0x001, 0x002
            xucred = conn.getsockopt(sol_local, peercred, 100)        # version, uid, ...
            uid = struct.unpack("2I", xucred[:8])[1]
            pid = struct.unpack("i", conn.getsockopt(sol_local, peerpid, 4))[0]
            return uid, pid
    except (OSError, struct.error):
        pass
    return None, None


def parent_pid(pid):
    """The parent of pid, or None (a shell may not exec the pane command).
    Linux: /proc/<pid>/stat; macOS: ps."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
                return int(f.read().rsplit(")", 1)[1].split()[1])
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5).stdout
        return int(out.strip() or 0) or None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


class Handover(object):
    """A ticket is answered once: our uid, the process tmux started for it, younger than
    TICKET_LIFETIME.  A console pane's ticket also carries the login for the device behind
    the terminal server (D51) - only that ticket, never an ssh pane's - and, when the
    terminal server takes its local account, that one in place of yours (D54).  A saved
    device set to the local account gets that in place of yours, one set to manual only
    its user (D56)."""

    def __init__(self, credentials, switch_credentials=None, server_credentials=None, local_credentials=None):
        self.credentials = credentials        # callable -> (user, password or None)
        self.switch_credentials = switch_credentials    # callable -> (user or None, password or None)
        self.server_credentials = server_credentials    # callable -> (user, password or None), or None
        self.local_credentials = local_credentials      # callable -> (user or None, password or None)
        self.dir = tempfile.mkdtemp(prefix=RUNTIME_PREFIX, dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        self.path = os.path.join(self.dir, "handover.sock")
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            self.server.bind(self.path)       # 0600, inside a 0700 directory
        finally:
            os.umask(old)
        self.server.listen(MAX_CLIENTS)
        self.tickets = {}                     # ticket -> {host, pid, created, fetched}
        self.refused = []                     # connections we turned away, shown to the user
        self.lock = threading.Lock()
        self.closed = False
        threading.Thread(target=self._serve, daemon=True).start()

    def issue(self, host, switch=False, login="radius", user=None):
        """A ticket for one pane.  bind() must follow once tmux reports the pane's pid.
        switch: a console pane - its answer includes the device login.  login: the
        device's (DEVICE_LOGINS) - "local" gets the local account, "manual" only `user`."""
        ticket = secrets.token_hex(16)
        with self.lock:
            self.tickets[ticket] = {"host": host, "pid": None, "created": time.time(), "fetched": False,
                                    "switch": switch, "login": login, "user": user}
        return ticket

    def bind(self, ticket, pid):
        with self.lock:
            if ticket in self.tickets:
                self.tickets[ticket]["pid"] = pid

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return                        # closed
            # one thread per connection: a client that connects and then says nothing
            # must not keep the other panes waiting for their login
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        with conn:
            try:
                conn.settimeout(3)
                conn.sendall(self._handle(conn).encode("utf-8") + b"\n")
            except (OSError, ValueError, TypeError, struct.error):
                pass

    def _refuse(self, why, answer):
        with self.lock:
            self.refused.append(why)
        return answer

    def _handle(self, conn):
        uid, pid = peer_identity(conn)
        if uid is None or uid != os.getuid():
            return self._refuse("connection from uid %s" % uid, "ERR refused")
        request = conn.recv(4096).decode("utf-8", "replace").strip()
        kind, _, ticket = request.partition(" ")
        ticket = ticket.strip()
        if kind != "GET":
            return "ERR refused"
        with self.lock:
            entry = self.tickets.get(ticket)
            if entry is None:
                return "ERR unknown ticket"
            if entry["fetched"]:
                self.refused.append("ticket for %s used twice" % entry["host"])
                return "ERR already used"
            if time.time() - entry["created"] > TICKET_LIFETIME:
                return "ERR ticket expired"
            expected, host, switch, kind = entry["pid"], entry["host"], entry["switch"], entry["login"]
            manual_user = entry["user"]
        # An unbound ticket is refused, never waited for (D29) - and refused BEFORE the
        # pid check: with no pid reported yet `expected` is None, and a parent lookup that
        # fails returns None too, so `None != None` let the check pass and handed the login
        # to a process tmux never started (a same-user process that connects, forks and
        # exits).  Outside the lock: the parent lookup runs `ps` on macOS.
        #
        # Not counted as a refusal: the pane TRuffle is still binding retries on this
        # answer, and every retry would otherwise end up in the user's REFUSED line.
        if expected is None:
            return ERR_UNBOUND
        if pid is None or (pid != expected and parent_pid(pid) != expected):   # ps only when needed
            return self._refuse("pid %s is not the pane for %s" % (pid, host), "ERR wrong process")
        # The login first, the ticket second: spending it on "no login" left the pane to ask
        # for the password with nothing handed over, and `unfetched_hosts` then counted that
        # pane as served - so the user was never told which one it was (user, 2026-12-11).
        if switch and self.server_credentials is not None:
            user, password = self.server_credentials()
        elif kind == "local":
            user, password = self.local_credentials() if self.local_credentials else (None, None)
        elif kind == "manual":
            user, password = manual_user, None        # you type the password in the pane
        else:
            user, password = self.credentials()
        if user is None:                      # nothing for this pane: it asks for the password
            return "ERR no login"
        with self.lock:
            entry = self.tickets.get(ticket)
            if entry is None or entry["fetched"]:     # checked again: single use must be exact
                return "ERR already used"
            entry["fetched"] = True           # spent: nothing may return before the answer
        login = {"user": user, "password": password or ""}
        if switch:
            # Which account this pane reached the terminal server with: the pane names it in
            # its note, and the ticket is the only thing that knows.  It used to travel as a
            # command-line flag of its own, which is a lot of plumbing for one sentence.
            login["server_mode"] = "local" if self.server_credentials is not None else "radius"
        if switch and self.switch_credentials is not None:
            switch_user, switch_password = self.switch_credentials()
            login.update(switch_user=switch_user or "", switch_password=switch_password or "")
        return "OK " + json.dumps(login)

    @property
    def pending(self):
        """Tickets that could still be fetched - what `wait` waits for.  Gone are the
        expired ones and the ones whose pane has died: neither is ever going to ask."""
        now = time.time()
        with self.lock:
            return any(not e["fetched"] and now - e["created"] <= TICKET_LIFETIME
                       and pane_alive(e["pid"]) for e in self.tickets.values())

    def wait(self, deadline=TICKET_LIFETIME):
        """Give the panes their window to fetch the login, and say whether every one of
        them did.  Ends as soon as no ticket can be fetched any more: a pane that died
        before asking costs a moment, and only one we are still waiting for costs the
        ticket lifetime.  After this the socket is no longer needed."""
        end = time.time() + deadline
        while self.pending and time.time() < end:
            time.sleep(0.05)
        with self.lock:
            return all(e["fetched"] for e in self.tickets.values())

    def unfetched_hosts(self):
        """The devices whose pane never came for its login - it asked you for the password
        itself, and with nine panes open "some panes" is not something you can act on."""
        with self.lock:
            return [e["host"] for e in self.tickets.values() if not e["fetched"]]

    def take_refusals(self):
        with self.lock:
            refused, self.refused = self.refused, []
        return refused

    def close(self):
        """Stop listening and remove the socket; panes that still hold a ticket can no
        longer fetch a login (they ask the user instead) and cannot report back."""
        if self.closed:
            return
        self.closed = True
        try:
            self.server.close()
        except OSError:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)      # the socket and its 0700 directory


def handover_request(path, line):
    """The pane's side: send one request line, return the answer line."""
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(5)
    try:
        conn.connect(path)
        conn.sendall(line.encode("utf-8") + b"\n")
        answer = b""
        while not answer.endswith(b"\n") and len(answer) < 65536:
            chunk = conn.recv(4096)
            if not chunk:
                break
            answer += chunk
        return answer.decode("utf-8", "replace").strip()
    finally:
        conn.close()
