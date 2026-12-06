"""The screen helpers that need no terminal: help page, theme, keys, paste, cells."""

import csv
import glob
import os
import re
import textwrap
import time
import types
import unittest

from support import SRC, FakeWin, TempDir, args
from truffle import config, export, inventory, results, state, tmux
from truffle.results import Results
from truffle.ui import dialogs, draw, keys, pages, switchlist, theme


START, END = "\x1b[200~", "\x1b[201~"


class TestHelpPage(TempDir):
    """The about / help page is data, so it can be checked against the real feature set."""

    def sections(self):
        cfg = config.load_config(args())
        return pages.help_sections(cfg, 7, 42)

    def text(self):
        return "\n".join(" ".join(e[1:]) for e in self.sections())

    def test_every_command_is_documented(self):
        documented = [e[1] for e in self.sections() if e[0] == "item"]
        for command in pages.COMMANDS:
            self.assertIn(command, documented, "help page does not document the '%s' command" % command)

    def test_the_esc_chain_names_every_step_it_does(self):
        """The ESC key walks search -> running ping -> marks -> sort.  The help page used
        to skip the marks step, which is exactly the kind of drift this page is data for."""
        items = [e for e in self.sections() if e[0] == "item"]
        index = next(i for i, e in enumerate(items) if e[1] == "ESC")
        esc = items[index][2]
        for entry in items[index + 1:]:                 # wrapped continuation lines
            if entry[1]:
                break
            esc += " " + entry[2]
        esc = esc.lower()
        for step in ("search", "mark", "ping", "sort"):
            self.assertIn(step, esc, "the help page's ESC entry (%r) does not mention '%s'" % (esc, step))

    def test_no_removed_feature_is_still_advertised(self):
        text = self.text().lower()
        for gone in ("ssh check", "traceroute", "tracepath", "no-answer", "ping + ssh",
                     "next / previous sort column",      # Tab sorts no longer, it marks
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
        """Where you look things up: the Setup block says the date and the age, also when
        the age is nowhere else because data_max_age_days is 0."""
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.1\n")
        when = time.time() - 43 * 86400 - 60
        os.utime(csv, (when, when))
        conf = self.write("c.conf", "[truffle]\ndata = %s\ndata_max_age_days = 0\n" % csv)
        cfg = config.load_config(args(config=conf))
        text = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 7, 1))
        self.assertIn("43 days ago", text)
        self.assertIn(time.strftime("%Y-%m-%d", time.localtime(when)), text)

    def test_without_a_device_list_it_says_nothing_about_a_date(self):
        conf = self.write("c.conf", "[truffle]\ndata = %s/nope.csv\n" % self.tmp)
        cfg = config.load_config(args(config=conf))
        text = "\n".join(" ".join(e[1:]) for e in pages.help_sections(cfg, 7, 0))
        self.assertIn("nope.csv", text)
        self.assertNotIn("written", text)


