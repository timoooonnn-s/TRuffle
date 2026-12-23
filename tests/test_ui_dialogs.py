"""The dialog windows, driven for real: keys in, text out, on a fake curses screen.

These windows do the arithmetic that decides what goes where and what to give up when the
terminal is short, and none of it was covered - every bug in it was found by a user on
their own screen.  They are also where the password is typed, so what reaches the screen
matters as much as what the function returns.
"""

import curses
import unittest

from support import args, fake_screen

from truffle import config
from truffle.ui import dialogs, form

ESC = ["\x1b", "__NOINPUT__"]
ENTER = ["\r"]
TAB = ["\t"]
BTAB = ["\x1b", "[", "Z"]
CTRL_U = "\x15"


def typing(text):
    return list(text)


class DialogTest(unittest.TestCase):

    def screen(self, keys, height=24, width=100):
        screen, scr = fake_screen(height, width, keys)
        self.scr = scr
        return screen


class TestLoginDialog(DialogTest):

    def test_escape_gives_nothing_back(self):
        self.assertIsNone(dialogs.login_dialog(self.screen(ESC), "timmy"))

    def test_a_username_and_a_password_come_back(self):
        keys = typing("secret") + ENTER
        self.assertEqual(dialogs.login_dialog(self.screen(keys), "timmy"), ("timmy", "secret"))

    def test_an_empty_password_comes_back_as_none_so_ssh_asks(self):
        self.assertEqual(dialogs.login_dialog(self.screen(ENTER), "timmy"), ("timmy", None))

    def test_the_username_is_typed_first_when_there_is_none(self):
        keys = typing("ruffy") + ENTER + typing("pw") + ENTER
        self.assertEqual(dialogs.login_dialog(self.screen(keys), ""), ("ruffy", "pw"))

    def test_a_username_that_cannot_be_used_is_refused_on_the_window(self):
        keys = ENTER + typing("bad user") + ENTER + ESC
        self.assertIsNone(dialogs.login_dialog(self.screen(keys), ""))
        self.assertIn("valid username", self.scr.text())

    def test_the_password_never_reaches_the_screen(self):
        """The window shows one mask character per letter and nothing else.  Checked here
        rather than read off the code, because this is the one thing in TRuffle that must
        not be got wrong by a refactor of the drawing."""
        keys = typing("hunter2") + ENTER
        dialogs.login_dialog(self.screen(keys), "timmy")
        for frame in self.scr.frames:
            text = "\n".join(frame)
            for secret in ("hunter2", "hunter", "unter2"):
                self.assertNotIn(secret, text)
        last = self.scr.frames[-1]
        self.assertTrue(any("*******" in line for line in last),
                        "no masked password row:\n%s" % "\n".join(last))

    def test_the_window_says_what_the_login_is_for(self):
        dialogs.login_dialog(self.screen(ESC), "timmy", server="ab-12-ts1-01")
        self.assertIn("ab-12-ts1-01", self.scr.text())
        dialogs.login_dialog(self.screen(ESC), "timmy", local_for="ab-12-ts1-01")
        self.assertIn("Local account", self.scr.text())

    def test_a_short_screen_keeps_the_fields_and_the_keys(self):
        """A window you cannot finish is worse than one you cannot fully read: the
        sentences give up their lines, the fields and the key row never do."""
        for height in (24, 16, 12, 10, 8):
            dialogs.login_dialog(self.screen(ESC, height=height), "timmy", lifetime=600)
            text = self.scr.text()
            self.assertIn("Username", text, "height %d" % height)
            self.assertIn("Password", text, "height %d" % height)
            self.assertIn("cancel", text, "height %d" % height)

    def test_a_narrow_screen_does_not_lose_the_fields_either(self):
        for width in (100, 74, 66, 50, 40):
            dialogs.login_dialog(self.screen(ESC, width=width), "timmy", lifetime=600)
            self.assertIn("Username", self.scr.text(), "width %d" % width)


