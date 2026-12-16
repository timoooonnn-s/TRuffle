"""Several devices at once: one tmux session, one pane per device or terminal-server line
(D23, D40, D51), and the session log of panes that are already running (pipe-pane, D41)."""

import errno
import os
import shlex
import subprocess
import sys
import time

from . import LAUNCHER, TMUX_OPTION, TMUX_PREFIX
from .credentials import behind_slot, pane_slot
from .logs import log_header, session_log_path
from .terminal import terminal_size
from .theme import eight as eight_colour

MAX_PANES = 9
HISTORY_LIMIT = 20000          # scrollback lines a TRuffle pane keeps
SESSION_PREFIX = TMUX_PREFIX
TMUX_ERRORS = (RuntimeError, OSError, subprocess.SubprocessError)
# Panes start in the tmux SERVER's environment; these decide where a pane reads and writes.
PANE_ENV = ("HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMUX_TMPDIR",
            "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR")


def tmux_run(*args):
    """Run a tmux command.  Returns its stripped output; raises RuntimeError on failure."""
    proc = subprocess.run(["tmux"] + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or "tmux failed")
    return proc.stdout.decode("utf-8", "replace").strip()


def tmux_try(*args):
    """Best effort: cosmetic tmux settings must not break the feature on an old tmux."""
    try:
        tmux_run(*args)
    except TMUX_ERRORS:
        pass


def tmux_batch(*commands):
    """Several tmux commands in ONE tmux client: `tmux a b ; c d`.  Opening nine panes ran
    about a hundred of them, each a fork, an exec and a round trip to the tmux server - on
    a loaded jump host that is most of the wait before the session appears.

    Best effort like tmux_try, with one difference that matters: tmux stops a sequence at
    the first command that fails, so a failed batch is retried one command at a time.  An
    old tmux that does not know ONE of these options must still get the others - a session
    without colours, not a session without its pane titles."""
    argv = []
    for command in commands:
        argv += list(command) + [";"]
    try:
        tmux_run(*argv[:-1])
    except TMUX_ERRORS:
        for command in commands:
            tmux_try(*command)


def truffle_sessions():
    """TRuffle's tmux sessions (of any window) that are still alive, oldest first."""
    try:
        lines = tmux_run("list-sessions", "-F", "#{session_created} #{session_name}").splitlines()
    except TMUX_ERRORS:
        return []
    names = [line.split(" ", 1)[1] for line in sorted(lines) if " " in line]
    return [n for n in names if n.startswith(SESSION_PREFIX)]


def session_exists(session):
    try:
        tmux_run("has-session", "-t", "=" + session)
        return True
    except TMUX_ERRORS:
        return False


def free_session_name():
    """truffle-HHMMSS, with a suffix if that name is taken - two multi-ssh actions in
    the same second would otherwise collide."""
    base = SESSION_PREFIX + time.strftime("%H%M%S")
    name, n = base, 1
    while session_exists(name) and n < 100:
        name, n = "%s-%d" % (base, n), n + 1
    return name


def enter_session(session):
    """Attach until you detach (inside tmux: switch-client).  Returns an error, or ''."""
    if os.environ.get("TMUX"):
        try:
            tmux_run("switch-client", "-t", "=" + session)
            return ""
        except TMUX_ERRORS as e:
            return str(e)
    if not session_exists(session):
        return "the tmux session %s is gone" % session
    try:
        code = subprocess.call(["tmux", "attach-session", "-t", "=" + session])
    except (OSError, subprocess.SubprocessError) as e:
        return "cannot run tmux: %s" % e
    return "" if code == 0 else "tmux attach ended with code %d" % code


SYNC_OPTION = TMUX_OPTION + "sync"            # session option: turn sync on once all panes are in
READY_OPTION = TMUX_OPTION + "in-"            # + pane number: that pane is logged in (or gave up)
SYNC_KEY = "S"                           # Ctrl-b S toggles sync - bound only if it is free
MOUSE_KEY = "m"                          # Ctrl-b m toggles the mouse - likewise


