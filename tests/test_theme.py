"""Themes and the colour maths under them.

What is worth testing here is not "does blue stay blue".  A theme file is now thirteen
colours and the program works out the other forty, so the things that can actually go
wrong are: a derived colour that cannot be read on the background it landed on, a theme
file that is silently half-ignored, and a broken file taking the program down with it.
"""

import configparser
import contextlib
import itertools
import os
import tempfile
import unittest

from support import CLEAN_INSTALL, ROOT                # noqa: F401  (sets INSTALL_DIR)

from truffle import colour, theme
from truffle.colour import DEFAULT

REPO_THEMES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "themes")


@contextlib.contextmanager
def shipped_themes():
    """The theme files that actually ship, named and loadable inside a test.

    tests/support points INSTALL_DIR at an empty folder, on purpose - a test must not read
    whatever a developer left in the install.  The side effect is that `theme_keys()` names
    only the BUILT-IN theme, so a test written to walk "every theme" quietly walked one.
    `theme_dir()` asks INSTALL_DIR afresh every call, so pointing it at the repository for
    the length of a test is enough, and nothing else sees it."""
    import truffle
    was = truffle.INSTALL_DIR
    truffle.INSTALL_DIR = ROOT
    try:
        yield theme.theme_keys()
    finally:
        truffle.INSTALL_DIR = was


class TestTheThemeSymbols(unittest.TestCase):
    """The three characters a theme may change, and what an ASCII terminal does with one
    it cannot draw.  Orchid's prompt is a heart; on `--ascii` it has to become the plain
    mark, not a row of question marks."""

    def syms(self, charset, key="orchid"):
        from truffle.ui.palette import Palette
        with shipped_themes():
            return Palette(charset, theme.load_theme(key)[0]).sym

    def test_a_heart_is_drawn_where_the_terminal_can_draw_it(self):
        self.assertEqual(self.syms("unicode")["prompt"], "\u2665")

    def test_an_ascii_terminal_falls_back_to_the_plain_mark(self):
        prompt = self.syms("ascii")["prompt"]
        self.assertEqual(prompt, ">")
        self.assertLess(ord(prompt), 128, "an ASCII screen has to stay ASCII")

    def test_every_theme_symbol_is_one_column(self):
        """Two characters where one is expected would push a whole column out of line."""
        with shipped_themes() as keys:
            self.assertIn("orchid", keys, "the shipped themes should be reachable here")
            for key in keys:
                look = theme.load_theme(key)[0].look
                for role in theme.SYMBOLS:
                    character = look.get(role, "")
                    if character:
                        self.assertEqual(len(character), 1,
                                         "%s: %s is %r" % (key, role, character))


