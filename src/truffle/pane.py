"""`truffle --pane ...`: what runs inside one tmux pane.  Fetch the login once, connect,
record the outcome, then the pane closes.  With --pane-console LINE LOGIN the pane is one
line of a terminal server (D51): ssh as user:<port>, then the device's login behind it.
The user:<port> login is yours or the terminal server's local account (D54); the ticket
holds the one to use and says which it was.  --pane-login: a saved device that takes the
device's local account or a manual login (D56), with --pane-user its ssh user for when the
ticket cannot be fetched."""

import json
import os
import time

from .connect import pause_on_failure, record_attempt, ssh_flow
from .console import ConsoleLogin, console_user
from .handover import ERR_UNBOUND, handover_request
from .inventory import valid_host
from .results import Results
from .state import UserState
from .terminal import CHARSETS, Notes
from .tmux import pane_logged_in, record_pane


BIND_WAIT = 2.0          # seconds we keep asking while the ticket is not bound yet


def fetch_login(socket_path, ticket, wait=BIND_WAIT):
    """The login from TRuffle: {"user", "password"} and, for a console pane, "switch_user" /
    "switch_password" (empty = you type it).  Raises OSError / ValueError / KeyError.

    tmux starts this pane before TRuffle has reported its process to the handover, so the
    first ask can land on a ticket that is not bound yet (user, 2026-12-08: "the first one
    didn't get the password").  That answer is retried, and so is a socket that will not
    talk to us yet - every other answer is final."""
    deadline = time.monotonic() + wait
    while True:
        try:
            answer = handover_request(socket_path, "GET %s" % ticket)
        except OSError:
            # Nine panes land on that socket at once; one connect turned away, or one made
            # a moment before TRuffle listens, is not the pane's answer - only a lasting
            # one is, and then this pane asks you for the password itself.
            if time.monotonic() >= deadline:
                raise
        else:
            if answer != ERR_UNBOUND or time.monotonic() >= deadline:
                break
        time.sleep(0.05)
    if not answer.startswith("OK "):
        raise ValueError(answer)
    login = json.loads(answer[3:])
    login["user"]                       # KeyError: not a login at all
    return login


def pane_main(cfg, socket_path, ticket, host, name, console=None, login_kind="radius", user=None):
    """console: (line, login) - this pane is that line of the terminal server `name`.
    login_kind / user: a saved device's login and, unless it is yours, its ssh user."""
    notes = Notes(os.environ.get("TERM", "dumb") not in ("", "dumb"), CHARSETS[cfg.live.charset]["gt"])
    close = "close this pane"
    if not valid_host(host):
        notes.ask("'%s' is not a usable host." % host, "Press any key to %s ..." % close)
        return 1
    # A pane is recorded through tmux (pipe-pane), never by ssh_flow, so TRuffle can switch
    # the log on and off while it runs - and it is never written twice.
    record, cfg.live.session_log = cfg.live.session_log, False
    login, problems = {"user": user or cfg.user}, []
    try:
        login = fetch_login(socket_path, ticket)
    except (OSError, ValueError, KeyError) as e:
        if login_kind != "manual":            # manual: there was no password to fetch
            problems += ["Could not get the login from TRuffle (%s)." % e,
                         "Connecting anyway - ssh will ask you for the password."]
    user, password = login["user"], login.get("password") or None
    if login_kind == "manual":
        problems.append("Manual login: you type the password for %s at the device." % user)
    label, ssh_user, switch_login = name, user, None
    if console:
        line, mode = int(console[0]), console[1]
        label, ssh_user = "%s line %d" % (name, line), console_user(user, line)
        switch = (login.get("switch_user") or None, login.get("switch_password") or None)
        # Which account got us into the terminal server - for the note, and the ticket is
        # what knows it ("radius" as well when the ticket never arrived).
        server_mode = login.get("server_mode") or "radius"
        if mode != "manual" and switch[0] is None:
            problems.append("No %s login for the device - you log in there yourself." % mode)

        def switch_login():
            return ConsoleLogin(switch[0], switch[1], mode, notes=notes, server_mode=server_mode)
    if record:                     # before anything is shown, so nothing is missed
        error = record_pane(cfg, os.environ.get("TMUX_PANE", ""), label, host, ssh_user)
        problems = ([error] if error else []) + problems
    if problems:
        notes.say(*problems)
    # The status file is shared and merges by time, so TRuffle picks the result up when
    # it comes back, however long this ran.
    store = UserState(cfg.state_dir)
    pane = os.environ.get("TMUX_PANE", "")
    result = ssh_flow(cfg, label, host, ssh_user, password, notes,
                      lambda r: record_attempt(store, Results(), host, name or host, r), back=close,
                      console=switch_login, on_start=lambda: pane_logged_in(pane))
    password = login = None        # the only copies of the logins this pane holds
    # Only a pane that GOT IN counts as in.  on_start already said so from a thread, which
    # a pane exiting right after can cut short, so it is said once more here.  A pane that
    # failed stays SILENT while it sits at "press any key": counting it as in turned
    # synchronized panes on over it, and the password typed by hand for the switch that
    # refused it then went into the live device as well (user, 2026-12-10, twice).  It says
    # so on its way out instead - see the end of this function.
    if result.started:
        pane_logged_in(pane)
    if result.auth_failed:
        # Tell TRuffle too, so it drops the password instead of spending it on the
        # next device as well - the socket is already closed by now.
        store.note_auth_failure(host)
        notes.ask("Login failed on %s - wrong password?" % label,
                  "TRuffle will ask for the %s again."
                  % ("local account" if login_kind == "local" else "RADIUS login"),
                  "Press any key to %s ..." % close)
    elif result.prompt_missed:
        notes.ask("No password prompt recognised on %s - you had to type it." % label,
                  "Run TRuffle with --debug and connect again to see what the device sent.",
                  "Press any key to %s ..." % close)
    else:
        pause_on_failure(notes, label, result, close)
    # On the way out: whatever happened here, this pane is not going to hold sync up any
    # longer.  Said now and not above, because this pane is still in `list-panes` for the
    # moment - so the last one standing turns sync on over the panes that DID get in,
    # instead of leaving a four-pane session with sync off for good.
    pane_logged_in(pane)
    return 0