class TestDeviceListAge(TempDir):
    """The age of the device list (a hand-run export): when nobody runs it any more,
    every device is still there and nothing in the list itself looks wrong."""

    def list_aged(self, days, extra=""):
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.1\n")
        when = time.time() - days * 86400 - 60
        os.utime(csv, (when, when))
        conf = self.write("c.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n%s" % (csv, extra))
        lst = switchlist.SwitchList(config.load_config(args(config=conf)),
                                    state.UserState(os.path.join(self.tmp, "st")), Results())
        lst.load()
        return lst

    def test_a_fresh_list_says_nothing(self):
        lst = self.list_aged(2)
        self.assertEqual(lst.data_age, 2)
        self.assertFalse(lst.data_stale())

    def test_the_threshold_is_the_last_good_day(self):
        self.assertFalse(self.list_aged(30).data_stale())        # exactly 30: still fine
        self.assertTrue(self.list_aged(31).data_stale())

    def test_zero_switches_it_off(self):
        lst = self.list_aged(400, "data_max_age_days = 0\n")
        self.assertEqual(lst.data_age, 400)                      # still known, never shown
        self.assertFalse(lst.data_stale())

    def test_a_reload_picks_up_a_new_export(self):
        """Ctrl-R: re-exporting the list must clear the note without a restart."""
        lst = self.list_aged(43)
        self.assertTrue(lst.data_stale())
        with open(lst.cfg.data, "a") as f:
            f.write("ab-2;10.0.0.2\n")
        lst.load()
        self.assertEqual(lst.data_age, 0)
        self.assertFalse(lst.data_stale())

    def test_without_a_list_there_is_no_age(self):
        conf = self.write("c.conf", "[truffle]\ndata = %s/nope.csv\n" % self.tmp)
        lst = switchlist.SwitchList(config.load_config(args(config=conf)),
                                    state.UserState(os.path.join(self.tmp, "st")), Results())
        lst.load()
        self.assertIsNotNone(lst.load_error)
        self.assertIsNone(lst.data_age)
        self.assertFalse(lst.data_stale())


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
        lines = pages.details_lines(theme.Theme("ascii"), dev, res, 0, 80)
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

    def palette(self):
        return set(theme.PALETTE)

    def test_every_theme_attribute_exists(self):
        source = ""
        for path in glob.glob(os.path.join(SRC, "truffle", "**", "*.py"), recursive=True):
            with open(path, encoding="utf-8") as f:
                source += f.read()
        used = set(re.findall(r"\bth\.(\w+)\b", source)) - {"sym", "colors", "status"}
        self.assertTrue(used)
        self.assertEqual(sorted(used - self.palette()), [], "theme attribute used but not defined")

    def test_status_and_banner_styles_exist(self):
        palette = self.palette()
        for state in (results.PING_UP, results.PING_DOWN, results.SSH_OK, results.SSH_FAILED, results.WAIT):
            style = theme.STATUS_STYLE[state]
            self.assertIn(style, palette)
            self.assertIn(style + "_sel", palette)       # built as style + "_sel" when selected
        for i in range(1, len(theme.BANNER) + 1):
            self.assertIn("banner%d" % i, palette)

    def test_mono_fallback_covers_only_real_names(self):
        self.assertEqual(sorted(set(theme.MONO) - self.palette()), [])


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
        cases = {"": "ESC", "[A": "UP", "OA": "UP", "[11~": "F1", "OP": "F1", "[[E": "F5",
                 "[17~": "F6", "[1;5A": "UP", "[15;2~": "F5", "[5~": "PGUP", "[Z": "BTAB", "[999~": None}
        for seq, key in cases.items():
            self.assertEqual(keys.parse_escape_sequence(seq), key, seq)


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
        self.assertEqual(dialogs.row_text("0", "f: paths", 8), "0  f: paths")
        self.assertEqual(dialogs.row_text("on", "/srv/a/very/long/way/down/to/logs", 12),
                         "on  \u2026/to/logs")
        self.assertEqual(dialogs.row_text("off", ""), "off")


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


class TestSwitchList(TempDir):
    """The main list as data: marks, the is:marked search, sorting off and on."""

    def make(self):
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.1\nab-2;10.0.0.2\ncd-1;10.0.0.3\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n" % csv)
        cfg = config.load_config(args(config=conf))
        lst = switchlist.SwitchList(cfg, state.UserState(os.path.join(self.tmp, "st")), Results())
        self.assertEqual(lst.load(), [])
        return lst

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

    def test_a_sort_whose_column_is_gone_after_a_reload_is_dropped(self):
        """Sorting by PING / SSH (F6 / F7) and then reloading a list with fewer columns -
        another export, or the list unreadable and only your own devices left (D55) -
        indexed past the status columns and killed TRuffle on the next draw."""
        csv_path = self.write("wide.csv", "Name;IP;subnet;aliases;comment\n"
                                          "ab-1;10.0.0.1;ber;Core;5520\n")
        conf = self.write("wide.conf", "[truffle]\ndata = %s\n" % csv_path)
        st = state.UserState(os.path.join(self.tmp, "st"))
        st.save_device("10.0.0.9", "lab-box")                     # survives the reload
        lst = switchlist.SwitchList(config.load_config(args(config=conf)), st, Results())
        lst.load()
        self.assertEqual(lst.ncols(), 7)                          # 5 columns + PING + SSH
        self.assertTrue(lst.set_sort(lst.ncols() - 1))            # the SSH column, F7
        os.unlink(csv_path)                                       # the export is gone
        lst.load()                                                # Ctrl-R
        self.assertEqual(lst.ncols(), 4)                          # fallback: Name, IP + both
        self.assertIsNotNone(lst.load_error)
        self.assertIsNone(lst.sort_col)                           # dropped, like ESC does
        self.assertEqual([d.name for d in lst.view], ["lab-box"])
        self.assertTrue(lst.set_sort(0))                          # and sorting works again

    def test_a_status_sort_follows_new_results(self):
        lst = self.make()
        self.assertTrue(lst.set_sort(lst.ncols() - 1))            # the SSH column
        lst.results.set("ssh", "10.0.0.3", "failed", 100)
        lst.status_changed()
        self.assertEqual(lst.view[0].name, "cd-1")                # problems first