def tmux_output(*args):
    """A tmux command's output, or None when it failed (an unset option, an old tmux)."""
    try:
        return tmux_run(*args)
    except TMUX_ERRORS:
        return None


def prefix_binding(key):
    """The words of the Ctrl-b <key> binding, or None when the key is free.  Key bindings
    belong to the whole tmux server, so one of your own is never replaced."""
    keys = tmux_output("list-keys", "-T", "prefix") or ""
    return next((words for words in (line.split() for line in keys.splitlines())
                 if words[3:4] == [key]), None)


def bind_sync_key():
    """Bind Ctrl-b S to toggle synchronized panes, unless your tmux already uses S.
    Returns the key text for the status bar."""
    bound = prefix_binding(SYNC_KEY)
    if bound is None:
        # an escaped ";" stays inside the binding - a bare one would end bind-key right there
        tmux_try("bind-key", "-T", "prefix", SYNC_KEY, "set-window-option", "synchronize-panes", "\\;",
                 "display-message", "sync #{?pane_synchronized,ON - typing goes to all panes,off}")
    elif "synchronize-panes" not in bound:       # yours, not ours: leave it alone
        return "Ctrl-b :setw synchronize-panes"
    return "Ctrl-b %s" % SYNC_KEY


def bind_mouse_key():
    """Bind Ctrl-b m to toggle the mouse, unless your tmux already uses m.  With the mouse
    on, tmux OWNS it: the terminal's own select-to-copy then needs SHIFT held, in every
    pane - so the toggle matters more than the default (tmux.conf.example).  No -g, so it
    switches the session you are in and not every tmux session on the machine."""
    bound = prefix_binding(MOUSE_KEY)
    if bound is None:
        tmux_try("bind-key", "-T", "prefix", MOUSE_KEY, "set-option", "mouse", "\\;",
                 "display-message", "mouse #{?mouse,ON - Shift selects text,off}")
    elif "mouse" not in bound:                   # yours, not ours: leave it alone
        return "Ctrl-b :set mouse"
    return "Ctrl-b %s" % MOUSE_KEY


# -- the theme, on a tmux session ----------------------------------------------
# tmux names an attribute differently from the theme files; `d` (dim) is not supported
# everywhere, which is why every one of these goes through tmux_try.
TMUX_FLAGS = {"b": "bold", "u": "underscore", "r": "reverse", "d": "dim"}


def tmux_style(spec):
    """(111, -1, 'b') -> 'fg=colour111,bg=default,bold'."""
    fg, bg, flags = spec
    return ",".join(["fg=%s" % ("colour%d" % fg if fg >= 0 else "default"),
                     "bg=%s" % ("colour%d" % bg if bg >= 0 else "default")]
                    + [TMUX_FLAGS[f] for f in flags if f in TMUX_FLAGS])


def style_session(session, theme, basic_colours=False):
    """Give one of our tmux sessions the theme's colours: its pane borders, pane titles,
    status line and copy-mode selection.

    Only the SESSION is styled, never with -g: your own tmux sessions keep whatever you
    set for them.  `window-style` colours the text inside the panes, which for a theme
    whose `text` role is the terminal's own colour (most of them) is a no-op - a theme has
    to ask for it before a device's output is recoloured."""
    style = theme.tmux
    if basic_colours:                 # an 8-colour terminal: the nearest basic colour
        style = dict((name, eight_colour(spec)) for name, spec in style.items())
    target = session_target(session)
    text = theme.palette["text"] if not basic_colours else eight_colour(theme.palette["text"])
    tmux_batch(*([("set-option", "-t", target, option, tmux_style(spec))
                  for option, spec in (("status-style", style["status"]),
                                       ("status-left-style", style["status_key"]),
                                       ("status-right-style", style["status"]),
                                       ("message-style", style["status_key"]))]
                 + [("set-window-option", "-t", target, option, tmux_style(spec))
                    for option, spec in (("pane-border-style", style["border"]),
                                         ("pane-active-border-style", style["border_active"]),
                                         ("mode-style", style["status_key"]),
                                         ("window-style", text))]
                 # The border carries the pane title, so it is coloured here and not where the
                 # rest of the border formats are set - the title has to stay readable on the
                 # border's colour.
                 + [("set-window-option", "-t", target, "pane-border-format",
                     " #[%s]#{pane_title}#[default] " % tmux_style(style["title"]))]))


