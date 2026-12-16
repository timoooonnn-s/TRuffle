"""Colouring what ssh shows.

The output being coloured is the DEVICE's, so the test that matters most is not "is an
interface blue".  It is that we never write into an escape sequence the device sent, never
lose what the device had set, and never put any of it in the log.
"""

import re
import unittest

from support import CLEAN_INSTALL                      # noqa: F401

from truffle import highlight
from truffle.highlight import ESCAPE, MATCH, Highlighter, sgr
from truffle.theme import builtin


def classes(text):
    return [(m.lastgroup, m.group()) for m in MATCH.finditer(text)]


def named(text):
    return [m.lastgroup for m in MATCH.finditer(text)]


class TestPatterns(unittest.TestCase):
    """Lines taken from what these devices actually print."""

    def test_an_interface_is_recognised_in_every_spelling(self):
        for name in ("GigabitEthernet1/0/1", "Gi1/0/24", "Te1/1/1", "FastEthernet0/1",
                     "Port-channel10", "eth0", "xe-0/0/1", "ge-0/0/0", "et-0/0/49",
                     "mgmt0", "lo0", "Po1", "ae3"):
            self.assertIn("iface", named(name), "%s was not read as an interface" % name)

    def test_up_and_down_are_not_confused(self):
        self.assertEqual(classes("line protocol is up"), [("up", "up")])
        self.assertEqual(classes("is administratively down"), [("down", "administratively down")])
        self.assertEqual(classes("err-disabled"), [("down", "err-disabled")])
        self.assertEqual(classes("half-duplex"), [("warn", "half-duplex")])

    def test_a_word_inside_another_word_is_left_alone(self):
        # "shutdown" is not "down", "Setup" is not "up", "backup" is not "up".
        for text in ("shutdown", "Setup complete", "backup", "errors", "downstream"):
            self.assertEqual([c for c in named(text) if c in ("up", "down")], [], text)

    def test_addresses(self):
        self.assertEqual(classes("10.0.0.1"), [("ip", "10.0.0.1")])
        self.assertEqual(classes("10.0.0.1/24"), [("ip", "10.0.0.1/24")])
        self.assertEqual(classes("0011.2233.4455"), [("mac", "0011.2233.4455")])
        self.assertEqual(classes("00:1a:2b:3c:4d:5e"), [("mac", "00:1a:2b:3c:4d:5e")])

    def test_a_mac_is_not_read_as_an_ipv6_address(self):
        # Both are hex separated by colons; the MAC has to win or every MAC goes the
        # wrong colour.
        self.assertEqual(classes("00:1a:2b:3c:4d:5e")[0][0], "mac")

    def test_ipv6(self):
        for address in ("2001:db8::1", "2001:0db8:85a3:0000:0000:8a2e:0370:7334",
                        "fe80::1%eth0".split("%")[0], "2001:db8::/32"):
            self.assertIn("ip", named(address), "%s was not read as an address" % address)

    def test_a_vlan(self):
        for text in ("Vlan10", "vlan 100", "VL20"):
            self.assertIn("vlan", named(text), text)


class TestEscaping(unittest.TestCase):
    """The device's own escape sequences."""

    def paint(self, data, colours=None):
        return Highlighter(colours or builtin().highlight).feed(data).decode()

    def test_nothing_is_ever_written_inside_an_escape_sequence(self):
        """A pattern that landed inside a sequence the device sent would change what that
        sequence does.  The stream is cut on its sequences first, so it cannot happen -
        this checks the property rather than the implementation."""
        # These contain the literal text of several patterns INSIDE escape sequences.
        for raw in (b"\x1b]0;up down 10.0.0.1\x07hello\n",
                    b"\x1b[38;5;10mup\x1b[0m\n",
                    b"\x1b]2;GigabitEthernet1/0/1\x07\n",
                    b"\x1b[?25lup\n"):
            out = self.paint(raw)
            for found in ESCAPE.finditer(raw.decode()):
                self.assertIn(found.group(), out,
                              "the device's %r did not come through whole" % found.group())

    def test_what_the_device_set_is_put_back_after_a_highlight(self):
        # A device that turns bold on for a block used to lose it at the first
        # highlighted word, because the highlight ended in a blanket reset.
        out = self.paint(b"\x1b[1mBOLD up still bold\x1b[0m plain\n")
        after = out.split("still bold")[0]
        self.assertIn("\x1b[1m", after.split("up")[-1], "the device's bold was not put back")

    def test_a_device_reset_puts_the_theme_s_text_colour_back(self):
        colours = dict(builtin().highlight)
        colours["text"] = (250, -1, "")                 # a theme that colours plain text
        out = Highlighter(colours).feed(b"\x1b[0mplain\n").decode()
        self.assertIn(sgr(250, -1, ""), out.split("plain")[0])

    def test_a_theme_that_asks_for_nothing_says_nothing(self):
        # text = the terminal's own colour with no attributes: there is no sequence to
        # emit, and emitting one anyway would override what the user set in PuTTY.
        self.assertEqual(sgr(-1, -1, ""), "")
        self.assertEqual(Highlighter(builtin().highlight).begin(), b"")

    def test_a_device_that_never_resets_does_not_grow_without_end(self):
        h = Highlighter(builtin().highlight)
        for _ in range(200):
            h.feed(b"\x1b[1mup\n")
        self.assertLessEqual(len(h.device), 256)


