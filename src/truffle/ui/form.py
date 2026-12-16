"""The shape every dialog window has: a title, some labelled rows, sentences under them,
an error line and a row of keys along the bottom.

The windows used to each do this arithmetic themselves.  They agreed on the look and
disagreed on everything else - four different ways of working out the height, and four
different rules for what to drop when the terminal is too short.  Those rules were written
one at a time, each after someone's screen cut a sentence in half, so the window you were
looking at decided which fix you got.

Form owns the arithmetic and the drawing.  A dialog says what its rows ARE, rebuilt every
frame, so a row that only exists sometimes - the User line of a manual login, the Login
line a terminal server does not have - is simply absent from the list that frame.  What
stays in the dialogs is what is actually different about them: what a key does and what
counts as a valid answer.

The one shrink rule, in place of four: a window grows to fit its sentences; when the
screen is too short for that, sentences give up their lines from the BOTTOM up, each down
to a single line marked as cut, and the fields and the keys are never given up."""

import os
import textwrap

from .draw import fit, put, short_path

LABEL_X = 3                 # the label, from the window's left edge
VALUE_X = 14                # the field or value
WIDE_VALUE_X = 21           # ... when a row's label is long (the console window's)
MIN_FIELD = 6               # columns a field keeps even on a window too narrow for it
# The lines a window spends on itself: the top frame (which carries the title), a blank
# line under it, one blank line above the key row, the key row, a blank line under that,
# and the bottom frame.
#
# The two outer blanks are padding, and they are why this is 6 and not 4.  Without them a
# window's first field sat directly against the title bar and its key row directly against
# the bottom frame, which is what made every dialog feel cramped however much room the
# screen had.  They cost two rows and are the first thing a short
# screen gives up - `heights` drops them before it starts cutting sentences.
CHROME = 6
PAD = 2                     # of CHROME: the top blank and the bottom blank


def wrapped(text, width):
    """A sentence as the lines it needs - never cut, because these are sentences and a
    window can grow.  break_on_hyphens off: a device or account name (ber-core-ts1-a)
    must not be torn apart at its hyphens.

    The floor of 10 is a layout preference, not a promise: wrapping a sentence into
    four-column lines helps nobody.  It means a line can come back WIDER than the window,
    so whoever draws these clips them - see `Note.draw` and `Shown.draw_hint`."""
    return textwrap.wrap(text, max(10, width), break_on_hyphens=False) or [""]


def cut_to(lines, room, more):
    """`lines` in `room` lines: the last one it can show is marked, so a sentence that had
    to give lines up says so instead of stopping mid-word."""
    if room >= len(lines):
        return lines
    kept = list(lines[:max(1, room)])
    kept[-1] = (kept[-1] + " " + more).rstrip() if kept[-1] else more
    return kept


class Row(object):
    """One line of a window, plus the sentence under it.  `focus` says whether Tab can
    land on it; `draw` is given the number of lines it may use, which is its full height
    unless the terminal is too short."""
    focus = False
    label = ""
    hint = ""
    value_x = VALUE_X

    def value_at(self, width):
        """Where this row's value starts.  On a window too narrow for the label column it
        is pulled left, so the LABEL gives way and never the frame: the field used to keep
        its six columns whatever the width and was drawn straight THROUGH the right border
        - and at twenty columns, outside the window altogether."""
        return min(self.value_x, max(LABEL_X + 1, width - 4 - MIN_FIELD))

    def hint_lines(self, width):
        return wrapped(self.hint, width - self.value_at(width) - 4) if self.hint else []

    def height(self, width):
        return 1 + len(self.hint_lines(width))

    def draw(self, screen, y, x0, width, active, room):
        raise NotImplementedError