class TestSaveDialog(DialogTest):

    def save(self, keys, **kw):
        kw.setdefault("address", "10.0.0.9")
        kw.setdefault("name", "sw9")
        kw.setdefault("login", "radius")
        kw.setdefault("user", None)
        return dialogs.save_dialog(self.screen(keys), kw.pop("address"), kw.pop("name"),
                                   kw.pop("login"), kw.pop("user"), **kw)

    def test_an_address_a_name_and_a_login_come_back(self):
        self.assertEqual(self.save(ENTER), ("10.0.0.9", "sw9", "radius", None))

    def test_escape_gives_nothing_back(self):
        self.assertIsNone(self.save(ESC))

    def test_the_login_is_changed_with_the_arrows(self):
        # curses hands arrow keys over as key CODES, not characters.
        self.assertEqual(self.save(TAB + [curses.KEY_RIGHT] + ENTER, login="radius")[2],
                         "local")                      # radius -> the next login along

    def test_a_name_is_required(self):
        keys = ENTER + typing("x") + ENTER
        self.assertEqual(self.save(keys, name="")[1], "x")

    def test_forget_only_when_it_is_already_saved(self):
        self.assertEqual(self.save(["\x04"], saved=True), "forget")
        self.assertIsNone(self.save(["\x04"] + ESC, saved=False))

    def test_a_terminal_server_has_no_login_row(self):
        """The console window asks who logs in there, so the row would be a lie."""
        self.save(ENTER, name="ab-12-ts1-01", is_console=lambda n: True)
        self.assertIn("terminal server", self.scr.text())

    def test_the_address_is_a_field_of_its_own(self):
        """It used to be shown and nothing else, so fixing a typo in the domain meant ESC,
        fix the search, ^N again.  The window starts on the Name, so getting to it is one
        Shift-Tab back."""
        got = self.save(BTAB + typing(".lab") + ENTER, address="sw9.lab")
        self.assertEqual(got[0], "sw9.lab.lab")

    # -- the address and the name fill each other (a clean entry, typed once) ----------

    def test_typing_a_name_moves_the_address_with_it(self):
        """The domain is kept - it is the part the window cannot guess - and only the
        label changes."""
        got = self.save([CTRL_U] + typing("core-01") + ENTER, address="newsw.lab.example", name="newsw")
        self.assertEqual(got[:2], ("core-01.lab.example", "core-01"))

    def test_a_name_never_overwrites_an_address_that_is_an_ip(self):
        """A device renamed to core-01 is still at 10.0.0.9."""
        got = self.save([CTRL_U] + typing("core-01") + ENTER, address="10.0.0.9", name="")
        self.assertEqual(got[:2], ("10.0.0.9", "core-01"))

    def test_typing_an_address_moves_the_name_with_it(self):
        got = self.save(BTAB + [CTRL_U] + typing("core-01.lab.example") + ENTER,
                        address="newsw.lab.example", name="newsw")
        self.assertEqual(got[:2], ("core-01.lab.example", "core-01"))

    def test_a_field_you_typed_in_yourself_is_left_alone(self):
        """Name by hand, then the address by hand: the name must not snap back to the
        address's first label and quietly undo what was typed."""
        keys = ([CTRL_U] + typing("my-core") + BTAB + [CTRL_U]
                + typing("sw5.lab.example") + ENTER)
        got = self.save(keys, address="newsw.lab.example", name="newsw")
        self.assertEqual(got[:2], ("sw5.lab.example", "my-core"))

    def test_an_address_that_could_not_be_read_back_is_refused_on_the_window(self):
        """It has to pass the rule the saved file is read with, or the row is dropped at
        the next start with nothing said."""
        got = self.save(BTAB + [CTRL_U] + typing("newsw") + ENTER + ESC, address="newsw.lab.example")
        self.assertIsNone(got)
        self.assertIn("needs its domain", self.scr.text())

    def test_an_emptied_address_is_refused_on_the_window(self):
        got = self.save(BTAB + [CTRL_U] + ENTER + ESC)
        self.assertIsNone(got)
        self.assertIn("enter an address", self.scr.text())


