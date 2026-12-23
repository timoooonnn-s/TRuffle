"""The screen helpers that need no terminal: help page, theme, keys, paste, cells."""

import csv
import glob
import os
import random
import re
import textwrap
import time
import types
import unittest

import support
from support import ROOT, SRC, FakeWin, TempDir, args
from truffle import config, credentials, inventory, results, state, tmux
from truffle.results import Results
from truffle import theme as apptheme
from truffle.ui import actions, devicelist, dialogs, draw, form, keys, pages, palette


START, END = "\x1b[200~", "\x1b[201~"


class TestHelpPage(TempDir):
    """The about / help page is data, so it can be checked against the real feature set."""

    def sections(self):
        cfg = config.load_config(args())
        return pages.help_sections(cfg, 42)

    def text(self):
        return "\n".join(" ".join(e[1:]) for e in self.sections())

    def test_every_command_is_documented(self):
        documented = [e[1] for e in self.sections() if e[0] == "item"]
        for command in pages.COMMANDS:
            self.assertIn(command, documented, "help page does not document the '%s' command" % command)

    def test_the_esc_chain_names_every_step_it_does(self):
        """The ESC key walks search -> running ping -> marks.  The help page used
        to skip the marks step, which is exactly the kind of drift this page is data for."""
        items = [e for e in self.sections() if e[0] == "item"]
        index = next(i for i, e in enumerate(items) if e[1] == "ESC")
        esc = items[index][2]
        for entry in items[index + 1:]:                 # wrapped continuation lines
            if entry[1]:
                break
            esc += " " + entry[2]
        esc = esc.lower()
        for step in ("search", "mark", "ping"):
            self.assertIn(step, esc, "the help page's ESC entry (%r) does not mention '%s'" % (esc, step))

    def test_no_removed_feature_is_still_advertised(self):
        text = self.text().lower()
        for gone in ("ssh check", "traceroute", "tracepath", "no-answer", "ping + ssh",
                     "next / previous sort column",      # Tab sorts no longer, it marks
                     "sort by column", "f1..", "live ping",           # F-key sort cut (review 2026-12-06)
                     "batch ping",                       # merged into ping (D35)
                     "^f", "favourite", "is:fav",          # favourites cut (D50)
                     "screen symbols",                     # Ctrl-G c cut (D50)
                     "round-trip", "slowest"):           # MS column removed (D36)
            self.assertNotIn(gone, text, "help page still mentions the removed '%s'" % gone)

    def test_shows_the_paths_in_use(self):
        cfg = config.load_config(args())
        text = self.text()
        self.assertIn(cfg.data, text)
        self.assertIn(cfg.state_dir, text)
        self.assertIn("42 devices", text)


class TestHelpPageSetup(TempDir):
    def test_the_setup_block_names_when_the_list_was_written(self):
        """Where you look things up: the Setup block says the date and the age - since the
        stale-list warning was cut (review 2026-12-06) the only place that does."""
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.1\n")
        when = time.time() - 43 * 86400 - 60
        os.utime(csv, (when, when))
        conf = self.write("c.conf", "[truffle]\ndata = %s\n" % csv)
        cfg = config.load_config(args(config=conf))
        text = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 1))
        self.assertIn("43 days ago", text)
        self.assertIn(time.strftime("%Y-%m-%d", time.localtime(when)), text)

    def test_the_data_warnings_are_readable_somewhere(self):
        """Cutting `truffle --check` took the only place that printed them with it, and
        the main screen went on counting them: "3 warnings in the device list", with
        nowhere to go and read what they were."""
        csv = self.write("sw.csv", "Name;IP\nsw1;10.0.0.1\nsw2;10.0.0.1\nsw3;\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\n" % csv)
        cfg = config.load_config(args(config=conf))
        report = {}
        headers, rows = inventory.read_table(cfg.data, report)
        devices, _, _, picked = inventory.build_devices(headers, rows, cfg)
        issues = inventory.data_issues(devices, report["lines"], report["issues"], picked["name"])
        self.assertTrue(issues, "the duplicate IP and the missing one should be reported")
        text = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 3, picked, issues))
        for issue in issues:
            self.assertIn(issue, text)
        # and nothing about them on a list that has none
        clean = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 3, picked, []))
        self.assertNotIn("warning", clean.lower())

    def test_without_a_device_list_it_says_nothing_about_a_date(self):
        conf = self.write("c.conf", "[truffle]\ndata = %s/nope.csv\n" % self.tmp)
        cfg = config.load_config(args(config=conf))
        text = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 0))
        self.assertIn("nope.csv", text)
        self.assertNotIn("written", text)


    def test_the_colour_line_says_what_the_switch_actually_does(self):
        """The Setup block reports the ssh colouring.  It used to name the
        highlight_command whenever one was configured - including with the colouring
        switched OFF in Ctrl-G, where a plain ssh is what actually runs."""
        conf = self.write("c.conf", "[truffle]\nhighlight_command = \"ct ssh\"\n")
        cfg = config.load_config(args(config=conf))

        def reported():
            for entry in pages.help_sections(cfg, 1):
                if entry[0] == "item" and entry[1] == "Theme / colour":
                    return entry[2].split("ssh output: ")[1]
            self.fail("the Setup block no longer reports the colour")

        cfg.live.highlight = True
        self.assertEqual(reported(), "ct ssh")
        cfg.live.highlight = False
        self.assertEqual(reported(), "not coloured",
                         "with the colouring off, a plain ssh runs - say so")
        cfg.highlight_command = []
        cfg.live.highlight = True
        self.assertEqual(reported(), "the theme's colours")


class TestTheGroupKey(unittest.TestCase):
    """Ctrl-E, and the label every screen prints for it.

    It was Ctrl-P until Tabby was found to bind its own profile-selector there, so the key
    never arrived (user, 2026-12-16).  The label lives in prose on eight screens while the
    dispatch reads one constant, which is exactly how the two drift apart - so this asserts
    they agree, and that nothing still tells anyone to press the old key."""

    def test_the_label_is_derived_from_the_key_itself(self):
        self.assertEqual(keys.GROUP_LABEL, "^" + keys.GROUP_KEY[-1])
        self.assertEqual(keys.GROUP_KEY, "CTRL_E")

    def test_the_key_is_one_a_terminal_can_actually_deliver(self):
        """curses.wrapper leaves the terminal in cbreak, where the tty still takes some
        control keys for itself, and tmux takes Ctrl-B as its prefix."""
        taken = {"CTRL_C", "CTRL_Z", "CTRL_S", "CTRL_Q", "CTRL_O", "CTRL_V", "CTRL_B",
                 "CTRL_M", "CTRL_I", "CTRL_J", "CTRL_H"}
        self.assertNotIn(keys.GROUP_KEY, taken)

    def test_no_screen_still_names_the_old_key(self):
        stale = []
        for folder, _, names in os.walk(os.path.join(ROOT, "src", "truffle")):
            for name in sorted(names):
                if name.endswith(".py"):
                    with open(os.path.join(folder, name), encoding="utf-8") as f:
                        for number, line in enumerate(f, 1):
                            if "^P" in line:
                                stale.append("%s:%d" % (name, number))
        self.assertEqual(stale, [], "these still name the old group key: %s" % ", ".join(stale))

    def test_the_manual_names_the_key_that_works(self):
        """The README is a screen too.  Scanning only src/ let the manual go on telling
        people to press Ctrl-P for three releases' worth of readers - found by grepping
        the tree by hand AFTER the test above passed, which is the whole lesson."""
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            manual = f.read()
        self.assertNotIn("Ctrl-P", manual, "the manual still names the old group key")
        self.assertNotIn("^P", manual, "the manual still names the old group key")
        self.assertIn("Ctrl-" + keys.GROUP_KEY[-1], manual, "the manual should name the key")


