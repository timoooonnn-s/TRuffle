"""Themes: a name, three symbols and thirteen colours -> every colour the screen, the
dialog windows, the tmux sessions and the ssh highlighting use.

Writing a theme is meant to be a two-minute job, so a theme file names ROLES - what a
colour is FOR - and everything else is worked out from them (colour.py):

    brand   the program name, headings, keys      ok     ping up, ssh ok
    accent  IP addresses in what ssh shows        bad    ping down, ssh failed, errors
    text    normal text                           warn   a check still running
    dim     hints, ages, anything quiet           panel  a dialog window  (fg bg)
    line    rules and frames                      field  an input field   (fg bg)
    select  the selected row  (fg bg)             mark   a marked device
                                                  match  letters the search matched

Thirteen lines and the theme is done: the forty-odd names the UI actually draws with - the
selected-row variant of every one of them, the window colours, the banner gradient - are
derived, and so are the 8-colour and the no-colour versions.  The old palette was a table
of 51 entries written out twice, once for 256 colours and once for 8, which is the reason
there was only ever one theme.

Anything on the SCREEN can still be overridden by name in an [overrides] section, so a theme
is never stuck with a blend it does not like.  The tmux and ssh-highlight colours are not in
that list: they come straight from the roles, so changing the role is the way to change them.

The default theme is built in, so a missing or broken theme file never stops the program:
whatever it lacks or gets wrong falls back to this one, with a message saying what."""

import configparser
import os
import re

from . import THEME_FOLDER, private_dir
from .colour import DEFAULT, basic, mix, readable, shade

# A theme names these, and nothing else is required.  (fg, bg, flags); bg DEFAULT = the
# terminal's own, which is what makes a theme work on a light and a dark terminal alike.
ROLES = ("brand", "accent", "text", "dim", "line", "select",
         "mark", "match", "ok", "bad", "warn", "panel", "field")
# The roles that carry a background: a theme must give both numbers for these.
BACKED = ("select", "panel", "field")
FLAG_LETTERS = "bdur"
BANNER_ROWS = 5             # lines of the ASCII art in ui/palette.py - see the gradient below                   # bold, dim, underline, reverse
SYMBOLS = ("rule", "marker", "prompt")  # the three a theme may change
NAME_RE = re.compile(r"^[a-z0-9_-]+$")

# The built-in theme - the original TRuffle palette, as roles.  Navy 18, Truffle Blue 25,
# Signal Blue 26, Steel 67, Sky 111, Mist 189 (STYLE.md).
BUILTIN = {
    "key": "truffle",
    "look": {"name": "Truffle Blue", "order": "0", "about": "navy and sky - the original",
             "rule": "─", "marker": "▌", "prompt": "›"},
    "colours": {
        "brand":  (111, DEFAULT, "b"),
        "accent": (26, DEFAULT, ""),
        "text":   (DEFAULT, DEFAULT, ""),
        "dim":    (67, DEFAULT, ""),
        "line":   (25, DEFAULT, ""),
        "select": (231, 25, "b"),
        "mark":   (120, DEFAULT, "b"),
        "match":  (111, DEFAULT, "bu"),
        "ok":     (78, DEFAULT, "b"),
        "bad":    (203, DEFAULT, "b"),
        "warn":   (179, DEFAULT, ""),
        "panel":  (189, 60, ""),      # 67 was the old palette's: 2.7:1 is too thin for body text
        "field":  (18, 189, ""),
    },
}

# Where the derived rule is not what the name means.  Only these few: everything else
# follows from its role.  (In no-colour terminals a background becomes reverse video -
# but then a field and an idle field would look the same, so the idle one is underlined.)
MONO = {"field_idle": "u", "backdrop": "d", "age": "d", "hint": "d", "placeholder": "d",
        "info": "d", "brand_sub": "d"}


class ThemeError(Exception):
    pass