class TestConsoleDialog(DialogTest):

    def console(self, keys, servers=(("ab-12-ts1-01", ""),), **kw):
        cfg = config.load_config(args())
        return dialogs.console_dialog(self.screen(keys), list(servers),
                                      kw.pop("mode", "radius"), "timmy", None, **kw)

    def test_a_line_comes_back(self):
        got = self.console(typing("12") + ENTER)
        self.assertEqual(got[0], [[12]])

    def test_no_line_means_the_server_itself(self):
        got = self.console(ENTER)
        self.assertEqual(got[0], [[]])
        self.assertIn("own CLI", self.scr.text())

    def test_nonsense_is_refused_on_the_window(self):
        got = self.console(typing("-") + ENTER + ESC)
        self.assertIsNone(got)
        self.assertIn("not a line number", self.scr.text())

    def test_several_servers_each_get_a_row(self):
        self.console(ESC, servers=(("ab-12-ts1-01", "3"), ("ab-12-ts2-01", "7")))
        text = self.scr.text()
        self.assertIn("ab-12-ts1-01", text)
        self.assertIn("ab-12-ts2-01", text)


class TestGroupDialog(DialogTest):

    def test_a_name_comes_back(self):
        self.assertEqual(dialogs.group_dialog(self.screen(typing("core") + ENTER),
                                              ["sw1", "sw2"]), "core")

    def test_an_empty_name_is_refused(self):
        self.assertIsNone(dialogs.group_dialog(self.screen(ENTER + ESC), ["sw1"]))
        self.assertIn("Letters, digits", self.scr.text())

    def test_the_devices_it_will_hold_are_listed(self):
        dialogs.group_dialog(self.screen(ESC), ["sw1", "sw2", "sw3"])
        self.assertIn("sw1, sw2, sw3", self.scr.text())


class TestTheWindowFrameHolds(unittest.TestCase):
    """Nothing a window draws may cross its own right frame.

    Three separate floors used to win over the room actually available - the field's six
    columns, the Pick arrows' fixed width, and `wrapped`'s refusal to wrap below ten - so
    from 28 columns down the fields, the arrows and the sentences were drawn THROUGH the
    border, and at 20 columns the field was drawn outside the window altogether.  Labels
    on Shown and Pick rows were not clipped at all.
    """

    # A window needs two frame columns and two margins before it can hold anything, so
    # below a window width of about seven there is nothing to keep inside: `Form.width()`
    # is the terminal less six, which makes 13 columns the narrowest real terminal.
    NARROWEST = 13

    def rows(self):
        return [form.Shown("Address", "10.0.0.1"),
                form.Entry("User", "timmy", hint="your RADIUS login"),
                form.Entry("Password", "secret", mask=True),
                form.Pick("Login", "radius", hint="a hint"),
                form.Err("wrong password"), form.Gap(),
                form.Note("In memory only, never written to disk")]

    def test_nothing_is_drawn_past_the_right_frame_at_any_usable_width(self):
        # Every width to 40, where the arithmetic bends, then a stride: the bug was a
        # floor winning over the room, which shows up in the narrow end.
        widths = list(range(self.NARROWEST, 41)) + list(range(42, 101, 4))
        for w in widths:
            for h in (24, 11, 8):
                screen, scr = fake_screen(h, w)
                shape = form.Form(screen, "Login", "asked once")
                shape.draw(self.rows(), 1, (("Enter", "ok"), ("ESC", "cancel")))
                for line in (text.rstrip() for text in scr.lines()):
                    body = line.lstrip()
                    if body.startswith("|"):
                        self.assertTrue(line.endswith("|"),
                                        "%dx%d: %r crosses the window's right frame"
                                        % (w, h, line))

    def test_the_label_gives_way_before_the_frame_does(self):
        """On a narrow window the value is pulled left, so a field still has somewhere to
        be - rather than the field keeping its width and the border losing."""
        wide = form.Entry("User", "timmy").value_at(60)
        narrow = form.Entry("User", "timmy").value_at(18)
        self.assertEqual(wide, form.VALUE_X, "a wide window should not move the value")
        self.assertLess(narrow, wide, "a narrow window should pull the value left")
        self.assertGreater(narrow, form.LABEL_X, "the label still needs a column")