class Note(Row):
    """A sentence on its own, wrapped to the window.  Not a row you can land on."""

    def __init__(self, text):
        self.text = text

    def lines(self, width):
        return wrapped(self.text, width - 2 * LABEL_X)

    def height(self, width):
        return len(self.lines(width))

    def draw(self, screen, y, x0, width, active, room):
        # fit(): `wrapped` will not wrap below ten columns, so on a window narrower than
        # that its lines are wider than the window and ran past the right frame.
        room_for_line = max(0, width - 2 * LABEL_X)
        for i, line in enumerate(cut_to(self.lines(width), room, screen.sym["more"])):
            put(screen.scr, y + i, x0 + LABEL_X,
                fit(line, room_for_line, screen.sym["more"]).rstrip(), screen.th.win_hint)


class Err(Row):
    """The one-line complaint about what was entered.  A row like any other, so each
    window decides where it sits - under the fields, where it is noticed, and not after
    the sentences that explain them."""

    def __init__(self, text):
        self.text = text

    def height(self, width):
        return 1 if self.text else 0

    def draw(self, screen, y, x0, width, active, room):
        if not self.text:
            return
        put(screen.scr, y, x0 + LABEL_X,
            fit(screen.sym["dot"] + " " + self.text, max(0, width - 2 * LABEL_X),
                screen.sym["more"]).rstrip(), screen.th.win_err)


class Gap(Row):
    def height(self, width):
        return 1

    def draw(self, screen, y, x0, width, active, room):
        pass


class Shown(Row):
    """A label and a value you cannot change - the address a window is about."""

    def __init__(self, label, value, hint="", value_x=VALUE_X):
        self.label, self.value, self.hint, self.value_x = label, value, hint, value_x

    def label_room(self, width):
        """What the label may use: up to where the value starts.  Shown and Pick drew it
        with no limit at all, so a label longer than a narrow window ran past the frame."""
        return max(1, self.value_at(width) - LABEL_X - 1)

    def draw(self, screen, y, x0, width, active, room):
        scr, th = screen.scr, screen.th
        value_x = self.value_at(width)
        put(scr, y, x0 + LABEL_X, fit(self.label, self.label_room(width),
                                      screen.sym["more"]).rstrip(), th.win)
        room_for_value = max(0, width - value_x - LABEL_X)
        put(scr, y, x0 + value_x + 1,
            fit(self.value, room_for_value, screen.sym["more"]), th.win_label)
        self.draw_hint(screen, y, x0, width, room)

    def draw_hint(self, screen, y, x0, width, room):
        lines = cut_to(self.hint_lines(width), room - 1, screen.sym["more"]) if room > 1 else []
        value_x = self.value_at(width)
        room_for_line = max(0, width - value_x - LABEL_X)       # fit(): see Note.draw
        for i, line in enumerate(lines):
            put(screen.scr, y + 1 + i, x0 + value_x + 1,
                fit(line, room_for_line, screen.sym["more"]).rstrip(), screen.th.win_hint)


def row_text(value, extra, room=None, more="\u2026"):
    """A settings row's value and what it is set to: "on  /var/log/truffle".  An absolute
    path is written with `~` for $HOME and, when `room` is too narrow for it, kept from its
    END - the log directory says nothing at all when it is cut from the right."""
    if not extra:
        return value
    return "%s  %s" % (value, short_path(extra, room, more) if os.path.isabs(extra) else extra)


