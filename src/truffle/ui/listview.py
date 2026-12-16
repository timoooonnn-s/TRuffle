"""How the main screen LOOKS: the top bar, the command tabs, the search line, the table
and its scrollbar.  Drawing only - it decides nothing and changes no device.

It owns the scroll position (`top`, and `body_h`, the rows the table has room for), because
that is view state: it follows from the window's size and the cursor, and the only thing
outside this file that wants it is PgUp/PgDn asking how far a page is.

What it draws with it is given, not reached for: `cmd` (the selected command tab), `ping`
(the percentage of a running batch, or None) and `escape_hint` (what the next ESC would
clear, or ""). Everything else it reads from the list, the results, the logins and the
pane sessions it was built with.
"""

import re
import time

from .. import CREDIT
from ..results import KINDS, STATUS_COLUMNS
from ..search import field_hint, known_field
from .draw import fit, fit_widths, put, row_hint_slot, status_cell
from .pages import COMMANDS

TABLE_X = 4          # column 1: selection marker, 2: the + of a marked device


class ListView(object):

    def __init__(self, screen, lst, results, creds, panes):
        self.screen, self.list, self.results = screen, lst, results
        self.creds, self.panes = creds, panes
        self.top = 0                   # first row on screen
        self.body_h = 1                # rows the table has room for

    def layout(self):
        """Where the blocks of the main screen sit.  Nothing to do with a device group -
        this is the screen's own layout."""
        h, w = self.screen.scr.getmaxyx()
        gap = 2 if h >= 22 else 1         # blank rows between the blocks when there is room
        y_tabs = 1 + gap
        y_search = y_tabs + gap
        return h, w, y_tabs, y_search, y_search + gap

    def draw(self, cmd, ping, escape_hint, refresh=True):
        scr, th = self.screen.scr, self.screen.th
        scr.erase()
        h, w, y_tabs, y_search, y_head = self.layout()
        if h < 10 or w < 40:
            put(scr, 0, 1, "TRuffle", th.brand)
            put(scr, 1, 1, "Terminal too small", th.err)
            put(scr, 2, 1, "min. 40 x 10", th.hint)
        else:
            self.draw_frame(ping, escape_hint)
            self.draw_commands(y_tabs, w, cmd)
            self.draw_search(y_search, w)
            self.draw_table(y_head, h, w)
        if refresh:
            scr.refresh()

    def draw_frame(self, ping, escape_hint):
        th, sym, lst = self.screen.th, self.screen.sym, self.list
        shown = sum(1 for d in lst.view if not d.is_group)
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
        # ^E always shows: what nobody can find does not get used (user, 2026-12-08)
        hints = [("Enter", "run"), (sym["lr"], "command"), ("Tab", "mark"),
                 ("^E", "save group" if len(lst.marked) >= 2 else "yours"), ("^A", "all"),
                 ("^G", "settings"), ("^C", "quit")]
        if self.panes.mine:
            hints[4:4] = [("^T", "back to tmux"), ("^K", "close tmux")]
        dev = lst.selected()
        if dev is not None and dev.origin in ("typed", "saved"):
            hints.insert(0, ("^N", "save" if dev.origin == "typed" else "change"))
        if escape_hint:            # what the next ESC does - it depends on what is set (D50)
            hints.insert(0, ("ESC", escape_hint))
        if ping is not None:
            footer, attr = "ping %d%%" % ping, th.wait
        else:
            # the credit only where it costs no key hint
            room = self.screen.scr.getmaxyx()[1] - 2 - sum(len(k) + len(t) + 3 for k, t in hints)
            footer, attr = (CREDIT if room >= len(CREDIT) + 2 else ""), th.placeholder
        self.screen.draw_frame("Device Manager", right, hints=hints, footer_right=footer, footer_attr=attr)

    def draw_commands(self, y, w, cmd):
        scr, th, sym = self.screen.scr, self.screen.th, self.screen.sym
        if 2 + sum(len(c) + 3 for c in COMMANDS) <= w:
            x = 2
            for i, name in enumerate(COMMANDS):
                put(scr, y, x, " %s " % name, th.tab_active if i == cmd else th.tab)
                x += len(name) + 3
        else:                                       # narrow terminal: only the selected command
            name = COMMANDS[cmd]
            put(scr, y, 2, sym["lt"], th.tab)
            put(scr, y, 4, " %s " % name, th.tab_active)
            put(scr, y, 7 + len(name), sym["gt"], th.tab)

    def draw_search(self, y, w):
        """The search line: "-" and "field:" parts of terms are highlighted."""
        scr, th, sym, query = self.screen.scr, self.screen.th, self.screen.sym, self.list.query
        put(scr, y, 2, sym["prompt"], th.prompt)
        x = 5
        for part in re.split(r"(\s+)", query[-(w - 9):]):
            neg = part[:1] if len(part) > 1 and part[0] == "-" else ""
            body = part[len(neg):]
            name, sep, value = body.partition(":")
            neg_attr = th.err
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
            if row.markable:                           # not "is it a group": the rows above the
                break                                  # devices are the first ones (refilter)
            widths = ([max(n, min(40, len(c))) for n, c in zip(widths, row.cells)]
                      + widths[len(row.cells):])
        widths = self.status_widths(widths)
        drawn = [i for i, width in enumerate(widths) if width > 0]
        widths = fit_widths(widths, w - TABLE_X - 3 - 2 * (len(drawn) - 1))
        labels = [label for _, label in lst.columns] + [label for label, _, _ in STATUS_COLUMNS]
        x = TABLE_X
        for i in drawn:
            put(scr, y_head, x, fit(labels[i].upper(), widths[i], sym["more"]), th.head)
            x += widths[i] + 2
        put(scr, y_head + 1, TABLE_X, sym["hline"] * max(0, x - TABLE_X - 2), th.rule)

        y_body = y_head + 2
        self.body_h = body_h = max(1, h - 2 - y_body)
        self.scroll_to_cursor()
        if not lst.view:
            if lst.load_error:
                text, attr = lst.load_error, th.err
            elif lst.devices and lst.query.strip().startswith("@") and len(lst.query.split()) == 1:
                text, attr = ("No group '%s'  %s  %s" % (
                    lst.query.strip(), sym["sep"], "^E lists yours: " + "  ".join("@" + n for n in lst.groups)
                    if lst.groups else "mark 2+ devices with Tab, then ^E saves them as one"), th.placeholder)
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

    def status_widths(self, widths):
        """PING and SSH keep their width only while they have something to say.  Empty,
        they give it up to the columns that do.

        They are a fixed 10 and 12 wide, and `fit_widths` shrinks whatever column is
        WIDEST - which is the name.  At 80 columns the table has 61 to divide and wants
        75, so the two of them held 22 of it to show nothing, and every ab-??-s??-??
        name came out as "ab-01-s\u2026": the same eight characters on every row, with the
        switch number and the unit - the only parts that tell two of them apart - inside
        the ellipsis (user, 2026-12-16).  Dropped, they hand back 26 columns with the
        gaps, and the names fit whole.

        A batch ping writes "wait" for every host before it tries any of them, so the
        column comes back as the ping starts, not when the first result lands.
        """
        n = len(self.list.columns)
        return list(widths[:n]) + [width if self.results.any_of(kind, self.list.view) else 0
                                   for width, kind in zip(widths[n:], KINDS)]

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
        if d.is_group:                             # before the mark: a device may share its name
            put(scr, y, 2, "@", th.age_sel if sel else th.hint)
        elif d.key in self.list.marked:
            put(scr, y, 2, "+", th.mark_sel if sel else th.mark)
        elif d.origin == "saved":                  # one of yours, not in the list (D55)
            put(scr, y, 2, "*", th.age_sel if sel else th.hint)
        x = TABLE_X
        marks = self.list.found.get(d, (0, {}))[1]
        if d.is_group:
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
            width = widths[len(d.cells) + k]
            if not width:                          # dropped: nothing in this column to show
                continue
            state = self.results.get(kind, d.host)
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
