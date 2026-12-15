"""The command line: `truffle`, `truffle --check` (it also says where the logs are), and the two internal
entry points tmux starts (--pane, --log-sink)."""

import argparse
import curses
import locale
import os
import signal
import sys
import time

from . import CREDIT, NAME, TITLE, VERSION
from .config import ConfigError, highlight_problem, load_config
from .console import is_console_server
from .credentials import minutes_text
from .export import exports_since
from .inventory import DEVICE_LOGINS, DataError, build_devices, data_age, data_issues, days_ago, read_table
from .logs import keep_text, log_sink, logs_since
from .pane import pane_main
from .session import not_plain_ssh, raw_mode_visible
from .state import CONSOLE_MODES, SERVER_MODES
from .theme import load_theme, theme_keys
from .terminal import bracketed_paste, harden_process, which
from .tmux import truffle_sessions
from .ui.app import App


def data_age_line(cfg):
    """"list written : ..." for --check, or None when there is no file.  Information only:
    the stale-list warning was cut in the review of 2026-12-06."""
    days, written = data_age(cfg.data)
    if days is None:
        return None
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(written))
    return "list written : %s  (%s)" % (when, days_ago(days))


def check(cfg):
    """--check: validate config and device list without starting the UI.  Exit code
    0 = fine, 1 = warnings only (so a cron check can gate on it), 2 = cannot run."""
    ok, no_warnings = True, True
    print("%s v%s  %s" % (TITLE, VERSION, CREDIT))
    print("config files : %s" % (", ".join(cfg.files) or "none (defaults)"))
    for retired in cfg.retired:
        print("  note: %s is no longer an option - ignored, delete the line" % retired)
    print("device list  : %s" % cfg.data)
    line = data_age_line(cfg)
    if line:
        print(line)
    try:
        report = {}
        headers, rows = read_table(cfg.data, report)
        devices, columns, warns, picked = build_devices(headers, rows, cfg)
        print("devices      : %d" % len(devices))
        print("columns      : %s" % ", ".join("%s (%s)" % c for c in columns))
        # Which column is which is the thing you cannot see from the table, so say it.
        print("device name  : %s" % picked["name"])
        print("ssh target   : %s" % picked["host"])
        print("headers found: %s" % ", ".join(headers))
        if devices:
            first = devices[0]
            print("first device : name %r  ssh to %r" % (first.values.get(picked["name"], ""), first.host))
        consoles = [d for d in devices if is_console_server(cfg, d)]
        print("term. servers: %d  (console_hosts = %s)%s" % (
            len(consoles), " ".join(cfg.console_hosts) or "off",
            "  e.g. %s" % consoles[0].name if consoles else ""))
        issues = warns + data_issues(devices, report["lines"], report["issues"], picked["name"])
        no_warnings = not issues
        print("data check   : %s" % ("ok" if no_warnings else "%d warning(s)" % len(issues)))
        for w in issues[:50]:
            print("  warning: %s" % w)
        if len(issues) > 50:
            print("  ... and %d more" % (len(issues) - 50))
    except DataError as e:
        print("  ERROR: %s" % e)
        ok = False
    ssh_path, plain = which(cfg.ssh_command[0]), which("ssh")
    if ssh_path is None and not_plain_ssh(cfg.ssh_command) and plain is not None:
        # The configured command is missing, but the plain ssh TRuffle falls back to is
        # there: a WARNING, not "cannot run".  Every login still works, without the
        # wrapper - for chromaterm that means without the colours (D61).
        print("ssh          : %s NOT FOUND - %s instead" % (cfg.ssh_command[0], plain))
        no_warnings = False
    else:
        print("%-13s: %s" % ("ssh", ssh_path or "NOT FOUND"))
        ok = ok and ssh_path is not None
    ping_path = which("ping")
    print("%-13s: %s" % ("ping", ping_path or "NOT FOUND"))
    ok = ok and ping_path is not None
    # The SSH column knows a login worked only by seeing ssh switch the pty to raw mode.
    if raw_mode_visible():
        print("ssh results  : ok (a started session is recognised)")
    else:
        no_warnings = False
        print("ssh results  : NOT RELIABLE - this system does not show TRuffle when ssh starts a\n"
              "               session, so every login would be recorded as failed")
    # The theme is a file now, so it is a thing that can be missing or wrong: --check is
    # where you find that out without starting the screen.
    theme, theme_problem = load_theme(cfg.live.theme)
    print("theme        : %s (%s)%s" % (theme.key, theme.name,
                                        "  -  %s" % theme_problem if theme_problem else ""))
    if theme_problem:
        no_warnings = False
    print("themes found : %s" % ", ".join(theme_keys()))
    print("ssh colours  : %s" % ("off" if not cfg.live.highlight else
                                 " ".join(cfg.highlight_command) or "the theme's"))
    problem = highlight_problem(cfg) if cfg.live.highlight else None
    if problem:
        print("  WARNING: %s" % problem)
    print("state dir    : %s" % cfg.state_dir)
    print("session log  : %s" % (cfg.log_dir if cfg.live.session_log else "off"))
    print("old logs     : %s" % keep_text(cfg))
    print("password     : %s" % ("in memory only; forgotten %s after you typed it, or when you quit "
                                 "(running sessions and panes are not touched)"
                                 % minutes_text(cfg.password_lifetime) if cfg.password_lifetime
                                 else "in memory only; forgotten when you quit (password_lifetime = 0)"))
    if not ok:
        return 2
    return 0 if no_warnings else 1