class TestTheTextPagesFit(TempDir):
    """Nothing on a full-screen page may run off the right edge.

    `show_text` wraps plain lines but passed segment lines - a label and its value, which
    is what every help and details row is - straight through, and `put` clips at the
    screen edge.  At 80 columns, the smallest TRuffle supports, 22 of the help page's own
    lines were cut off mid-word, the worst losing 57 characters, and nothing said so.
    """

    def page(self, width, issues=()):
        screen, _ = support.fake_screen(40, width)
        csv = self.write("sw.csv", "Name;IP\nab-12-s34-w4;10.0.0.1\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\n" % csv)
        cfg = config.load_config(args(config=conf))
        cfg.live.highlight = True
        lines = pages.help_lines(screen.th, cfg, 42, picked={"name": "Name", "host": "IP"},
                                 issues=issues)
        return screen, screen._text_rows(lines, width - 5)

    def test_no_help_line_runs_off_the_right_edge(self):
        for width in (80, 92, 100, 132):
            _, rows = self.page(width)
            for row in rows:
                self.assertLessEqual(
                    sum(len(text) for text, _ in row), width - 5,
                    "at %d columns this help row is wider than the page: %r"
                    % (width, "".join(text for text, _ in row)))

    def test_a_long_line_is_wrapped_under_its_label_not_cut(self):
        """The sentence arrives whole, on as many rows as it needs, indented to where the
        value starts - rather than stopping mid-word at the screen edge."""
        _, rows = self.page(80)
        page = "\n".join("".join(text for text, _ in row) for row in rows)
        self.assertIn("sync on/off: typing goes to all panes", page)
        self.assertIn("on", page.split("sync on/off")[1])
        # the tail of the sentence survived, on its own row, indented past the label
        tail = [row for row in rows
                if "".join(t for t, _ in row).strip().startswith("by itself once all are")]
        self.assertTrue(tail, "the rest of the Ctrl-b S line should be on a row of its own")
        self.assertTrue("".join(t for t, _ in tail[0]).startswith("    "),
                        "a wrapped value should line up under the value, not the label")

    def test_a_device_list_warning_is_readable_in_full(self):
        issue = "ab-12-s34-w4 and ab-12-s34-w5 both claim 10.20.30.40 (lines 22, 109)"
        _, rows = self.page(80, issues=[issue])
        page = " ".join(" ".join(t.strip() for t, _ in row) for row in rows)
        self.assertIn("both claim 10.20.30.40 (lines 22, 109)", " ".join(page.split()))


class TestLoginWindowText(unittest.TestCase):
    """The hints under the login fields.  They were cut off mid-word on every screen,
    however wide, and the password line said something else than the truth."""

    WIDEST = 66 - 6          # the room the window has for a hint at its widest

    def all_hints(self):
        for lifetime in (0, 45, 90, 600, 1440):
            for local_for in (None, "ab-12-ts1-01"):
                for which in ("", "Only the device - not the terminal server in front of it.",
                              "Only the terminal server, not the device behind it.",
                              "Your devices set to local, and consoles that take it.",
                              "For the terminal server ab-12-ts1-01."):
                    for hint in dialogs.login_hints(lifetime, local_for, which):
                        yield lifetime, hint

    def test_every_hint_fits_the_window(self):
        for lifetime, hint in self.all_hints():
            self.assertLessEqual(len(hint), self.WIDEST, "%r (lifetime %s)" % (hint, lifetime))

    def test_a_narrow_window_wraps_instead_of_cutting(self):
        """40 columns is the smallest screen TRuffle draws on: a hint may take two lines
        there, but no word may be lost."""
        for lifetime, hint in self.all_hints():
            room = 40 - 6 - 6
            lines = textwrap.wrap(hint, room)
            self.assertEqual(" ".join(lines).split(), hint.split(), hint)
            for line in lines:
                self.assertLessEqual(len(line), room, line)

    def test_every_hint_of_the_save_and_console_windows_fits_too(self):
        """The save window's line under Login and the console window's two login lines
        were cut off on every terminal under ~74 columns - the user saw "the devices'
        local account, asked once" with the rest gone (2026-11-18).  They are sentences:
        at its widest a window must show each one whole, and narrower it wraps."""
        for text, room in self.save_and_console_hints():
            self.assertLessEqual(len(text), room, "%r has only %d columns" % (text, room))

    def test_the_save_and_console_hints_wrap_without_losing_a_word(self):
        for text, room in self.save_and_console_hints(long_names=True):
            room -= 26                                    # the room left on a 40-column screen
            lines = dialogs.wrapped(text, room)
            # nothing is lost, and nothing reaches past the frame.  A login name longer
            # than the window is the one thing that has to be broken mid-word.
            self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""), text)
            for line in lines:
                self.assertLessEqual(len(line), room, "%r of %r" % (line, text))

    def save_and_console_hints(self, long_names=False):
        """(sentence, the columns its window has for it at its widest).  A login name is
        the user's own and may be any length - only wrapping can save those."""
        users = ["admin", "lab-local"] + (["a-long-local-account-name"] if long_names else [])
        for text in list(dialogs.SAVE_LOGIN_TEXT.values()) + [dialogs.SAVE_CONSOLE_TEXT]:
            yield text, 66 - 18                           # window 66 wide, hint at column 15
        yield dialogs.SAVE_ADDRESS_TEXT, 66 - 18       # a row's hint, at column 15 like the rest
        yield dialogs.SAVE_NOTE, 66 - 6
        for server_mode in ("radius", "local"):
            for who in [""] + ["%s:7012" % u for u in users]:
                yield dialogs.server_login_text(server_mode, who), 74 - 24
        for mode in ("radius", "local", "manual"):
            for local_user in [None] + users:
                yield dialogs.device_login_text(mode, "timmy", local_user), 74 - 24

    def test_the_password_line_says_how_long_it_is_kept(self):
        """It used to say "Kept in memory only - forgotten when TRuffle exits", whatever
        password_lifetime said - which also reads as if it were kept at exit."""
        self.assertEqual(dialogs.login_hints(600)[1], "Forgotten 10 h after you typed it, or when you quit")
        self.assertEqual(dialogs.login_hints(90)[1],
                         "Forgotten 1 h 30 min after you typed it, or when you quit")
        self.assertEqual(dialogs.login_hints(0)[1], "Forgotten when TRuffle exits")
        self.assertIn("never written to disk", dialogs.login_hints(600)[0])