class TestTheFieldsHaveRoomToBreathe(unittest.TestCase):
    """A blank line between the input fields, and typing that survives it.

    Run together, a label-and-box on every line reads as one block and the window looks
    cramped however much room is around it (reported twice).  The console window had
    always put a blank between its two choices; login and save had not.

    The blank is also what broke them: `field` indexed the ROWS and the two-element
    `entry` list at the same time, which held only while the fields were rows 0 and 1.
    A blank between them moved the password to row 2, and the first Tab took TRuffle down
    with an IndexError - so these drive the fields, they do not only look at them.
    """

    def screen_of(self, call, height=24, width=80, keys=()):
        screen, scr = fake_screen(height, width, keys=list(keys) + ["__NOINPUT__"] * 30)
        result = call(screen)
        return [line.rstrip() for line in scr.lines()], result

    def gap_between(self, lines, first, second):
        at = next(i for i, line in enumerate(lines) if first in line)
        to = next(i for i, line in enumerate(lines) if second in line)
        return any(not line.strip().strip("|").strip() for line in lines[at + 1:to])

    def test_the_login_window_separates_username_from_password(self):
        lines, _ = self.screen_of(lambda s: dialogs.login_dialog(s, "timmy", lifetime=60), keys=ESC)
        self.assertTrue(self.gap_between(lines, "Username", "Password"),
                        "the two fields of the login window run together")

    def test_the_save_window_separates_its_rows(self):
        lines, _ = self.screen_of(
            lambda s: dialogs.save_dialog(s, "10.0.0.9", "lab-box", "manual", "admin"), keys=ESC)
        for first, second in (("Address", "Name"), ("Name", "Login")):
            self.assertTrue(self.gap_between(lines, first, second),
                            "%s and %s run together in the save window" % (first, second))

    def test_tab_moves_between_the_fields_and_what_you_type_lands_in_them(self):
        """What the blank broke: Tab, then a keystroke, used to raise IndexError."""
        _, got = self.screen_of(lambda s: dialogs.login_dialog(s, None, lifetime=60),
                                keys=["a", "d", "m", "\t", "p", "w", "1", "\r"])
        self.assertEqual(got, ("adm", "pw1"))

    def test_a_filled_username_starts_the_cursor_on_the_password(self):
        _, got = self.screen_of(lambda s: dialogs.login_dialog(s, "timmy", lifetime=60),
                                keys=["s", "e", "c", "\r"])
        self.assertEqual(got, ("timmy", "sec"), "typing should go straight to the password")

    def test_a_short_window_keeps_both_fields_and_the_way_out(self):
        """The blank gives way when the terminal is short - never a field, and never the
        key row that says ESC cancels."""
        for height in (24, 14, 11, 9):
            lines, _ = self.screen_of(lambda s: dialogs.login_dialog(s, "timmy", lifetime=60),
                                      height=height, keys=ESC)
            page = "\n".join(lines)
            for want in ("Username", "Password", "ESC cancel"):
                self.assertIn(want, page, "%s is missing at 80x%d" % (want, height))


class TestTheSettingsWindow(unittest.TestCase):
    ROWS = [("<> t", "Theme", "< truffle >", "warm browns on near-black"),
            ("l", "Session log", "on", "/home/timmy/.local/state/truffle/logs"),
            ("d", "Debug log", "off", ""),
            ("c", "Colour in ssh", "on", ""),
            ("1", "Forget the RADIUS login", "held", "timmy"),
            ("f", "Log files of this session", "3", "f: paths")]

    def draw(self, width, height=24):
        screen, scr = fake_screen(height, width, keys=ESC)
        dialogs.settings_window(screen, self.ROWS)
        return [line.rstrip() for line in scr.lines()]

    def test_the_key_never_runs_into_its_label(self):
        """The key column was a hard-coded four wide and the theme row's key IS four
        ("<> t"), so that one row read "<> tTheme" - at every width, 80 and 100 too."""
        for width in (80, 100, 132):
            rows = [line for line in self.draw(width) if "Theme" in line]
            self.assertTrue(rows, "the theme row should be on the screen at %d" % width)
            self.assertIn("<> t Theme", rows[0],
                          "the key and the label have to be separated at %d columns" % width)

    def test_the_frame_holds_at_every_usable_width(self):
        # Below 11 the window cannot be as narrow as the screen: `room` keeps it ten wide.
        for width in list(range(11, 46)) + list(range(48, 121, 6)):
            for line in self.draw(width):
                if line.lstrip().startswith(("|", "+")):
                    self.assertTrue(line.endswith(("|", "+")),
                                    "at %d columns this row leaves the window: %r"
                                    % (width, line))


