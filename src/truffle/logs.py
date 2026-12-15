"""Session logs (what a device showed you), the debug log (what happened around a login),
and finding them again.  Every file is created 0600 in a 0700 folder (D8)."""

import os
import re
import shlex
import stat
import time

from . import private_dir
from .inventory import days_text
from .session import EscapeStripper


# What session_log_path names a file - the only files the cleanup ever deletes.
SESSION_LOG_NAME = re.compile(r"^[0-9]{8}-[0-9]{6}_[A-Za-z0-9_.-]+\.log$")
DEBUG_LOG_MAX = 1 << 20      # debug.log is support data: over 1 MB it moves to debug.log.1
LIVE_LOG_SECONDS = 3600      # the size cleanup never deletes a log written to this recently


def session_log_path(cfg, name, host):
    """Where a new session log goes; creates the 0700 log folder - and its parents, or the
    log NAMES (every device, and when) would be readable by anyone.  Raises OSError."""
    private_dir(cfg.log_dir)
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name or host)[:60]
    return os.path.join(cfg.log_dir, "%s_%s.log" % (time.strftime("%Y%m%d-%H%M%S"), safe))


def log_header(name, host, user):
    return "# TRuffle session log: %s (%s) as %s, %s\n" % (name, host, user, time.strftime("%Y-%m-%d %H:%M:%S"))


def open_log_file(path):
    """Open (or create, 0600) a log file for appending.  O_NOFOLLOW: never through a symlink."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600), "ab")


class SessionLog(object):
    """--log: one 0600 log file for one session; written by run_session."""

    def __init__(self, cfg, name, host, user):
        self.path = session_log_path(cfg, name, host)
        self.file = open_log_file(self.path)
        try:
            self.file.write(log_header(name, host, user).encode("utf-8"))
        except OSError:
            self.file.close()
            raise

    def write(self, data):
        self.file.write(data)

    def flush(self):
        self.file.flush()

    def close(self):
        self.file.close()


def open_session_log(cfg, name, host, user):
    """Returns (SessionLog or None, error text or None)."""
    try:
        return SessionLog(cfg, name, host, user), None
    except OSError as e:
        return None, "cannot write session log: %s" % e


def log_sink(path, header):
    """`truffle --log-sink FILE HEADER` (tmux pipe-pane): header, then stdin without escape
    sequences, into FILE (0600).  tmux pipes what a pane SHOWS, never what is typed."""
    try:
        out = open_log_file(path)
    except OSError:
        return 1
    strip = EscapeStripper()
    with out:
        out.write(header.encode("utf-8"))
        for chunk in iter(lambda: os.read(0, 65536), b""):
            out.write(strip.feed(chunk))
            out.flush()
        out.write(strip.flush())
    return 0


def write_debug_report(cfg, name, host, argv, password, result):
    """--debug: append this login's command, events and output BEFORE the login to
    debug.log (0600) - never the password, never the session.  Returns an error or None."""
    lines = [
        "=== %s  %s (%s)" % (time.strftime("%Y-%m-%d %H:%M:%S"), name, host),
        "command      : %s" % " ".join(shlex.quote(a) for a in argv),
        "password     : %s" % ("stored, TRuffle types it" if password else "none stored, you type it"),
    ] + ["event        : %s" % e for e in result.events] + [
        "exit code    : %s   session started: %s   failed: %s   auth failed: %s   host key changed: %s" % (
            result.exit_code, result.started, result.failed, result.auth_failed, result.hostkey_changed),
        "last line    : %s" % result.last_line,
        "before login :",
    ] + ["  | " + line for line in result.pre_login.strip("\n").split("\n")[-40:]] + [""]
    path = cfg.debug_log
    try:
        private_dir(cfg.state_dir)
        rotate_debug_log(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return None
    except OSError as e:
        return "cannot write %s: %s" % (path, e.strerror or e)


def rotate_debug_log(path, limit=DEBUG_LOG_MAX):
    """debug.log over `limit` becomes debug.log.1 (replacing the previous one), so it never
    grows without end - one rotation is plenty for a support file (D50)."""
    try:
        if os.lstat(path).st_size > limit:
            os.replace(path, path + ".1")
    except FileNotFoundError:
        pass


def prune_logs(cfg, now=None):
    """Keep the log folder from flooding the disk, at every start (D50, review 2026-12-06):

    1. session logs nobody has written to for log_keep_days go (0 = no age limit);
    2. then, while the rest is over log_max_mb in all, the oldest go (0 = no size limit) -
       but never one written in the last LIVE_LOG_SECONDS: a running tmux pane may still
       be writing it.

    Only files named like a session log, directly in log_dir, plain files (a symlink is left
    alone).  A log you want to keep goes out of the folder.  Returns (deleted, error or None)."""
    if not cfg.log_keep_days and not cfg.log_max_mb:
        return 0, None
    now = time.time() if now is None else now
    try:
        names = os.listdir(cfg.log_dir)
    except FileNotFoundError:
        return 0, None
    except OSError as e:
        return 0, "cannot clean up %s: %s" % (cfg.log_dir, e.strerror or e)
    files, error = [], None                      # (mtime, size, path) of every session log
    for name in names:
        if not SESSION_LOG_NAME.match(name):
            continue
        path = os.path.join(cfg.log_dir, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            files.append((st.st_mtime, st.st_size, path))
    files.sort()                                 # oldest first
    cutoff = now - cfg.log_keep_days * 86400 if cfg.log_keep_days else None
    total = sum(size for _, size, _ in files)
    limit = cfg.log_max_mb * (1 << 20)
    deleted = 0
    for mtime, size, path in files:
        too_old = cutoff is not None and mtime < cutoff
        too_big = bool(limit) and total > limit and mtime < now - LIVE_LOG_SECONDS
        if not (too_old or too_big):
            continue
        try:
            os.unlink(path)
        except OSError as e:
            error = "cannot delete the old log %s: %s" % (path, e.strerror or e)
            continue
        deleted += 1
        total -= size
    return deleted, error


def keep_text(cfg):
    """How the cleanup treats old logs, for --check and the log page."""
    parts = []
    if cfg.log_keep_days:
        parts.append("deleted after %s without a change (log_keep_days)" % days_text(cfg.log_keep_days))
    if cfg.log_max_mb:
        parts.append("the oldest go once all of them pass %d MB (log_max_mb)" % cfg.log_max_mb)
    return "; ".join(parts) if parts else "kept forever (log_keep_days = 0, log_max_mb = 0)"


def log_note(result):
    """' - session log NAME' for the footer: the file name only, Ctrl-G f has the path."""
    if not result.log_path:
        return ""
    return " - session log %s (Ctrl-G f: full path)" % os.path.basename(result.log_path)


def logs_since(cfg, since):
    """Session logs (panes' too) and the debug log written since `since`, oldest first."""
    candidates = [cfg.debug_log]
    try:
        candidates += [os.path.join(cfg.log_dir, n) for n in os.listdir(cfg.log_dir) if n.endswith(".log")]
    except OSError:
        pass
    found = []
    for path in candidates:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            continue
        if mtime >= since:
            found.append((mtime, path))
    return [path for _, path in sorted(found)]