class TestDetailsPage(unittest.TestCase):
    """The details page carries the only lasting answer to "how did I get in?"."""

    def device(self):
        cfg = types.SimpleNamespace(columns=[("Name", "Name"), ("IP", "IP")])
        rows = [{"Name": "sw1", "IP": "10.0.0.1"}]
        return inventory.build_devices(["Name", "IP"], rows, cfg)[0][0]

    def labels(self, state, reason):
        dev = self.device()
        res = Results()
        res.set("ssh", dev.host, state, time.time(), reason)
        lines = pages.details_lines(palette.Palette("ascii"), dev, res, 0, 80)
        return [parts[0][0].strip() for parts in lines], \
               " ".join(parts[-1][0] for parts in lines)

    def test_a_failure_is_called_a_failure(self):
        labels, text = self.labels(results.SSH_FAILED, "login refused (wrong password?)")
        self.assertIn("why it failed", labels)
        self.assertNotIn("note", labels)
        self.assertIn("login refused", text)

    def test_a_login_that_worked_a_different_way_is_a_note_not_a_failure(self):
        """D61: the reason field is also how a login WITHOUT the configured wrapper is
        recorded.  Labelled "why it failed", it would have called a good login a failure."""
        labels, text = self.labels(results.SSH_OK, "connected with plain ssh - ct could not be run")
        self.assertIn("note", labels)
        self.assertNotIn("why it failed", labels)
        self.assertIn("connected with plain ssh", text)

    def test_no_reason_adds_no_row(self):
        labels, _ = self.labels(results.SSH_OK, "")
        self.assertNotIn("note", labels)
        self.assertNotIn("why it failed", labels)


class TestTheme(unittest.TestCase):
    """Theme names are looked up as attributes, so a typo only shows on a rare screen.
    This checks every name the source uses against the palette."""

    def names(self):
        """Every colour name a theme defines."""
        return set(apptheme.builtin().palette)

    def not_colours(self):
        """Everything on a Palette that is NOT a colour name - its methods and its own
        attributes.  Taken from the class, not written out here: a new helper on Palette
        would otherwise fail this test until someone added it to a list by hand."""
        return set(dir(apptheme.builtin())) | set(dir(palette.Palette)) | set(vars(palette.Palette("ascii"))) \
            - self.names()

    def test_every_theme_attribute_exists(self):
        source = ""
        for path in glob.glob(os.path.join(SRC, "truffle", "**", "*.py"), recursive=True):
            with open(path, encoding="utf-8") as f:
                source += f.read()
        used = set(re.findall(r"\bth\.(\w+)\b", source)) - self.not_colours()
        self.assertTrue(used)
        self.assertEqual(sorted(used - self.names()), [], "theme attribute used but not defined")

    def test_status_and_banner_styles_exist(self):
        names = self.names()
        for state in (results.PING_UP, results.PING_DOWN, results.SSH_OK, results.SSH_FAILED, results.WAIT):
            style = palette.STATUS_STYLE[state]
            self.assertIn(style, names)
            self.assertIn(style + "_sel", names)         # built as style + "_sel" when selected
        for i in range(1, len(palette.BANNER) + 1):
            self.assertIn("banner%d" % i, names)

    def test_mono_fallback_covers_only_real_names(self):
        self.assertEqual(sorted(set(apptheme.MONO) - self.names()), [])


class TestPaste(unittest.TestCase):
    """A pasted newline used to arrive as Enter, which ran ssh on whatever switch
    happened to be selected.  Pasted text must be text."""

    def text(self, raw, multiline=True):
        return keys.Paste(raw).as_text(multiline)

    def test_control_characters_never_become_keys(self):
        self.assertEqual(self.text("ber-core-01\n"), "ber-core-01")
        self.assertEqual(self.text("a\tb"), "ab")                  # a tab would mark a switch
        self.assertEqual(self.text("10.0.0.1\r\n10.0.0.2\n"), "10.0.0.1 10.0.0.2")
        self.assertEqual(self.text(""), "")
        self.assertEqual(self.text(None), "")

    def test_a_password_field_takes_only_the_first_line(self):
        self.assertEqual(self.text("secret\n", multiline=False), "secret")
        self.assertEqual(self.text("secret\nmore", multiline=False), "secret")

    def test_long_pastes_are_capped(self):
        self.assertEqual(len(self.text("x" * 5000)), keys.MAX_PASTE)

    def test_the_paste_travels_with_its_key(self):
        """D44: the text used to wait in a global for whoever read it next."""
        key = self.drain(START + "ber core" + END)[0]
        self.assertEqual(key, "PASTE")
        self.assertEqual(key.as_text(), "ber core")

    def test_the_markers_are_parsed_as_keys(self):
        self.assertEqual(keys.parse_escape_sequence("[200~"), "PASTE_START")
        self.assertEqual(keys.parse_escape_sequence("[201~"), "PASTE_END")

    def test_an_oversized_paste_is_fully_drained(self):
        """The cap limits what we KEEP, never what we consume.  Stopping early left the
        rest of the paste in the input queue, where its newlines became Enter again -
        and Enter runs ssh on the selected switch."""
        got = self.drain(START + "10.0.0.1\n" * 200 + END)
        self.assertEqual([k for k in got if k != "PASTE"], [],
                         "characters leaked out of the paste and were read as keys")
        self.assertEqual(got.count("PASTE"), 1)

    def test_a_paste_without_an_end_marker_still_terminates(self):
        got = self.drain(START + "abc")             # terminal stops mid-paste
        self.assertEqual(got, ["PASTE"])

    def drain(self, text):
        """Every key read_key reports for this character stream, as the app sees it."""
        win, out = FakeWin(text), []
        while win.buf:
            key = keys.read_key(win, 250)
            if key is not None:
                out.append(key)
        return out


class TestKeys(unittest.TestCase):
    def test_escape_sequences(self):
        cases = {"": "ESC", "[A": "UP", "OA": "UP", "[1;5A": "UP", "[5~": "PGUP", "[6~": "PGDN",
                 "[3~": "DELETE", "[Z": "BTAB", "[H": "HOME", "[999~": None, "[11~": None}
        for seq, key in cases.items():
            self.assertEqual(keys.parse_escape_sequence(seq), key, seq)