def pane_logged_in(pane):
    """A pane is in (or has given up): mark it, and turn sync on when it was the last one.
    Runs in the pane's own TRuffle (--pane), so no state of the main window is needed."""
    if not pane:
        return
    session = tmux_output("display-message", "-p", "-t", pane, "#{session_name}")
    if session:
        tmux_try("set-option", "-t", session_target(session), READY_OPTION + pane.lstrip("%"), "1")
        sync_when_all_in(session)


def session_target(session):
    """-t for an option or a window of exactly this session.  "=name" alone is refused
    by set-option / show-options on tmux 3.x (they want a pane); "=name:" is one."""
    return "=%s:" % session


def sync_when_all_in(session):
    """Turn synchronize-panes on when the session wants it and every pane in it is in.
    Each pane and TRuffle itself call this; it does it once - whoever sees the last pane."""
    target = session_target(session)
    # One read for both: the option that says this session wants sync and the ones every
    # pane sets when it is in are all in `show-options`.  Each of the nine panes runs this,
    # so a read saved here is nine tmux clients saved.
    shown = (tmux_output("show-options", "-t", target) or "").splitlines()
    if ("%s on" % SYNC_OPTION) not in shown:
        return
    panes = (tmux_output("list-panes", "-s", "-t", target, "-F", "#{pane_id}") or "").split()
    ready = set(line.split()[0][len(READY_OPTION):] for line in shown
                if line.startswith(READY_OPTION))
    if panes and all(p.lstrip("%") in ready for p in panes):
        tmux_try("set-option", "-u", "-t", target, SYNC_OPTION)      # once: Ctrl-b S stays yours
        tmux_try("set-window-option", "-t", target, "synchronize-panes", "on")
        tmux_try("display-message", "-t", target, "All panes logged in - sync ON: typing goes to all of them")


def format_text(text):
    """Text for a tmux argument that expands formats, with every '#' doubled: a CSV name
    like 'sw #{pane_id}' would otherwise be expanded by tmux itself (D44).  Needed for
    pipe-pane (the shell command) and for `select-pane -T` (the pane title)."""
    return text.replace("#", "##")


def shell_command(argv):
    """argv quoted for the shell, every '#' doubled: pipe-pane expands tmux formats before
    the shell runs, so a CSV name like 'sw #{pane_id}' was expanded (D44)."""
    return format_text(" ".join(shlex.quote(a) for a in argv))


def back_key():
    """The tmux key that brings you back to TRuffle.  Started from a plain terminal that
    is `Ctrl-b d`, which detaches the pane session.  Inside tmux, TRuffle is a session of
    the same client, so detaching would drop the whole client: `Ctrl-b L` is the way back."""
    return "Ctrl-b L" if os.environ.get("TMUX") else "Ctrl-b d"


def pipe_command(path, header):
    """What tmux runs to record a pane that is already running (pipe-pane): TRuffle
    itself, writing what the pane shows to a session log."""
    return shell_command([sys.executable, LAUNCHER, "--log-sink", path, header])


def record_pane(cfg, pane, name, host, user):
    """Record one pane into a new session log via pipe-pane.  `-o` TOGGLES - it opens a
    pipe only when the pane has none and CLOSES an existing one - so the caller must know
    the pane has no pipe: `PaneSessions.record` checks `#{pane_pipe}` first, and a pane
    that is just starting up has none.  The recorder creates the file, so a pipe that
    fails leaves none.  Returns an error or None."""
    try:
        path = session_log_path(cfg, name, host)
        if not os.access(cfg.log_dir, os.W_OK):
            raise OSError(errno.EACCES, "not writable", cfg.log_dir)
    except OSError as e:
        return "cannot write session log: %s" % e
    try:
        tmux_run("pipe-pane", "-o", "-t", pane, pipe_command(path, log_header(name, host, user)))
    except TMUX_ERRORS as e:
        return "cannot record the tmux pane: %s" % e
    return None