class TestColour(unittest.TestCase):
    """The colour maths.  Every one of these started as something that looked right and
    came out wrong on the screen."""

    def test_the_terminal_s_own_colour_is_never_guessed_at(self):
        # -1 means "whatever the user set in PuTTY".  Deriving from it has to pass it
        # through, not turn it into a number that fights the terminal's background.
        self.assertEqual(colour.rgb(DEFAULT), None)
        self.assertEqual(colour.shade(DEFAULT, 0.5), DEFAULT)
        self.assertEqual(colour.mix(DEFAULT, 111, 0.5), 111)
        self.assertEqual(colour.mix(DEFAULT, DEFAULT, 0.5), DEFAULT)
        self.assertEqual(colour.contrast(DEFAULT, 111), None)
        self.assertEqual(colour.readable(DEFAULT, 111), DEFAULT)

    def test_a_number_survives_a_round_trip(self):
        for n in (16, 67, 111, 196, 231, 240, 255):
            self.assertEqual(colour.nearest(colour.rgb(n)), n)

    def test_a_darkened_colour_keeps_its_hue(self):
        # The 6x6x6 cube is sparse in its dark corner and the grey ramp has 24 steps, so
        # plain nearest-distance turned every dark shade grey: a theme's dark accents all
        # collapsed to the same #4e4e4e.
        for n in (25, 67, 111, 78, 203):
            dark = colour.shade(n, -0.4)
            self.assertTrue(colour.saturated(colour.rgb(dark)),
                            "shade(%d) went grey: %d %s" % (n, dark, colour.rgb(dark)))

    def test_a_grey_is_allowed_to_stay_grey(self):
        self.assertFalse(colour.saturated(colour.rgb(colour.shade(246, -0.3))))

    def test_nothing_derived_lands_on_the_terminal_s_own_palette(self):
        # 0-15 are whatever the terminal says they are - a derived colour must not land
        # on one, or the theme changes meaning between PuTTY profiles.
        for n in range(16, 256):
            self.assertGreaterEqual(colour.nearest(colour.rgb(n)), 16)

    def test_readable_moves_away_from_the_background_not_through_it(self):
        # On a background of middling luminance, "bg is darker than mid grey, so lighten"
        # walks the colour THROUGH the background: the cursor came out white on pale blue.
        for bg in (60, 67, 103, 111, 131, 240, 244):
            for fg in (25, 67, 189, 231, 16):
                got = colour.readable(fg, bg, 4.0)
                self.assertGreaterEqual(colour.contrast(got, bg), 4.0,
                                        "readable(%d, %d) -> %d is still unreadable" % (fg, bg, got))

    def test_readable_leaves_a_colour_that_is_already_fine_alone(self):
        self.assertEqual(colour.readable(231, 16, 4.0), 231)

    def test_a_grey_has_no_eight_colour_equivalent(self):
        self.assertIsNone(colour.basic(240))        # the caller uses an attribute instead
        self.assertEqual(colour.basic(196), 1)
        self.assertEqual(colour.basic(21), 4)
        self.assertEqual(colour.basic(DEFAULT), DEFAULT)