def parse_colour(text, want_bg=False):
    """'111', '231 25', '231 25 b' -> (fg, bg, flags).  '-' is the terminal's own colour.

    Anything from a `#` on is a comment.  A colour is numbers, '-' and flag letters, so a
    `#` can never be part of one - and a theme file is meant to be edited by hand, where
    saying what a line is for next to the line itself is the natural thing to do."""
    parts = text.partition("#")[0].split()
    if not 1 <= len(parts) <= 3:
        raise ThemeError("expected  <fg> [bg] [flags]")
    flags = parts[2] if len(parts) == 3 else ""
    if set(flags) - set(FLAG_LETTERS):
        raise ThemeError("flags are %s (bold, dim, underline, reverse)" % ", ".join(FLAG_LETTERS))
    numbers = []
    for part in parts[:2]:
        if part == "-":
            numbers.append(DEFAULT)
            continue
        # Plain ASCII digits only, checked BEFORE int().  str.isdigit() is true for "--5"
        # once the minus signs are stripped and for characters like "2" (superscript two)
        # and full-width digits, so the old check let three kinds of nonsense reach int():
        # two of them raised ValueError, which load_theme does not catch - a theme file
        # edited by hand could stop TRuffle starting - and the third was accepted silently.
        if not part.isascii() or not part.isdigit() or not 0 <= int(part) <= 255:
            raise ThemeError("'%s' is not a colour: 0-255, or - for the terminal's own" % part)
        numbers.append(int(part))
    fg = numbers[0]
    bg = numbers[1] if len(numbers) == 2 else DEFAULT
    if want_bg and len(numbers) < 2:
        raise ThemeError("needs a background too: <fg> <bg>")
    return fg, bg, flags


def with_flags(spec, flags):
    """The same colour with exactly these flags."""
    return (spec[0], spec[1], flags)


def add_flags(spec, flags):
    return (spec[0], spec[1], "".join(sorted(set(spec[2]) | set(flags))))


def derive(roles):
    """The thirteen roles -> every name the UI draws with.  A colour that ends up on a
    background it was not chosen for is checked for contrast and moved away from it if it
    cannot be read (colour.readable): a theme names a `match` colour once, and it has to
    work both on the terminal's own background and on the selected row."""
    brand, accent, text, dim = (roles[n] for n in ("brand", "accent", "text", "dim"))
    line, select, mark, match = (roles[n] for n in ("line", "select", "mark", "match"))
    ok, bad, warn, panel, field = (roles[n] for n in ("ok", "bad", "warn", "panel", "field"))
    sel_bg, panel_bg = select[1], panel[1]

    def on(spec, bg, flags=None):
        """`spec`'s colour put on `bg`, still readable."""
        return fg_on(spec[0], bg, spec[2] if flags is None else flags)

    def fg_on(fg, bg, flags=""):
        """One colour put on `bg`, still readable."""
        return (readable(fg, bg), bg, flags)

    def panel_fg():
        """What a dialog's titles, labels and keys are drawn in: the BRAND colour on the
        panel, not a brighter version of the panel's own text.

        Brightening was the obvious thing and it does not work: a panel whose text is
        already near-white has nothing left to brighten, so the title came out identical
        to the body and only the bold told them apart.  A window title is branded text -
        taking it from the brand role says that, and it can never collide with the body
        because it is a different role."""
        return brand[0] if brand[0] != DEFAULT else panel[0]

    # Worked out once, not once per name that wants it: both are used again further down,
    # and `panel_text` costs a contrast walk that used to be made three times over for the
    # same answer.
    branded = add_flags(brand, "b")         # the program's own voice
    panel_text = fg_on(panel_fg(), panel_bg, "b")

    palette = {
        # the frame and plain text
        "text": text,
        "rule": line,
        "msg": with_flags(brand, ""),
        "err": add_flags(bad, "b"),
        "tab": with_flags(brand, ""),
        "tab_active": add_flags(select, "b"),
        # the device list
        "sel": select,
        "age_sel": fg_on(mix(select[0], sel_bg, 0.35), sel_bg),
        # The cursor: a block in the brand colour - unless the theme left `brand` as the
        # terminal's own colour, which is a legal thing to write.  There is then no
        # background to put a block ON, and the cursor came out as a plain space: invisible,
        # in every field of every window.  Reverse video is what a terminal has for exactly
        # this, and it needs no colour at all.
        "cursor": (fg_on(panel_bg if panel_bg != DEFAULT else 231, brand[0])
                   if brand[0] != DEFAULT else (DEFAULT, DEFAULT, "r")),
        # dialog windows
        "backdrop": dim,
        "win": panel,
        # The DIM attribute, not a dimmer colour.  `win_hint` used to be `panel` exactly,
        # so a dialog's sentences were drawn in the body text's colour with nothing marking
        # them as the quieter thing they are.  Mixing towards the panel's background does
        # not work: on a dark panel the result (189 -> 146 here) drops to 2.8:1, below the
        # floor every other cell is held to, and contrast-correcting it puts it straight
        # back to the body colour.  A terminal already has an attribute for exactly this,
        # and on one that ignores A_DIM the hint merely looks as it did before.
        "win_hint": add_flags(panel, "d"),
        "win_frame": fg_on(mix(panel[0], brand[0], 0.5), panel_bg),
        "win_err": on(bad, panel_bg, "b"),
        "field": field,
        # An idle field is the field's colours on a background moved towards the panel's,
        # so the active one stands out.  Its foreground has to be checked against that new
        # background: on a light theme the blend lands near the foreground itself, and the
        # text in every field you were not typing in disappeared.
        "field_idle": fg_on(field[0], mix(field[1], panel_bg, 0.45), field[2]),
    }
    # Several names, one colour.  They are separate names because the UI draws them in
    # different places and an [overrides] section can part them - a theme that wants its
    # hints quieter than its ages can say so - but nothing should have to write the same
    # colour out five times to get that.
    for spec, names in ((dim, ("brand_sub", "info", "hint", "placeholder", "age")),
                        (branded, ("brand", "key", "head", "prompt", "marker")),
                        (panel_text, ("win_title", "win_label", "win_key"))):
        palette.update(dict.fromkeys(names, spec))
    # A status cell, and the same cell on the selected row - where the colour was chosen
    # against the terminal's background and has to be read on the selection's instead.
    for name, spec in (("up", ok), ("down", bad), ("wait", warn),
                       ("mark", mark), ("match", match)):
        palette[name] = spec
        palette[name + "_sel"] = on(spec, sel_bg)
    # The banner: a gradient from the rule colour up to the brand colour, one step per line
    # of the ASCII art in ui/palette.py.  That file cannot be imported from here (it is a
    # curses module and this one sits below ui/), so the length lives in both places;
    # test_ui asserts a `banner<n>` exists for every line of BANNER, which is what keeps
    # them in step if the art is ever redrawn.
    for i in range(BANNER_ROWS):
        palette["banner%d" % (i + 1)] = (mix(line[0], brand[0], i / (BANNER_ROWS - 1.0)), DEFAULT, "b")
    # What ssh output is coloured with (highlight.py) - the same roles, no extra section.
    #
    # BOLD on the things you are actually looking for.  Only up/down/vlan used to carry it:
    # `iface` had the brand's bold stripped off and `ip`, the most frequent thing in any
    # ssh output there is, never had any - so the colouring was there but easy to miss
    # (user, 2026-12-16: "a bit more intense, so that this is more obvious").  Bold is the
    # right lever rather than louder colours: `eight()` passes flags straight through, so
    # it brightens PuTTY's 8-colour fallback too, where a bolder COLOUR has nowhere to go.
    # `mac` stays quiet on purpose - a MAC address is what you read past, and making every
    # role shout would leave nothing standing out.
    highlight = {"text": text, "up": ok, "down": bad, "warn": add_flags(warn, "b"),
                 "iface": with_flags(brand, "b"), "ip": add_flags(accent, "b"),
                 "mac": dim, "vlan": mark}
    # what a tmux session is styled with (tmux.py)
    tmux = {"border": line, "border_active": with_flags(brand, ""),
            "title": branded, "status": panel, "status_key": panel_text}
    return palette, highlight, tmux