class TestFooterHints(unittest.TestCase):
    """The footer dropped hints from the END and said nothing about it, so adding `^E`
    silently cost `^C quit` on a standard 80-column PuTTY (user, 2026-12-08)."""

    FOOTER = [("Enter", "run"), ("←→", "command"), ("Tab", "mark"), ("^E", "yours"),
              ("^A", "all"), ("^G", "settings"), ("^C", "quit")]

    def fit(self, hints, room):
        shown, dropped = draw.fit_hints(hints, room, 3, marker=3)
        return [key for key, _ in shown], dropped

    def test_everything_fits_on_a_wide_terminal(self):
        keys, dropped = self.fit(self.FOOTER, 120)
        self.assertEqual(keys, [k for k, _ in self.FOOTER])
        self.assertFalse(dropped)

    def full_width(self):
        return sum(len(key) + len(label) + 3 for key, label in self.FOOTER) - 3

    def test_the_whole_row_fits_a_standard_80_column_terminal(self):
        """What the footer is held to.  Cutting Ctrl-E bought back 9 columns of it."""
        self.assertLessEqual(self.full_width(), 80, "the footer no longer fits 80 columns")

    def test_the_first_and_the_way_out_survive_a_narrow_one(self):
        # Derived, not a number: this used to say 76, which stopped forcing a drop at all
        # the day the footer got shorter - and then proved nothing.
        for room in (self.full_width() - 1, 60, 40, 20):
            keys, dropped = self.fit(self.FOOTER, room)
            self.assertEqual(keys[0], "Enter", room)
            self.assertEqual(keys[-1], "^C", room)
            self.assertTrue(dropped, room)

    def test_the_marker_does_not_push_the_row_past_its_room(self):
        """It is charged only when something is dropped - a set that fits exactly must not
        lose a hint to make space for a marker that is never drawn."""
        def width(hints):
            return sum(len(key) + len(label) + 3 for key, label in hints) - 3

        exact = width(self.FOOTER)
        self.assertEqual(draw.fit_hints(self.FOOTER, exact, 3, marker=3), (self.FOOTER, False))
        shown, dropped = draw.fit_hints(self.FOOTER, exact - 1, 3, marker=3)
        self.assertTrue(dropped)
        self.assertLessEqual(width(shown) + 3, exact - 1)        # the marker fits as well

    def test_two_hints_are_never_dropped(self):
        keys, _ = self.fit(self.FOOTER, 1)
        self.assertEqual(keys, ["Enter", "^C"])


class TestDrawingHelpers(unittest.TestCase):
    def test_fit(self):
        self.assertEqual(draw.fit("abc", 5), "abc  ")
        self.assertEqual(draw.fit("abcdef", 4), "abc~")
        self.assertEqual(draw.fit("abcdef", 4, "\u2026"), "abc\u2026")

    def test_fit_widths(self):
        self.assertEqual(sum(draw.fit_widths([40, 20, 6], 50)), 50)
        self.assertEqual(draw.fit_widths([10, 10], 50), [10, 10])

    def test_wrap(self):
        self.assertEqual(draw.wrap_lines(["a" * 25, ""], 10), ["a" * 10, "a" * 10, "a" * 5, ""])

    def test_short_path_keeps_the_end_not_the_start(self):
        """Ctrl-G showed "on  /var/folders/4n/7ktpb9t…": a path cut from the right says
        nothing at all (user, 2026-11-18).  The last folders are the ones that do."""
        home = os.path.expanduser("~")
        self.assertEqual(draw.short_path(home + "/.local/state/truffle/logs"),
                         "~/.local/state/truffle/logs")
        self.assertEqual(draw.short_path(home), "~")
        self.assertEqual(draw.short_path("/var/log/truffle", 20), "/var/log/truffle")
        self.assertEqual(draw.short_path("/var/log/truffle", 16), "/var/log/truffle")
        long = "/srv/netops/shared/truffle/sessions/by-user/timmy/logs"
        for width in range(4, len(long) + 2):
            shown = draw.short_path(long, width)
            self.assertLessEqual(len(shown), width, "%d: %r" % (width, shown))
            self.assertTrue(long.endswith(shown.lstrip("\u2026")), "%d: %r" % (width, shown))
            if len(shown) < len(long):
                self.assertTrue(shown.startswith("\u2026"), "%d: %r" % (width, shown))
        self.assertEqual(draw.short_path(long, 12), "\u2026/timmy/logs")

    def test_the_typed_row_hint_has_a_place_in_a_two_column_table(self):
        """The row of an address you typed says "not in the list - ^N saves it" in its
        first EMPTY column.  A two-column table has none - `columns = <h>:Name, <h>:IP`
        is the documented Infoblox setup, and it is also the fallback when under two of
        the configured columns exist - and the row then said nothing at all."""
        hint = "not in the list \u00b7 ^N saves it"
        five, widths5 = ["10.0.0.9", "10.0.0.9", "", "", ""], [12, 13, 8, 20, 9, 10, 12]
        two, widths2 = ["10.0.0.9", "10.0.0.9"], [24, 15, 10, 12]
        # unchanged: it borrows the first empty column
        at, room = draw.row_hint_slot(five, widths5, 4, 120, False)
        self.assertEqual(at, 4 + 12 + 13 + 4)
        self.assertGreaterEqual(room, len(hint))
        # two columns: the free PING / SSH cells and the rest of the line
        at, room = draw.row_hint_slot(two, widths2, 4, 80, False)
        self.assertEqual(at, 4 + 24 + 15 + 4)
        self.assertGreaterEqual(room, len(hint))
        self.assertEqual(draw.fit(hint, room, "\u2026").rstrip(), hint)
        # a result in those cells wins - it is the row's own data
        self.assertEqual(draw.row_hint_slot(two, widths2, 4, 80, True), (0, 0))
        # and it never runs over the right edge, however narrow
        for width in range(40, 121):
            at, room = draw.row_hint_slot(two, widths2, 4, width, False)
            self.assertLessEqual(at + room, width - 1, width)

    def test_a_settings_row_shortens_a_path_but_not_a_hint(self):
        self.assertEqual(form.row_text("0", "f: paths", 8), "0  f: paths")
        self.assertEqual(form.row_text("on", "/srv/a/very/long/way/down/to/logs", 12),
                         "on  \u2026/to/logs")
        self.assertEqual(form.row_text("off", ""), "off")


class TestStatusAge(unittest.TestCase):
    """The PING / SSH cells carry how old the result is."""

    def test_age_text(self):
        for seconds, text in ((0, "now"), (59, "now"), (60, "1m"), (3599, "59m"), (3600, "1h"),
                              (47 * 3600, "47h"), (48 * 3600, "2d"), (30 * 86400, "30d")):
            self.assertEqual(draw.age_text(seconds), text, seconds)

    def test_cell(self):
        now = 100000.0
        self.assertEqual(draw.status_cell("down", now - 7200, now, 12, "*"), ("* down", "2h", False))
        self.assertEqual(draw.status_cell("failed", now - 3 * 86400, now, 12, "*"), ("* failed", "3d", True))
        self.assertEqual(draw.status_cell("wait", now - 5, now, 12, "*"), ("* wait", "", False))
        self.assertEqual(draw.status_cell("up", None, now, 12, "*"), ("* up", "", False))
        # a column squeezed by a narrow terminal keeps the word and drops the age
        self.assertEqual(draw.status_cell("failed", now - 7200, now, 8, "*"), ("* failed", "", False))
        self.assertEqual(draw.status_cell("up", now + 30, now, 12, "*")[1], "now")   # clock skew between windows

    def test_the_columns_fit_the_longest_cell(self):
        widths = dict((kind, width) for _, width, kind in results.STATUS_COLUMNS)
        self.assertGreaterEqual(widths["ssh"], len("● failed 47h"))
        self.assertGreaterEqual(widths["ping"], len("● down 47h"))


