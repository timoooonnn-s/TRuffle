"""The main screen: the device list, its keys, and the commands of the command bar.

 TRuffle  Device Manager                          timmy · 2/29 devices    top bar
───────────────────────────────────────────────────────────────────────  rule
  ssh   ping   details   help   exit                                      commands
  ›  ber core                                                              search
   NAME          IP           ...                        PING     SSH     table head
   ─────────────────────────────────────────────────────────────────      rule
 ▌+ ber-core-01  192.0.2.1    ...                        ● up 5m  ● ok 2h rows
───────────────────────────────────────────────────────────────────────  rule
 ESC clear search  Enter run  ←→ command  Tab mark  ^A all  ^G settings  footer
"""

import os
import re
import time

from .. import CREDIT
from ..credentials import Credentials
from ..inventory import valid_host
from ..logs import keep_text, logs_since, prune_logs
from ..ping import BatchPing
from ..console import is_console_name, is_console_server
from ..export import export_csv, export_path
from ..results import KINDS, PING_UP, STATUS_COLUMNS
from ..search import field_hint, known_field
from ..config import highlight_problem
from ..state import UserState
from ..theme import load_theme, save_theme, theme_keys
from ..terminal import which
from ..tmux import MAX_PANES, PaneSessions
from .actions import Actions
from .dialogs import group_dialog, save_dialog, saved_picker, settings_window
from .draw import fit, fit_widths, put, row_hint_slot, status_cell
from .pages import COMMANDS, details_lines, help_lines, log_lines
from .screen import Screen
from .switchlist import SwitchList

TABLE_X = 4          # column 1: selection marker, 2: the + of a marked device
KEY_BATCH = 30       # queued keys handled per screen update (see run)
SCREEN_POLL_MS = 250

PING_CONFIRM = 200    # pinging more devices than this at once asks first (D50)

# Ctrl-G: what you may want to flip mid-day - (key, label, Runtime field).  Every one of
# these is in cfg.live, so a tmux pane is told about it (Runtime.pane_args).  tmux itself
# is set in truffle.conf only (D50: nobody switched it for an hour).
TOGGLES = [("l", "Session log", "session_log"),
           ("d", "Debug log", "debug"),
           ("c", "Colour in ssh", "highlight")]


def login_rows(held):
    """The Ctrl-G rows for the logins held, one each, keyed 1 2 3 and named by the user
    they log in as: one mistyped login used to cost you all of them (user, 2026-12-08).
    `p` still drops the lot - it only needs a row of its own once there is a lot."""
    if not held:
        return [("", "No login stored", "not held", "")]
    rows = [(str(i), "Forget the %s" % label, "held", user)
            for i, (_, label, user) in enumerate(held, 1)]
    if len(held) > 1:
        rows.append(("p", "Forget all of them", "held", ""))     # the rows above name them
    return rows