class TestFormLayout(unittest.TestCase):
    """The arithmetic on its own."""

    def form(self, height=24, width=100):
        screen, scr = fake_screen(height, width)
        return form.Form(screen, "T", "s"), scr

    def test_a_window_is_padded_top_and_bottom(self):
        """Every dialog felt cramped however much room the screen had: the first field sat
        against the title bar and the key row against the bottom frame (user, 2026-12-15)."""
        f, scr = self.form()
        rows = [form.Entry("Username", "timmy"), form.Entry("Password", "", mask=True)]
        f.draw(rows, 0, (("Enter", "OK"), ("ESC", "cancel")))
        drawn = [r.rstrip() for r in ("".join(c) for c in scr.cells) if r.strip()]
        self.assertFalse(drawn[1].strip("| "), "no blank line under the title bar:\n%s" % "\n".join(drawn))
        self.assertFalse(drawn[-2].strip("| "), "no blank line above the bottom frame:\n%s" % "\n".join(drawn))

    def test_the_padding_goes_before_a_sentence_does(self):
        """Two blank rows are worth less than two lines explaining what is being asked, so a
        short screen drops the padding first and only then starts cutting sentences."""
        rows = [form.Entry("A", ""), form.Note("x " * 40)]
        roomy, _ = self.form(height=24)
        tight, _ = self.form(height=7)
        roomy.heights(rows)
        tight.heights(rows)
        self.assertEqual(roomy.pad, form.PAD)
        self.assertEqual(tight.pad, 0)

    def test_a_window_grows_for_its_sentences(self):
        f, _ = self.form()
        short = f.heights([form.Entry("A", "")])[0]
        tall = f.heights([form.Entry("A", ""), form.Note("x " * 60)])[0]
        self.assertGreater(tall, short)

    def test_sentences_give_up_their_lines_from_the_bottom_up(self):
        f, _ = self.form(height=12)
        rows = [form.Entry("A", ""), form.Note("x " * 80), form.Note("y " * 80)]
        _, keep = f.heights(rows)
        self.assertEqual(keep[0], 1)                       # the field keeps its line
        self.assertGreaterEqual(keep[1], keep[2])          # the last one gave up first

    def test_no_row_is_ever_given_up_entirely(self):
        f, _ = self.form(height=8)
        rows = [form.Entry("A", ""), form.Entry("B", ""), form.Note("x " * 90), form.Note("y " * 90)]
        _, keep = f.heights(rows)
        self.assertTrue(all(n >= 1 for n in keep), keep)

    def test_a_window_never_asks_for_more_rows_than_the_screen_has(self):
        for height in range(7, 30):
            f, _ = self.form(height=height)
            rows = [form.Entry("A", ""), form.Note("x " * 120), form.Note("y " * 120)]
            self.assertLessEqual(f.heights(rows)[0], height, "height %d" % height)

    def test_a_cut_sentence_says_that_it_was_cut(self):
        self.assertEqual(form.cut_to(["one", "two", "three"], 2, "..."), ["one", "two ..."])
        self.assertEqual(form.cut_to(["one"], 5, "..."), ["one"])

    def test_tab_skips_a_row_it_cannot_land_on(self):
        f, _ = self.form()
        rows = [form.Shown("Address", "x"), form.Entry("Name", ""), form.Note("n"),
                form.Pick("Login", "radius")]
        self.assertEqual(f.move("TAB", rows, 1), 3)
        self.assertEqual(f.move("TAB", rows, 3), 1)        # wraps back past the note
        self.assertEqual(f.move("BTAB", rows, 1), 3)
        self.assertEqual(f.move("ENTER", rows, 1), 1)      # not a move at all

    def test_a_row_nobody_can_land_on_is_skipped_too(self):
        f, _ = self.form()
        rows = [form.Entry("Name", ""), form.Pick("Login", "radius", focus=False)]
        self.assertEqual(f.move("TAB", rows, 0), 0)


if __name__ == "__main__":
    unittest.main()