def eight(spec, mono_flags=""):
    """A 256-colour (fg, bg, flags) as an 8-colour terminal can show it.

    A grey background has no equivalent in 8 colours, and painting it blue would be worse
    than not painting it: it becomes the terminal's own background plus the attribute that
    marked it (reverse, underline), which is what the no-colour version does anyway."""
    fg, bg, flags = spec
    bg8 = basic(bg)
    if bg8 is None:                       # a grey bar: the terminal's own background
        bg8, flags = DEFAULT, "".join(sorted(set(flags) | set(mono_flags or "r")))
    fg8 = basic(fg)
    if bg8 >= 0 and (fg8 is None or fg8 == bg8):      # on a coloured bar: readable, not invisible
        fg8 = 7 if bg8 in (1, 4, 5) else 0
    elif fg8 is None:
        fg8 = DEFAULT
    return fg8, bg8, flags


def mono(name, spec):
    """The attributes alone, for a terminal with no colours at all."""
    if name in MONO:
        return MONO[name]
    flags = set(spec[2])
    if spec[1] != DEFAULT:                # a background becomes reverse video
        flags.add("r")
    return "".join(sorted(flags))


class Theme(object):
    """One theme, ready to use: `look` (name and the three symbols), `colours` (the roles
    as given), `palette` / `highlight` / `tmux` (everything derived)."""

    def __init__(self, key, look, colours):
        self.key, self.look, self.colours = key, dict(look), dict(colours)
        self.palette, self.highlight, self.tmux = derive(self.colours)

    @property
    def name(self):
        return self.look.get("name") or self.key

    def eight(self):
        return dict((n, eight(s, mono(n, s))) for n, s in self.palette.items())

    def mono(self):
        return dict((n, mono(n, s)) for n, s in self.palette.items())


