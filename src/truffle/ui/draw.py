"""Small drawing helpers: text that never raises, fits its cell, and the PING / SSH cell."""

import curses
import os

from ..results import STALE_SECONDS, WAIT


def put(win, y, x, text, attr=0):
    """addstr that never raises: clips at the screen edge, survives odd locales."""
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    text = text[:w - x]
    if y == h - 1 and x + len(text) >= w:
        text = text[:w - x - 1]      # writing the bottom-right cell raises in curses
    if not text:
        return
    try:
        win.addstr(y, x, text, attr)
    except (curses.error, UnicodeError, ValueError):
        try:
            win.addstr(y, x, text.encode("ascii", "replace").decode("ascii"), attr)
        except (curses.error, ValueError):
            pass


def fit(text, width, more="~"):
    """text padded or cut to exactly width, a cut marked with `more`."""
    if width <= 0:
        return ""
    if len(text) <= width:
        return text.ljust(width)
    return text[:width - 1] + more


def short_path(path, width=None, more="\u2026"):
    """A path for a narrow column: $HOME written as `~`, and when it still does not fit,
    the END of it kept.  The last folders say what a path is ("\u2026/state/truffle/logs");
    the first ones never do, and cutting a path from the right leaves nothing to go on
    (user, 2026-11-18: the settings window showed "on  /var/folders/4n/7ktpb9t\u2026").
    width=None only writes $HOME as `~`."""
    home = os.path.expanduser("~")
    if home and home != os.sep:
        if path == home:
            path = "~"
        elif path.startswith(home + os.sep):
            path = "~" + path[len(home):]
    if width is None or len(path) <= width:
        return path
    if width <= len(more) + 1:
        return path[-width:] if width > 0 else ""
    tail = path[-(width - len(more)):]
    cut = tail.find(os.sep)
    if 0 < cut <= 12:                    # start the tail at a folder boundary when one is near
        tail = tail[cut:]
    return more + tail


def fit_widths(widths, available, minimum=6):
    """Shrink the widest columns first until they fit (never below minimum)."""
    widths = list(widths)
    while sum(widths) > available and max(widths) > minimum:
        i = widths.index(max(widths))
        widths[i] -= 1
    return widths


def fit_hints(hints, room, gap, marker=0):
    """The key hints that fit in `room` columns with `gap` between them, and whether any
    had to go.  Too many: the ones in the MIDDLE go, because the first (what this screen
    does) and the last (the way out) are the two you cannot do without.  `marker`: columns
    kept free for the sign that some are missing - charged only when some are.

    Dropping from the END is what the footer used to do, and it silently swallowed `^C
    quit` the moment the group key was added (user, 2026-12-08)."""
    hints = list(hints)

    def width(some):
        return sum(len(key) + len(label) + gap for key, label in some) - gap if some else 0

    if width(hints) <= room:
        return hints, False
    while len(hints) > 2 and width(hints) + marker > room:
        del hints[-2]
    return hints, True


def wrap_lines(lines, width):
    """Hard-wrap lines at width (a terminal does not break at words either)."""
    out = []
    width = max(10, width)
    for line in lines:
        line = line.expandtabs(8)
        if not line:
            out.append("")
        while line:
            out.append(line[:width])
            line = line[width:]
    return out


def row_hint_slot(cells, widths, table_x, screen_w, has_result):
    """(x, room) for the hint on a typed-address row ("not in the list - ^N saves it"),
    or (0, 0) when there is nowhere to put it.

    It borrows the first EMPTY column of the row.  A table whose every column is filled
    has none - two columns do that (the documented `columns = PRIMARY_DN_CODE:Name,
    ADDRESS:IP`, and the fallback when under two of the configured columns exist) - and
    the row then said nothing at all about being an address you typed; only the missing
    `*` gave it away.  So the hint falls back to the PING / SSH cells and the rest of the
    line, which are free as long as that address has no result yet.  A real result wins."""
    if "" in cells:
        i = cells.index("")
        return (table_x + sum(widths[:i]) + 2 * i,
                sum(widths[i:len(cells)]) + 2 * (len(cells) - i - 1))
    if has_result:
        return 0, 0
    x = table_x + sum(widths[:len(cells)]) + 2 * len(cells)
    room = max(0, screen_w - 1 - x)
    return (x, room) if room else (0, 0)       # no room is no slot, never an x off-screen


def age_text(seconds):
    """'now', '12m', '5h', '3d': how old a ping / ssh result is, short enough for its cell.
    Hours up to two days, because "26h" is still "since yesterday morning"."""
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    if seconds < 48 * 3600:
        return "%dh" % (seconds // 3600)
    return "%dd" % (seconds // 86400)


def status_cell(state, checked, now, width, dot):
    """(word, age, stale) for one PING / SSH cell.  The age is left out when the column
    is too narrow for it, and a running ping ("wait") has none."""
    word = "%s %s" % (dot, state)
    if not checked or state == WAIT:
        return word, "", False
    age = age_text(max(0, now - checked))
    if len(word) + 1 + len(age) > width:
        age = ""
    return word, age, now - checked >= STALE_SECONDS
