"""The command line: `truffle`, and the two internal entry points tmux starts
(--pane, --log-sink)."""

import argparse
import curses
import locale
import os
import signal
import sys

from . import NAME, TITLE, VERSION
from .config import ConfigError, load_config
from .inventory import DEVICE_LOGINS
from .logs import log_sink, logs_since
from .pane import pane_main
from .session import raw_mode_visible
from .state import CONSOLE_MODES, SERVER_MODES
from .terminal import bracketed_paste, harden_process, which
from .tmux import truffle_sessions
from .ui.app import App


def parse_args(argv):
    parser = argparse.ArgumentParser(prog=NAME, description=TITLE + " - connect to your network devices over SSH.")
    parser.add_argument("--data", metavar="CSV",
                        help="device list (default: 'data' in truffle.conf, else data.csv next to truffle)")
    parser.add_argument("--config", metavar="FILE", help="additional config file")
    parser.add_argument("--log", action="store_true", help="record ssh sessions to log files")
    parser.add_argument("--debug", action="store_true",
                        help="write what happens around each ssh login to debug.log in the "
                             "state directory (named when TRuffle closes)")
    parser.add_argument("--ascii", action="store_true", help="plain ASCII screen (if lines/symbols look garbled)")
    parser.add_argument("--theme", metavar="NAME", help="colour theme (themes/NAME.conf; Ctrl-G picks one)")
    parser.add_argument("--highlight", action="store_true", help="colour what ssh shows (Ctrl-G switches it)")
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
    written = logs_since(cfg, cfg.started)
    if written:
        print("Log files written while TRuffle was open:")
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