class TestTheWholeMainScreen(TempDir):
    """App itself, which no test had ever built - so the table, the scrollbar and the
    column widths in ui/listview.py were only ever checked by looking at them.

    Keys that open a window of their own (Enter, ^N, ^E, ^T) are left out: those windows
    wait for keys and are driven in their own tests.  What is left is the main screen -
    moving, searching, marking - and the arithmetic behind drawing it."""

    KEYS = ["UP", "DOWN", "PGUP", "PGDN", "HOME", "END", "LEFT", "RIGHT", "ESC",
            "TAB", "BTAB", "BACKSPACE", "DEL", "^A", "^W", "^U", "^R", "^L",
            "a", "b", "1", "-", ":", "'", "*", "|", "@", "s", "w", " ", "z"]
    # 80x24 is the floor; 40 wide and 11 high are under it on purpose - a window that small
    # must still not raise, because put() clipping is what keeps it readable, not luck.
    SIZES = ((24, 80), (24, 100), (14, 80), (11, 40))

    def app_config(self, rows=40):
        lines = ["sw-%02d;10.0.%d.%d;site%d;core" % (i, i // 250, i % 250 + 1, i % 3)
                 for i in range(rows)]
        csv = self.write("d.csv", "Name;IP;site;type\n" + "\n".join(lines) + "\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\nstate_dir = %s\n"
                                    "columns = Name, IP, site, type\n"
                                    % (csv, os.path.join(self.tmp, "state")))
        return config.load_config(args(config=conf))

    def status_config(self):
        """The real shape of a site list: five columns, and ??-??-s00-?? names that need
        every one of their twelve characters."""
        lines = ["ab-%02d-s%02d-%02d;10.100.200.%d;site-ab;Switch ab %02d;VSP4900"
                 % (i, i, i, i, i) for i in range(1, 12)]
        csv = self.write("status.csv",
                         "Name;IP;subnet;aliases;comment\n" + "\n".join(lines) + "\n")
        conf = self.write("status.conf",
                          "[truffle]\ndata = %s\nstate_dir = %s\n"
                          "columns = Name, IP, subnet, aliases:Alias, comment\n"
                          % (csv, os.path.join(self.tmp, "state")))
        return config.load_config(args(config=conf))

    def test_an_empty_status_column_does_not_shorten_the_names(self):
        """PING and SSH are a fixed 10 and 12 wide, and fit_widths shrinks whatever column
        is WIDEST - which is the name.  At 80 columns the table has 61 to divide and the
        columns want 77, so the two of them held 22 of it to show nothing at all and every
        name came out as "ab-01-s\u2026": the same eight characters on every row, with the
        switch number and the unit - the only parts that tell two of them apart - inside
        the ellipsis (user, 2026-12-16)."""
        cfg = self.status_config()
        with support.fake_app(cfg, 24, 80) as (app, scr):
            app.draw()
            text = scr.text()
            self.assertNotIn("PING", text)         # nothing to say, so it takes no width
            self.assertNotIn("SSH", text)
            for dev in app.list.devices:
                self.assertIn(dev.name, text,
                              "%s was cut at 80 columns: %r"
                              % (dev.name, scr.row_with(dev.name[:7])))

    def test_a_result_brings_its_column_back(self):
        """The width is given up, not thrown away: one result and the column is drawn
        again.  A batch ping writes "wait" for every host before it tries any of them, so
        this happens as the ping starts, not when the first answer lands."""
        cfg = self.status_config()
        with support.fake_app(cfg, 24, 80) as (app, scr):
            host = app.list.devices[0].host
            app.results.set("ping", host, results.WAIT, time.time())
            app.draw()
            self.assertIn("PING", scr.text())      # back, before any answer
            self.assertNotIn("SSH", scr.text())    # still nothing to say
            app.results.set("ssh", host, results.SSH_FAILED, time.time())
            app.draw()
            self.assertIn("SSH", scr.text())

    def test_the_table_fits_the_window_at_every_width(self):
        """Dropping a column must drop its gap too, or the rule under the headers runs
        past the right edge."""
        cfg = self.status_config()
        # Every width where a column changes size, plus the ones a dragged PuTTY passes.
        for width in list(range(40, 101)) + [110, 120, 160, 200, 300]:
            with support.fake_app(cfg, 24, width) as (app, scr):
                for kinds in ((), ("ping",), ("ping", "ssh")):
                    app.results = Results()
                    for kind in kinds:
                        app.results.set(kind, app.list.devices[0].host, results.WAIT, time.time())
                    app.view.results = app.results
                    app.draw()
                    for y, line in enumerate(scr.lines()):
                        self.assertLessEqual(len(line), width,
                                             "row %d is %d wide in a %d-column window "
                                             "with %s: %r" % (y, len(line), width, kinds, line))

    def test_no_key_sequence_breaks_the_main_screen(self):
        """Seeded, so a failure names the seed, the size and the keys that got there."""
        cfg = self.app_config()
        for seed in range(6):
            for h, w in self.SIZES:
                rnd = random.Random(seed)
                with support.fake_app(cfg, h, w) as (app, _):
                    sent = []
                    for _ in range(150):
                        key = rnd.choice(self.KEYS)
                        sent.append(key)
                        try:
                            app.handle(key)
                            app.draw()
                        except Exception as e:          # noqa: BLE001 - that IS the assertion
                            self.fail("seed %d at %dx%d, keys %s: %s: %s"
                                      % (seed, h, w, sent[-10:], type(e).__name__, e))

    def test_the_selected_row_is_always_on_the_screen(self):
        """put() clips instead of raising, so a cursor scrolled off the table draws
        nothing at all and the user sees no selected row - with no error anywhere."""
        cfg = self.app_config()
        for seed in range(6):
            for h, w in self.SIZES:
                rnd = random.Random(seed + 100)
                with support.fake_app(cfg, h, w) as (app, _):
                    for _ in range(150):
                        app.handle(rnd.choice(self.KEYS))
                        app.draw()
                        if app.list.selected() is None:
                            continue
                        top, body = app.view.top, app.view.body_h
                        self.assertTrue(top <= app.list.cursor < top + body,
                                        "seed %d at %dx%d: row %d is outside the drawn "
                                        "rows %d..%d" % (seed, h, w, app.list.cursor,
                                                         top, top + body - 1))

    # Sizes a PuTTY window really passes through while it is dragged, plus some that are
    # absurd.  3x10 cannot show a table at all; it must still not raise.
    RESIZES = ((24, 80), (24, 100), (50, 200), (14, 80), (11, 40), (5, 20), (3, 10),
               (40, 60), (24, 300), (60, 80))

    def test_resizing_the_window_mid_search_breaks_nothing(self):
        """A dragged PuTTY window changes the size between two keys.  Everything the table
        is drawn from - the column widths, the rows there is room for, the scroll position -
        is recomputed from it, and that arithmetic had no test at all."""
        cfg = self.app_config(rows=30)
        for seed in range(6):
            rnd = random.Random(seed + 200)
            with support.fake_app(cfg, 24, 80) as (app, scr):
                sent = []
                for _ in range(120):
                    if rnd.random() < 0.25:
                        h, w = rnd.choice(self.RESIZES)
                        scr.h, scr.w = h, w
                        scr.cells = [[" "] * w for _ in range(h)]
                        sent.append("resize to %dx%d" % (h, w))
                    key = rnd.choice(self.KEYS)
                    sent.append(key)
                    try:
                        app.handle(key)
                        app.draw()
                    except Exception as e:          # noqa: BLE001 - that IS the assertion
                        self.fail("seed %d, %s: %s: %s"
                                  % (seed, sent[-8:], type(e).__name__, e))
                    # Only on a screen with room for a table: at 3 or 5 rows high there is
                    # none, and what the cursor then points at is not drawn either way.
                    if app.list.selected() is not None and scr.h >= 11:
                        top, body = app.view.top, app.view.body_h
                        self.assertTrue(top <= app.list.cursor < top + body,
                                        "seed %d: row %d outside %d..%d at %dx%d (%s)"
                                        % (seed, app.list.cursor, top, top + body - 1,
                                           scr.h, scr.w, sent[-4:]))

    def test_the_list_is_drawn_with_the_devices_in_it(self):
        """The plain case, so the fuzz above is not the only thing that builds an App."""
        cfg = self.app_config(rows=5)
        with support.fake_app(cfg, 24, 100) as (app, scr):
            app.draw()
            text = scr.text()
            for name in ("sw-00", "sw-04"):
                self.assertIn(name, text)
            for ch in "sw-03":                 # one key at a time, as a terminal sends it
                app.handle(ch)
            app.draw()
            self.assertIn("sw-03", scr.text())
            self.assertNotIn("sw-00", scr.text())


class TestDeviceList(TempDir):
    """The main list as data: marks, the is:marked search."""

    def make(self):
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.1\nab-2;10.0.0.2\ncd-1;10.0.0.3\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n" % csv)
        cfg = config.load_config(args(config=conf))
        lst = devicelist.DeviceList(cfg, state.UserState(os.path.join(self.tmp, "st")), Results())
        self.assertEqual(lst.load(), [])
        return lst

    def test_a_list_that_went_away_takes_its_warnings_with_it(self):
        """Ctrl-R after the list disappeared - an NFS mount dropped, the file half-written -
        kept reporting the data problems of the load before it, naming devices that are no
        longer there, right next to "device list not found"."""
        csv = self.write("sw.csv", "Name;IP\nsw1;10.0.0.1\nsw2;10.0.0.1\n")   # duplicate IP
        conf = self.write("c.conf", "[truffle]\ndata = %s\n" % csv)
        lst = devicelist.DeviceList(config.load_config(args(config=conf)),
                                    state.UserState(os.path.join(self.tmp, "st")), Results())
        lst.load()
        self.assertTrue(lst.issues, "the duplicate IP should have been reported")
        os.remove(csv)
        lst.load()
        self.assertTrue(lst.load_error)
        self.assertEqual(lst.issues, [])

    def test_marks_survive_a_new_search_and_keep_their_order(self):
        lst = self.make()
        lst.set_query("cd")
        lst.toggle_mark(lst.selected())
        lst.set_query("ab-2")
        lst.toggle_mark(lst.selected())
        lst.set_query("zzz")
        self.assertEqual([d.name for d in lst.marked_devices()], ["cd-1", "ab-2"])
        lst.set_query("is:marked")
        self.assertEqual(sorted(d.name for d in lst.view), ["ab-2", "cd-1"])

    def test_the_cursor_stays_inside_the_list(self):
        lst = self.make()
        lst.move(-5)
        self.assertEqual(lst.cursor, 0)
        lst.move(50)
        self.assertEqual(lst.cursor, 2)
        lst.set_query("nothing matches")
        lst.move(1)
        self.assertIsNone(lst.selected())


class TestLayoutsInTheList(TempDir):
    def test_a_group_names_its_devices_and_what_is_gone(self):
        lst = TestDeviceList.make(self)
        lst.set_query("cd")
        lst.toggle_mark(lst.selected())
        lst.set_query("ab-1")
        lst.toggle_mark(lst.selected())
        lst.save_group("pair", lst.marked_devices())
        lst.set_query("@pair")
        self.assertEqual(lst.group(), "pair")
        # the group is a row of its own above the devices it opens, which stay in pane order
        self.assertEqual([(d.origin, d.name) for d in lst.view],
                         [("group", "pair"), ("csv", "cd-1"), ("csv", "ab-1")])
        lst.store.save_group("pair", ["cd-1", "gone-9", "ab-1"])
        lst.load()
        devices, missing = lst.group_devices("pair")
        self.assertEqual(([d.name for d in devices], missing), (["cd-1", "ab-1"], ["gone-9"]))
        lst.forget_group("pair")
        self.assertIsNone(lst.group())
        self.assertEqual(lst.view, [])

    def groups(self):
        """Two groups that share a device, as real ones do - `labor` and `labor-core` both
        hold cd-1 - and a device whose own name holds "lab"."""
        csv = self.write("g.csv", "Name;IP\nab-1;10.0.0.1\nlab-sw-1;10.0.0.2\ncd-1;10.0.0.3\n")
        conf = self.write("g.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n" % csv)
        cfg = config.load_config(args(config=conf))
        lst = devicelist.DeviceList(cfg, state.UserState(os.path.join(self.tmp, "st")), Results())
        self.assertEqual(lst.load(), [])
        lst.store.save_group("labor", ["cd-1", "ab-1"])
        lst.store.save_group("labor-core", ["cd-1", "lab-sw-1"])
        lst.load()
        return lst

    def test_a_bare_at_lists_every_group_and_no_device(self):
        """User, 2026-12-10: the groups were findable only by typing a name in full.  "@"
        used to show the WHOLE list - it was read as a term not yet typed."""
        lst = self.groups()
        lst.set_query("@")
        self.assertEqual([(d.origin, d.name) for d in lst.view],
                         [("group", "labor"), ("group", "labor-core")])
        self.assertEqual(lst.selected().name, "labor")       # @ means groups: Enter opens one
        self.assertEqual(lst.selected().cells[0], "@labor")  # how the row reads

    def test_part_of_a_name_finds_the_group_and_leaves_the_cursor_on_a_device(self):
        """"lab" shows the group `labor` (user, 2026-12-10) - but Enter after a word you
        typed still ssh's a switch, so the cursor stays on the first device."""
        lst = self.groups()
        lst.set_query("lab")
        self.assertEqual([(d.origin, d.name) for d in lst.view],
                         [("group", "labor"), ("group", "labor-core"), ("csv", "lab-sw-1")])
        self.assertEqual(lst.selected().name, "lab-sw-1")    # the device, not either group
        lst.set_query("@lab")                                # the same two groups, now picked
        self.assertEqual((lst.selected().origin, lst.selected().name), ("group", "labor"))

    def test_a_group_row_is_no_device(self):
        """It has no address of its own, and its devices stay in pane order."""
        lst = self.groups()
        lst.set_query("@")
        row = lst.selected()
        self.assertEqual((row.host, row.user, row.login), ("", None, "radius"))
        self.assertEqual([d.name for d in lst.group_devices(row.name)[0]], ["cd-1", "ab-1"])

    def test_only_one_word_names_groups(self):
        """A longer search is a device filter - a group row in it is noise."""
        lst = self.groups()
        lst.set_query("lab 10.0.0.2")
        self.assertEqual([(d.origin, d.name) for d in lst.view], [("csv", "lab-sw-1")])
        lst.set_query("")
        self.assertEqual([d.origin for d in lst.view], ["csv", "csv", "csv"])

    def test_the_selected_group_survives_another_letter(self):
        """Down to the second group, then one more letter: the row you were on stays."""
        lst = self.groups()
        lst.set_query("@labor")
        lst.move(1)
        self.assertEqual(lst.selected().name, "labor-core")
        lst.set_query("@labor-")
        self.assertEqual([d.name for d in lst.view], ["labor-core"])
        self.assertEqual(lst.selected().name, "labor-core")


class TestTypedAndSavedDevices(TempDir):
    """D55: an address typed in the search, and your own saved devices."""

    def make(self):
        return TestDeviceList.make(self)

    def test_an_unknown_address_is_the_first_row(self):
        lst = self.make()
        lst.set_query("10.0.0.9")
        self.assertEqual([(d.origin, d.host) for d in lst.view], [("typed", "10.0.0.9")])
        self.assertEqual(lst.selected().cells, ["10.0.0.9", "10.0.0.9"])

    def test_it_comes_before_the_devices_it_is_part_of(self):
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.10\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n" % csv)
        lst = devicelist.DeviceList(config.load_config(args(config=conf)),
                                    state.UserState(os.path.join(self.tmp, "st")), Results())
        lst.load()
        lst.set_query("10.0.0.1")
        self.assertEqual([d.name for d in lst.view], ["10.0.0.1", "ab-1"])
        self.assertEqual(lst.selected().origin, "typed")         # Enter never hits 10.0.0.10

    def test_a_listed_address_or_a_matching_hostname_is_no_typed_row(self):
        lst = self.make()
        lst.set_query("10.0.0.1")
        self.assertEqual([d.name for d in lst.view], ["ab-1"])
        lst.set_query("10.0")
        self.assertFalse(any(d.origin == "typed" for d in lst.view))
        lst.set_query("ab.1")                                    # a search that finds ab-1
        self.assertEqual([d.name for d in lst.view], ["ab-1"])
        lst.set_query("sw1.lab.example")
        self.assertEqual([d.origin for d in lst.view], ["typed"])

    def test_user_at_host_is_offered_even_for_a_listed_device(self):
        lst = self.make()
        lst.set_query("admin@10.0.0.1")
        dev = lst.selected()
        self.assertEqual((dev.origin, dev.login, dev.user, dev.host, dev.name),
                         ("typed", "manual", "admin", "10.0.0.1", "admin@10.0.0.1"))     # D56: you type the password
        lst.set_query("10.0.0.9")
        self.assertEqual((lst.selected().login, lst.selected().user), ("radius", None))

    def test_saved_devices_join_the_list_and_can_be_forgotten(self):
        lst = self.make()
        lst.store.save_device("10.0.0.9", "lab-box", "manual", "admin")
        lst.load()
        lst.set_query("is:saved")
        dev = lst.selected()
        self.assertEqual((dev.name, dev.host, dev.login, dev.user, dev.origin),
                         ("lab-box", "10.0.0.9", "manual", "admin", "saved"))
        lst.toggle_mark(dev)
        self.assertEqual([d.name for d in lst.marked_devices()], ["lab-box"])
        lst.set_query("admin@10.0.0.9")                         # saved like that: no typed row
        self.assertEqual([d.origin for d in lst.view], [])
        lst.remove_saved(dev)
        self.assertEqual(lst.marked_devices(), [])
        lst.set_query("is:saved")
        self.assertEqual(lst.view, [])

    def test_saving_shows_it_under_its_name(self):
        lst = self.make()
        lst.set_query("10.0.0.9")
        dev = lst.add_saved("10.0.0.9", "lab-box-with-a-long-name")
        self.assertIs(lst.selected(), dev)
        self.assertEqual(lst.query, "lab-box-with-a-long-name")
        self.assertGreaterEqual(lst.widths[0], len("lab-box-with-a-long-name"))

    def test_a_changed_device_takes_the_place_of_the_old_one_with_its_mark(self):
        """D56: ^N on one of yours changes its name and login."""
        lst = self.make()
        old = lst.add_saved("10.0.0.9", "lab-box")
        lst.toggle_mark(old)
        new = lst.add_saved("10.0.0.9", "lab-1", "local", old=old)
        self.assertEqual([(d.name, d.login) for d in lst.loaded if d.origin == "saved"], [("lab-1", "local")])
        self.assertEqual(lst.marked_devices(), [new])
        self.assertIs(lst.selected(), new)

    def test_without_a_device_list_typed_and_saved_still_work(self):
        conf = self.write("c.conf", "[truffle]\ndata = %s/nope.csv\n" % self.tmp)
        st = state.UserState(os.path.join(self.tmp, "st"))
        st.save_device("10.0.0.9", "lab-box")
        lst = devicelist.DeviceList(config.load_config(args(config=conf)), st, Results())
        lst.load()
        self.assertIsNotNone(lst.load_error)
        self.assertEqual([d.name for d in lst.view], ["lab-box"])
        lst.set_query("10.0.0.8")
        self.assertEqual(lst.selected().cells, ["10.0.0.8", "10.0.0.8"])

    def test_a_session_noticed_as_ended_elsewhere_is_still_reported(self):
        """D45 review: Ctrl-T / Ctrl-G l refreshed the list and threw away which sessions
        had ended, so their panes' results were never picked up."""
        alive = ["truffle-1", "truffle-2"]
        originals = tmux.truffle_sessions, tmux.tmux_try
        tmux.truffle_sessions = lambda: list(alive)
        tmux.tmux_try = lambda *args: alive.remove(args[-1][1:]) if args[0] == "kill-session" else None
        try:
            panes = tmux.PaneSessions()
            panes.add("truffle-1", {}, lambda target: "u")
            panes.add("truffle-2", {}, lambda target: "u")
            alive.remove("truffle-1")
            self.assertEqual(panes.refresh(), ["truffle-2"])     # e.g. Ctrl-T
            self.assertEqual(panes.take_ended(), ["truffle-1"])
            self.assertEqual(panes.take_ended(), [])
            panes.close(["truffle-2"])                           # closed by you: not "ended"
            self.assertEqual(panes.take_ended(), [])
        finally:
            tmux.truffle_sessions, tmux.tmux_try = originals


class TestCommandBar(TempDir):
    """The bar the arrow keys move, and what Enter then runs.

    `exit` throws the window away - the held login with it - and the bar used to wrap, so
    one Left on the default selected it. The search box has no cursor to move, which makes
    Left the key a hand reaches for after mistyping an address; the Enter meant for the
    device closed TRuffle instead (user, 2026-12-22)."""

    def config(self):
        csv = self.write("d.csv", "Name;IP\nab-01-s01;10.100.200.1\nab-02-s02;10.100.200.2\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\nstate_dir = %s\ncolumns = Name, IP\n"
                                    % (csv, os.path.join(self.tmp, "state")))
        return config.load_config(args(config=conf))

    def after(self, keys):
        """The command selected after `keys`, and whether the app is still running."""
        with support.fake_app(self.config(), 24, 100) as (app, _):
            alive = all(app.handle(key) is not False for key in keys)
            return pages.COMMANDS[app.cmd], alive

    def test_left_on_the_default_does_not_arm_exit(self):
        self.assertEqual(self.after(["LEFT"]), ("ssh", True))
        self.assertEqual(self.after(["LEFT", "LEFT", "LEFT"]), ("ssh", True))

    def test_the_whole_sequence_that_closed_truffle_no_longer_does(self):
        """Type an address, Left (the typo reflex), then Enter: the device, not the exit."""
        keys = list("10.1.2.3") + ["LEFT"]
        command, alive = self.after(keys)
        self.assertEqual(command, "ssh")
        self.assertTrue(alive)

    def test_right_still_reaches_every_command_and_stops_at_the_end(self):
        for n, expected in enumerate(pages.COMMANDS):
            self.assertEqual(self.after(["RIGHT"] * n)[0], expected, n)
        self.assertEqual(self.after(["RIGHT"] * 20)[0], "exit")      # clamped, not wrapped round

    def test_exit_still_exits_when_it_is_the_one_you_picked(self):
        with support.fake_app(self.config(), 24, 100) as (app, _):
            for _ in range(len(pages.COMMANDS) - 1):
                app.handle("RIGHT")
            self.assertEqual(pages.COMMANDS[app.cmd], "exit")
            self.assertIs(app.handle("ENTER"), False)


class TestSaveDevice(TempDir):
    """^N, the whole flow: what it refuses and what it says while refusing.

    Every sentence here was reported by a user.  ^N answered three different situations
    with one message - "this device is in the list already" - so a hostname typed without
    its domain came back as a device that exists, and a device of that name does not
    (2026-12-22)."""

    def config(self):
        lines = ["ab-%02d-s%02d;10.100.200.%d;site-ab;core" % (i, i, i) for i in range(1, 6)]
        csv = self.write("d.csv", "Name;IP;site;type\n" + "\n".join(lines) + "\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\nstate_dir = %s\n"
                                    "columns = Name, IP, site, type\n"
                                    % (csv, os.path.join(self.tmp, "state")))
        return config.load_config(args(config=conf))

    def press(self, query, keys=(), height=30, width=110):
        """^N on `query`, then `keys` into whatever window opens.  Returns (app, message)."""
        cfg = self.config()
        with support.fake_app(cfg, height, width, list(keys) + ["\x1b", "__NOINPUT__"]) as (app, _):
            app.list.set_query(query)
            app.own.device()
            return app, app.screen.msg or ""

    # -- what it refuses, and why -------------------------------------------------

    def test_a_hostname_without_its_domain_is_not_called_a_device_that_exists(self):
        """The bug report: "I wanted to add a device by hostname. It failed. Said the
        device's hostname already exists. It doesn't." - nothing is selected at all here,
        so there was no device and nothing in the list to be in."""
        _, msg = self.press("newsw")
        self.assertNotIn("already", msg)
        self.assertIn("newsw.example.com", msg)       # what would work instead

    def test_part_of_an_address_is_not_called_a_device_that_exists(self):
        _, msg = self.press("10.100.200")
        self.assertNotIn("already", msg)

    def test_a_row_of_the_list_says_it_is_a_row_of_the_list(self):
        """^N on a device of the shared list: that one it cannot change, and it says so
        by name rather than talking about the search."""
        _, msg = self.press("ab-01")
        self.assertIn("ab-01-s01", msg)
        self.assertIn("device list", msg)

    def test_an_address_the_list_already_has_names_the_device_that_has_it(self):
        _, msg = self.press("10.100.200.3")
        self.assertIn("already", msg)
        self.assertIn("ab-03-s03", msg)

    def test_no_search_at_all_says_what_to_type(self):
        _, msg = self.press("")
        self.assertIn("10.1.2.3", msg)

    # -- what it saves ------------------------------------------------------------

    def test_a_hostname_is_saved_under_its_first_label(self):
        app, msg = self.press("newsw.lab.example", ["\r"])
        saved = [d for d in app.list.loaded if d.origin == "saved"]
        self.assertEqual([(d.name, d.host) for d in saved], [("newsw", "newsw.lab.example")])
        self.assertIn("Saved newsw", msg)

    def test_a_first_label_another_device_owns_is_not_suggested(self):
        """TRuffle picks the name itself, so it must not pick one it will then refuse:
        the whole hostname is offered instead, and Enter saves it."""
        app, msg = self.press("ab-01-s01.lab.example", ["\r"])
        saved = [d for d in app.list.loaded if d.origin == "saved"]
        self.assertEqual([(d.name, d.host) for d in saved],
                         [("ab-01-s01.lab.example", "ab-01-s01.lab.example")])

    def test_a_name_another_device_has_is_refused_as_a_name(self):
        """Typed over the suggestion: the window says which field is wrong, and that the
        device it clashes with is in the list - not that the address cannot be saved."""
        cfg = self.config()
        keys = ["\x15"] + list("ab-02-s02") + ["\r", "\x1b", "__NOINPUT__"]   # ^U clears the suggestion
        with support.fake_app(cfg, 30, 110, keys) as (app, scr):
            app.list.set_query("newsw.lab.example")
            app.own.device()
            shown = scr.text()
        self.assertIn("another device's name", shown)
        self.assertIn("in the list", shown)
        self.assertEqual([d for d in app.list.loaded if d.origin == "saved"], [])


if __name__ == "__main__":
    unittest.main()


class TestPanesThatAsk(unittest.TestCase):
    """Which panes TRuffle holds no password for - what the connect message names, worked
    out before tmux opens (user, 2026-12-11: one pane of nine at a prompt, unnamed)."""

    def dev(self, name, login="radius"):
        return inventory.Device({}, "10.0.0.1", name, [], login=login)

    def ask(self, targets, own="secret", local=False, server=False, server_mode="radius"):
        """What is held in each slot: a password, None for a user name without one, False
        for nothing held at all."""
        creds = credentials.Credentials(0)
        for slot, password in (("own", own), ("local", local), ("server", server)):
            if password is not False:
                setattr(creds, slot, credentials.Login("timmy", password))
        return actions.panes_that_ask(targets, creds, server_mode)

    def test_a_held_password_covers_every_plain_pane(self):
        targets = [tmux.PaneTarget(self.dev("sw-1")), tmux.PaneTarget(self.dev("sw-2"))]
        self.assertEqual(self.ask(targets), set())

    def test_a_manual_device_always_asks(self):
        """D56: you type the password at the device - nothing is held for it."""
        targets = [tmux.PaneTarget(self.dev("sw-1")),
                   tmux.PaneTarget(self.dev("lab-box", login="manual"))]
        self.assertEqual(self.ask(targets), {"lab-box"})

    def test_a_user_name_with_no_password_asks(self):
        """A login may be a user name and nothing else - the pane then asks at the switch,
        and its ticket is served all the same, so only this says so."""
        self.assertEqual(self.ask([tmux.PaneTarget(self.dev("sw-1"))], own=None), {"sw-1"})

    def test_a_device_on_the_local_account_asks_when_none_is_held(self):
        targets = [tmux.PaneTarget(self.dev("lab-1", login="local"))]
        self.assertEqual(self.ask(targets, local=False), {"lab-1"})
        self.assertEqual(self.ask(targets, local="lab123"), set())

    def test_console_lines_read_as_the_one_server(self):
        """Three lines of one terminal server are one name, not three."""
        server = self.dev("ts-1")
        targets = [tmux.PaneTarget(server, line=n) for n in (1, 2, 3)]
        self.assertEqual(self.ask(targets, own=None), {"ts-1"})       # yours, and no password
        self.assertEqual(self.ask(targets, server="lab123", server_mode="local"), set())