class TestLineBoundaries(unittest.TestCase):

    def setUp(self):
        self.h = Highlighter(builtin().highlight)

    def test_a_line_that_has_not_ended_is_held_back(self):
        self.assertEqual(self.h.feed(b"Gigabit"), b"")
        self.assertTrue(self.h.pending)

    def test_a_pattern_split_across_two_reads_is_still_matched(self):
        # The reason a line is held back at all: 65536-byte reads cut words in half.
        self.h.feed(b"GigabitEther")
        out = self.h.feed(b"net1/0/1 is up\n").decode()
        self.assertIn(sgr(*builtin().highlight["iface"]) + "GigabitEthernet1/0/1", out)

    def test_a_prompt_is_let_through_so_the_terminal_never_looks_stuck(self):
        # A prompt never ends in a newline.  run_session calls flush when nothing more
        # arrives, or you would be typing at an empty screen.
        self.h.feed(b"switch#")
        self.assertEqual(self.h.flush(), b"switch#")
        self.assertEqual(self.h.pending, b"")

    def test_output_that_is_not_utf8_is_passed_through_not_dropped(self):
        out = self.h.feed(b"up \xff\xfe bytes\n")
        self.assertIn(b"\xff\xfe", out)


class TestSwitchedOff(unittest.TestCase):

    def test_who_colours_the_stream(self):
        """Exactly one of them, or neither - never both.  Two colourisers on one stream
        write their escapes over each other."""
        from truffle.config import external_colouring, own_colouring

        class Cfg(object):
            def __init__(self, on, command):
                self.live = type("L", (), {"highlight": on})()
                self.highlight_command = command

        ours = Cfg(True, [])
        theirs = Cfg(True, ["ct"])
        off = Cfg(False, [])
        off_but_set = Cfg(False, ["ct"])
        self.assertEqual((own_colouring(ours), external_colouring(ours)), (True, False))
        self.assertEqual((own_colouring(theirs), external_colouring(theirs)), (False, True))
        self.assertEqual((own_colouring(off), external_colouring(off)), (False, False))
        self.assertEqual((own_colouring(off_but_set), external_colouring(off_but_set)), (False, False))

    def test_the_colours_come_from_the_theme(self):
        got = Highlighter(builtin().highlight)
        self.assertEqual(got.start["up"], sgr(*builtin().colours["ok"]))
        accent = builtin().colours["accent"]
        self.assertEqual(got.start["ip"], sgr(accent[0], accent[1], "b"))

    def test_what_you_look_for_in_ssh_output_is_bold(self):
        """An IP address, an interface and a warning are the things you scan output FOR,
        and the colouring was easy to miss without weight behind it (user, 2026-12-16).
        A MAC address stays plain on purpose: it is what you read past."""
        got = Highlighter(builtin().highlight)
        for role in ("ip", "iface", "warn", "up", "down"):
            self.assertIn("\x1b[1;", got.start[role], "%s should be bold" % role)
        self.assertNotIn("\x1b[1;", got.start["mac"], "a MAC address stays quiet")


if __name__ == "__main__":
    unittest.main()
