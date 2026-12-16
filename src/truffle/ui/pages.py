"""The read-only pages: help, details of one device, the log files.  Each builds the
lines Screen.show_text draws; the help page is plain data first, so tests can check it."""

import os
import textwrap
import time

from .. import CREDIT, TITLE, VERSION
from ..config import external_colouring, own_colouring
from ..console import ConsoleLogin
from ..credentials import minutes_text
from ..inventory import data_age, days_ago
from ..logs import keep_text
from ..results import SSH_FAILED
from ..terminal import which
from ..tmux import MAX_PANES, back_key
from .palette import BANNER

COMMANDS = ["ssh", "ping", "details", "help", "exit"]


def written_text(cfg):
    """', written 2026-09-25 - 43 days ago' for the help page's Setup block, or ''."""
    days, written = data_age(cfg.data)
    if days is None:
        return ""
    return ", written %s - %s" % (time.strftime("%Y-%m-%d", time.localtime(written)), days_ago(days))


SEP_HINT = "\u2022"


def ssh_text(cfg):
    """Which ssh actually runs.  A wrapper that is not installed is the one setup problem
    you cannot see from inside TRuffle - the connection just quietly uses plain ssh."""
    program = cfg.ssh_command[0]
    found = which(program)
    if found:
        return " ".join([found] + cfg.ssh_command[1:])
    return "%s NOT FOUND - connecting with plain ssh instead" % program


def help_sections(cfg, switches, picked=None, issues=()):
    """The help page as plain data, so it renders and tests the same: ("section", title)
    and ("item", key, text).  Short on purpose - the README explains."""
    lifetime = ("%s after you typed it, or when you quit" % minutes_text(cfg.password_lifetime)
                if cfg.password_lifetime else "when you quit")
    setup = [
        ("section", "Keys"),
        ("item", "Up Down PgUp PgDn Home End", "select a device"),
        ("item", "Left Right  Enter", "choose a command, run it"),
        ("item", "type  Backspace ^W ^U", "search; delete a character / word / all"),
        ("item", "ESC", "clear step by step: search, running ping, marks"),
        ("item", "Tab  Shift-Tab", "mark / unmark for several at once (kept across searches)"),
        ("item", "^A", "mark all devices of this search (again: unmark them)"),
        ("item", "^E", "your groups and devices (Enter, Del); with 2+ marked: save them as a group"),
        ("item", "^G  ^R  ^L  ^C", "settings, reload list, redraw, quit"),
        ("section", "Search"),
        ("item", "ab12s34  ab 12 s34", "each piece starts a part of the name (ab-12-s34-w4)"),
        ("item", "'10.1.2  *-l1  w3|w4", "exact text; pattern over a whole column; either"),
        ("item", "type:core  location:", "a CSV column contains / is empty"),
        ("item", "-test  -type:edge", "exclude"),
        ("item", "ping:down  ssh:failed", "results: up down wait / ok failed, or none"),
        ("item", "is:recent  is:marked", "connected to (newest first), marked"),
        ("item", "@name", "a saved group (^E) - Enter (ssh) opens all its devices in tmux"),
        ("item", "10.1.2.3  admin@sw1.lab.net", "not in the list: the top row connects to it, ^N saves it"),
        ("item", "is:saved", "your own devices (* in front, ^E lists them); ^N: radius / local / manual"),
        ("section", "Commands"),
        ("item", "ssh", "connect; with 2+ marked: one tmux pane each (max %d)" % MAX_PANES),
        ("item", "", "the password is kept in memory only, forgotten %s" % lifetime),
        ("item", "ping", "into the PING column; with 2+ marked: all at once"),
        ("item", "details", "every field, and why the last ssh failed"),
        ("item", "help", "this page"),
        ("item", "exit", "quit and forget the credentials"),
        ("item", "SSH column", "ok = TRuffle saw you logged in; stopped while connecting = failed"),
        ("section", "tmux (%s)" % ("on" if cfg.tmux else "off: tmux = yes in truffle.conf")),
        ("item", "%s  ^T  ^K" % back_key(), "back here, back into tmux, close the sessions"),
        ("item", "Ctrl-b [", "scroll back / copy in a pane - tmux keeps that history, not PuTTY"),
        ("item", "Ctrl-b S", "sync on/off: typing goes to all panes - on by itself once all are logged in"),
        ("item", "^G l  ^G f", "session log on/off (panes too); this session's log files"),
        ("section", "Terminal servers (%s)" % (", ".join(cfg.console_hosts) or "off")),
        ("item", "Enter (ssh)", "asks the lines (12 = port %d; several: 3 7 12 = one tmux pane each)"
                                % (cfg.console_port_base + 12)),
        ("item", "Tab + ssh", "mark terminal servers (and other devices): one tmux session for all"),
        ("item", ConsoleLogin.EXIT_NAME, "back to TRuffle / close a console pane - log out of the device FIRST"),
        ("section", "Setup"),
        ("item", "Device list", "%s  (%d device%s%s)"
                                % (cfg.data, switches, "" if switches == 1 else "s", written_text(cfg))),
        ("item", "Config files", ", ".join(cfg.files) or "none (defaults)"),
        ("item", "State / results", cfg.state_dir),
        ("item", "Logs", "%s  (^G f lists them)" % cfg.log_dir),
        ("item", "ssh", ssh_text(cfg)),
        # Through the same two predicates the connection itself uses.  Spelled out here a
        # third time, this line said "ssh output: ct ssh" whenever a highlight_command was
        # configured - even with the colouring switched OFF in Ctrl-G, where the ssh that
        # actually runs is a plain one.  The page that reports the setting said the
        # opposite of what the setting did.
        ("item", "Theme / colour", "%s  %s  ssh output: %s" % (
            cfg.live.theme, SEP_HINT,
            " ".join(cfg.highlight_command) if external_colouring(cfg)
            else "the theme's colours" if own_colouring(cfg) else "not coloured")),
    ]
    # Which column became the name and which the address.  With an IPAM export whose headers
    # are nothing like Name and IP, this is the line that says whether TRuffle guessed right -
    # and the name is what marks, groups and history are keyed by, so a wrong guess matters.
    if picked:
        setup.append(("item", "Name / IP columns", "%s  %s  %s"
                      % (picked["name"], SEP_HINT, picked["host"])))
    setup += [("item", "Retired option", "%s - ignored, delete the line" % r) for r in cfg.retired]
    # The data check's own findings.  They used to be reachable only through `truffle
    # --check`; when that went, the main screen still counted them ("3 warnings in the
    # device list") and there was no longer anywhere to read what they were.
    if issues:
        setup.append(("section", "Device list warnings"))
        setup += [("item", "", issue) for issue in issues]
    return setup