class TestTypedAndSavedDevices(TempDir):
    """D55: an address typed in the search, and your own saved devices."""

    def make(self):
        return TestSwitchList.make(self)

    def test_an_unknown_address_is_the_first_row(self):
        lst = self.make()
        lst.set_query("10.0.0.9")
        self.assertEqual([(d.origin, d.host) for d in lst.view], [("typed", "10.0.0.9")])
        self.assertEqual(lst.selected().cells, ["10.0.0.9", "10.0.0.9"])

    def test_it_comes_before_the_devices_it_is_part_of(self):
        csv = self.write("sw.csv", "Name;IP\nab-1;10.0.0.10\n")
        conf = self.write("c.conf", "[truffle]\ndata = %s\ncolumns = Name, IP\n" % csv)
        lst = switchlist.SwitchList(config.load_config(args(config=conf)),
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
        lst = switchlist.SwitchList(config.load_config(args(config=conf)), st, Results())
        lst.load()
        self.assertIsNotNone(lst.load_error)
        self.assertEqual([d.name for d in lst.view], ["lab-box"])
        lst.set_query("10.0.0.8")
        self.assertEqual(lst.selected().cells, ["10.0.0.8", "10.0.0.8"])

    def test_the_export_still_names_them_without_a_device_list(self):
        """Ctrl-E reads `headers` from the list; without one it stayed empty, and the CSV
        came out with the five result columns and nothing else - no name, no address,
        while the footer said "Exported 1 device"."""
        conf = self.write("c.conf", "[truffle]\ndata = %s/nope.csv\n" % self.tmp)
        st = state.UserState(os.path.join(self.tmp, "st"))
        st.save_device("10.0.0.9", "lab-box")
        lst = switchlist.SwitchList(config.load_config(args(config=conf)), st, Results())
        lst.load()
        path = export.export_csv(os.path.join(self.tmp, "e.csv"), lst.view, lst.headers,
                                 lst.delimiter, lst.results)
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f, delimiter=lst.delimiter))
        self.assertEqual(rows[0][:2], ["Name", "IP"])
        self.assertEqual(rows[1][:2], ["lab-box", "10.0.0.9"])


class TestPaneSessions(unittest.TestCase):
    def test_a_session_noticed_as_ended_elsewhere_is_still_reported(self):
        """D45 review: Ctrl-T / Ctrl-G l refreshed the list and threw away which sessions
        had ended, so their panes' results were never picked up."""
        alive = ["truffle-1", "truffle-2"]
        originals = tmux.truffle_sessions, tmux.tmux_try
        tmux.truffle_sessions = lambda: list(alive)
        tmux.tmux_try = lambda *args: alive.remove(args[-1][1:]) if args[0] == "kill-session" else None
        try:
            panes = tmux.PaneSessions()
            panes.add("truffle-1", {}, "u")
            panes.add("truffle-2", {}, "u")
            alive.remove("truffle-1")
            self.assertEqual(panes.refresh(), ["truffle-2"])     # e.g. Ctrl-T
            self.assertEqual(panes.take_ended(), ["truffle-1"])
            self.assertEqual(panes.take_ended(), [])
            panes.close(["truffle-2"])                           # closed by you: not "ended"
            self.assertEqual(panes.take_ended(), [])
        finally:
            tmux.truffle_sessions, tmux.tmux_try = originals


if __name__ == "__main__":
    unittest.main()