class App(object):

    def __init__(self, scr, cfg):
        self.cfg = cfg
        theme, theme_problem = load_theme(cfg.live.theme)
        self.screen = Screen(scr, cfg.live.charset, theme)
        self.screen.backdrop = lambda: self.draw(refresh=False)
        self.store = UserState(cfg.state_dir)
        self.results = self.store.load_results()          # the last check's results
        self.creds = Credentials(cfg.password_lifetime)
        self.panes = PaneSessions()
        self.list = SwitchList(cfg, self.store, self.results)
        self.actions = Actions(cfg, self.screen, self.list, self.store, self.results, self.creds, self.panes)
        self.batch = None
        self.batch_label = None        # the device name of a one-device ping
        self.cmd = 0                   # the selected command
        self.top = 0                   # first row on screen
        self.body_h = 1                # rows the table has room for
        self.screen.set_cursor(False)
        self.screen.resume()           # bracketed paste on
        self.load()
        pruned, prune_error = prune_logs(cfg)
        # Switched on, but the command it names is not installed.  Off, and said once:
        # doing nothing quietly is how a setting stays wrong for a year.
        highlight_error = highlight_problem(cfg) if cfg.live.highlight else None
        if highlight_error:
            cfg.live.highlight = False
            self.message(highlight_error, error=True, seconds=15)
        elif theme_problem:
            self.message(theme_problem, error=True, seconds=15)
        elif self.store.error or prune_error:
            self.message(self.store.error or prune_error, error=True, seconds=15)
        elif pruned and not self.list.load_error and not self.list.issues:
            self.message("Deleted %d old session log%s - %s"
                         % (pruned, "" if pruned == 1 else "s", keep_text(cfg)), seconds=10)
        elif self.results.checked and not self.list.load_error and not self.list.issues:
            self.message("Ping / SSH results from the last check (%s) - ping refreshes them"
                         % time.strftime("%Y-%m-%d %H:%M", time.localtime(self.results.newest())), seconds=8)

    def message(self, *args, **kw):
        self.screen.message(*args, **kw)

    def load(self):
        warns = self.list.load()
        if self.list.load_error:
            self.message(self.list.load_error, error=True, seconds=30)
        elif warns:
            self.message("; ".join(warns), error=True, seconds=15)
        elif self.list.issues:
            n = len(self.list.issues)
            self.message("%d warning%s in the device list - run: truffle --check" % (n, "" if n == 1 else "s"),
                         error=True, seconds=15)

    def save_results(self):
        self.store.save_results(self.results)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)

    # -- drawing --------------------------------------------------------------------

    def layout(self):
        """Where the blocks of the main screen sit.  Nothing to do with a device group -
        this is the screen's own layout."""
        h, w = self.screen.scr.getmaxyx()
        gap = 2 if h >= 22 else 1         # blank rows between the blocks when there is room
        y_tabs = 1 + gap
        y_search = y_tabs + gap
        return h, w, y_tabs, y_search, y_search + gap

    def draw(self, refresh=True):
        scr, th = self.screen.scr, self.screen.th
        scr.erase()
        h, w, y_tabs, y_search, y_head = self.layout()
        if h < 10 or w < 40:
            put(scr, 0, 1, "TRuffle", th.brand)
            put(scr, 1, 1, "Terminal too small", th.err)
            put(scr, 2, 1, "min. 40 x 10", th.hint)
        else:
            self.draw_frame()
            self.draw_commands(y_tabs, w)
            self.draw_search(y_search, w)
            self.draw_table(y_head, h, w)
        if refresh:
            scr.refresh()

    def draw_frame(self):
        th, sym, lst = self.screen.th, self.screen.sym, self.list
        shown = sum(1 for d in lst.view if d.origin != "group")
        right = "%d/%d devices" % (shown, len(lst.devices))
        if len(lst.view) > shown:               # group rows: "@" alone finds no device at all
            found = len(lst.view) - shown
            right = "%d group%s %s %s" % (found, "" if found == 1 else "s", sym["sep"], right)
        if self.creds.own:
            right = "%s %s %s" % (self.creds.own.user, sym["sep"], right)
        if self.creds.local:
            right = "local: %s %s %s" % (self.creds.local.user, sym["sep"], right)
        if self.creds.server:
            right = "ts local: %s %s %s" % (self.creds.server.user, sym["sep"], right)
        if lst.marked:
            right = "%d marked %s %s" % (len(lst.marked), sym["sep"], right)
        if self.panes.mine:
            right = "%d tmux %s %s" % (len(self.panes.mine), sym["sep"], right)
        # ^P always shows: what nobody can find does not get used (user, 2026-12-08)
        hints = [("Enter", "run"), (sym["lr"], "command"), ("Tab", "mark"),
                 ("^P", "save group" if len(lst.marked) >= 2 else "yours"), ("^A", "all"), ("^E", "export"),
                 ("^G", "settings"), ("^C", "quit")]
        if self.panes.mine:
            hints[4:4] = [("^T", "back to tmux"), ("^K", "close tmux")]
        dev = lst.selected()
        if dev is not None and dev.origin in ("typed", "saved"):
            hints.insert(0, ("^N", "save" if dev.origin == "typed" else "change"))
        esc = self.escape_step()
        if esc:                    # what the next ESC does - it depends on what is set (D50)
            hints.insert(0, ("ESC", esc[1]))
        if self.ping_running():
            footer, attr = "ping %d%%" % self.batch.percent, th.wait
        else:
            # the credit only where it costs no key hint
            room = self.screen.scr.getmaxyx()[1] - 2 - sum(len(k) + len(t) + 3 for k, t in hints)
            footer, attr = (CREDIT if room >= len(CREDIT) + 2 else ""), th.placeholder
        self.screen.draw_frame("Device Manager", right, hints=hints, footer_right=footer, footer_attr=attr)

    def draw_commands(self, y, w):
        scr, th, sym = self.screen.scr, self.screen.th, self.screen.sym
        if 2 + sum(len(c) + 3 for c in COMMANDS) <= w:
            x = 2
            for i, name in enumerate(COMMANDS):
                put(scr, y, x, " %s " % name, th.tab_active if i == self.cmd else th.tab)
                x += len(name) + 3
        else:                                       # narrow terminal: only the selected command
            name = COMMANDS[self.cmd]
            put(scr, y, 2, sym["lt"], th.tab)
            put(scr, y, 4, " %s " % name, th.tab_active)
            put(scr, y, 7 + len(name), sym["gt"], th.tab)

    def draw_search(self, y, w):
        """The search line: "-" and "field:" parts of terms are highlighted."""
        scr, th, sym, query = self.screen.scr, self.screen.th, self.screen.sym, self.list.query
        put(scr, y, 2, sym["prompt"], th.prompt)
        x = 5
        for part in re.split(r"(\s+)", query[-(w - 9):]):
            neg = part[:1] if len(part) > 1 and part[0] in "-'" else ""
            body = part[len(neg):]
            name, sep, value = body.partition(":")
            neg_attr = th.err if neg == "-" else th.key
            if known_field(body.lower(), self.list.fields):
                pieces = [(neg, neg_attr), (name + sep, th.key), (value, th.text)]
            else:
                pieces = [(neg, neg_attr), (body, th.text)]
            for text, attr in pieces:
                put(scr, y, x, text, attr)
                x += len(text)
        put(scr, y, x, " ", th.cursor)
        if not query:
            put(scr, y, 7, "type to search %s ab12s34  @group  *-w4  w3|w4  type:core  ping:down  -test" % sym["sep"],
                th.placeholder)

    def draw_table(self, y_head, h, w):
        scr, th, sym, lst = self.screen.scr, self.screen.th, self.screen.sym, self.list
        widths = lst.widths
        for row in lst.view:
            # The columns are as wide as the DEVICES need; the rows above them have names of
            # their own - an address longer than any device's, "@labor-core" - and a group cut
            # to "@labor-c…" is the one thing its row is there to say.
            if row.origin not in ("typed", "group"):
                break                                  # those rows are the first ones (refilter)
            widths = ([max(n, min(40, len(c))) for n, c in zip(widths, row.cells)]
                      + widths[len(row.cells):])
        widths = fit_widths(widths, w - TABLE_X - 3 - 2 * (len(widths) - 1))
        labels = [label for _, label in lst.columns] + [label for label, _, _ in STATUS_COLUMNS]
        x = TABLE_X
        for i, label in enumerate(labels):
            label = label.upper()
            put(scr, y_head, x, fit(label, widths[i], sym["more"]), th.head)
            x += widths[i] + 2
        put(scr, y_head + 1, TABLE_X, sym["hline"] * (sum(widths) + 2 * (len(widths) - 1)), th.rule)

        y_body = y_head + 2
        self.body_h = body_h = max(1, h - 2 - y_body)
        self.scroll_to_cursor()
        if not lst.view:
            if lst.load_error:
                text, attr = lst.load_error, th.err
            elif lst.devices and lst.query.strip().startswith("@") and len(lst.query.split()) == 1:
                text, attr = ("No group '%s'  %s  %s" % (
                    lst.query.strip(), sym["sep"], "^P lists yours: " + "  ".join("@" + n for n in lst.groups)
                    if lst.groups else "mark 2+ devices with Tab, then ^P saves them as one"), th.placeholder)
            elif lst.devices:
                hint = field_hint(lst.query, lst.fields)
                text, attr = "No device matches '%s'  %s  %s" % (
                    lst.query, sym["sep"], "%s is a column - did you mean  %s ?" % (hint.partition(":")[0], hint)
                    if hint else "ESC clears the search"), th.placeholder
            else:
                text, attr = "The device list is empty", th.placeholder
            put(scr, y_body + 1, TABLE_X, text, attr)
        now = time.time()
        for row, d in enumerate(lst.view[self.top:self.top + body_h]):
            self.draw_row(y_body + row, w, d, widths, self.top + row == lst.cursor, now)
        if len(lst.view) > body_h:
            self.draw_scrollbar(y_body, body_h, w)

    def scroll_to_cursor(self):
        lst, body_h = self.list, self.body_h
        if lst.cursor < self.top:
            self.top = lst.cursor
        elif lst.cursor >= self.top + body_h:
            self.top = lst.cursor - body_h + 1
        self.top = max(0, min(self.top, len(lst.view) - body_h))

    def draw_row(self, y, w, d, widths, sel, now):
        scr, th, sym = self.screen.scr, self.screen.th, self.screen.sym
        if sel:
            put(scr, y, 1, sym["marker"], th.marker)
            put(scr, y, 2, " " * (w - 4), th.sel)
        if d.origin == "group":                    # before the mark: a device may share its name
            put(scr, y, 2, "@", th.age_sel if sel else th.hint)
        elif d.key in self.list.marked:
            put(scr, y, 2, "+", th.mark_sel if sel else th.mark)
        elif d.origin == "saved":                  # one of yours, not in the list (D55)
            put(scr, y, 2, "*", th.age_sel if sel else th.hint)
        x = TABLE_X
        marks = self.list.found.get(d, (0, {}))[1]
        if d.origin == "group":
            # its devices, in the columns a group has nothing to put in - the whole point of
            # the row is telling two groups of overlapping switches apart (user, 2026-12-10)
            hint = ", ".join(self.list.groups.get(d.name, ()))
        else:
            hint = d.origin == "typed" and ("manual login as %s %s ^N saves it" % (d.user, sym["sep"])
                                            if d.user else "not in the list %s ^N saves it" % sym["sep"])
        for i, value in enumerate(d.cells):
            put(scr, y, x, fit(value, widths[i], sym["more"]), th.sel if sel else th.text)
            visible = len(value) if len(value) <= widths[i] else widths[i] - 1
            if len(d.lcells[i]) != len(value):     # lower() changed the length: positions unreliable
                visible = 0
            for pos in marks.get(i, ()):           # letters that matched the search
                if pos < visible:
                    put(scr, y, x + pos, value[pos], th.match_sel if sel else th.match)
            x += widths[i] + 2
        if hint:
            at, room = row_hint_slot(d.cells, widths, TABLE_X, w,
                                     any(self.results.get(kind, d.host) for kind in KINDS))
            if room:
                put(scr, y, at, fit(hint, room, sym["more"]), th.age_sel if sel else th.hint)
        for k, kind in enumerate(KINDS):
            state = self.results.get(kind, d.host)
            width = widths[len(d.cells) + k]
            if state:
                word, age, stale = status_cell(state, self.results.taken(kind, d.host), now, width, sym["dot"])
                put(scr, y, x, fit(word, width), th.status(state, sel, stale))
                if age:
                    put(scr, y, x + len(word) + 1, age, th.age_sel if sel else th.age)
            x += width + 2

    def draw_scrollbar(self, y_body, body_h, w):
        scr, th, sym, n = self.screen.scr, self.screen.th, self.screen.sym, len(self.list.view)
        thumb = max(1, body_h * body_h // n)
        pos = self.top * (body_h - thumb) // max(1, n - body_h)
        for row in range(body_h):
            inside = pos <= row < pos + thumb
            put(scr, y_body + row, w - 1, sym["thumb"] if inside else sym["track"], th.marker if inside else th.rule)

    # -- main loop ----------------------------------------------------------------------

    def run(self):
        try:
            while self.step():
                pass
        except KeyboardInterrupt:
            pass                                      # Ctrl-C: still save what we have
        finally:
            # also on a hang-up or SIGTERM (SystemExit, see cli.run_ui): finished pings
            # of a batch are not thrown away
            if self.batch:
                self.batch.cancel()
                self.save_results()

    def step(self):
        """One screen update; keys already waiting are handled before the next draw, up
        to KEY_BATCH (D43: a held arrow key over ssh).  False = quit."""
        self.background()
        self.draw()
        timeout = SCREEN_POLL_MS
        for _ in range(KEY_BATCH):
            key = self.screen.read_key(timeout)
            if key is None:
                break
            if self.handle(key) is False:
                return False
            timeout = 0
        return True

    def background(self):
        """What moves on by itself: held logins, tmux sessions, a finished ping."""
        self.actions.check_sessions()
        self.actions.check_password_lifetime()
        if self.batch and not self.batch.running and not self.batch.reported:
            self.batch.reported = True
            if not self.batch.cancelled:
                if self.batch_label is None:
                    self.message("Ping done: %s" % self.batch.summary(), seconds=20)
                else:
                    self.message("Ping %s: %s" % (self.batch_label, self.batch.single_text()),
                                 error=self.batch.counts.get(PING_UP) is None, seconds=8)
            self.save_results()
            self.list.status_changed()

    def ping_running(self):
        return self.batch is not None and self.batch.running and not self.batch.cancelled

    # -- keys ---------------------------------------------------------------------------

    def handle(self, key):
        """One key on the main screen.  Returns False to quit."""
        lst = self.list
        moves = {"UP": -1, "DOWN": 1, "PGUP": -self.body_h, "PGDN": self.body_h}
        if key == "PASTE":
            # Pasted text is text: no Enter runs a command, no Tab marks a device.
            if key.as_text():
                lst.set_query(lst.query + key.as_text())
        elif key in moves:
            lst.move(moves[key])
        elif key == "HOME":
            lst.move_to(0)
        elif key == "END":
            lst.move_to(len(lst.view) - 1)
        elif key in ("LEFT", "RIGHT"):
            self.cmd = (self.cmd + (1 if key == "RIGHT" else -1)) % len(COMMANDS)
        elif key == "ENTER":
            return self.execute()
        elif key in ("TAB", "BTAB"):
            self.mark(key)
        elif key == "BACKSPACE":
            if lst.query:
                lst.set_query(lst.query[:-1])
        elif key == "CTRL_U":
            lst.set_query("")
        elif key == "CTRL_W":
            words = lst.query.split()
            lst.set_query(" ".join(words[:-1]) + (" " if len(words) > 1 else ""))
        elif key == "ESC":
            self.escape()
        elif key == "CTRL_A":
            self.mark_all()
        elif key == "CTRL_E":
            self.export()
        elif key == "CTRL_T":
            self.actions.reattach()
        elif key == "CTRL_K":
            self.actions.close_sessions()
        elif key == "CTRL_G":
            self.settings()
        elif key == "CTRL_N":
            self.own_device()
        elif key == "CTRL_P":
            self.groups()
        elif key == "CTRL_R":
            self.load()
            if not lst.load_error:
                self.message("Device list reloaded: %d device%s"
                             % (len(lst.devices), "" if len(lst.devices) == 1 else "s"))
        elif key == "CTRL_L":
            self.screen.sync_size()
        elif len(key) == 1:
            lst.set_query(lst.query + key)
        return True

    def mark(self, key):
        """Tab marks and moves down, Shift-Tab moves up and marks."""
        lst = self.list
        if key == "BTAB":
            lst.move(-1)
        dev = lst.selected()
        if dev is None:
            return
        if dev.origin == "typed":
            self.message("%s is not in the list - ^N saves it, then it can be marked" % dev.name)
            return
        if dev.origin == "group":
            self.message("@%s is a group, not a device - Enter opens it, Tab marks the devices below"
                         % dev.name)
            return
        at = lst.cursor
        lst.toggle_mark(dev)
        if "is:marked" in lst.query.lower():
            # the list IS the marks: an unmarked row leaves it, the next slides up (D29)
            lst.refilter()
            lst.move_to(at)
        elif key == "TAB":
            lst.move(1)

    def escape_step(self):
        """What the next ESC does, as (step, footer text), or None: search, running ping,
        marks - one step per ESC.  The ping comes before the marks: a ping needs 2+
        marks, so they are ALWAYS set while one runs, and clearing them first made the
        footer's "ESC cancels" a lie."""
        lst = self.list
        if lst.query:
            return "search", "clear search"
        if self.ping_running():
            return "ping", "cancel ping"
        if lst.marked:
            return "marks", "clear %d mark%s" % (len(lst.marked), "" if len(lst.marked) == 1 else "s")
        return None

    def escape(self):
        step = self.escape_step()
        lst = self.list
        if step is None:
            return
        if step[0] == "search":
            lst.set_query("")
        elif step[0] == "ping":
            self.batch.cancel()
            self.message("Ping cancelled")
        else:
            lst.marked.clear()
            self.message("Marks cleared")

    def mark_all(self):
        """Ctrl-A: mark every device in the current view - or, when they all are marked
        already, unmark them (D50: the sweep was done by holding Tab).  Marks elsewhere stay.
        The typed-address row is left out, exactly as Tab refuses it (D55): a mark on it
        could not be used by ssh or ping, and only made the counters disagree.  A group row
        is left out for the same reason - and its devices are in the view anyway."""
        lst = self.list
        view = [d for d in lst.view if d.origin not in ("typed", "group")]
        if not view:
            typed = next((d for d in lst.view if d.origin == "typed"), None)
            self.message(("%s is not in the list - ^N saves it, then it can be marked" % typed.name)
                         if typed else "Nothing to mark - the search shows no device")
            return
        if all(d.key in lst.marked for d in view):
            for d in view:
                lst.marked.pop(d.key, None)
            self.message("Unmarked the %d device%s of this view - %d still marked"
                         % (len(view), "" if len(view) == 1 else "s", len(lst.marked)))
        else:
            for d in view:
                lst.marked.setdefault(d.key, True)
            self.message("Marked the %d device%s of this view - %d marked, ESC clears them"
                         % (len(view), "" if len(view) == 1 else "s", len(lst.marked)))
        if "is:marked" in lst.query.lower():
            lst.refilter()

    def export(self):
        """Ctrl-E: the devices in the current view, with their results, as a CSV in your
        home folder (D50)."""
        lst = self.list
        devices = [d for d in lst.view if d.origin != "group"]      # a group has no CSV row
        if not devices:
            self.message("Nothing to export - the search shows no device")
            return
        try:
            path = export_csv(export_path(), devices, lst.headers, lst.delimiter, self.results)
        except OSError as e:
            self.message("cannot write the export: %s" % (e.strerror or e), error=True, seconds=12)
            return
        home = os.path.expanduser("~")
        shown = "~" + path[len(home):] if path.startswith(home + os.sep) else path
        self.message("Exported %d device%s to %s"
                     % (len(devices), "" if len(devices) == 1 else "s", shown), seconds=15)

    # -- commands -----------------------------------------------------------------------

    def execute(self):
        command = COMMANDS[self.cmd]
        if command == "exit":
            return False
        if command == "help":
            self.screen.show_text("help", lines=help_lines(self.screen.th, self.cfg,
                                                           len(self.list.devices)))
            return True
        if command in ("ssh", "ping") and self.run_on_marks(command):
            return True
        dev = self.list.selected()
        if dev is None:
            self.message("No device selected", error=True)
        elif dev.origin == "group":
            self.group_row(dev, command)
        elif command == "details":
            self.show_details(dev)
        elif not valid_host(dev.host):
            self.message("'%s' has no usable IP/host ('%s')" % (dev.name, dev.host), error=True)
        elif command == "ping":
            self.ping(dev)
        elif is_console_server(self.cfg, dev):
            # `local` is allowed now: with no line the console window sshes to the server's
            # OWN CLI, and then the device's login slot is what decides.  `manual` still
            # cannot work - the console window asks for the login itself.
            if dev.login == "manual":
                self.message("%s is a terminal server - %s, the console window asks who logs in"
                             % (dev.name, "leave out the %s@" % dev.user if dev.origin == "typed"
                                else "set its login to radius or local (^N)"), error=True, seconds=10)
            else:
                self.actions.console(dev)
        else:
            self.actions.ssh(dev)
        return True

    def group_row(self, dev, command):
        """A group row Enter did NOT open: ssh and ping went through `run_on_marks`, which
        opens two devices or more, so what reaches here is a group the list has lost its
        devices from - and `details`, which belong to a device."""
        left, _ = self.list.group_devices(dev.name)
        if command == "details":
            self.message("Group @%s: %s  %s  Enter opens them all in tmux, ^P forgets the group"
                         % (dev.name, ", ".join(self.list.groups[dev.name]), self.screen.sym["sep"]),
                         seconds=15)
        else:
            self.message("Group @%s: %d of its devices %s still in the list - it needs two to open "
                         "as a group, ^P forgets it" % (dev.name, len(left), "is" if len(left) == 1 else "are"),
                         error=True, seconds=12)

    def run_on_marks(self, command):
        """With 2+ usable marks ssh / ping act on them, whatever is selected (D38) - and
        with none, on the group the search is (@name).  False = the selected row is meant."""
        marked = [d for d in self.list.marked_devices() if valid_host(d.host)]
        selected = self.list.selected()
        group = None
        if not self.list.marked:
            # the group row you are ON, else the group the search is (@name alone) - one
            # Enter on the row opens the whole group (user, 2026-12-10)
            group = (selected.name if selected is not None and selected.origin == "group"
                     else self.list.group())
        missing = []
        if group is not None:
            marked, missing = self.list.group_devices(group)
            marked = [d for d in marked if valid_host(d.host)]
        if len(marked) < 2:
            return False
        if command == "ping":
            self.start_batch(marked)
            self.group_missing(group, missing)
            return True
        servers = [d for d in marked if is_console_server(self.cfg, d)]
        if servers:           # terminal servers among the marks: ask their lines (D51)
            opened = self.actions.with_consoles(servers, [d for d in marked if d not in servers])
        else:
            opened = self.actions.many(marked)
        # Only what got a pane: the devices past MAX_PANES were reported as NOT opened in
        # the same breath, so their marks stay and the next Enter opens the rest.
        for d in marked:
            if d.key in opened:
                self.list.marked.pop(d.key, None)
        self.group_missing(group, missing)
        return True

    def group_missing(self, group, missing):
        """A group names devices the list no longer has: say so after what opened."""
        if missing:
            self.message("Group @%s: %s no longer in the list - opened the others"
                         % (group, ", ".join(missing[:3]) + (" ..." if len(missing) > 3 else "")),
                         error=True, seconds=12)

    def ping(self, dev):
        """ping on one device: straight into its PING column, no window (review
        2026-12-06 cut the live ping view - it popped up when nobody wanted it)."""
        self.start_batch([dev])

    def start_batch(self, devices):
        """ping the marked devices (or the selected one) at once, into the PING column (D35)."""
        if self.ping_running():
            self.message("A ping is already running (ESC cancels it once the search is empty)")
            return
        if not which("ping"):
            self.message("'ping' is not installed", error=True)
            return
        hosts = list(dict.fromkeys(d.host for d in devices))     # each address once, in order
        if len(hosts) > PING_CONFIRM and not self.screen.confirm(
                "Ping", "Ping %d devices at once?" % len(hosts),
                ("About %d s with %d at a time. ESC with an empty search cancels it."
                 % (len(hosts) // BatchPing.MAX_THREADS * (self.cfg.ping_timeout + 1) + 1, BatchPing.MAX_THREADS),)):
            self.message("Ping not started - %d devices stay marked" % len(devices))
            return
        self.batch = BatchPing(hosts, self.cfg.ping_timeout, self.results)
        self.batch_label = devices[0].name if len(hosts) == 1 else None
        if self.batch_label is None:
            self.message("Pinging %d marked devices - ESC cancels" % len(hosts))

    def own_device(self):
        """^N: save the address you typed in the search to your own list - or, on one of
        yours, change its name and login or forget it (D55, D56).  The shared device list
        is never written."""
        lst, dev = self.list, self.list.selected()
        if dev is not None and dev.origin == "group":
            self.message("^N is for a device - ^P lists your groups and forgets @%s" % dev.name)
            return
        if dev is None or dev.origin == "csv":
            self.message("^N saves an address you typed in the search (10.1.2.3, sw1.lab.example, "
                         "admin@10.1.2.3) - this device is in the list already")
            return
        saved = dev.origin == "saved"
        # a hostname suggests its first label, an address nothing
        name = dev.name if saved else "" if dev.host.replace(".", "").isdigit() else dev.host.split(".")[0]
        login, user, error = dev.login, dev.user or self.cfg.user, None
        while True:
            choice = save_dialog(self.screen, dev.host, name, login, user, saved, error,
                                 lambda name: is_console_name(self.cfg, name))
            if choice is None:
                self.message("Nothing changed" if saved else "Not saved")
                return
            if choice == "forget":
                self.forget_device(dev)
                return
            name, login, picked = choice
            user = picked or user              # the User line keeps what you typed in it
            taken = next((d for d in lst.loaded if d is not dev and d.key.lower() == name.lower()), None)
            if taken is None:
                break
            error = "%s is taken already (%s)." % (name, "one of yours" if taken.origin == "saved" else "in the list")
        self.store.save_device(dev.host, name, login, picked, old=dev.name if saved else None)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        lst.add_saved(dev.host, name, login, picked, old=dev if saved else None)
        how = {"radius": "your login", "local": "the local account", "manual": "manual as %s" % picked}[login]
        if saved:
            self.message("Changed %s (%s, %s)" % (name, dev.host, how), seconds=10)
        else:
            self.message("Saved %s (%s, %s) to your devices - only you see it, ^N on it changes or forgets it"
                         % (name, dev.host, how), seconds=10)

    def groups(self):
        """^P: with 2+ marks, save them as a group (one tmux pane per device); otherwise
        `saved_list`, everything you saved."""
        lst = self.list
        marked = lst.marked_devices()
        if len(marked) < 2:
            self.saved_list()
            return
        if len(marked) > MAX_PANES:
            self.message("A group opens one tmux pane per device - %d at most, %d are marked"
                         % (MAX_PANES, len(marked)), error=True, seconds=10)
            return
        name, error = lst.group() or "", None
        while True:
            name = group_dialog(self.screen, [d.name for d in marked], name, list(lst.groups), error)
            if name is None:
                self.message("Group not saved")
                return
            taken = next((n for n in lst.groups if n.lower() == name.lower()), None)
            if taken is None or self.screen.confirm("Replace group", "@%s exists - replace it?" % taken):
                name = taken or name
                break
            error = "@%s exists - pick another name" % taken
        lst.save_group(name, marked)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        self.message("Saved group @%s: %d devices - ^P lists your groups, Enter on @%s opens them all"
                     % (name, len(marked), name), seconds=12)

    def saved_rows(self):
        """What ^P lists: your groups, then your own devices.  (kind, name, detail) rows -
        a group's detail is its devices, a device's is its address."""
        lst = self.list
        return ([("group", name, ", ".join(keys)) for name, keys in lst.groups.items()]
                + [("device", d.name, d.host) for d in lst.loaded if d.origin == "saved"])

    def saved_list(self):
        """^P without marks: the groups and devices you saved.  Enter shows one, Del
        forgets it.  Neither was findable before without knowing it was there."""
        lst = self.list
        at = 0
        while True:
            rows = self.saved_rows()
            at = next((i for i, (kind, name, _) in enumerate(rows)
                       if kind == "group" and name == lst.group()), at)
            choice = saved_picker(self.screen, rows, at)
            if choice is None:
                return
            what, kind, name = choice
            at = [(k, n) for k, n, _ in rows].index((kind, name))
            if what == "open":          # into the search: a group as @name, a device by name
                lst.set_query(("@" if kind == "group" else "") + name)
                if kind == "group":
                    self.message("Group @%s: %d devices - Enter opens them all in tmux"
                                 % (name, len(lst.group_devices(name)[0])), seconds=10)
                return
            if kind == "group":
                self.forget_group(name)
            else:
                self.forget_device(next(d for d in lst.loaded if d.origin == "saved" and d.name == name))
            if self.store.error:
                return

    def forget_group(self, name):
        lst = self.list
        if not self.screen.confirm("Forget group", "Delete the group @%s?" % name,
                                   detail=["  %s" % ", ".join(lst.groups[name])[:200],
                                           "  the devices stay where they are"]):
            self.message("Nothing deleted")
            return
        lst.forget_group(name)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        if lst.group() is None and lst.query.strip().lower() == "@" + name.lower():
            lst.set_query("")
        self.message("Group @%s deleted" % name)

    def forget_device(self, dev):
        if not self.screen.confirm("Forget saved device", "Remove %s (%s) from your devices?" % (dev.name, dev.host),
                                   detail=["  only from your own list - the device list stays as it is"]):
            self.message("Nothing removed")
            return
        self.store.forget_device(dev.name)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        self.list.remove_saved(dev)
        self.message("Removed %s from your devices" % dev.name)

    def show_details(self, dev):
        lines = details_lines(self.screen.th, dev, self.results, self.store.recent.get(dev.key),
                              self.screen.scr.getmaxyx()[1])
        self.screen.show_text("details %s %s" % (self.screen.sym["sep"], dev.name), lines=lines)

    def show_logs(self):
        files = logs_since(self.cfg, self.cfg.started)
        self.screen.show_text("log files", lines=log_lines(self.screen.th, self.cfg, files))

    # -- settings -----------------------------------------------------------------------

    def settings(self):
        """Ctrl-G: settings for this session only - never written back to truffle.conf.
        Not Ctrl-O: the tty driver eats ^O (VDISCARD) before curses sees it (D29)."""
        while True:
            held = self.creds.held_logins()
            key = settings_window(self.screen, self.settings_rows(held))
            if key in ("ESC", "ENTER", "q", "Q", "CTRL_G"):
                return
            if key in ("LEFT", "RIGHT", "t", "T"):
                self.cycle_theme(-1 if key in ("LEFT", "T") else 1)
                continue
            option = next((option for k, _, option in TOGGLES if k == key), None)
            slot = next((s for i, (s, _, _) in enumerate(held, 1) if key == str(i)), None)
            if option:
                self.toggle(option)
            elif slot is not None:
                self.actions.forget_logins("you asked", slot)
            elif key == "p" and held:
                self.actions.forget_logins("you asked")
            elif key == "f":
                self.show_logs()

    def settings_rows(self, held):
        cfg = self.cfg
        sym = self.screen.sym
        rows = [("%s t" % sym["lr"], "Theme",
                 "%s %s %s" % (sym["lt"], self.screen.th.theme.name, sym["gt"]),
                 self.screen.th.theme.look.get("about", ""))]
        for key, label, option in TOGGLES:
            on = getattr(cfg.live, option)
            extra = {"session_log": cfg.log_dir, "debug": cfg.debug_log}.get(option, "") if on else ""
            rows.append((key, label, "on" if on else "off", extra))
        rows += login_rows(held)
        written = logs_since(cfg, cfg.started)
        rows.append(("f", "Log files of this session", "%d" % len(written), "f: paths"))
        return rows

    def cycle_theme(self, step):
        """Ctrl-G left / right: the next theme, applied at once so you can see it.  Which
        one you picked is remembered for the next start - truffle.conf is the site's
        default and is never written to."""
        keys = theme_keys()
        at = keys.index(self.cfg.live.theme) if self.cfg.live.theme in keys else 0
        key = keys[(at + step) % len(keys)]
        theme, problem = load_theme(key)
        self.cfg.live.theme = key
        self.screen.apply_theme(theme)
        self.actions.restyle_panes(theme)
        error = save_theme(self.cfg.state_dir, key)
        if problem or error:
            self.message(problem or error, error=True, seconds=12)
        else:
            self.message("Theme %s%s" % (theme.name,
                                         " - kept for the next start" if len(keys) > 1 else ""), seconds=6)

    def toggle(self, option):
        live = self.cfg.live
        on = not getattr(live, option)
        setattr(live, option, on)
        label = next(label for _, label, o in TOGGLES if o == option)
        text, error = "%s %s" % (label, "on" if on else "off"), None
        if option == "highlight" and on:
            error = highlight_problem(self.cfg)
            if error:
                live.highlight = on = False
                text = error
            else:
                text += " - %s" % (" ".join(self.cfg.highlight_command) or "the theme's colours")
        if option == "session_log":
            n, error, others = self.actions.record_panes(on)
            if n:
                text += " - %s %d running tmux pane%s" % (
                    "recording" if on else "stopped recording", n, "" if n == 1 else "s")
            if others:
                text += " - NOT %s: %s (another TRuffle window's, or from before a restart)" % (
                    "recorded" if on else "changed", ", ".join(others))
            if error:                # leads: a long message is cut at the right edge
                text = "%s - %s" % (error, text)
        self.message(text, error=bool(error), seconds=15 if error else 6)
