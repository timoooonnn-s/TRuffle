"""xterm-256 colours as numbers you can do arithmetic on: blend two, lighten one, ask how
readable it is on another, or find the nearest of the 8 colours an old terminal has.

This is what lets a theme file name 13 colours and leave the other forty to be worked out
(theme.py).  Deriving them by hand is what made the old palette a table of 51 entries
written twice - once for 256 colours and once for 8 - which is why nobody wrote a second one.

A colour is an xterm-256 number, or -1 for "the terminal's own".  -1 has no RGB value: the
terminal decides it, and whether it is black or white is exactly what we cannot know.  Every
function here passes it through untouched rather than guessing, and the callers treat a
derivation involving it as "leave it alone"."""

DEFAULT = -1                    # the terminal's own colour

# 0-15 as xterm renders them; 16-231 a 6x6x6 cube; 232-255 a grey ramp.
CUBE = (0, 95, 135, 175, 215, 255)
BASIC_RGB = ((0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0),
             (0, 0, 238), (205, 0, 205), (0, 205, 205), (229, 229, 229),
             (127, 127, 127), (255, 0, 0), (0, 255, 0), (255, 255, 0),
             (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255))
# The 8 colours curses knows by name, as hues to match against.
BLACK, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, WHITE = range(8)


def rgb(n):
    """An xterm-256 number as (r, g, b).  -1 has none: None."""
    if n < 0:
        return None
    if n < 16:
        return BASIC_RGB[n]
    if n >= 232:
        return (8 + 10 * (n - 232),) * 3
    n -= 16
    return (CUBE[n // 36], CUBE[n // 6 % 6], CUBE[n % 6])


def saturated(colour):
    """Does this (r, g, b) have a hue worth keeping?"""
    # 20, where `basic` asks the same question with 40.  They are different questions:
    # here it is "does this have a hue worth preserving", so that nearest() does not let a
    # darkened blue land on a grey; there it is "is there a hue strong enough to survive
    # being mapped onto one of eight colours", which needs more of one to be worth it.
    return max(colour) - min(colour) >= 20


def nearest(colour):
    """(r, g, b) as the closest xterm-256 number, looking only at the cube and the grey
    ramp - 0-15 are whatever the terminal's palette says they are, so a derived colour
    never lands on one.

    A colour that has a hue never lands on a grey either.  The dark corner of the 6x6x6
    cube is sparse while the grey ramp has 24 steps, so plain nearest-distance turned
    every darkened colour grey: shade(steel blue, -40%) came out as #4e4e4e, and a theme's
    dark accents all collapsed to the same grey."""
    if colour is None:
        return DEFAULT
    r, g, b = (max(0, min(255, int(round(c)))) for c in colour)
    keep_hue = saturated((r, g, b))
    best, distance = 16, None
    for n in range(16, 256):
        candidate = rgb(n)
        if keep_hue and not saturated(candidate):
            continue
        cr, cg, cb = candidate
        # weighted: the eye is most sensitive to green, least to red
        d = 2 * (cr - r) ** 2 + 4 * (cg - g) ** 2 + 3 * (cb - b) ** 2
        if distance is None or d < distance:
            best, distance = n, d
    return best


def mix(a, b, t):
    """`a` blended `t` of the way towards `b` (0.0 = a, 1.0 = b).

    If one of them is the terminal's own colour there is nothing to blend, and the other
    one is returned: a theme whose `line` is the terminal's own colour would otherwise get
    a banner gradient of five identical cells, when a flat brand-coloured banner is
    plainly what it meant.  Both unknown stays unknown."""
    ca, cb = rgb(a), rgb(b)
    if ca is None:
        return b
    if cb is None:
        return a
    return nearest(tuple(x + (y - x) * t for x, y in zip(ca, cb)))


def shade(colour, t):
    """Lighter (t > 0) or darker (t < 0), by that fraction of the way to white or black."""
    if colour < 0:
        return colour
    return mix(colour, nearest((255, 255, 255) if t > 0 else (0, 0, 0)), abs(t))


def luminance(colour):
    """Relative luminance, 0.0 (black) to 1.0 (white), or None for the terminal's own."""
    c = rgb(colour)
    if c is None:
        return None

    def channel(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg, bg):
    """The WCAG contrast ratio, 1.0 (identical) to 21.0 (black on white).  None when one
    of them is the terminal's own colour and so unknown."""
    a, b = luminance(fg), luminance(bg)
    if a is None or b is None:
        return None
    lo, hi = sorted((a, b))
    return (hi + 0.05) / (lo + 0.05)


def readable(fg, bg, ratio=4.0):
    """`fg` moved away from `bg` until it reaches `ratio`, keeping its hue.

    A theme names 13 colours; the rest are blends of them, and a blend can land too close
    to the background it ends up on - a pale "match" colour on a pale panel, say.  Rather
    than refuse the theme, the colour is walked towards white or black (whichever `bg` is
    not) until it can be read.  Unknown contrast (the terminal's own colour) is left alone:
    we cannot measure it, and guessing would override a choice the user made in PuTTY."""
    have = contrast(fg, bg)
    if have is None or have >= ratio:
        return fg
    # Which way is away?  Not "bg is darker than mid grey, so go lighter": on a background
    # of middling luminance - a steel blue, say - lightening a darker colour walks it
    # THROUGH the background before it ever gets clear of it, and the cursor came out as
    # white on pale blue.  The direction is whichever end, black or white, this background
    # has more room towards.
    white, black = nearest((255, 255, 255)), nearest((0, 0, 0))
    towards = 1.0 if contrast(white, bg) >= contrast(black, bg) else -1.0
    best = fg
    for step in range(1, 21):
        candidate = shade(fg, towards * step / 20.0)
        best = candidate
        if contrast(candidate, bg) >= ratio:
            break
    return best


def basic(colour):
    """The nearest of the 8 colours an 8-colour terminal has, by hue; None for a grey or
    near-grey, which has no useful equivalent and is better shown as the terminal's own
    colour with an attribute instead (see theme.eight)."""
    if colour < 0:
        return DEFAULT
    r, g, b = rgb(colour)
    hi, lo = max(r, g, b), min(r, g, b)
    if hi - lo < 40:                      # grey: no hue to match
        return None
    if hi == r:
        hue = (60 * (g - b) / (hi - lo)) % 360
    elif hi == g:
        hue = 60 * (b - r) / (hi - lo) + 120
    else:
        hue = 60 * (r - g) / (hi - lo) + 240
    # The formula above gives -60..300, so this table covers every hue it can produce;
    # red is the answer at both ends of it, which is why it closes the list as well.
    for limit, name in ((30, RED), (90, YELLOW), (165, GREEN), (200, CYAN),
                        (280, BLUE), (330, MAGENTA)):
        if hue < limit:
            return name
    return RED