class TestThemeFile(unittest.TestCase):

    def write(self, text, key="probe"):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: None)
        os.makedirs(os.path.join(folder, "themes"), exist_ok=True)
        with open(os.path.join(folder, "themes", key + ".conf"), "w", encoding="utf-8") as f:
            f.write(text)
        import truffle
        old = truffle.INSTALL_DIR
        truffle.INSTALL_DIR = folder
        self.addCleanup(setattr, truffle, "INSTALL_DIR", old)
        return key

    def test_a_colour_is_read_three_ways(self):
        self.assertEqual(theme.parse_colour("111"), (111, DEFAULT, ""))
        self.assertEqual(theme.parse_colour("231 25"), (231, 25, ""))
        self.assertEqual(theme.parse_colour("231 25 b"), (231, 25, "b"))
        self.assertEqual(theme.parse_colour("- -"), (DEFAULT, DEFAULT, ""))
        self.assertEqual(theme.parse_colour("- - u"), (DEFAULT, DEFAULT, "u"))

    def test_nonsense_in_a_colour_is_refused_rather_than_guessed(self):
        for text in ("", "256", "-2", "blue", "111 25 x", "1 2 3 4", "111 blue"):
            self.assertRaises(theme.ThemeError, theme.parse_colour, text)

    def test_a_role_that_needs_a_background_must_be_given_one(self):
        self.assertRaises(theme.ThemeError, theme.parse_colour, "111", True)
        self.assertEqual(theme.parse_colour("111 25", True), (111, 25, ""))

    def test_a_missing_theme_falls_back_and_says_so(self):
        got, problem = theme.load_theme("no-such-theme")
        self.assertEqual(got.key, theme.BUILTIN["key"])
        self.assertIn("not found", problem)

    def test_a_name_that_is_not_a_name_is_refused(self):
        # The key becomes a path, so "../../etc/passwd" must not get that far.
        for key in ("../x", "/etc/passwd", "a b", "", None):
            got, problem = theme.load_theme(key)
            self.assertEqual(got.key, theme.BUILTIN["key"])
            self.assertIn("not a theme name", problem)

    def test_the_built_in_theme_needs_no_file(self):
        self.write("[theme]\nname = x\n", key="other")       # themes/ exists, truffle.conf does not
        got, problem = theme.load_theme(theme.BUILTIN["key"])
        self.assertIsNone(problem)
        self.assertEqual(got.name, "Truffle Blue")

    def test_a_half_written_theme_still_runs(self):
        key = self.write("[theme]\nname = Half\n[colours]\nbrand = 200\n")
        got, problem = theme.load_theme(key)
        self.assertIsNone(problem)
        self.assertEqual(got.name, "Half")
        self.assertEqual(got.colours["brand"], (200, DEFAULT, ""))
        self.assertEqual(got.colours["ok"], theme.BUILTIN["colours"]["ok"])    # the rest built in

    def test_a_line_that_cannot_be_used_is_named_not_ignored(self):
        # The quiet version of this is the worst outcome: you change a colour, nothing
        # happens, and nothing tells you the name was wrong.
        key = self.write("[colours]\nbrand = nonsense\nbrnad = 111\nselect = 200\n")
        got, problem = theme.load_theme(key)
        self.assertIn("colours.brand", problem)
        self.assertIn("colours.brnad", problem)       # a typo in a role name
        self.assertIn("colours.select", problem)      # needs a background and has none
        self.assertEqual(got.colours["brand"], theme.BUILTIN["colours"]["brand"])

    def test_a_broken_file_does_not_stop_the_program(self):
        key = self.write("[colours\nthis is not ini at all ][\n")
        got, problem = theme.load_theme(key)
        self.assertEqual(got.key, theme.BUILTIN["key"])
        self.assertTrue(problem)

    def test_an_override_replaces_a_derived_colour(self):
        key = self.write("[overrides]\nbanner3 = 200 - b\n")
        got, problem = theme.load_theme(key)
        self.assertIsNone(problem)
        self.assertEqual(got.palette["banner3"], (200, DEFAULT, "b"))

    def test_an_override_of_something_that_is_not_drawn_is_named(self):
        key = self.write("[overrides]\nbanner9 = 200\n")
        got, problem = theme.load_theme(key)
        self.assertIn("overrides.banner9", problem)

    def test_only_a_single_character_may_replace_a_symbol(self):
        key = self.write("[theme]\nrule = ---\nmarker = |\n")
        got, problem = theme.load_theme(key)
        self.assertIn("theme.rule", problem)
        self.assertEqual(got.look["marker"], "|")

    def test_the_theme_you_picked_is_remembered(self):
        folder = tempfile.mkdtemp()
        state = os.path.join(folder, "state")
        self.assertEqual(theme.saved_theme(state), "")              # nothing yet
        self.assertIsNone(theme.save_theme(state, "orchid"))
        self.assertEqual(theme.saved_theme(state), "orchid")
        self.assertEqual(os.stat(state).st_mode & 0o777, 0o700)

    def test_a_remembered_name_that_is_not_a_name_is_ignored(self):
        folder = tempfile.mkdtemp()
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, theme.STATE_FILE), "w", encoding="utf-8") as f:
            f.write("../../etc/passwd\n")
        self.assertEqual(theme.saved_theme(folder), "")


