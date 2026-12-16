"""The curses screen every view shares: the frame (top bar + footer), the status
message, dialog windows, the full-screen text viewer, and handing the terminal to ssh
or tmux and taking it back."""

import curses
import textwrap
import time

from .. import terminal
from .draw import fit, fit_hints, put, wrap_lines
from .keys import read_key
from .palette import Palette


class Screen(object):

    def __init__(self, scr, charset, theme=None):
        self.scr = scr
        self.th = Palette(charset, theme)
        self.msg, self.msg_error, self.msg_until = "", False, 0.0
        self.backdrop = lambda: None      # draws what a dialog window sits on (the main screen)

    @property
    def sym(self):
        return self.th.sym

    def apply_theme(self, theme):
        """Use another theme now; every cell is repainted, not only the changed ones."""
        self.th.apply(theme)
        self.scr.clear()

    def notes(self):
        """How TRuffle talks while ssh has the terminal, in this screen's symbols."""
        return terminal.Notes(bool(self.th.colors), self.sym["gt"])

    def message(self, text, error=False, seconds=6):
        self.msg, self.msg_error, self.msg_until = text, error, time.time() + seconds

    def set_cursor(self, visible):
        try:
            curses.curs_set(1 if visible else 0)
        except curses.error:
            pass

    def sync_size(self):
        """Redraw everything, at the size the terminal has NOW (Ctrl-L, a resize)."""
        size = terminal.terminal_size()
        if size and size != self.scr.getmaxyx():
            try:
                curses.resizeterm(*size)
            except curses.error:
                pass
        self.scr.clear()

    def read_key(self, timeout_ms):
        """A key, with a resize already applied (it still comes back as 'RESIZE')."""
        key = read_key(self.scr, timeout_ms)
        if key == "RESIZE":
            self.sync_size()
        return key

    # -- handing the terminal over ----------------------------------------------

    def leave(self):
        """Give the plain terminal to ssh or tmux: our paste mode goes with it."""
        terminal.bracketed_paste(False)
        curses.endwin()

    def resume(self):
        terminal.bracketed_paste(True)
        self.scr.keypad(True)
        curses.flushinp()
        self.sync_size()
        self.scr.refresh()
        self.set_cursor(False)

    # -- the frame --------------------------------------------------------------

    def draw_frame(self, subtitle, right="", hints=(), footer_right="", footer_attr=None,
                   show_message=True):
        """Top bar + rule, footer rule + key hints or the message.  Shared by all screens."""
        scr, th, sym = self.scr, self.th, self.sym
        h, w = scr.getmaxyx()
        put(scr, 0, 2, "TRuffle", th.brand)
        put(scr, 0, 11, subtitle[:max(0, w - 14 - len(right))], th.brand_sub)
        if right:
            put(scr, 0, max(0, w - len(right) - 2), right, th.info)
        put(scr, 1, 0, sym["hline"] * w, th.rule)
        put(scr, h - 2, 0, sym["hline"] * w, th.rule)

        if footer_right:
            put(scr, h - 1, max(0, w - len(footer_right) - 2), footer_right,
                th.hint if footer_attr is None else footer_attr)
        room = w - (len(footer_right) + 4 if footer_right else 2)
        if show_message and time.time() < self.msg_until:
            text = sym["dot"] + " " + self.msg
            if len(text) > room:                  # a message beats the right-hand info
                room = w - 3
                put(scr, h - 1, 0, " " * (w - 1))
            put(scr, h - 1, 2, fit(text, room, sym["more"]).rstrip(), th.err if self.msg_error else th.msg)
            return
        x = 2
        hints, dropped = fit_hints(hints, room - x, 3, marker=len(sym["more"]) + 2)
        for key, label in hints:
            put(scr, h - 1, x, key, th.key)
            put(scr, h - 1, x + len(key) + 1, label, th.hint)
            x += len(key) + len(label) + 3
        if dropped:
            put(scr, h - 1, x - 1, sym["more"], th.placeholder)       # help lists them all

    def draw_window(self, title, subtitle, bh, bw):
        """The backdrop slightly faded, then an empty framed window of bh x bw, centred,
        with the title in the top frame line.  Returns its top-left corner."""
        scr, th = self.scr, self.th
        tl, tr, bl, br, hl, vl = self.sym["box"]
        self.backdrop()
        h, w = scr.getmaxyx()
        for y in range(h):                       # fade what is behind the window
            try:
                scr.chgat(y, 0, w - 1 if y == h - 1 else -1, th.backdrop)
            except curses.error:
                pass
        y0, x0 = max(0, (h - bh) // 2), max(0, (w - bw) // 2)
        put(scr, y0, x0, tl + hl * (bw - 2) + tr, th.win_frame)
        for y in range(y0 + 1, y0 + bh - 1):
            put(scr, y, x0, vl + " " * (bw - 2) + vl, th.win_frame)
            put(scr, y, x0 + 1, " " * (bw - 2), th.win)
        put(scr, y0 + bh - 1, x0, bl + hl * (bw - 2) + br, th.win_frame)
        # The subtitle below was fitted to the window and the title was not, though it runs
        # over the same corner: a window narrower than its own title lost its top-right
        # corner and wrote across the screen beyond it.
        head = fit(title, max(0, bw - 5), self.sym["more"]).rstrip()
        put(scr, y0, x0 + 2, " %s " % head, th.win_title)
        if subtitle:
            # Inside the frame, never over it: a saved device may be named with 64 characters,
            # and the title line then ran over the window's corner and across the screen.
            room = max(0, bw - 5 - len(head))
            shown = fit("%s %s" % (self.sym["sep"], subtitle), room, self.sym["more"]).rstrip()
            if len(shown) < room:
                shown += " "          # one space before the frame line picks up again
            put(scr, y0, x0 + 4 + len(head), shown, th.win_frame)
        return y0, x0

    def draw_keys(self, y, x, keys, right=None):
        """A row of key hints inside a window: [("Enter", "OK"), ("ESC", "cancel")].
        `right` is the first column the row may NOT reach - the window's frame.  The row
        used to run straight through the frame and out across the screen on a narrow
        terminal; fit_hints says which of them fit."""
        keys = list(keys)
        if right is not None:
            keys, _ = fit_hints(keys, right - x, 4)
        for key, label in keys:
            if right is not None and x + len(key) + 1 + len(label) > right:
                return
            put(self.scr, y, x, key, self.th.win_key)
            put(self.scr, y, x + len(key) + 1, label, self.th.win_hint)
            x += len(key) + len(label) + 4

    # -- standard views -----------------------------------------------------------

    def confirm(self, title, question, detail=()):
        """A y/n window: y means yes, any other key no - a resize just redraws."""
        while True:
            # max(40, ...) won over the screen it had to fit in, so under 46 columns the
            # window was drawn wider than the terminal, right frame off the edge.  Its
            # CONTENT was clipped carefully; only the frame was not.
            width = min(72, max(10, self.scr.getmaxyx()[1] - 6))
            lines = list(textwrap.wrap(question, width - 6)) + [""] + list(detail)
            y0, x0 = self.draw_window(title, "", len(lines) + 4, width)
            for i, line in enumerate(lines):
                put(self.scr, y0 + 1 + i, x0 + 3, line[:width - 6], self.th.win_hint if i else self.th.win_label)
            put(self.scr, y0 + len(lines) + 2, x0 + 3, "y", self.th.win_key)
            put(self.scr, y0 + len(lines) + 2, x0 + 5,
                "yes      any other key: no"[:max(0, width - 8)], self.th.win_hint)
            self.scr.refresh()
            key = self.read_key(-1)
            if key != "RESIZE":
                return key in ("y", "Y")

    def show_text(self, title, lines):
        """Full-screen viewer of lines (strings, or [(text, attr)] segments)."""
        scr, th, sym = self.scr, self.th, self.sym
        offset = 0
        try:
            while True:
                h, w = scr.getmaxyx()
                rows = self._text_rows(lines, w - 5)
                body_h = max(1, h - 5)          # top bar, rule, blank ... rule, footer
                max_off = max(0, len(rows) - body_h)
                offset = max(0, min(offset, max_off))

                scr.erase()
                position = ""
                if len(rows) > body_h:
                    position = "%d-%d / %d" % (offset + 1, min(len(rows), offset + body_h), len(rows))
                hints = [("ESC", "close"), (sym["ud"], "scroll"), ("PgUp PgDn", "page")]
                self.draw_frame("%s %s" % (sym["gt"], title), hints=hints, footer_right=position,
                                show_message=False)
                for i, segments in enumerate(rows[offset:offset + body_h]):
                    x = 3
                    for text, attr in segments:
                        put(scr, 3 + i, x, text, attr)
                        x += len(text)
                scr.refresh()

                key = self.read_key(-1)
                if key in ("ESC", "ENTER", "q", "Q"):
                    break
                if key == "UP":
                    offset -= 1
                elif key == "DOWN":
                    offset += 1
                elif key == "PGUP":
                    offset -= body_h
                elif key in ("PGDN", " "):
                    offset += body_h
                elif key == "HOME":
                    offset = 0
                elif key == "END":
                    offset = max_off
        finally:
            # full repaint: a laggy link left lines in the device list (D37)
            self.scr.clear()

    def _text_rows(self, content, width):
        th, rows = self.th, []
        for line in content:
            if isinstance(line, list):
                rows += self._fold(line, width)
                continue
            attr = th.text
            rows += [[(part, attr)] for part in wrap_lines([line], width)]
        return rows

    def _fold(self, segments, width):
        """A label-and-value line too wide for the screen, wrapped UNDER its own label.

        Segment lines used to go out exactly as they came, and `put` clips at the screen
        edge: on an 80-column terminal - the smallest TRuffle supports - 22 of the HELP
        page's own lines were cut off mid-word, the worst of them losing 57 characters,
        with no ellipsis and nothing else to say it had happened.  The help page is the
        one place the tool explains itself, so this was the text that mattered most.

        Word-wrapped, not hard-wrapped: these are sentences, unlike the `details` body.
        """
        if len(segments) < 2 or sum(len(text) for text, _ in segments) <= width:
            return [segments]
        label, label_attr = segments[0]
        body_attr = segments[1][1]
        body = "".join(text for text, _ in segments[1:])
        if len(label) * 2 >= width:          # no room to hang the value beside the label
            head, indent = [[(label, label_attr)]], 2
        else:
            head, indent = [], len(label)
        # `textwrap` will not wrap below ten columns and hands back lines wider than the
        # room asked for, so the chunks are cut to it.  Past that there is no honest answer
        # for a nine-column page; what matters is that the row never leaves it.
        room = max(1, width - indent)
        chunks = [chunk[:room] for chunk
                  in textwrap.wrap(body, max(10, room), break_on_hyphens=False) or [""]]
        if head:
            return head + [[(" " * indent + chunk, body_attr)] for chunk in chunks]
        return ([[(label, label_attr), (chunks[0], body_attr)]]
                + [[(" " * indent + chunk, body_attr)] for chunk in chunks[1:]])