class Setting(Row):
    """One line of the settings window: the key that changes it, what it changes, and what
    it is set to.  A table rather than a form of fields - but its columns are worked out
    here, with the rest of the layout, and not a second time in the window itself, where
    they collected layout bugs of their own: a label longer than a narrow window ran over
    the right frame, a four-column key ran into its label ("<> tTheme"), and the labels ate
    the column the log path needs.

    key_w / label_w are the widest key and label in the WINDOW: a row cannot see its
    neighbours, and a table whose columns do not line up is not a table."""

    def __init__(self, key, label, value, extra="", key_w=2, label_w=20):
        self.key, self.label, self.value, self.extra = key, label, value, extra
        self.key_w, self.label_w = key_w, label_w

    def height(self, width):
        return 1

    def columns(self, width):
        """(where the label starts, what it may use, where the value starts, its room).
        A narrow window pays from the labels; the value keeps thirteen columns, at which
        `short_path` can still start its tail at a folder boundary ("\u2026/logs" rather than
        "\u2026logs").  Every column is clamped to the window: a floor that wins over the room
        actually available is exactly how the frame came to be drawn through."""
        label_x = min(LABEL_X + self.key_w + 1, max(LABEL_X, width - 5))
        label_w = max(0, min(self.label_w, width - label_x - 15))
        value_x = min(label_x + label_w + 2, max(0, width - 3))
        return label_x, label_w, value_x, max(0, width - value_x - 3)

    def draw(self, screen, y, x0, width, active, room):
        scr, th, more = screen.scr, screen.th, screen.sym["more"]
        label_x, label_w, value_x, budget = self.columns(width)
        put(scr, y, x0 + LABEL_X, fit(self.key, max(0, width - 4), more), th.win_key)
        put(scr, y, x0 + label_x, fit(self.label, label_w, more).rstrip(), th.win_label)
        text = row_text(self.value, self.extra, max(0, budget - len(self.value) - 2), more)
        put(scr, y, x0 + value_x, fit(text, budget, more).rstrip(),
            th.win_key if self.value == "on" else th.win_hint)


def settings_rows(rows):
    """(key, label, value, extra) in, Setting rows out, with the key and label columns
    sized for the widest of them."""
    key_w = max(len(key) for key, _, _, _ in rows)
    label_w = min(34, max(len(label) for _, label, _, _ in rows))
    return [Setting(key, label, value, extra, key_w, label_w)
            for key, label, value, extra in rows]


class Entry(Shown):
    """A label and a one-line text field, with the cursor when it has the focus."""
    focus = True

    def __init__(self, label, value, mask=False, prefix="", hint="", value_x=VALUE_X,
                 field_width=None, extra=""):
        Shown.__init__(self, label, value, hint, value_x)
        self.mask, self.prefix = mask, prefix
        # field_width: a field that does NOT stretch to the window, so something can sit
        # beside it - `extra`, which the console window uses for "3 panes".
        self.field_width, self.extra = field_width, extra

    def draw(self, screen, y, x0, width, active, room):
        scr, th, sym = screen.scr, screen.th, screen.sym
        value_x = self.value_at(width)
        put(scr, y, x0 + LABEL_X, fit(self.label, self.label_room(width), sym["more"]).rstrip(),
            th.win_label if active else th.win)
        # max(1, ...) and not max(6, ...): the floor used to win over the room actually
        # there, and the field was then drawn past the window's right frame.  The label
        # column gives way first (value_at); only once that is spent does the field shrink.
        fw = max(1, min(self.field_width or width, width - value_x - 4))
        text = sym["mask"] * len(self.value) if self.mask else self.value
        shown = (self.prefix + text)[-fw:]
        put(scr, y, x0 + value_x, " " + shown.ljust(fw), th.field if active else th.field_idle)
        if active:
            # min(): a field filled to its width put the cursor one column PAST the field,
            # onto the window frame.  It sits on the last character instead.
            put(scr, y, x0 + value_x + 1 + min(len(shown), fw - 1), " ", th.cursor)
        if self.extra:
            at = x0 + value_x + fw + 2
            put(scr, y, at, fit(self.extra, max(0, (x0 + width - 2) - at), sym["more"]), th.win_hint)
        self.draw_hint(screen, y, x0, width, room)


class Pick(Shown):
    """A label and one of several values, changed with Left and Right."""

    def __init__(self, label, value, hint="", value_x=VALUE_X, focus=True, pad=6):
        Shown.__init__(self, label, value, hint, value_x)
        self.focus, self.pad = focus, pad

    def draw(self, screen, y, x0, width, active, room):
        scr, th, sym = screen.scr, screen.th, screen.sym
        value_x = self.value_at(width)
        put(scr, y, x0 + LABEL_X, fit(self.label, self.label_room(width), sym["more"]).rstrip(),
            th.win_label if active else th.win)
        if self.focus:
            # fit(): the arrows and the value were a fixed width whatever the window, and
            # the closing arrow was drawn on top of - or past - the right frame.
            put(scr, y, x0 + value_x,
                fit(" %s %s %s" % (sym["lt"], self.value.ljust(self.pad), sym["gt"]),
                    max(0, width - value_x - 2), sym["more"]).rstrip(),
                th.field if active else th.field_idle)
        self.draw_hint(screen, y, x0, width, room)