class TestDerived(unittest.TestCase):
    """What the program works out from the thirteen."""

    def themes(self):
        """Every theme shipped in themes/, read from the repository itself."""
        import truffle
        old = truffle.INSTALL_DIR
        truffle.INSTALL_DIR = os.path.dirname(REPO_THEMES)
        self.addCleanup(setattr, truffle, "INSTALL_DIR", old)
        keys = theme.theme_keys()
        self.assertGreater(len(keys), 1, "no themes found in %s" % REPO_THEMES)
        return [(key,) + theme.load_theme(key) for key in keys]

    def roles(self, key):
        """The thirteen as the file writes them - the derived palette cannot show a
        collision, because deriving spreads one role over many names."""
        if key == theme.BUILTIN["key"]:
            return dict(theme.BUILTIN["colours"])
        parser = configparser.ConfigParser()
        parser.read(theme.theme_path(key), encoding="utf-8")
        return {name: theme.parse_colour(spec, want_bg=name in theme.BACKED)
                for name, spec in theme.section(parser, "colours", "colors").items()}

    def test_every_shipped_theme_loads_with_nothing_ignored(self):
        for key, _, problem in self.themes():
            self.assertIsNone(problem, "themes/%s.conf: %s" % (key, problem))

    def test_every_derived_colour_stays_readable(self):
        """The reason the derivation exists: a theme author names thirteen colours and
        cannot be expected to check the forty combinations they imply.  A `match` colour
        is given once and has to work on the terminal's own background AND on the
        selected row; an idle field's text has to survive its background moving."""
        for key, got, _ in self.themes():
            for name, (fg, bg, flags) in sorted(got.palette.items()):
                if bg == DEFAULT:
                    continue                     # against an unknown background: not ours to judge
                ratio = colour.contrast(fg, bg)
                if ratio is None:
                    continue
                self.assertGreaterEqual(ratio, 3.0, "themes/%s.conf: %s is %.1f:1 (%d on %d)"
                                        % (key, name, ratio, fg, bg))

    ROLE_PAIRS = [("ok", "bad"), ("ok", "warn"), ("bad", "warn"),
                  ("mark", "ok"), ("mark", "bad"), ("mark", "warn"),
                  ("select", "panel"), ("brand", "bad"), ("dim", "line"),
                  ("match", "accent"), ("field", "panel")]

    def test_no_shipped_theme_gives_two_roles_the_same_colour(self):
        """Two roles with one colour is a theme that cannot say something it is meant to.
        Every one of these was real, and every one got shipped:

            moss      `select` and `panel` identical - a selected row was drawn exactly
                      like a dialog window
            graphite  `brand`, `mark` and `bad` all 170 - an error looked like the title
            fjord     `mark` and `ok`; amber the same, plus `dim` = `line` and
                      `match` = `accent`
            paper     `mark` and `ok`

        The pairs below are the ones that have to differ: the semantic three from each
        other, the mark from all three (it is a status glyph too), a selected row from a
        panel, an error from the brand, a quiet rule from secondary text, and the field
        you type in from the window behind it."""
        for key in theme.theme_keys():
            roles = self.roles(key)
            for a, b in self.ROLE_PAIRS:
                if a in roles and b in roles:
                    self.assertNotEqual(roles[a][:2], roles[b][:2],
                                        "themes/%s.conf: %s and %s are both %s"
                                        % (key, a, b, roles[a][:2]))

    def test_a_dialog_title_never_collapses_into_the_body_text(self):
        # Deriving the title by brightening the panel's own text failed on any theme whose
        # panel text was already near-white: title and body came out identical.
        for key, got, _ in self.themes():
            self.assertNotEqual(got.palette["win_title"][:2], got.palette["win"][:2],
                                "themes/%s.conf: the window title is the body text" % key)

    def test_a_selected_row_variant_exists_for_everything_drawn_on_it(self):
        got = theme.builtin()
        for name in ("mark", "match", "up", "down", "wait", "age"):
            self.assertIn(name + "_sel", got.palette)
            self.assertEqual(got.palette[name + "_sel"][1], got.colours["select"][1],
                             "%s_sel is not on the selected row's background" % name)

    def test_eight_colours_turn_a_grey_bar_into_an_attribute(self):
        # Painting a grey bar blue would be worse than not painting it.
        fg, bg, flags = theme.eight((252, 236, ""))
        self.assertEqual(bg, DEFAULT)
        self.assertIn("r", flags)

    def test_eight_colours_never_leave_text_invisible(self):
        for key, got, _ in self.themes():
            for name, spec in got.eight().items():
                fg, bg, flags = spec
                self.assertTrue(0 <= fg <= 7 or fg == DEFAULT, "%s/%s: fg %d" % (key, name, fg))
                self.assertTrue(0 <= bg <= 7 or bg == DEFAULT, "%s/%s: bg %d" % (key, name, bg))
                if bg != DEFAULT:
                    self.assertNotEqual(fg, bg, "%s/%s: %d on %d is invisible" % (key, name, fg, bg))

    def test_without_colours_a_bar_becomes_reverse_video(self):
        got = theme.builtin().mono()
        self.assertIn("r", got["sel"])
        self.assertIn("r", got["field"])
        self.assertEqual(got["field_idle"], "u")      # or it would look just like a field
        self.assertEqual(got["text"], "")

    def test_the_tmux_and_highlight_colours_come_from_the_same_thirteen(self):
        """There is no [tmux] or [highlight] section to keep in step with [colours].

        The COLOUR is the role's; the flags are not, because ssh output leans on bold to
        be noticed at all (see derive()).  Comparing the whole tuple made this test fail
        the moment `ip` was given bold - which was the colouring working, not breaking."""
        got = theme.builtin()
        self.assertEqual(got.tmux["border"], got.colours["line"])
        self.assertEqual(got.highlight["up"], got.colours["ok"])
        self.assertEqual(got.highlight["ip"][:2], got.colours["accent"][:2])
        self.assertIn("b", got.highlight["ip"][2], "an IP address is bold in ssh output")

    def test_no_two_things_in_ssh_output_get_the_same_colour(self):
        """The highlight colours are all shown in ONE stream, so any two of them being
        equal is a defect by construction - no curated list of pairs needed, which is how
        moss shipped with `accent` = `ok` = 150 and painted an IP address and the word
        "up" identically.  `text` is excluded: it is the terminal's own by default.

        Over the themes that SHIP: written against `theme_keys()` alone this walked only
        the built-in one, because support.py empties the install folder - so the very
        files it was written to guard were the ones it did not read."""
        with shipped_themes() as keys:
            self.assertGreater(len(keys), 1, "the shipped themes should be reachable here")
            self.check_collisions(keys)

    def check_collisions(self, keys):
        for key in keys:
            hl = theme.load_theme(key)[0].highlight
            names = sorted(n for n in hl if n != "text")
            for a, b in itertools.combinations(names, 2):
                if hl[a][0] < 0 or hl[b][0] < 0:
                    continue                      # the terminal's own: nothing to compare
                self.assertNotEqual(hl[a][0], hl[b][0],
                                    "%s: ssh output draws %s and %s both in colour %d"
                                    % (key, a, b, hl[a][0]))

    def test_every_pattern_the_highlighter_colours_has_a_colour(self):
        """Highlighter asks the theme for one colour per pattern by name, and the theme
        builds that list by hand - nothing makes the two agree.  Adding a pattern without
        adding its colour is a KeyError raised when someone connects, which is the worst
        possible moment to find out."""
        from truffle.highlight import PATTERNS, Highlighter
        for key in theme.theme_keys():
            got, _ = theme.load_theme(key)
            for name, _ in PATTERNS:
                self.assertIn(name, got.highlight, "themes/%s.conf: no colour for '%s'" % (key, name))
            self.assertIn("text", got.highlight)
            Highlighter(got.highlight)              # and it builds

    def test_a_cursor_is_visible_even_with_no_brand_colour(self):
        """`brand = - -` is a legal theme: it says "use the terminal's own colour". The
        cursor was then a block with nothing to be a block ON - a plain space, invisible, in
        every field of every window."""
        roles = dict(theme.BUILTIN["colours"])
        roles["brand"] = (DEFAULT, DEFAULT, "b")
        palette, _, _ = theme.derive(roles)
        fg, bg, flags = palette["cursor"]
        self.assertTrue(bg != DEFAULT or "r" in flags, "the cursor is invisible: %s" % (palette["cursor"],))

    def test_the_built_in_theme_is_always_offered(self):
        import truffle
        old = truffle.INSTALL_DIR
        truffle.INSTALL_DIR = tempfile.mkdtemp()           # no themes/ at all
        self.addCleanup(setattr, truffle, "INSTALL_DIR", old)
        self.assertEqual(theme.theme_keys(), [theme.BUILTIN["key"]])


if __name__ == "__main__":
    unittest.main()