def builtin():
    return Theme(BUILTIN["key"], BUILTIN["look"], BUILTIN["colours"])


# -- the theme you picked, remembered for the next start -----------------------
# A one-line file in the state folder.  Not truffle.conf: TRuffle never writes that, and a
# shared truffle.conf is the site's, while the theme is yours.
STATE_FILE = "theme"


def saved_theme(state_dir):
    """The theme key remembered in the state folder, or ''."""
    try:
        with open(os.path.join(state_dir, STATE_FILE), encoding="utf-8") as f:
            key = f.read().strip()
    except (OSError, UnicodeError):
        return ""
    return key if NAME_RE.match(key) else ""


def save_theme(state_dir, key):
    """Remember it.  Returns an error text or None."""
    path = os.path.join(state_dir, STATE_FILE)
    try:
        private_dir(state_dir)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(key + "\n")
        os.replace(tmp, path)
    except OSError as e:
        return "cannot remember the theme: %s" % (e.strerror or e)
    return None


def theme_dir():
    """Where themes/ is, asked each time: the tests point INSTALL_DIR somewhere clean, and
    a path captured at import would still read the one next to the source.  Hence the
    folder NAME, not THEME_DIR, which this used to import only to take it apart again."""
    from . import INSTALL_DIR
    return os.path.join(INSTALL_DIR, THEME_FOLDER)


def theme_path(key):
    return os.path.join(theme_dir(), key + ".conf")


def theme_exists(key):
    """Is there a theme by this name?  The built-in one is always there, file or not."""
    return bool(NAME_RE.match(key or "")) and (key == BUILTIN["key"] or os.path.isfile(theme_path(key)))


def theme_keys():
    """The installed themes, by their `order` then their name; the built-in one is always
    there, whether or not its file is."""
    found = {}
    folder = theme_dir()
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        entries = []            # gone, or not ours to read: the built-in theme still works
    for entry in entries:
        if not entry.endswith(".conf"):
            continue
        key = entry[:-len(".conf")]
        if not NAME_RE.match(key):
            continue
        try:
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(theme_path(key), encoding="utf-8")
            found[key] = int(parser.get("theme", "order", fallback="99"))
        except (configparser.Error, OSError, UnicodeError, ValueError):
            found[key] = 99
    found.setdefault(BUILTIN["key"], int(BUILTIN["look"]["order"]))
    return [key for key, _ in sorted(found.items(), key=lambda kv: (kv[1], kv[0]))]


def section(parser, *names):
    """The first of these sections the file has, as a dict (British or American spelling)."""
    for name in names:
        if parser.has_section(name):
            return dict(parser[name])
    return {}


def load_theme(key):
    """(Theme, problem or None).  Whatever the file lacks or gets wrong comes from the
    built-in theme, named in the problem text so it can be fixed."""
    fallback = builtin()
    if not NAME_RE.match(key or ""):
        return fallback, "'%s' is not a theme name - %s instead" % (key, fallback.name)
    if not os.path.isfile(theme_path(key)):
        if key == BUILTIN["key"]:
            return fallback, None                   # built in: its file is optional
        return fallback, "Theme '%s' not found in %s - %s instead" % (key, theme_dir(), fallback.name)
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(theme_path(key), encoding="utf-8")
    except (configparser.Error, OSError, UnicodeError) as e:
        return fallback, "Theme %s: %s - %s instead" % (key, str(e).splitlines()[0], fallback.name)

    bad, look = [], dict(BUILTIN["look"])
    for name, value in section(parser, "theme").items():
        if name in ("name", "about", "order"):
            look[name] = value.strip()
        elif name in SYMBOLS and len(value.strip()) == 1:
            look[name] = value.strip()
        else:
            bad.append("theme.%s" % name)

    colours = dict(BUILTIN["colours"])
    for name, value in section(parser, "colours", "colors").items():
        if name not in ROLES:
            bad.append("colours.%s" % name)
            continue
        try:
            colours[name] = parse_colour(value, want_bg=name in BACKED)
        except ThemeError:
            bad.append("colours.%s" % name)

    theme = Theme(key, look, colours)
    for name, value in section(parser, "overrides").items():
        if name not in theme.palette:
            bad.append("overrides.%s" % name)
            continue
        try:
            theme.palette[name] = parse_colour(value)
        except ThemeError:
            bad.append("overrides.%s" % name)

    problem = None
    if bad:
        problem = "Theme %s: cannot use %s - the built-in colours there instead" % (
            key, ", ".join(sorted(bad)[:4]) + (" ..." if len(bad) > 4 else ""))
    return theme, problem