class PaneTarget(object):
    """What one pane connects to: a device by ssh, or one line of a terminal server."""

    def __init__(self, dev, line=None):
        self.dev, self.line = dev, line

    @property
    def console(self):
        return self.line is not None

    @property
    def name(self):
        return self.dev.name if self.line is None else "%s line %d" % (self.dev.name, self.line)


def pane_command(cfg, socket_path, ticket, host, name, console=None, login="radius", user=None):
    """TRuffle in --pane mode: the ticket, never the password.  console: (line, login) for
    a terminal-server line; login: a saved device's (D56) and user its ssh user, for when the
    ticket cannot be fetched.  (new-session and split-window do not
    expand tmux formats, so shell quoting is enough.)"""
    argv = ["env"] + ["%s=%s" % (k, os.environ[k]) for k in PANE_ENV if os.environ.get(k)]
    argv += [sys.executable, LAUNCHER]
    if cfg.config_file:
        argv += ["--config", cfg.config_file]
    argv += cfg.live.pane_args()         # what is switched on right now, Ctrl-G included
    if console:
        argv += ["--pane-console", str(console[0]), console[1]]
    if login != "radius":
        argv += ["--pane-login", login]
    if user:
        argv += ["--pane-user", user]
    argv += ["--pane", socket_path, ticket, host, name]
    return " ".join(shlex.quote(a) for a in argv)