def help_lines(th, cfg, switches, picked=None, issues=()):
    lines = [[(b, getattr(th, "banner%d" % (i + 1)))] for i, b in enumerate(BANNER)]
    lines += [[], [(TITLE, th.brand), ("   v" + VERSION, th.hint)], []]
    for entry in help_sections(cfg, switches, picked, issues):
        if entry[0] == "section":
            lines += [[], [(entry[1].upper(), th.head)]]
        else:
            lines.append([("  " + entry[1].ljust(30), th.key), (entry[2], th.text)])
    lines += [[], [(CREDIT, th.brand_sub), ("  %s  Inspired by V-Li: Switch Manager (Franz, 2025)."
                                               % th.sym["sep"], th.hint)]]
    return lines


def when(stamp):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


def details_lines(th, dev, results, last_connected, width):
    """Every CSV field of one device, its results with their time, and why the last ssh
    attempt failed - wrapped onto its own lines, it is why the reason is kept at all."""
    def result(kind):
        stamp = results.taken(kind, dev.host)
        text = results.get(kind, dev.host) or "not checked"
        return text + ("   (%s)" % when(stamp) if stamp else "")
    values = list(dev.values.items())
    if dev.origin != "csv":
        values.append(("Login", {"radius": "your RADIUS login", "local": "the devices' local account",
                                  "manual": "manual - ssh as %s, you type the password" % dev.user}[dev.login]))
        values.append(("From", "your own devices (^N changes or forgets it)" if dev.origin == "saved"
                       else "typed in the search - not in the list (^N saves it)"))
    values += [("Ping", result("ping")), ("SSH (last try)", result("ssh"))]
    # The same field carries the reason a login worked a different way than truffle.conf
    # says - plain ssh after the wrapper could not be run (D61) - so the label follows the
    # state instead of calling a successful login a failure.
    label = "why it failed" if results.get("ssh", dev.host) == SSH_FAILED else "note"
    for i, line in enumerate(textwrap.wrap(results.why("ssh", dev.host), max(20, width - 24))[:4]):
        values.append((label if i == 0 else "", line))
    values += [("Last connected", when(last_connected) if last_connected else "never")]
    label_w = max(len(k) for k, _ in values)
    return [[(k.ljust(label_w), th.head), ("   ", th.text), (v, th.text)] for k, v in values]


def log_lines(th, cfg, files):
    """Ctrl-G f: the log files of this TRuffle session with their whole path - the
    footer is far too short for one.  Grouped by folder, so a name fits on a line."""
    lines = [] if files else ["No log file written since TRuffle started."]
    folder = None
    for path in files:
        if os.path.dirname(path) != folder:
            folder = os.path.dirname(path)
            lines += [[], [(folder + os.sep, th.key)]]
        lines.append("    " + os.path.basename(path))
    lines += [[], [("Session logs ", th.hint), (cfg.log_dir, th.text),
                   ("  (%s)" % ("on" if cfg.live.session_log else "off - Ctrl-G l"), th.hint)],
              [("Debug log    ", th.hint), (cfg.debug_log, th.text),
               ("  (%s)" % ("on" if cfg.live.debug else "off - Ctrl-G d"), th.hint)],
              [("Old logs     ", th.hint), (keep_text(cfg), th.text)],
              [],
              "TRuffle prints this list with the full paths when it exits."]
    return lines
