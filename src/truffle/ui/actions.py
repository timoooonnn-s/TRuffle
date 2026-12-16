"""What the ssh command does from the main screen: one device, a terminal-server line, or
several devices and terminal-server lines in tmux (D51) - plus the background duties that come with held logins (the
password lifetime, a pane that reported a wrong password, tmux sessions that ended)."""

import os
import time

from ..config import valid_user
from ..connect import pause_on_failure, record_attempt, ssh_flow
from ..console import ConsoleLogin, console_user, lines_text
from ..credentials import as_sentence, behind_slot, minutes_text, pane_slot, slots_needed
from ..handover import Handover
from ..logs import log_note
from ..results import SSH_FAILED
from ..terminal import which
from ..tmux import MAX_PANES, TMUX_ERRORS, PaneTarget, back_key, enter_session, open_panes
from .dialogs import console_dialog, login_dialog

SESSION_POLL = 3.0          # seconds between looks at our tmux sessions
QUICK_WAIT = 5.0            # panes normally take their login well inside this


def panes_that_ask(targets, creds, server_mode="radius"):
    """The devices TRuffle holds no password for.  Those panes ask you at the device, and
    their ticket is served all the same - so the handover never learns of them, and one
    pane of nine left at a prompt went unnamed (user, 2026-12-11, "lost one again").

    Known before tmux opens, from the login slot each pane is handed (a manual device has
    none, which is what asking means).  By device name, so a terminal server's lines read
    as the one server."""
    asking = set()
    for t in targets:
        login = creds.login(pane_slot(t.console, t.dev.login, server_mode))
        if login is None or login.password is None:
            asking.add(t.dev.name)
    return asking