def parse_args(argv):
    parser = argparse.ArgumentParser(prog=NAME, description=TITLE + " - connect to your network devices over SSH.")
    parser.add_argument("--data", metavar="CSV",
                        help="device list (default: 'data' in truffle.conf, else data.csv next to truffle)")
    parser.add_argument("--config", metavar="FILE", help="additional config file")
    parser.add_argument("--log", action="store_true", help="record ssh sessions to log files")
    parser.add_argument("--debug", action="store_true",
                        help="write what happens around each ssh login to debug.log in the state "
                             "directory (truffle --check prints the path)")
    parser.add_argument("--ascii", action="store_true", help="plain ASCII screen (if lines/symbols look garbled)")
    parser.add_argument("--theme", metavar="NAME", help="colour theme (themes/NAME.conf; Ctrl-G picks one)")
    parser.add_argument("--highlight", action="store_true", help="colour what ssh shows (Ctrl-G switches it)")
    parser.add_argument("--check", action="store_true", help="check config and device list, then exit")
    parser.add_argument("--pane", nargs=4, metavar=("SOCKET", "TICKET", "HOST", "NAME"),
                        help=argparse.SUPPRESS)        # internal: one device inside a tmux pane
    parser.add_argument("--pane-console", nargs=2, metavar=("LINE", "LOGIN"),
                        help=argparse.SUPPRESS)        # internal: ... that is a terminal-server line
    parser.add_argument("--pane-server-login", choices=SERVER_MODES, default="radius",
                        help=argparse.SUPPRESS)        # internal: ... reached with its local account
    parser.add_argument("--pane-login", choices=DEVICE_LOGINS, default="radius",
                        help=argparse.SUPPRESS)        # internal: a saved device's login (D56) ...
    parser.add_argument("--pane-user", help=argparse.SUPPRESS)    # ... and its ssh user
    parser.add_argument("--log-sink", nargs=2, metavar=("FILE", "HEADER"),
                        help=argparse.SUPPRESS)        # internal: tmux records one pane into FILE
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    return parser.parse_args(argv)


def run_ui(cfg):
    os.environ.setdefault("ESCDELAY", "50")       # before initscr: fast ESC key
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(143))
    # Closing the PuTTY window or killing the tmux session sends SIGHUP.  Its default
    # kills TRuffle on the spot - a ping running or still on screen was then never saved,
    # and after a restart ping:down could not find those devices (D48).  As an exit, the
    # results are saved on the way out like after Ctrl-C.
    signal.signal(signal.SIGHUP, lambda signum, frame: sys.exit(129))
    try:
        curses.wrapper(lambda scr: App(scr, cfg).run())
    except KeyboardInterrupt:
        pass
    except curses.error as e:
        print("truffle: terminal error: %s (TERM=%s)" % (e, os.environ.get("TERM", "")), file=sys.stderr)
        return 1
    finally:
        # Every way out - a normal exit, a failed startup, a curses error: the
        # terminal must not keep a mode we switched on.
        bracketed_paste(False)
    print("TRuffle closed - credentials forgotten.")
    written = logs_since(cfg, cfg.started) + exports_since(cfg.started)
    if written:
        print("Files written while TRuffle was open (logs, exports):")
        for path in written:
            print("  %s" % path)
    for session in truffle_sessions():
        print("  note: tmux session %s is still running (logged-in devices):  tmux attach -t %s"
              % (session, session))
    return 0


def main(argv=None):
    args = parse_args(argv)
    if args.log_sink:                             # started by tmux pipe-pane, needs no config
        return log_sink(*args.log_sink)
    try:
        cfg = load_config(args)
    except ConfigError as e:
        print("truffle: config error: %s" % e, file=sys.stderr)
        return 2
    if args.check:
        return check(cfg)
    harden_process()                              # before the password can ever be in memory
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    if args.pane:                                 # started by TRuffle inside a tmux pane
        # Only what TRuffle passed counts - not truffle.conf, which a Ctrl-G change in
        # TRuffle (log off, other symbols) does not touch.
        cfg.live.session_log = args.log
        cfg.live.highlight = args.highlight
        cfg.live.charset_setting = "ascii" if args.ascii else "unicode"
        console = args.pane_console
        if console and not (console[0].isdigit() and console[1] in CONSOLE_MODES):
            print("truffle: --pane-console wants LINE and one of %s" % ", ".join(CONSOLE_MODES), file=sys.stderr)
            return 2
        return pane_main(cfg, *args.pane, console=console, server_mode=args.pane_server_login,
                         login_kind=args.pane_login, user=args.pane_user)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("truffle: must be run in an interactive terminal", file=sys.stderr)
        return 2
    return run_ui(cfg)