def open_panes(cfg, targets, handover, mode=None, server_mode="radius", users=None,
               theme=None, basic_colours=False):
    """Create a tmux session with one pane per PaneTarget (a bare device is an ssh pane).
    mode / server_mode: the device and terminal-server login of the console panes;
    users: the ssh user held in each slot, {"own": ..., "local": ..., "server": ...};
    theme: the colours to style the session with (None leaves tmux's own).
    Returns the session name and {pane id: target} - the pane title cannot be trusted for
    that, a device can set it.

    Every pane is told the user it logs in as, not only the ones with a login of their own
    (D56): a pane whose ticket does not reach it asks for the password itself, and without
    the user it asked for the account the jump host runs as instead of yours."""
    session = free_session_name()
    panes = {}
    targets = [t if isinstance(t, PaneTarget) else PaneTarget(t) for t in targets]

    held = users or {}

    def pane_argv(target, *where):
        """The tmux command that starts one pane, and the ticket that pane will fetch.

        The slot says where its login comes from (credentials.pane_slot); `login` is the
        device's own kind, which is a different thing - the pane only shows it, in the
        prompt it falls back to and in the note it writes when a login is refused."""
        dev = target.dev
        login = "radius" if target.console else dev.login
        slot = pane_slot(target.console, login, server_mode)
        user = dev.user if slot is None else held.get(slot)
        ticket = handover.issue(dev.host, slot, console=target.console, user=user,
                                behind=behind_slot(mode) if target.console else None)
        command = pane_command(cfg, handover.path, ticket, dev.host, dev.name,
                               (target.line, mode) if target.console else None, login, user)
        return ticket, list(where) + ["-P", "-F", "#{pane_pid} #{pane_id}", command]

    rows, cols = terminal_size() or (24, 80)          # a detached session would default to 80x24
    tickets, argv = [], []
    for i, target in enumerate(targets):
        if i:
            ticket, one = pane_argv(target, "split-window", "-t", session)
            # Re-tiled after EVERY split, not once at the end: tmux splits the active pane,
            # and by the fifth one there is no room left in it for another.
            one += [";", "select-layout", "-t", session, "tiled"]
        else:
            ticket, one = pane_argv(target, "new-session", "-d", "-s", session,
                                    "-x", str(cols), "-y", str(rows))
            # How much scrollback a pane keeps is the one thing that decides whether a config
            # dump that scrolled past is still there at all (tmux's own default is 2000 lines,
            # and the terminal's scrollbar cannot reach any of it).  A SESSION option, so the
            # user's other tmux sessions are untouched.  Set before the splits: tmux 3.x
            # applies it to the pane that already exists, an older one only to later panes.
            one += [";", "set-option", "-t", session, "history-limit", str(HISTORY_LIMIT)]
        tickets.append(ticket)
        argv += one + [";"]
    try:
        # Every pane in ONE tmux client, which is the whole point: nine of them were nine
        # forks and nine round trips before the first login could even be handed over.  The
        # panes therefore start before their tickets are bound - which is a case the pane
        # side already has to handle (it retries on ERR_UNBOUND), because tmux has always
        # started a pane before its pid came back.
        out = tmux_run(*argv[:-1])
        lines = [line for line in out.splitlines() if line.strip()]
        if len(lines) != len(targets):
            # Each pane prints one "pid pane_id" line, in the order the commands ran, and
            # that order is the only thing tying a ticket to a pane.  Fewer lines than panes
            # means they cannot be paired, so none of them is.
            raise RuntimeError("tmux reported %d of %d panes" % (len(lines), len(targets)))
        titles = []
        for target, ticket, line in zip(targets, tickets, lines):
            pid, _, pane_id = line.strip().partition(" ")
            handover.bind(ticket, int(pid or 0))
            panes[pane_id] = target
            titles.append(("select-pane", "-t", pane_id, "-T",
                           format_text("%s (%s)" % (target.name, target.dev.host))))
        tmux_batch(*titles)
    except BaseException:
        tmux_try("kill-session", "-t", "=" + session)       # never leave half a session behind
        raise
    # Synchronized panes (review 2026-12-06: "the first thing I always do").  Off until
    # every pane is logged in: typing while a pane still waits at its password prompt
    # would go in AS the password - into nine panes at once, nine refused logins on one
    # RADIUS account.  Each pane says when it is in (pane_logged_in); the last one turns
    # sync on.  Never with a console pane: a terminal-server line has a login of its own.
    consoles = any(t.console for t in targets)
    wants_sync = not consoles and len(targets) > 1
    # The key bindings first: they are tmux SERVER options, they can be refused (a key you
    # bound yourself is left alone), and what they return goes into the status line below.
    sync_key, mouse_key = bind_sync_key(), bind_mouse_key()
    options = [("set-window-option", "-t", session, "synchronize-panes", "off"),
               # The mouse: the wheel scrolls a pane's history, which is what you reach for
               # first in a pane that has scrolled away (user, 2026-12-15).  A SESSION
               # option, unlike set-clipboard - our sessions get it and your own tmux keeps
               # whatever it had.  tmux then owns the mouse, so selecting text needs SHIFT:
               # Ctrl-b m drops it for a moment.
               ("set-option", "-t", session_target(session), "mouse", "on"),
               ("set-window-option", "-t", session, "pane-border-status", "top"),
               # The plain format before the coloured one, and ALWAYS: the border bar is
               # switched on a line above, and without a format tmux fills it with its own
               # default (the pane index and the running command) instead of the pane title,
               # which is the device's name.  style_session puts a coloured version over it.
               ("set-window-option", "-t", session, "pane-border-format", " #{pane_title} "),
               ("set-option", "-t", session, "status-left", "[TRuffle]  "),
               # status-right is a tmux format: the SYNC marker follows the window option
               # live, also when you switch it yourself.
               ("set-option", "-t", session, "status-right",
                "#{?pane_synchronized,#[reverse] SYNC: typing goes to ALL panes #[noreverse]  ,}"
                " %s = back to TRuffle   %s = sync on/off   %s = mouse (Shift selects)   "
                "Ctrl-b o = next pane   Ctrl-b [ = scroll/copy "
                % (back_key(), sync_key, mouse_key)
                + ("  console: log out, then Ctrl-Q " if consoles else "")),
               ("set-option", "-t", session, "status-right-length", "230")]
    if os.environ.get("TMUX"):
        # Inside tmux the client is in TRuffle's own session: with tmux's default
        # detach-on-destroy the last pane logging out would drop the whole client instead
        # of leaving the client where it was.
        options.append(("set-option", "-t", session, "detach-on-destroy", "off"))
    if wants_sync:
        options.append(("set-option", "-t", session_target(session), SYNC_OPTION, "on"))
    tmux_batch(*options)
    if wants_sync:
        sync_when_all_in(session)            # every pane may be in already
    if theme is not None:
        style_session(session, theme, basic_colours)
    return session, panes