class Form(object):
    """One dialog window.  `draw` puts a frame's worth on the screen; the dialog keeps its
    own loop, because what a key means and what a valid answer is are the parts that
    actually differ between windows."""

    def __init__(self, screen, title, subtitle, width=66):
        self.screen, self.title, self.subtitle, self.max_width = screen, title, subtitle, width

    def width(self):
        return min(self.max_width, self.screen.scr.getmaxyx()[1] - 6)

    def focusable(self, rows):
        return [i for i, row in enumerate(rows) if row.focus]

    def move(self, key, rows, field):
        """Tab / Shift-Tab / Up / Down -> the next row you can land on, or `field`
        unchanged when the key was not one of those."""
        order = self.focusable(rows)
        if not order or key not in ("TAB", "BTAB", "UP", "DOWN"):
            return field
        step = -1 if key in ("BTAB", "UP") else 1
        at = order.index(field) if field in order else 0
        return order[(at + step) % len(order)]

    def heights(self, rows):
        """(the window's height, the lines each row may use).

        The one shrink rule: the window grows to fit its sentences, and when the screen is
        too short for that, sentences give up their lines from the BOTTOM up - each down
        to one, marked as cut.  The fields and the row of keys are never given up, because
        a window you cannot finish is worse than one you cannot fully read."""
        width, screen_h = self.width(), self.screen.scr.getmaxyx()[0]
        keep = [row.height(width) for row in rows]
        # Padding goes before sentences do: two blank rows are worth less than two lines of
        # a sentence explaining what the window is asking for.
        self.pad = PAD if CHROME + sum(keep) <= screen_h else 0
        chrome = CHROME - PAD + self.pad
        over = chrome + sum(keep) - screen_h
        for i in range(len(rows) - 1, -1, -1):
            if over <= 0:
                break
            # max(0, ...): the error row is 0 lines high when there is no error, and
            # `keep[i] - 1` is then -1 - which SUBTRACTED a line, so the empty row gained
            # a blank line of its own and every other row gave up one more.
            give = max(0, min(keep[i] - 1, over))    # every row keeps at least its own line
            keep[i] -= give
            over -= give
        # Still too tall: there are more ROWS than the screen has lines, and no amount of
        # shrinking sentences helps.  The window then stays inside the screen and the rows
        # that do not fit are simply not drawn - never the frame and never the key row,
        # which is the only thing that says how to finish or escape the window.  Without
        # this the login window on a 12-line terminal drew its keys past the bottom edge.
        return max(CHROME - PAD, min(chrome + sum(keep), screen_h)), keep

    def draw(self, rows, field, keys):
        """One frame.  Returns the window's (y0, x0), for anything a dialog draws itself."""
        screen = self.screen
        width = self.width()
        height, keep = self.heights(rows)
        y0, x0 = screen.draw_window(self.title, self.subtitle, height, width)
        top = self.pad // 2                  # 1 blank under the title bar, 0 on a short screen
        y = y0 + 1 + top
        # The last line a row may use.  Below it: a blank, the key row, the bottom padding
        # and the frame.
        last = y0 + height - 3 - (self.pad - top)
        for i, (row, room) in enumerate(zip(rows, keep)):
            if y > last:
                break                        # out of room; the key row below is still drawn
            # A row may legitimately want NO lines - the error line when there is no error.
            # Treating that as "out of room" dropped every row after it, which is how the
            # login window came to draw its two fields and none of its sentences.
            row.draw(screen, y, x0, width, field == i, min(room, last - y + 1))
            y += room
        screen.draw_keys(y0 + height - 2 - (self.pad - top), x0 + LABEL_X, keys, right=x0 + width - 2)
        screen.scr.refresh()
        return y0, x0
