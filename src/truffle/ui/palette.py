"""A theme as ready-to-use curses attributes: every palette name becomes an attribute you
can pass straight to addstr (th.err, th.win_key).

The colours themselves live in truffle/theme.py, which derives them from a theme file's
thirteen roles.  Two files called theme.py, one of them in ui/, was a daily guess at which
was which; this one is named after the class it exists for.  This module only decides what the terminal in front of us can show:

    256 colours  the theme as it is
    8 colours    the nearest basic colour of each, greys becoming an attribute instead
    none         attributes alone - bold, dim, underline, reverse

That choice is made once, here, so no drawing code ever asks how many colours there are."""

import curses

from ..results import PING_DOWN, PING_UP, SSH_FAILED, SSH_OK, WAIT
from ..terminal import CHARSETS
from ..theme import builtin

FLAGS = {"b": curses.A_BOLD, "d": curses.A_DIM, "u": curses.A_UNDERLINE, "r": curses.A_REVERSE}
# The palette name a status word is drawn with ("_sel" is added on the selected row).
STATUS_STYLE = {PING_UP: "up", SSH_OK: "up", PING_DOWN: "down", SSH_FAILED: "down", WAIT: "wait"}

BANNER = [
    r" _____  ____           __   __  _        ",
    r"|_   _||  _ \  _   _  / _| / _|| |  ___  ",
    r"  | |  | |_) || | | || |_ | |_ | | / _ \ ",
    r"  | |  |  _ < | |_| ||  _||  _|| ||  __/ ",
    r"  |_|  |_| \_\ \__,_||_|  |_|  |_| \___| ",
]


def attributes(flags):
    value = 0
    for f in flags:
        value |= FLAGS[f]
    return value


class Palette(object):
    """One theme on this terminal.  Every name in the theme's palette is an attribute
    holding a curses attribute; `sym` is the symbol set, `colors` 256, 8 or 0."""

    def __init__(self, charset, theme=None):
        self.colors = 0
        self.apply(theme or builtin(), charset)

    def apply(self, theme, charset=None):
        """Use this theme now - also while TRuffle runs, so a theme can be picked live."""
        self.theme = theme
        if charset is not None:
            self.charset = charset
        self.sym = dict(CHARSETS[self.charset])
        # The three symbols a theme may change.  Only where the terminal can draw them:
        # an ASCII screen keeps its own, or the rule would come out as a row of '?'.
        for look, symbol in (("rule", "hline"), ("marker", "marker"), ("prompt", "prompt")):
            character = theme.look.get(look, "")
            if len(character) == 1 and (self.charset != "ascii" or ord(character) < 128):
                self.sym[symbol] = character
        self._colours()

    def _colours(self):
        # Set, not returned as a side effect of asking: _depth used to assign self.colors
        # on its way past, while being called inline as an argument to theme_palette.
        self.colors = self._depth()
        palette, mono = theme_palette(self.theme, self.colors), self.theme.mono()
        for name, spec in palette.items():
            setattr(self, name, attributes(mono.get(name, "")))
        if not self.colors:
            return
        try:
            curses.use_default_colors()
        except curses.error:
            pass
        for number, (name, (fg, bg, flags)) in enumerate(sorted(palette.items()), 1):
            try:
                curses.init_pair(number, fg, bg)
                setattr(self, name, curses.color_pair(number) | attributes(flags))
            except curses.error:
                pass                      # more pairs than this terminal has: attributes only

    def _depth(self):
        """How many colours this terminal lets us use: 256, 8, or none.

        PuTTY's default `TERM=xterm` answers 8 however many the window can really draw -
        curses goes by terminfo.  `TERM=xterm-256color` is what gets the full theme."""
        try:
            if curses.has_colors() and curses.COLORS >= 8:
                return 256 if curses.COLORS >= 256 and curses.COLOR_PAIRS > 64 else 8
        except curses.error:
            pass
        return 0

    def status(self, state, selected=False, stale=False):
        """The attribute of a status word."""
        return getattr(self, ("age" if stale else STATUS_STYLE.get(state, "wait")) + ("_sel" if selected else ""))


def theme_palette(theme, depth):
    """The theme's colours as this terminal can show them."""
    if depth >= 256:
        return theme.palette
    if depth >= 8:
        return theme.eight()
    return theme.palette              # colours unused; mono() supplies the attributes