class PaneSessions(object):
    """The tmux sessions THIS window opened, and what is in which pane."""

    def __init__(self):
        self.mine = []                 # session names, oldest first
        self.panes = {}                # session -> {pane id: (PaneTarget, ssh user)}
        self.foreign = False           # the only live sessions are not ours
        self.ended = []                # ours that ended, not yet reported (take_ended)
        self.checked_at = 0.0

    def add(self, session, panes, user_for):
        """panes: {pane id: PaneTarget}; user_for: target -> the ssh user of its pane."""
        self.mine.append(session)
        self.panes[session] = dict((pane, (t, user_for(t))) for pane, t in panes.items())

    def consoles(self, sessions):
        """The console panes among these sessions: closing them leaves the device consoles
        behind them logged in (D51), so Ctrl-K has to say so."""
        return [t.name for s in sessions for t, _ in self.panes.get(s, {}).values() if t.console]

    def refresh(self):
        """Ask tmux now.  Returns the sessions Ctrl-T / Ctrl-K act on: ours, else any TRuffle
        session (`foreign`).  Ours that ended wait in `ended`."""
        alive = set(truffle_sessions())
        self.ended += [s for s in self.mine if s not in alive]
        self.mine = [s for s in self.mine if s in alive]
        self.panes = dict((s, p) for s, p in self.panes.items() if s in self.mine)
        self.checked_at = time.time()
        self.foreign = not self.mine and bool(alive)
        return self.mine or sorted(alive)

    def take_ended(self):
        ended, self.ended = self.ended, []
        return ended

    def record(self, cfg, on):
        """Session log on/off for our running panes (D41).  Returns (panes changed, error or
        None, sessions it could not reach)."""
        self.refresh()
        changed, others = 0, [s for s in truffle_sessions() if s not in self.mine]
        for session in self.mine:
            ours = self.panes.get(session, {})
            try:
                listed = tmux_run("list-panes", "-s", "-t", "=" + session, "-F", "#{pane_id} #{pane_pipe}")
            except TMUX_ERRORS:
                continue
            for line in listed.splitlines():
                pane, _, piping = line.partition(" ")
                if pane not in ours or (piping == "1") == on:
                    continue                         # not ours, or already as wanted
                target, user = ours[pane]
                if on:
                    error = record_pane(cfg, pane, target.name, target.dev.host, user)
                else:
                    try:
                        tmux_run("pipe-pane", "-t", pane)        # no command: stop recording
                        error = None
                    except TMUX_ERRORS as e:
                        error = "cannot stop recording %s: %s" % (target.name, e)
                if error:
                    return changed, error, others
                changed += 1
        return changed, None, others

    def restyle(self, theme, basic_colours=False):
        """A theme was picked while our panes are running: give it to them now, so the
        choice is not only visible after the next multi-ssh."""
        for session in self.refresh() if self.mine else []:
            style_session(session, theme, basic_colours)

    def close(self, sessions):
        """Kill them - you closed them, so they are not reported as "ended"."""
        for session in sessions:
            tmux_try("kill-session", "-t", "=" + session)
        self.refresh()
        self.ended = [s for s in self.ended if s not in sessions]