class Actions(object):

    def __init__(self, cfg, screen, lst, store, results, creds, panes):
        self.cfg, self.screen, self.lst = cfg, screen, lst
        self.store, self.results, self.creds, self.panes = store, results, creds, panes
        self.authfail_seen = 0.0       # the last pane login failure already acted on
        self.local_servers = set()     # terminal servers our panes reached with their local account
        self.local_hosts = set()       # saved devices our panes reached with the local account (D56)

    def message(self, *args, **kw):
        self.screen.message(*args, **kw)

    # -- logins -------------------------------------------------------------------

    def ask_login(self, error=None, server=None):
        """Your own login, asked once and kept.  Returns the Login, or None on ESC.
        server: the terminal server it is asked for, so the window says what it is for."""
        if self.creds.own is None:
            entered = login_dialog(self.screen, self.creds.last_user or self.cfg.user, error=error, server=server,
                                   lifetime=self.cfg.password_lifetime)
            if entered is None:
                return None
            self.creds.set_own(*entered)
        return self.creds.own

    def ask_local_login(self, server=None, error=None, device=None):
        """The devices' local account, asked once and kept - for the device behind a
        terminal server, or for `device`, one of yours set to it (D56)."""
        if self.creds.local is None:
            entered = login_dialog(self.screen, self.creds.last_local_user, local_for=server, error=error,
                                   local_device=device, lifetime=self.cfg.password_lifetime)
            if entered is None:
                return None
            self.creds.set_local(*entered)
        return self.creds.local

    def ask_server_login(self, server, error=None):
        """A terminal server's own local account (D54), asked once and kept."""
        if self.creds.server is None:
            entered = login_dialog(self.screen, self.creds.last_server_user, error=error, local_server=server,
                                   lifetime=self.cfg.password_lifetime)
            if entered is None:
                return None
            self.creds.set_server(*entered)
        return self.creds.server

    def forget_logins(self, why, slot=None):
        """Ctrl-G: drop the login in `slot`, or every one held.  The message names what
        really went - it said "Password forgotten" while the local accounts went with it."""
        gone = self.creds.forget(slot)
        self.message("%s forgotten (%s) - you will be asked again."
                     % (as_sentence(gone) or "Nothing", why), seconds=15)

    # -- one device -----------------------------------------------------------------

    def ssh(self, dev):
        """A device: your login, the local account, or - manual - none at all (D56)."""
        if dev.login == "manual":
            self._report(dev, dev.name, self._run(dev, dev.name, dev.user, None, None))
        else:
            self._connect(dev, dev.name, lambda login: login.user, local=dev.login == "local")

    def console(self, dev):
        """A terminal server: ask which lines and who logs in - at the terminal server
        (your login, or its local account: D54) and at the device behind it.  One line runs
        here, as user:<port>; several open one tmux pane each (D51)."""
        return self.with_consoles([dev], [])

    def with_consoles(self, servers, devices):
        """ssh on terminal servers - alone, or marked together with other devices, which
        get an ssh pane next to the console panes.  Returns the keys of the devices that
        were opened (empty = nothing), so the caller keeps the marks of the rest."""
        choice = self.ask_lines(servers, len(devices))
        if choice is None:
            self.message("Console cancelled")
            return set()
        lines, mode, server_mode = choice
        server = servers[0].name if len(servers) == 1 else "the terminal servers"
        # A server whose line field was left empty means its OWN command line, which is a
        # plain ssh like any other device: no :port in the username, no second login
        # behind a serial line.  Keeping it a plain ssh is the point - nothing in the
        # password handover has to know about it.
        pairs = list(zip(servers, lines))
        cli_only = [s for s, ls in pairs if not ls]
        with_lines = [(s, ls) for s, ls in pairs if ls]
        targets = ([PaneTarget(d) for d in devices + cli_only]
                   + [PaneTarget(s, n) for s, ls in with_lines for n in ls])
        if len(targets) > 1:
            return self.many(targets, mode, server_mode)      # it asks for what its panes need
        if cli_only:                     # one target, and it is a server's own CLI
            self.ssh(cli_only[0])
            return set([cli_only[0].key])
        # One line.  `_connect` asks for the login this pane needs itself, retrying on a
        # refused password - but the one TRuffle types at the device BEHIND the line has
        # to be held before the session starts, so it is asked for here.
        dev, line = with_lines[0][0], with_lines[0][1][0]
        if not self.ask_slots(slots_needed(targets, mode, server_mode), server, "Console cancelled"):
            return set()
        self._connect(dev, "%s line %d" % (dev.name, line), lambda login: console_user(login.user, line),
                      console=lambda: ConsoleLogin(*self.held_login(behind_slot(mode)), mode=mode,
                                                   server_mode=server_mode, notes=self.screen.notes()),
                      mode=mode, server_local=server_mode == "local")
        return set([dev.key])

    def ask_lines(self, servers, others):
        """The console window, filled with what you used last on each terminal server.
        Returns ([[line, ...] per server], mode, server mode) or None; the choice is
        remembered per terminal server, the logins are one for all in the window."""
        remembered = [self.store.console_choice(s.key) for s in servers]
        user = self.creds.own.user if self.creds.own else (self.creds.last_user or self.cfg.user or "user")
        local = self.creds.local.user if self.creds.local else None
        server_user = self.creds.server.user if self.creds.server else (self.creds.last_server_user or None)
        choice = console_dialog(self.screen, [(s.name, lines_text(r[0])) for s, r in zip(servers, remembered)],
                                remembered[0][1], user, local, others, remembered[0][2], server_user)
        if choice is not None:
            for s, ls in zip(servers, choice[0]):
                self.store.save_console_choice(s.key, ls, choice[1], choice[2])
        return choice

    def wait_for_panes(self, handover, panes):
        """Let the panes fetch their logins, and keep the screen moving while they do.
        Normally they are all in well inside QUICK_WAIT; one pane that never asks holds the
        rest for the whole ticket lifetime, and half a minute of a screen that does not
        move is indistinguishable from TRuffle having hung.  No key is read: there is
        nothing to cancel here - the panes are already open and logging themselves in."""
        if handover.wait(deadline=QUICK_WAIT):
            return
        while handover.pending:
            self.message("Waiting for %d of %d panes to take their login ..."
                         % (len(handover.unfetched_hosts()), panes), seconds=30)
            self.screen.backdrop()
            self.screen.scr.refresh()
            if handover.wait(deadline=1.0):
                return

    def held_login(self, slot):
        """(user, password) held in `slot`, or (None, None) - what the panes fetch, and
        what TRuffle types at the device behind a terminal-server line.  Read when it is
        asked for, so a password re-typed in the meantime counts."""
        login = self.creds.login(slot)
        return (login.user, login.password) if login else (None, None)

    def ask_slots(self, slots, server=None, cancelled="ssh cancelled"):
        """Ask for every login in `slots` that is not held yet, in the order they happen:
        the terminal server, then the device.  True, or False on ESC.  server: the terminal
        server they are asked for, so the windows say what they are for."""
        asking = (("server", lambda: self.ask_server_login(server or "the terminal servers")),
                  ("own", lambda: self.ask_login(server=server)),
                  ("local", lambda: self.ask_local_login(server) if server else
                   self.ask_local_login(device="your local devices")))
        for slot, ask in asking:
            if slot in slots and ask() is None:
                self.message(cancelled)
                return False
        return True

    def _connect(self, dev, label, ssh_user, console=None, mode=None, server_local=False, local=False):
        """Login, connect, record; a refused password is wiped and asked again (D3).
        ssh_user maps the login to the ssh user (terminal server: user:port).
        server_local: the terminal server takes its local account, not yours (D54).
        local: one of your devices that takes the devices' local account (D56)."""
        error = None
        while True:
            if local:
                login = self.ask_local_login(error=error, device=dev.name)
            elif server_local:
                login = self.ask_server_login(dev.name, error)
            else:
                login = self.ask_login(error, server=dev.name if console else None)
            if login is None:
                self.message("%s cancelled" % ("Console" if console else "ssh"))
                return
            user = ssh_user(login)
            if not valid_user(user):
                # Not console_login, as this used to say: that option was retired and is
                # a fixed {user}:{port} now, so the only part that can be wrong is the
                # login name itself.
                self.message("'%s' is not a usable ssh username - check the login name you entered" % user,
                             error=True, seconds=12)
                return
            result = self._run(dev, label, user, login.password, console)
            if not result.auth_failed:
                break
            # The wrong password goes, only that one: on a terminal server the device's
            # local account stays.
            self.creds.forget_login(login)
            error = "Login failed for '%s' on %s - please re-enter." % (user, dev.name)
        self._report(dev, label, result, mode)

    def _run(self, dev, label, user, password, console):
        """One attempt with the terminal handed to ssh.  The outcome is recorded while
        still outside curses, before any 'press a key'."""
        notes = self.screen.notes()

        def record(result):
            record_attempt(self.store, self.results, dev.host, dev.key, result)
        self.screen.leave()
        try:
            result = ssh_flow(self.cfg, label, dev.host, user, password, notes, record, console=console)
            pause_on_failure(notes, label, result, "return to TRuffle")
        finally:
            self.screen.resume()
        self.lst.status_changed(dev, force=True)        # is:recent, ssh: searches, status sorts
        return result

    def _report(self, dev, label, result, mode=None):
        reason = self.results.why("ssh", dev.host)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
        elif result.prompt_missed:
            self.message("%s: no password prompt recognised - you had to type it yourself. "
                         "Run 'truffle --debug' and connect again to see what the device sent."
                         % dev.name, error=True, seconds=20)
        elif result.hostkey_changed:
            self.message("%s: %s" % (dev.name, reason), error=True, seconds=15)
        elif reason and self.results.get("ssh", dev.host) == SSH_FAILED:
            self.message("%s: ssh failed - %s" % (label, reason), error=True, seconds=10)
        elif reason:
            # A reason on a login that WORKED: you got in without the wrapper (D61).  Worth
            # saying, and not in red - "ssh failed - connected with plain ssh" would be a lie.
            self.message("%s: %s" % (label, reason), seconds=12)
        elif result.switch_refused:
            self.message("%s: the device refused the %s login, so you logged in by hand - "
                         "the password is kept%s" % (label, mode, log_note(result)), seconds=12)
        elif result.console_closed:
            self.message("Console closed: %s%s" % (label, log_note(result)))
        else:
            self.message("Disconnected from %s%s" % (label, log_note(result)))

    # -- several devices -------------------------------------------------------------

    def many(self, targets, mode=None, server_mode="radius"):
        """One tmux session, a pane per device or terminal-server line (PaneTargets; a bare
        device is an ssh pane), one login.  mode: the device login of the console panes,
        server_mode: who logs in at their terminal servers (D54).  Returns the keys of the
        devices that got a pane - the ones past MAX_PANES did not, and keep their mark."""
        targets = [t if isinstance(t, PaneTarget) else PaneTarget(t) for t in targets]
        if not self.cfg.tmux or not which("tmux"):
            why = "tmux mode is off (tmux = yes in truffle.conf)" if not self.cfg.tmux else "tmux is not installed"
            if any(t.console for t in targets):
                self.message("%s - several console lines at once need it. Open one line at a time." % why,
                             error=True, seconds=12)
            else:
                self.message("%s - connecting to several devices at once needs it. Marks still decide what "
                             "ping checks; ESC (empty search) clears them to ssh one." % why, error=True, seconds=12)
            return set()
        left_out = [t.name for t in targets[MAX_PANES:]]
        targets = targets[:MAX_PANES]
        consoles = [t for t in targets if t.console]
        server_name = (consoles[0].dev.name if len(set(t.dev.name for t in consoles)) == 1
                       else "the terminal servers") if consoles else None
        slots = slots_needed(targets, mode, server_mode)
        if not self.ask_slots(slots, server_name, "Console cancelled" if consoles else "ssh cancelled"):
            return set()
        own, local, server = (self.creds.login(s) if s in slots else None
                              for s in ("own", "local", "server"))
        try:
            handover = Handover(self.held_login)
        except OSError as e:
            self.message("cannot open the login handover for the panes: %s" % e, error=True, seconds=15)
            return set()
        # The user each pane logs in as.  A pane that cannot fetch its ticket asks for the
        # password itself, and has to ask for the right account (user, 2026-12-08).
        users = dict((slot, self.creds.login(slot).user) for slot in slots)
        try:
            session, panes = open_panes(self.cfg, targets, handover, mode, server_mode, users,
                                        self.screen.th.theme, self.basic_colours())
        except TMUX_ERRORS + (ValueError,) as e:
            handover.close()
            self.message("tmux failed: %s" % e, error=True, seconds=15)
            return set()
        opened = set(t.dev.key for t in targets)       # what a mark was actually spent on
        hosts = set(t.dev.host for t in targets if t.console)
        self.local_servers = (self.local_servers | hosts) if server else (self.local_servers - hosts)
        hosts = set(t.dev.host for t in targets if not t.console)
        self.local_hosts = (self.local_hosts - hosts) | set(t.dev.host for t in targets
                                                            if not t.console and t.dev.login == "local")

        def pane_user(t):
            login = self.creds.login(pane_slot(t.console, t.dev.login, server_mode)) or t.dev
            return console_user(login.user, t.line) if t.console else login.user

        self.panes.add(session, panes, pane_user)
        self.message("Starting %d panes and logging them in ..." % len(targets), seconds=30)
        self.screen.backdrop()                         # the wait is short, but never silent
        self.screen.scr.refresh()
        self.wait_for_panes(handover, len(targets))
        asked_themselves = handover.unfetched_hosts()   # by host: a console's is its terminal server
        handover.close()                               # the socket is not needed any more
        refused = handover.take_refusals()
        error = self.enter(session)                    # also picks up what the panes wrote
        # A pane may have reported a wrong password while we were in tmux; that message
        # matters most, so it leads the line - a long one is cut off at the right edge.
        own_lost = own is not None and self.creds.own is not own
        server_lost = server is not None and self.creds.server is not server
        local_lost = local is not None and self.creds.local is not local
        lost = own_lost or server_lost or local_lost
        lead = ("%s was wrong and has been dropped - you will be asked again.  %s  "
                % ("Your RADIUS login" if own_lost else "The terminal server's local account" if server_lost
                   else "The local account", self.screen.sym["sep"])) if lost else ""
        if error:
            self.message("%stmux session %s started, but could not show it: %s" % (lead, session, error),
                         error=True, seconds=15)
            return opened
        consoles = sum(1 for t in targets if t.console)
        what = "%d pane%s" % (len(targets), "" if len(targets) == 1 else "s")
        if consoles:
            what += " (%d console%s)" % (consoles, "" if consoles == 1 else "s")
        note = lead + "%s in tmux session %s" % (what, session)
        # Named, not counted: with nine panes open "some panes" is nothing you can act on.
        # The device name, so a terminal server's lines read as the one server.  The two
        # are kept apart because they mean different things: the first is TRuffle holding
        # no password for that pane, the second is a pane that should have been logged in
        # and was not - the one worth telling us about (user, 2026-12-11).
        names = dict((t.dev.host, t.dev.name) for t in targets)
        asks = panes_that_ask(targets, self.creds, server_mode)
        # What TRuffle knew in advance stays in the first list even though its ticket went
        # unfetched - "no login to hand over" is why, and that is not a fault.
        never_got = sorted(set(names.get(host, host) for host in asked_themselves) - asks)
        asks = sorted(asks)
        if asks:
            note += " - asks for the password: %s%s" % (
                ", ".join(asks[:3]), " ..." if len(asks) > 3 else "")
        if never_got:
            note += " - COULD NOT BE LOGGED IN, asked for the password: %s%s" % (
                ", ".join(never_got[:3]), " ..." if len(never_got) > 3 else "")
        if left_out:
            note += " - NOT opened (%d panes at most), still marked: %s%s" % (
                MAX_PANES, ", ".join(left_out[:3]), "..." if len(left_out) > 3 else "")
        if refused:
            note += " - REFUSED: %s" % "; ".join(refused[:2])
        note += "  %s  %s comes back here, Ctrl-T goes back in, Ctrl-K closes them" % (
            self.screen.sym["sep"], back_key())
        self.message(note, error=bool(refused or lost or never_got), seconds=20)
        return opened

    def enter(self, session):
        """Hand the terminal to tmux and come back.  Returns an error text or ''."""
        self.screen.leave()
        try:
            return enter_session(session)
        finally:
            self.screen.resume()
            self.reload_results()

    def reattach(self):
        """Ctrl-T: back into the tmux session that holds the open devices."""
        if not which("tmux"):
            self.message("tmux is not installed", error=True, seconds=10)
            return
        sessions = self.panes.refresh()
        if not sessions:
            self.message("No open tmux session - mark 2 or more devices with Tab, then run ssh", seconds=10)
            return
        session = sessions[-1]              # the newest one
        if self.panes.foreign and not self.screen.confirm(
                "Go into another window's session",
                "%s was not started by this TRuffle window. Go into it anyway?" % session,
                detail=["  another TRuffle of yours is probably using it"]):
            self.message("Nothing opened")
            return
        error = self.enter(session)
        if error:
            self.message("Could not go back to %s: %s" % (session, error), error=True, seconds=15)
            return
        left = self.panes.refresh()
        if os.environ.get("TMUX"):
            self.message("Switched to %s (Ctrl-b L switches back here)" % session, seconds=10)
        elif len(left) > 1:
            self.message("Back from %s - still running: %s"
                         % (session, ", ".join(s for s in left if s != session)), seconds=15)
        else:
            self.message("Back from %s" % session if session in left else "%s has ended" % session)

    def close_sessions(self):
        """Ctrl-K: close the device sessions without hunting for a tmux key."""
        sessions = self.panes.refresh()
        if not sessions:
            self.message("No open tmux session", seconds=8)
            return
        detail = ["  " + s for s in sessions]
        if self.panes.foreign:           # not ours: say so before logging anyone out
            detail += ["", "  NOT started by this TRuffle window - another", "  TRuffle of yours may be using them."]
        consoles = self.panes.consoles(sessions)
        title = "Close tmux sessions"
        if consoles:
            # Killing a console pane only ends the ssh to the terminal server: the device
            # console behind it STAYS LOGGED IN for the next person on that line (D51).
            title = "Close tmux sessions - %d CONSOLE%s" % (len(consoles), "" if len(consoles) == 1 else "S")
            detail += ["", "  !! %d console pane%s: %s" % (len(consoles), "" if len(consoles) == 1 else "s",
                                                            ", ".join(consoles[:3]) + ("..." if len(consoles) > 3 else "")),
                       "  !! Closing does NOT log you out of those devices -",
                       "  !! their consoles stay logged in for the next person.",
                       "  !! Log out of each device first, then Ctrl-Q in its pane."]
        if not self.screen.confirm(title,
                                   "Close %d tmux session%s and log out of every device in them?"
                                   % (len(sessions), "" if len(sessions) == 1 else "s") if not consoles else
                                   "Close %d tmux session%s anyway?" % (len(sessions), "" if len(sessions) == 1 else "s"),
                                   detail=detail):
            self.message("Nothing closed")
            return
        self.panes.close(sessions)
        self.reload_results()
        self.message("Closed %d tmux session%s" % (len(sessions), "" if len(sessions) == 1 else "s"))

    def record_panes(self, on):
        return self.panes.record(self.cfg, on)

    def basic_colours(self):
        """Is this terminal down to the 8 colours PuTTY's default `xterm` has?"""
        return self.screen.th.colors == 8

    def restyle_panes(self, theme):
        """A theme was picked in Ctrl-G: restyle the tmux sessions this window opened."""
        self.panes.restyle(theme, self.basic_colours())

    # -- background duties ------------------------------------------------------------

    def reload_results(self):
        """Pick up results another TRuffle - or one of our tmux panes - has written."""
        self.results.merge_newer(self.store.load_results())
        self.store.load()                   # the recent list too
        self.check_pane_auth_failure()
        self.lst.status_changed(force=True)

    def check_pane_auth_failure(self):
        """A tmux pane could not log in: drop the login it used instead of spending it on
        device after device (a central TACACS+/RADIUS account would lock out).  EVERY
        failure since the last look, not just the newest: two panes can fail with two
        different logins between two polls, and both of them have to go."""
        for stamp, host in self.store.load_auth_failures():
            if stamp <= self.authfail_seen:
                continue
            self.authfail_seen = stamp
            if host in self.local_servers:                 # a terminal server's local account (D54)
                if self.creds.forget_if_older(stamp, "server"):
                    self.message("The terminal server's local account was forgotten (a tmux pane could not "
                                 "log in to %s) - you will be asked again." % host, seconds=15)
            elif host in self.local_hosts:                  # one of yours with the local account (D56)
                if self.creds.forget_if_older(stamp, "local"):
                    self.message("The local account was forgotten (a tmux pane could not log in to %s) - "
                                 "you will be asked again." % host, seconds=15)
            elif self.creds.forget_if_older(stamp):          # it was THIS password that failed
                self.message("Your RADIUS login was forgotten (a tmux pane could not log in to %s) - "
                             "you will be asked again." % host, seconds=15)

    def check_sessions(self):
        """Poll our tmux sessions; when one ended (noticed here or elsewhere), load what its
        panes wrote."""
        if self.panes.mine and time.time() - self.panes.checked_at >= SESSION_POLL:
            # Do not wait for the session to end: a pane that could not log in has already
            # said so, and the password it used must go now, not in an hour.
            self.check_pane_auth_failure()
            self.panes.refresh()
        ended = self.panes.take_ended()
        if ended:
            self.reload_results()
            self.message("tmux session %s ended" % ", ".join(ended))

    def check_password_lifetime(self):
        """Forget the password `password_lifetime` after it was typed - in TRuffle only (D28)."""
        gone = self.creds.expire()
        if gone:
            self.message("%s forgotten (typed %s ago) - you will be asked again."
                         % (as_sentence(gone), minutes_text(self.cfg.password_lifetime)),
                         seconds=15)

