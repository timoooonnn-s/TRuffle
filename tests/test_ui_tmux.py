"""End-to-end: the real curses UI in a tmux pane, ssh = tests/fake_ssh.py.
Runs on a private tmux server (support.PrivateTmux) - never on yours.
Skipped when tmux is not installed."""

# This module waits on real processes - real tmux sessions, the real curses UI.  tests/run.py reads this.
SLOW = True
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from support import FAKE_SSH, LAUNCHER, PrivateTmux
from truffle.tmux import MAX_PANES, MOUSE_KEY

SESSION = "uitest-%d" % os.getpid()     # not truffle-*: TRuffle would count it as its own
TMUX = PrivateTmux()


def setUpModule():
    if shutil.which("tmux"):
        TMUX.start()


def tearDownModule():
    if shutil.which("tmux"):
        TMUX.stop()


def tmux(*args):
    return subprocess.run(["tmux"] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          check=False).stdout.decode("utf-8", "replace")


@unittest.skipUnless(shutil.which("tmux"), "tmux not installed")
class TmuxHarness(unittest.TestCase):
    """TRuffle in a tmux session, driven by keystrokes and read back off the screen.
    The helpers only - the tests are in UiSmokeTest, and a test class of its own (one
    with another CSV, say) inherits these without re-running them."""

    DATA = ("Name;IP;subnet;aliases;comment\n"
            "fake-good;10.99.0.1;lab;Good switch;pw secret\n"
            "fake-two;10.99.0.5;lab;Second good switch;pw secret\n"
            "fake-dead;10.99.0.3;lab;Dead switch;timeout\n"
            "slow-mac;10.99.0.6;lab;Dead, macOS wording;timeout\n"
            "hang-sw;10.99.0.4;lab;Hangs while connecting;\n"
            "sw10;192.0.2.10;ber;Core Berlin;\n")

    def setUp(self):
        # DATA is a class attribute so a subclass with its own devices gets ONE start.
        # BurstTest used to write its CSV after this and start again, which started and
        # threw away a whole TRuffle per test.
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(self.tmp, "data.csv"), "w") as f:
            f.write(self.DATA)
        self.start()

    # Everything these tests rely on is set here: the launcher is the real one, so it
    # reads the install folder's truffle.conf first, and whatever a developer or the
    # server has put in it must not decide how the test runs.  A key in `extra_conf` is
    # left out here - configparser refuses the same option twice in one file.
    CONF = (("data", "data.csv"), ("user", "timmy"), ("tmux", "yes"), ("session_log", "no"),
            ("charset", "unicode"), ("console_hosts", "*-*-ts?-*"), ("password_lifetime", "600"),
            ("log_keep_days", "180"), ("log_max_mb", "500"))

    def start(self, extra_conf=""):
        """(Re)start TRuffle in the test session, with extra lines for its config."""
        tmux("kill-session", "-t", SESSION)
        conf = os.path.join(self.tmp, "test.conf")
        given = set(line.split("=")[0].strip() for line in extra_conf.splitlines() if "=" in line)
        base = "".join("%s = %s\n" % (k, v) for k, v in self.CONF if k not in given)
        with open(conf, "w") as f:
            f.write("[truffle]\n%sssh_command = %s %s\n%s"
                    % (base, sys.executable, FAKE_SSH, extra_conf))
        cmd = "env HOME=%s XDG_CONFIG_HOME=%s TERM=xterm %s %s --config %s; echo EXITED; sleep 30" % (
            shlex.quote(self.tmp), shlex.quote(self.tmp), shlex.quote(sys.executable),
            shlex.quote(LAUNCHER), shlex.quote(conf))
        tmux("new-session", "-d", "-s", SESSION, "-x", "110", "-y", "30", cmd)
        self.wait_for("TRuffle")

    def tearDown(self):
        tmux("kill-session", "-t", SESSION)
        for name in self.our_sessions():
            tmux("kill-session", "-t", "=" + name)
        shutil.rmtree(self.tmp)

    def our_sessions(self):
        """The tmux sessions TRuffle itself started (truffle-HHMMSS)."""
        out = tmux("list-sessions", "-F", "#{session_name}")
        return [n for n in out.splitlines() if n.startswith("truffle-")]

    def wait_for_session(self, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            names = self.our_sessions()
            if names:
                return names[0]
            time.sleep(0.2)
        self.fail("TRuffle never started a tmux session:\n%s" % self.screen())

    def panes(self, session):
        out = tmux("list-panes", "-t", "=" + session, "-F", "#{pane_id}")
        return [p for p in out.splitlines() if p.startswith("%")]

    def sync(self, session):
        return tmux("show-window-options", "-v", "-t", "=" + session, "synchronize-panes").strip()

    def session_option(self, session, option):
        return tmux("show-options", "-v", "-t", "=%s:" % session, option).strip()

    def pane_showing(self, session, text, timeout=20):
        """The one pane of that session that shows text - the one that failed, say, while
        the others are busy logging in."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for pane in self.panes(session):
                if text in tmux("capture-pane", "-p", "-t", pane):
                    return pane
            time.sleep(0.2)
        self.fail("no pane of %s showed %r" % (session, text))

    def wait_until(self, what, get, want, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline and get() != want:
            time.sleep(0.2)
        self.assertEqual(get(), want, what)

    def wait_in_panes(self, session, text, timeout=15):
        """Wait until every pane of that session shows text."""
        deadline = time.time() + timeout
        seen = []
        while time.time() < deadline:
            ids = self.panes(session)
            seen = [tmux("capture-pane", "-p", "-t", p) for p in ids]
            if len(ids) >= 2 and all(text in s for s in seen):
                return
            time.sleep(0.2)
        self.fail("%r not in every pane of %s:\n%s" % (text, session, "\n--\n".join(seen)))

    def mark_two_and_ssh(self, password):
        """Mark the two good switches with Tab, then run ssh with that password."""
        self.keys("fake", literal=True)          # fake-good, fake-two, fake-dead
        self.keys("Tab")                         # marks fake-good, moves down
        self.keys("Tab")                         # marks fake-two
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys(password, literal=True)
        self.keys("Enter")

    def screen(self):
        return tmux("capture-pane", "-p", "-t", SESSION)

    def window_text(self):
        """The text inside the open dialog window, as one line: of every row, the part
        between its two frame borders.  Not the whole screen - the footer has a "\u2026" of
        its own when a key hint did not fit, and the tests that check a WINDOW for a cut
        sentence read that as their own.  Nor only the rows that START with the border:
        the selection marker and the search prompt sit to the left of it."""
        rows = []
        for line in self.screen().splitlines():
            _, border, rest = line.partition("\u2502")
            if border:
                rows.append(rest.rpartition("\u2502")[0] or rest)
        return " ".join(" ".join(rows).split())

    def keys(self, *keys, literal=False):
        tmux("send-keys", "-t", SESSION, *(["-l"] if literal else []), *keys)
        time.sleep(0.3)

    def quit_truffle(self):
        """Pick `exit` on the command bar and run it.

        Four Rights, not one Left: the bar used to wrap, so `exit` sat one keystroke left
        of the default `ssh`, and these tests quit by that shortcut - which is how it went
        unnoticed that a stray Left armed the quit for everyone else.  The bar clamps now,
        so this walks to the end the way a user would."""
        self.keys(*(["Right"] * 4), "Enter")

    def wait_for(self, text, timeout=8):
        """Wait until the TRuffle screen shows text.  The last look is the one the failure
        prints: a redraw that landed just past the deadline used to fail the test and then
        dump a screen with the text right there on it."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if text in self.screen():
                return
            time.sleep(0.1)
        screen = self.screen()
        if text not in screen:
            self.fail("%r not on screen:\n%s" % (text, screen))


class UiSmokeTest(TmuxHarness):
    """What the user does: search, mark, ssh, come back, and what the screen then says."""

    def test_search_ssh_and_back(self):
        self.keys("sw10", literal=True)
        self.assertNotIn("fake-good", self.screen())
        # ESC and a key in the same burst: search is cleared AND the key is kept
        self.keys("\x1bf", literal=True)
        self.wait_for("fake-good")
        self.assertNotIn("sw10", self.screen())             # the search is "f" now
        self.keys("C-u")
        self.keys("Enter")                       # ssh is the default command
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from fake-good")
        self.quit_truffle()
        self.wait_for("credentials forgotten")

    def test_an_address_not_in_the_list_connect_save_forget(self):
        """D55: typed in the search, connected with Enter, saved with ^N - only to your own
        list, and back after a restart - then forgotten in its ^N window (D56)."""
        self.keys("10.99.0.11", literal=True)
        self.wait_for("not in the list")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from 10.99.0.11")
        self.keys("C-n")
        self.wait_for("Save device")
        self.assertIn("your RADIUS login", self.screen())           # the default: like the list
        self.keys("lab-box", literal=True)
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        with open(os.path.join(self.tmp, "data.csv")) as f:
            self.assertNotIn("10.99.0.11", f.read())                # the shared list stays as it is
        self.start()
        self.keys("is:saved", literal=True)
        self.wait_for("lab-box")
        self.assertIn("ok", [line for line in self.screen().splitlines() if "lab-box" in line][0])
        self.keys("C-n")
        self.wait_for("^D forget")
        self.keys("C-d")
        self.wait_for("Forget saved device")
        self.keys("y")
        self.wait_for("Removed lab-box")

    def test_a_terminal_server_is_saved_without_a_login_choice(self):
        """D56: a name that matches console_hosts gets no Login line - the console window
        asks who logs in; a user@ in front is dropped with it."""
        self.keys("admin@ab-12-ts1-09.lab.example", literal=True)
        self.wait_for("manual login as admin")
        self.keys("C-n")
        self.wait_for("terminal server - the console window asks")    # the suggested name is one
        self.assertNotIn("ssh as the user below", self.screen())
        self.keys("BSpace", "BSpace", "BSpace", "BSpace")                # ab-12-ts: no terminal server
        self.wait_for("ssh as the user below")
        self.keys("1-09", literal=True)
        self.wait_for("terminal server - the console window asks")
        self.keys("Enter")
        self.wait_for("Saved ab-12-ts1-09 (ab-12-ts1-09.lab.example, your login)")

    def test_a_saved_device_with_the_local_account_alone_and_in_tmux(self):
        """D56: Login <local> - the switches' local account, asked once, logs in there
        instead of yours; marked next to a normal switch each pane gets its own login."""
        self.keys("10.99.0.12", literal=True)
        self.wait_for("not in the list")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box", literal=True)
        self.keys("Down", "Right")                      # radius -> local
        self.wait_for("the devices' local account")
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        self.keys("Enter")
        self.wait_for("Your devices set to local, and consoles that take it.")   # whole, not cut off
        self.assertIn("Forgotten 10 h after you typed it, or when you quit", self.screen())
        self.keys("labadmin", literal=True)
        self.keys("Tab")
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from lab-box")
        self.assertIn("local: labadmin", self.screen())
        self.keys("C-g")                                 # one row per login held, naming it
        self.wait_for("Forget the local account")
        self.assertIn("held  labadmin", self.screen())   # not yours: a local device asks for it alone
        self.assertNotIn("Forget all of them", self.screen())   # one login: nothing to pick between
        self.keys("Escape")
        self.keys("Tab")
        self.keys("C-u")
        self.keys("fake-good", literal=True)
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")                  # yours, for fake-good - the local account is kept
        self.assertIn("asked once per session", self.screen())
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-SW:1>")
        seen = [tmux("capture-pane", "-p", "-t", p) for p in self.panes(session)]
        self.assertEqual(sorted("as labadmin" in s for s in seen), [False, True])

    def test_each_login_held_is_forgotten_on_its_own(self):
        """User, 2026-12-08: one mistyped login cost you all of them.  Ctrl-G has a row per
        login held, keyed 1 2 3 and named by the account it logs in as - here your own and a
        device's local account side by side, and only the one you pick goes."""
        self.keys("10.99.0.12", literal=True)            # a device that takes the local account
        self.wait_for("not in the list")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box", literal=True)
        self.keys("Down", "Right")                       # radius -> local
        self.wait_for("the devices' local account")
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        self.keys("Enter")
        self.wait_for("Local account")
        self.keys("labadmin", literal=True)
        self.keys("Tab")
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from lab-box")
        self.keys("C-u")
        self.keys("fake-good", literal=True)             # and your own login, for a CSV device
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from fake-good")
        self.assertIn("local: labadmin", self.screen())  # both held, and the top bar says so
        self.keys("C-g")
        self.wait_for("Forget the RADIUS login")
        window = self.window_text()
        self.assertIn("1 Forget the RADIUS login held", window)
        self.assertIn("2 Forget the local account held labadmin", window)
        self.assertIn("p Forget all of them", window)    # only worth a row when there are several
        self.keys("2", literal=True)                     # the mistyped one, and nothing else
        self.wait_until("the row for all of them stayed, so more than one is still held",
                        lambda: "Forget all of them" in self.window_text(), False)
        window = self.window_text()
        self.assertIn("Forget the RADIUS login", window)   # yours untouched
        self.assertNotIn("local account", window)
        self.keys("Escape")
        self.wait_for("Local account forgotten (you asked)")
        self.assertNotIn("local: labadmin", self.screen())

    def test_user_at_an_address_is_a_manual_login_saved_and_changed(self):
        """D56: labadmin@ - ssh as labadmin, you type the password at the switch, TRuffle
        asks and keeps nothing; saved with that user, then changed in its ^N window."""
        self.keys("labadmin@10.99.0.13", literal=True)
        self.wait_for("manual login as labadmin")
        self.keys("Enter")
        self.wait_for("labadmin@10.99.0.13's password:")       # ssh's own prompt
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from labadmin@10.99.0.13")
        self.keys("C-n")
        self.wait_for("Save device")
        self.assertIn("ssh as the user below", self.screen())
        self.assertIn("labadmin", self.screen())
        self.keys("lab-box", literal=True)
        self.keys("Enter")
        self.wait_for("Saved lab-box (10.99.0.13, manual as labadmin)")
        self.keys("C-n")
        self.wait_for("^D forget")
        self.keys("Down", "Left", "Left")                 # manual -> local -> radius
        self.wait_for("your RADIUS login, like")
        self.keys("Enter")
        self.wait_for("Changed lab-box (10.99.0.13, your login)")
        with open(os.path.join(self.tmp, ".local", "state", "truffle", "saved")) as f:
            self.assertEqual(f.read(), "10.99.0.13\tlab-box\tradius\n")

    def test_terminal_server_console_and_the_log_paths(self):
        """A terminal server row: line dialog, both logins typed, Ctrl-Q back after the
        logout, and the session log's path in Ctrl-G f and on exit."""
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("ab-12-ts1-01;10.99.0.9;lab;Terminal server;\n")
        self.start("session_log = yes\n")
        self.keys("ts1", literal=True)
        self.keys("Enter")
        self.wait_for("Device login")
        self.assertIn("your RADIUS login", self.screen())       # the terminal server's login: radius by default
        self.keys("1", literal=True)
        self.wait_for("timmy:7001")
        self.keys("Enter")
        self.wait_for("Username")
        self.assertIn("For the terminal server", self.screen())  # the login window says what it is for
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-CON:1>", timeout=15)
        self.assertIn("terminal server: your RADIUS login", self.screen())
        self.assertNotIn("you typed: timmy", self.screen())
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("goes back to TRuffle")
        self.keys("C-q")
        self.wait_for("Console closed: ab-12-ts1-01 line 1")
        self.assertIn("ab-12-ts1-01_line_1.log", self.screen())
        self.keys("Enter")                               # remembered: line 1, radius
        self.wait_for("timmy:7001")
        self.keys("Escape")
        self.keys("C-g")
        self.wait_for("Log files of this session")
        self.keys("f", literal=True)
        self.wait_for("_ab-12-ts1-01_line_1.log")
        self.assertIn(os.path.join(self.tmp, ".local", "state", "truffle", "logs") + os.sep, self.screen())
        self.keys("Escape")
        self.keys("Escape")
        self.quit_truffle()
        self.wait_for("Log files written while TRuffle was open")
        self.assertIn("_ab-12-ts1-01_line_1.log", self.screen().replace("\n", ""))   # the shell wraps it

    def test_a_lab_terminal_server_with_its_own_local_account(self):
        """D54: Terminal server <local> - its local account (labts:7001) logs in at the
        terminal server, your RADIUS login at the switch behind it; remembered."""
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("ab-12-ts1-01;10.99.0.9;lab;Terminal server;\n")
        self.start()
        self.keys("ts1", literal=True)
        self.keys("Enter")
        self.wait_for("Device login")
        self.keys("1", literal=True)
        self.keys("Down", "Right")                       # the terminal server's login: radius -> local
        self.wait_for("its local account")
        self.keys("Enter")
        self.wait_for("terminal server ab-12-ts1-01")    # the local account window, for the server
        self.keys("C-u")
        self.keys("labts", literal=True)
        self.keys("Tab")
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("your RADIUS login")               # then yours, for the switch
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-CON:1>", timeout=15)
        self.assertIn("terminal server: its local account", self.screen())
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("goes back to TRuffle")
        self.keys("C-q")
        self.wait_for("Console closed: ab-12-ts1-01 line 1")
        self.assertIn("ts local: labts", self.screen())
        self.keys("Enter")                               # remembered: line 1, local at the server
        self.wait_for("labts:7001")

    def test_a_lab_with_local_accounts_only_never_asks_for_yours(self):
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("ab-12-ts1-01;10.99.0.9;lab;Terminal server;\n")
        self.start()
        self.keys("ts1", literal=True)
        self.keys("Enter")
        self.wait_for("Device login")
        self.keys("3", literal=True)
        self.keys("Right")                               # on the line: the switch login, radius -> local
        self.keys("Down", "Right")                       # the terminal server: radius -> local
        self.wait_for("its local account")
        self.keys("Enter")
        self.wait_for("terminal server ab-12-ts1-01")
        self.keys("C-u")
        self.keys("labts", literal=True)
        self.keys("Tab")
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("device behind ab-12-ts1-01")
        self.keys("C-u")
        self.keys("admin", literal=True)
        self.keys("Tab")
        self.keys("local123", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-CON:1>", timeout=15)
        self.assertNotIn("Login incorrect", self.screen())

    def test_the_screen_follows_a_resize_also_after_an_ssh_session(self):
        """Ruffy's bug: after the first ssh session, TRuffle stopped following the
        window size (the SIGWINCH handler ncurses relies on was gone)."""
        def width():
            return len(self.screen().splitlines()[1].rstrip())         # the rule under the top bar
        self.keys("good", literal=True)
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("FAKE-SW:1>")
        self.keys("exit", literal=True)
        self.keys("Enter")
        self.wait_for("Disconnected from fake-good")
        for cols, rows in ((140, 36), (90, 24)):
            tmux("resize-window", "-t", SESSION, "-x", str(cols), "-y", str(rows))
            deadline = time.time() + 5
            while width() != cols and time.time() < deadline:
                time.sleep(0.1)
            self.assertEqual(width(), cols, self.screen())

    def test_a_ping_on_one_device_goes_into_its_column_and_is_kept(self):
        """ping on one device opens no window any more (review 2026-12-06): it fills the
        PING column and says the outcome in a word.  The result survives a hang-up (D48)."""
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("loop;127.0.0.1;lab;Answers ping;\n")
        self.start()
        self.keys("loop", literal=True)
        self.keys("Right")                               # ping
        self.keys("Enter")
        self.wait_for("Ping loop: up", timeout=10)
        self.assertNotIn("bytes from", self.screen())    # no live ping window
        tmux("kill-session", "-t", SESSION)              # the hang-up
        status = os.path.join(self.tmp, ".local", "state", "truffle", "status")
        deadline, saved = time.time() + 5, ""
        while "127.0.0.1\tping\tup" not in saved and time.time() < deadline:
            time.sleep(0.2)
            if os.path.exists(status):
                with open(status) as f:            # a `with`: the loop leaked a handle per turn
                    saved = f.read()
        self.assertIn("127.0.0.1\tping\tup", saved)
        self.start()
        self.keys("ping:up", literal=True)
        self.wait_for("1/7 devices")

    def test_mark_all_and_the_esc_hint(self):
        """Ctrl-A marks the whole view (again: unmarks it), and the footer says what the
        next ESC does."""
        self.keys("fake", literal=True)                  # fake-good, fake-two, fake-dead
        self.wait_for("ESC clear search")
        self.keys("C-a")
        self.wait_for("Marked the 3 devices")
        self.keys("C-a")
        self.wait_for("Unmarked the 3 devices")
        self.keys("C-a")
        self.keys("C-u")
        self.wait_for("ESC clear 3 marks", timeout=12)
        self.keys("Escape")
        self.wait_for("Marks cleared")

    def test_mark_all_leaves_out_the_typed_address_row(self):
        """^A marked the typed row too, which Tab refuses (D55) and neither ssh nor ping
        can use: the top bar and the ESC hint then counted one mark more than there were."""
        self.keys("192.0.2.1", literal=True)             # not in the list; sw10 is 192.0.2.10
        self.wait_for("not in the list")
        self.keys("C-a")
        self.wait_for("1 marked")
        self.assertIn("Marked the 1 device of this view", self.screen())
        self.keys("C-u")
        self.keys("is:marked", literal=True)
        self.wait_for("sw10")
        self.assertNotIn("192.0.2.1 ", self.screen())

    def test_more_marks_than_panes_leaves_the_rest_marked(self):
        """9 panes at most: the devices that did not get one were reported as NOT opened
        and had their marks cleared in the same breath, so the rest could not simply be
        opened with the next Enter."""
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            for i in range(11):
                f.write("cap-%02d;10.97.0.%d;lab;Capped;\n" % (i, i + 1))
        self.start()
        self.keys("cap-", literal=True)
        self.keys("C-a")
        self.wait_for("Marked the 11 devices")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        deadline = time.time() + 20
        while len(self.panes(session)) < MAX_PANES and time.time() < deadline:
            time.sleep(0.2)
        self.assertEqual(len(self.panes(session)), MAX_PANES)
        self.wait_for("2 marked", timeout=20)            # the two that did not get a pane
        self.assertNotIn("11 marked", self.screen())

    def test_a_long_device_name_stays_inside_the_window(self):
        """A saved name may be 64 characters long, and the window title ran over the
        window's own corner and on across the screen (user, 2026-11-17)."""
        self.keys("10.99.0.12", literal=True)
        self.wait_for("not in the list")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box-in-the-second-rack-of-row-twelve-berlin-and-further", literal=True)
        self.keys("Down", "Right")                       # radius -> local
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        self.keys("Enter")                               # connect: the local account window opens
        self.wait_for("Local account")
        title = next(line for line in self.screen().splitlines() if "Local account" in line)
        # the name is cut, it says so, and the window's own top-right corner is still there
        self.assertIn("\u2026\u256e", title)

    def test_the_settings_window_shows_the_end_of_the_log_path(self):
        """Ctrl-G cut the session log's directory from the right - "on  /var/folders/4n/
        7ktpb9t\u2026", which says nothing about where the logs are (2026-11-18).  The window
        is as wide as its rows need now, and a path that still does not fit keeps its END."""
        deep = os.path.join(self.tmp, "srv", "netops", "shared", "truffle", "sessions", "by-user", "logs")
        self.start("session_log = yes\nlog_dir = %s\n" % deep)
        self.keys("C-g")
        self.wait_for("Session log")
        row = next(line for line in self.screen().splitlines() if "Session log" in line)
        self.assertIn("by-user/logs", row, self.screen())       # the end of it, whatever the width
        self.assertTrue(row.rstrip().endswith("\u2502"), row)    # and inside the window frame
        # at 46 columns the window used to be 56 wide - its right border was off the screen
        tmux("resize-window", "-t", SESSION, "-x", "46", "-y", "20")
        try:
            self.wait_for("Session log")
            rows = [line for line in self.screen().splitlines() if line.lstrip().startswith("\u2502")]
            self.assertGreaterEqual(len(rows), 6, self.screen())
            for line in rows:
                self.assertGreaterEqual(line.count("\u2502"), 2, "%r\n%s" % (line, self.screen()))
            row = next(line for line in self.screen().splitlines() if "Session log" in line)
            self.assertIn("/logs", row, self.screen())          # still says where the logs are
        finally:
            tmux("resize-window", "-t", SESSION, "-x", "110", "-y", "30")

    def test_the_local_account_line_wraps_instead_of_being_cut(self):
        """On a 64-column terminal the save window cut its Login sentence: the user read
        "the devices\u2019 local account, asked once" and the rest was gone (2026-11-18).
        The window wraps the sentence and grows a row for it."""
        tmux("resize-window", "-t", SESSION, "-x", "64", "-y", "24")
        try:
            self.keys("10.99.0.77", literal=True)
            self.wait_for("not in the list")
            self.keys("C-n")
            self.wait_for("Save device")
            self.keys("Down", "Right")                   # radius -> local
            self.wait_for("local")
            inside = self.window_text()
            self.assertIn("the devices' local account, asked once and kept", inside, self.screen())
            self.assertNotIn("\u2026", inside, self.screen())      # nothing was cut
        finally:
            tmux("resize-window", "-t", SESSION, "-x", "110", "-y", "30")

    def test_the_console_window_wraps_its_two_login_lines(self):
        """The console window cut both login sentences on any terminal under 80 columns
        (the hints start at column 21 of the window).  At 56 they take two rows each and
        the window grows for them."""
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("ab-12-ts1-01;10.99.0.9;lab;Terminal server;\n")
        self.start()
        tmux("resize-window", "-t", SESSION, "-x", "56", "-y", "26")
        try:
            self.keys("ts1", literal=True)           # the name itself is cut in the table here
            self.keys("Enter")
            self.wait_for("Terminal server")
            self.keys("12", literal=True)
            self.keys("Down", "Right")                   # terminal server: radius -> local
            self.keys("Down", "Right")                   # device login: radius -> local
            self.wait_for("Device login")
            inside = self.window_text()
            self.assertIn("its local account \u00b7 asked once and kept", inside, self.screen())
            self.assertIn("its local account, asked once and kept", inside, self.screen())
            self.assertNotIn("\u2026", inside, self.screen())
        finally:
            tmux("resize-window", "-t", SESSION, "-x", "110", "-y", "30")

    def test_a_window_stays_inside_its_frame_on_a_narrow_screen(self):
        """At 46 columns the key row ("Enter save  Tab next  ←→ login  ESC cancel") ran
        straight through the right border and out across the screen (user: "the
        scalability fails").  Every row of a window has both of its borders."""
        tmux("resize-window", "-t", SESSION, "-x", "46", "-y", "20")
        try:
            self.keys("10.99.0.21", literal=True)
            self.wait_for("not in the list")
            self.keys("C-n")
            self.wait_for("Save device")
            rows = [line for line in self.screen().splitlines() if line.lstrip().startswith("\u2502")]
            self.assertGreaterEqual(len(rows), 8, self.screen())
            for row in rows:
                self.assertGreaterEqual(row.count("\u2502"), 2, "%r\n%s" % (row, self.screen()))
            self.assertIn("ESC cancel", self.screen())       # the way out is never the one dropped
        finally:
            tmux("resize-window", "-t", SESSION, "-x", "110", "-y", "30")

    def test_pinging_hundreds_asks_first(self):
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            for i in range(210):
                f.write("bulk-%03d;10.98.%d.%d;lab;;\n" % (i, i // 200, i % 200 + 1))
        self.start()
        self.keys("bulk", literal=True)
        self.keys("C-a")
        self.wait_for("Marked the 210 devices")
        self.keys("Right")                               # ping
        self.keys("Enter")
        self.wait_for("Ping 210 devices at once?")
        self.keys("n", literal=True)
        self.wait_for("Ping not started")

    def add_terminal_server(self):
        with open(os.path.join(self.tmp, "data.csv"), "a") as f:
            f.write("ab-12-ts1-01;10.99.0.9;lab;Terminal server;\n")
        self.start()

    def test_several_lines_of_one_terminal_server_open_console_panes(self):
        """D51: "1 4" in the line window opens one tmux pane per line, both logged in at
        the switch behind them - and Ctrl-K warns loudly that consoles stay logged in."""
        self.add_terminal_server()
        self.keys("ts1", literal=True)
        self.keys("Enter")
        self.wait_for("Device login")
        self.keys("1 4", literal=True)
        self.wait_for("2 tmux panes")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-CON:1>", timeout=20)
        titles = tmux("list-panes", "-t", "=" + session, "-F", "#{pane_title}")
        time.sleep(1)                                    # sync would have come by now
        self.assertEqual(self.sync(session), "off", "console panes must never go sync")
        self.assertIn("ab-12-ts1-01 line 1", titles)
        self.assertIn("ab-12-ts1-01 line 4", titles)
        self.keys("C-k")
        self.wait_for("2 CONSOLES")
        self.assertIn("does NOT log you out", self.screen())
        self.keys("y", literal=True)
        self.wait_for("Closed 1 tmux session")
        self.keys("Enter")                               # remembered: lines 1 4
        self.wait_for("2 tmux panes")

    def test_console_panes_on_a_lab_terminal_server(self):
        """D54 in tmux: two lines of a terminal server that takes its local account - both
        panes log in as labts:70NN, the switches behind them with your login."""
        self.add_terminal_server()
        self.keys("ts1", literal=True)
        self.keys("Enter")
        self.wait_for("Device login")
        self.keys("1 4", literal=True)
        self.keys("Down", "Right")
        self.wait_for("its local account")
        self.keys("Enter")
        self.wait_for("terminal server")
        self.keys("C-u")
        self.keys("labts", literal=True)
        self.keys("Tab")
        self.keys("lab123", literal=True)
        self.keys("Enter")
        self.wait_for("your RADIUS login")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-CON:1>", timeout=20)
        seen = [tmux("capture-pane", "-p", "-t", p) for p in self.panes(session)]
        self.assertTrue(all("its local account" in s for s in seen), seen)

    def test_marked_devices_and_a_terminal_server_share_one_session(self):
        """D51: a marked switch gets an ssh pane, the marked terminal server's line a
        console pane - here with the switch's local account, which travels to the
        console pane only."""
        self.add_terminal_server()
        self.keys("fake-good", literal=True)
        self.keys("Tab")
        self.keys("C-u")
        self.keys("ts1", literal=True)
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Device login")
        self.keys("3", literal=True)
        self.keys("Right")                               # radius -> local
        self.wait_for("1 of them ssh")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("Local account")
        self.keys("C-u")
        self.keys("admin", literal=True)
        self.keys("Tab")
        self.keys("local123", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, ":1>", timeout=20)  # FAKE-SW:1> and FAKE-CON:1>
        seen = [tmux("capture-pane", "-p", "-t", p) for p in self.panes(session)]
        self.assertEqual(sorted("FAKE-CON" in s for s in seen), [False, True])
        self.assertFalse(any("Login incorrect" in s for s in seen))

    def test_two_marked_switches_share_one_login(self):
        """The whole handover, end to end: one password typed in TRuffle, two panes
        logged in by themselves, no password on any command line."""
        self.mark_two_and_ssh("secret")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-SW:1>")
        self.assertEqual(len(self.panes(session)), 2)
        self.wait_for("1 tmux", timeout=15)              # the top bar names the open session
        ps = subprocess.run(["ps", "-Ao", "args"], stdout=subprocess.PIPE).stdout.decode("utf-8", "replace")
        ours = [line for line in ps.splitlines() if " --pane " in line]
        self.assertTrue(ours, "no pane process found:\n%s" % ps[:2000])
        for line in ours:                      # only the one-time ticket may be visible
            self.assertNotIn("secret", line, "the password reached a command line: %s" % line)

    def test_panes_go_sync_once_all_of_them_are_logged_in(self):
        """Review 2026-12-06: synchronized panes on by default - but only once every pane
        is in, or what you type would go into the others' password prompts."""
        self.mark_two_and_ssh("secret")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-SW:1>")
        self.wait_until("sync never came on", lambda: self.sync(session), "on")
        # (send-keys bypasses sync - only a real client's typing is mirrored - so the
        # mirroring itself is tmux's job and not tested here.)  The status bar says it:
        pane = self.panes(session)[0]
        self.assertIn("SYNC", tmux("display-message", "-p", "-t", pane, "#{T:status-right}"))
        self.assertIn("synchronize-panes", tmux("list-keys", "-T", "prefix", "S"))     # Ctrl-b S toggles

    def test_the_mouse_is_on_in_our_sessions_and_toggles(self):
        """The wheel scrolls a pane's history without anyone's tmux.conf (user,
        2026-12-15).  Only in TRuffle's own sessions - `mouse` is a session option - and
        Ctrl-b m is there to drop it for a Shift-free selection."""
        before = tmux("show-options", "-gv", "mouse").strip()         # your own tmux
        self.mark_two_and_ssh("secret")
        session = self.wait_for_session()
        self.wait_until("the mouse is on in our session", lambda: self.session_option(session, "mouse"), "on")
        self.assertIn("mouse", tmux("list-keys", "-T", "prefix", MOUSE_KEY))
        self.assertIn("= mouse (Shift selects)", self.session_option(session, "status-right"))
        # What that key runs, not the key itself: a prefix key is handled by an ATTACHED
        # client and this harness has none, so the binding's own command is what is tried -
        # `mouse` with no value, which is what makes it a toggle and not a switch-on.
        tmux("set-option", "-t", "=%s:" % session, "mouse")
        self.assertEqual(self.session_option(session, "mouse"), "off")
        self.assertEqual(tmux("show-options", "-gv", "mouse").strip(), before,
                         "your own tmux must keep the mouse setting it had")

    def test_sync_comes_on_once_the_pane_that_failed_is_closed(self):
        """A pane that did not get in holds sync off - what you typed would go into its
        prompt.  It used to hold it off FOR GOOD, though: you closed it and the panes that
        DID get in stayed unsynchronized (user, 2026-12-08).  It says it is done on its
        way out now, while tmux still counts it, so the last one in turns sync on."""
        self.keys("fake-good", literal=True)
        self.keys("Tab")
        self.keys("C-u")
        self.keys("fake-dead", literal=True)             # never answers: the pane gives up
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        failed = self.pane_showing(session, "Press any key")
        self.assertEqual(self.sync(session), "off")      # one pane is not in: nothing is mirrored
        tmux("send-keys", "-t", failed, "q")             # close it, as you would at 3 a.m.
        self.wait_until("sync stayed off after the failed pane went",
                        lambda: self.sync(session), "on")
        self.assertEqual(len(self.panes(session)), 1)    # only the one that got in is left

    def test_a_pane_waiting_for_a_typed_password_keeps_sync_off(self):
        """User, 2026-12-10, twice: two switches, one would not take the login, so the
        password was typed BY HAND - and went into both panes, the live device included,
        while the other was still not logged in.  A pane whose password you have to type
        is the one case where sync must not be on, so it is held to ssh's own prompt."""
        self.keys("labadmin@10.99.0.13", literal=True)   # no password held for it: you type it
        self.wait_for("manual login as labadmin")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box", literal=True)
        self.keys("Enter")
        self.wait_for("Saved lab-box (10.99.0.13, manual as labadmin)")
        self.keys("C-u")
        self.keys("fake-good", literal=True)
        self.keys("Tab")
        self.keys("C-u")
        self.keys("lab-box", literal=True)
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")                        # yours, for fake-good alone
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        waiting = self.pane_showing(session, "labadmin@10.99.0.13's password:")
        self.pane_showing(session, "FAKE-SW:1>")         # the other one IS in, and alone in it
        deadline = time.time() + 3                       # it must not come on a moment later
        while time.time() < deadline:
            self.assertEqual(self.sync(session), "off",
                             "sync came on while a pane was waiting for a typed password")
            time.sleep(0.2)
        tmux("send-keys", "-t", waiting, "-l", "lab123")   # only that pane, as you would
        tmux("send-keys", "-t", waiting, "Enter")
        self.wait_until("sync never came on once both panes were in",
                        lambda: self.sync(session), "on", timeout=15)

    def test_a_refused_pane_keeps_sync_off_while_it_waits_for_a_key(self):
        """User, 2026-12-10: the switch REFUSED the login, so that pane was done - and
        counted as in, which turned sync on while it still sat at "press any key".  The
        password typed by hand next went into the live device as well.  A pane that did
        not get in counts as in only on its way OUT."""
        self.keys("10.99.0.12", literal=True)
        self.wait_for("not in the list")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box", literal=True)
        self.keys("Down", "Right")                       # radius -> local account
        self.wait_for("the devices' local account")
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        self.keys("C-u")
        self.keys("fake-good", literal=True)
        self.keys("Tab")
        self.keys("C-u")
        self.keys("lab-box", literal=True)
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")                        # yours, for fake-good
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("Local account")                   # lab-box: wrong on purpose
        self.keys("labadmin", literal=True)
        self.keys("Tab")
        self.keys("nottheone", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        refused = self.pane_showing(session, "Press any key")
        self.pane_showing(session, "FAKE-SW:1>")         # the other one is in, and alone in it
        deadline = time.time() + 3
        while time.time() < deadline:
            self.assertEqual(self.sync(session), "off",
                             "sync came on while a refused pane waited at its prompt")
            time.sleep(0.2)
        tmux("send-keys", "-t", refused, "q")            # close it: now sync is safe
        self.wait_until("sync stayed off after the refused pane went",
                        lambda: self.sync(session), "on")

    def test_the_reattach_key_arrives_at_all(self):
        """^T, which had no test of its own until the key audit of 2026-12-16.

        It is worth one: `^T` is VSTATUS on BSD and macOS, an IEXTEN special of exactly
        the kind the tty DOES swallow in cbreak - `^O` (VDISCARD) and `^V` (VLNEXT) never
        reach curses at all, which is why no shortcut may use them.  A bare openpty()
        says `^T` survives, but the kernel's status handling hangs off a controlling
        terminal and a foreground process group, which such a pty has neither of; a real
        tmux pane has both.  With no session open ^T only prints, so this proves the key
        arrived without touching anything.
        """
        self.wait_for("^E yours")                        # the screen is up
        self.keys("C-t")
        self.wait_for("No open tmux session")

    def test_a_saved_group_opens_its_devices_again(self):
        """Review 2026-12-06: ^E saves the marked devices as a group; ^E without marks
        lists what you saved (2026-12-08: else nobody finds it), Enter there brings one
        back and Enter again opens them all in tmux - without marking them."""
        self.wait_for("^E yours")                        # always in the footer
        self.keys("fake", literal=True)
        self.keys("Tab")
        self.keys("Tab")
        self.wait_for("2 marked")
        self.wait_for("^E save group")
        self.keys("C-e")
        self.wait_for("Save group")
        self.keys("pair", literal=True)
        self.keys("Enter")
        self.wait_for("Saved group @pair: 2 devices")
        self.keys("C-u")
        self.keys("Escape")                              # the marks go
        self.keys("Escape")
        self.keys("C-e")
        self.wait_for("1 group")
        self.wait_for("@pair")
        self.keys("Enter")
        self.wait_for("2/6 devices")
        self.assertNotIn("marked", self.screen().splitlines()[0])
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-SW:1>")
        titles = tmux("list-panes", "-t", "=" + session, "-F", "#{pane_title}")
        self.assertIn("fake-good", titles)
        self.assertIn("fake-two", titles)

    def save_group(self, name, *devices):
        """Mark those devices and save them as a group, then clear the search and marks."""
        for i, device in enumerate(devices):
            if i:
                self.keys("C-u")
            self.keys(device, literal=True)
            self.keys("Tab")
        self.wait_for("%d marked" % len(devices))
        self.keys("C-e")
        self.wait_for("Save group")
        self.keys(name, literal=True)
        self.keys("Enter")
        self.wait_for("Saved group @%s: %d devices" % (name, len(devices)))
        self.keys("C-u")
        self.keys("Escape")
        self.wait_for("Marks cleared")

    def test_the_search_finds_your_groups_and_opens_one(self):
        """User, 2026-12-10: a group was findable only by typing its name in full, and
        what you then saw were its DEVICES - so two groups holding the same switches could
        not be told apart, let alone opened as a group.  "@" lists them all, part of a name
        finds them, each row names its devices, and Enter on the row opens that group."""
        self.save_group("labor", "fake-good", "fake-two")
        self.save_group("labor-core", "fake-good", "fake-dead")   # shares a switch with it
        self.keys("@", literal=True)
        self.wait_for("@labor-core")
        screen = self.screen()
        self.assertIn("fake-good, fake-two", screen)       # which devices are in which group
        self.assertIn("fake-good, fake-dead", screen)
        self.assertIn("2 groups", screen)
        self.assertIn("0/6 devices", screen)               # "@" is the groups: no device is one
        self.keys("C-u")
        self.keys("lab", literal=True)                     # part of the name finds them too
        self.wait_for("@labor")
        self.assertIn("2 groups", self.screen())
        self.keys("C-u")
        self.keys("@labor-", literal=True)                 # down to the one that is meant
        self.wait_for("1 group")
        self.keys("Enter")                                 # one Enter on the row: the group
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.pane_showing(session, "FAKE-SW:1>")
        titles = tmux("list-panes", "-t", "=" + session, "-F", "#{pane_title}")
        self.assertIn("fake-good", titles)
        self.assertIn("fake-dead", titles)                 # labor-core, not labor
        self.assertNotIn("fake-two", titles)

    def test_a_group_row_is_not_a_device(self):
        """It has no address, so nothing that needs one may take it: Tab and ^A leave it
        alone, ^N is for devices, and the device count does not count it."""
        self.save_group("labor", "fake-good", "fake-two")
        self.keys("@", literal=True)
        self.wait_for("@labor")
        self.keys("Tab")
        self.wait_for("@labor is a group, not a device")
        self.assertIn("0/6 devices", self.screen())        # the Tab marked nothing
        self.keys("C-n")
        self.wait_for("^N is for a device")
        self.keys("C-a")
        self.wait_for("Nothing to mark - the search shows no device")

    def test_the_saved_list_finds_your_own_devices_too(self):
        """User, 2026-12-08: what you saved has to be findable without knowing it is
        there.  ^N saved a device, and ^E is the one key that lists it - `is:saved` only
        worked if you remembered it."""
        self.keys("10.99.0.11", literal=True)
        self.wait_for("not in the list")
        self.keys("C-n")
        self.wait_for("Save device")
        self.keys("lab-box", literal=True)
        self.keys("Enter")
        self.wait_for("Saved lab-box")
        self.keys("C-u")
        self.keys("C-e")
        self.wait_for("1 device")
        self.wait_for("*lab-box")                        # the mark the device list uses
        self.wait_for("10.99.0.11")
        self.keys("Enter")                               # Enter puts it in the search
        self.wait_for("lab-box")
        self.keys("C-e")
        self.keys("DC")                                  # Del forgets it, same question as ^N ^D
        self.wait_for("Forget saved device")
        self.keys("y")
        self.wait_for("Nothing saved yet")

    def test_the_saved_list_explains_itself_and_deletes(self):
        """^E with nothing saved says how to save something; Del deletes one (asks)."""
        self.keys("C-e")
        self.wait_for("Nothing saved yet")
        self.keys("Escape")
        self.keys("fake", literal=True)
        self.keys("Tab")
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("C-e")
        self.wait_for("Save group")
        self.keys("pair", literal=True)
        self.keys("Enter")
        self.wait_for("Saved group @pair")
        self.keys("C-u")
        self.keys("Escape")
        self.keys("Escape")
        self.keys("C-e")
        self.wait_for("1 group")
        self.keys("DC")
        self.wait_for("Delete the group @pair?")
        self.keys("y", literal=True)
        self.wait_for("Nothing saved yet")
        self.keys("Escape")
        self.wait_for("Group @pair deleted")

    def test_marks_connect_even_when_the_search_shows_nothing(self):
        """With 2+ marks the selected row does not matter - not even when there is none.
        This used to say "No switch selected" while ping in the same state worked."""
        self.keys("fake", literal=True)
        self.keys("Tab")
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("C-u")
        self.keys("zzzz", literal=True)
        self.wait_for("No device matches")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_in_panes(self.wait_for_session(), "FAKE-SW:1>")

    def test_escape_closes_the_settings_window(self):
        """Reported by the user: Ctrl-G opens, ESC does not close it.

        Every other settings test flips a toggle FIRST and then waits for the message it
        prints - but `draw_window` paints the main screen behind the window as its
        backdrop, message and all, so that text is on the screen whether the window closed
        or not.  This presses nothing but ESC and looks for the window itself.
        """
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("Escape")
        deadline = time.time() + 6
        while time.time() < deadline:
            if "Settings" not in self.screen():
                return
            time.sleep(0.1)
        self.fail("ESC left the settings window open:\n%s" % self.screen())

    def test_the_session_log_can_be_switched_on_while_the_panes_run(self):
        """Logged in without a log, then Ctrl-G -> l: the show commands typed into the
        running panes from now on are on file - and the password never is."""
        self.mark_two_and_ssh("secret")
        session = self.wait_for_session()
        self.wait_in_panes(session, "FAKE-SW:1>")
        logs = os.path.join(self.tmp, ".local", "state", "truffle", "logs")
        self.assertFalse(os.path.isdir(logs) and os.listdir(logs), "nothing may be logged yet")
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("l")
        self.keys("Escape")
        self.wait_for("recording 2 running tmux panes")
        files = sorted(os.listdir(logs))
        self.assertEqual(len(files), 2, files)
        pane = self.panes(session)[0]
        tmux("send-keys", "-t", pane, "-l", "show vlan")
        tmux("send-keys", "-t", pane, "Enter")
        texts = self.wait_for_log(logs, "you typed: show vlan")
        for name in files:
            self.assertEqual(os.stat(os.path.join(logs, name)).st_mode & 0o777, 0o600)
        self.assertNotIn("secret", texts)
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("l")
        self.keys("Escape")
        self.wait_for("stopped recording 2 running tmux panes")
        tmux("send-keys", "-t", pane, "-l", "after the log")
        tmux("send-keys", "-t", pane, "Enter")
        deadline = time.time() + 10
        while "you typed: after the log" not in tmux("capture-pane", "-p", "-t", pane):
            self.assertLess(time.time(), deadline, "the pane never answered")
            time.sleep(0.2)
        time.sleep(1)                            # give a pipe that wrongly survived time to write
        self.assertNotIn("after the log", self.wait_for_log(logs, "show vlan"))

    def test_panes_started_with_the_log_on_are_recorded_from_the_login(self):
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("l")
        self.keys("Escape")
        self.mark_two_and_ssh("secret")
        self.wait_in_panes(self.wait_for_session(), "FAKE-SW:1>")
        logs = os.path.join(self.tmp, ".local", "state", "truffle", "logs")
        texts = self.wait_for_log(logs, "Extreme Networks Fabric Engine")
        self.assertEqual(len(os.listdir(logs)), 2)               # one per pane, not two each
        self.assertIn("password:", texts)                       # the prompt is there ...
        self.assertNotIn("secret", texts)                       # ... the password is not

    def test_switching_the_log_off_beats_truffle_conf(self):
        """truffle.conf says session_log = yes, Ctrl-G says off: new panes must not record.
        They used to re-read truffle.conf and record anyway."""
        self.start("session_log = yes\n")
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("l")
        self.keys("Escape")
        self.mark_two_and_ssh("secret")
        self.wait_in_panes(self.wait_for_session(), "FAKE-SW:1>")
        time.sleep(1)
        logs = os.path.join(self.tmp, ".local", "state", "truffle", "logs")
        self.assertFalse(os.path.isdir(logs) and os.listdir(logs), "panes recorded although the log is off")

    def test_a_log_that_cannot_be_written_says_so(self):
        """The error used to be overwritten by 'Session log on - recording 0 panes'."""
        blocked = os.path.join(self.tmp, "blocked")
        os.makedirs(blocked, mode=0o500)
        self.start("log_dir = %s\n" % blocked)
        self.mark_two_and_ssh("secret")
        self.wait_in_panes(self.wait_for_session(), "FAKE-SW:1>")
        self.keys("C-g")
        self.wait_for("Settings")
        self.keys("l")
        self.keys("Escape")
        self.wait_for("cannot write session log")
        os.chmod(blocked, 0o700)

    def wait_for_log(self, logs, text, timeout=10):
        deadline = time.time() + timeout
        while True:
            texts = ""
            for name in os.listdir(logs):
                with open(os.path.join(logs, name), encoding="utf-8", errors="replace") as f:
                    texts += f.read()
            if text in texts or time.time() > deadline:
                self.assertIn(text, texts)
                return texts
            time.sleep(0.2)

    def test_a_pane_login_failure_makes_truffle_forget_the_password(self):
        """A pane cannot answer over the socket (it is closed by then), so it reports a
        wrong password through the status directory - TRuffle must drop that password
        instead of spending it on switch after switch (TACACS+ lockout)."""
        self.mark_two_and_ssh("wrong-password")
        session = self.wait_for_session()
        self.wait_in_panes(session, "Login failed")
        # Either wording is correct: the wipe can land while TRuffle is still in
        # connect_many (then it is carried into that message) or later, from the poll.
        self.wait_for("you will be asked again", timeout=25)

    def test_ctrl_c_on_a_hanging_switch_is_recorded_as_failed(self):
        """D44, the field report: Ctrl-C on an unreachable switch put "ok" in the SSH
        column and the switch into is:recent."""
        self.keys("hang", literal=True)
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("Connecting to hang-sw")
        time.sleep(0.5)
        self.keys("C-c")
        self.wait_for("cancelled while connecting")
        self.assertIn("failed", self.screen())
        self.assertNotIn("Press any key", self.screen())    # you stopped it yourself: no extra key
        self.keys("C-u")
        self.keys("is:recent", literal=True)
        self.wait_for("No device matches")

    def test_closing_the_session_keeps_the_failures_of_its_panes(self):
        """D44: a pane recorded its result only after "Press any key", so Ctrl-K killed
        the failed panes before they had written anything."""
        self.keys("fake-dead", literal=True)
        self.keys("Tab")
        self.keys("C-u")
        self.keys("slow", literal=True)
        self.keys("Tab")
        self.wait_for("2 marked")
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        session = self.wait_for_session()
        self.wait_in_panes(session, "Press any key")
        self.keys("C-k")
        self.wait_for("Close tmux sessions")
        self.keys("y", literal=True)
        self.wait_for("Closed 1 tmux session")
        self.keys("C-u")
        self.keys("ssh:failed", literal=True)
        self.wait_for("2/6 devices")
        screen = self.screen()
        self.assertIn("fake-dead", screen)
        self.assertIn("slow-mac", screen)

    def test_a_refused_password_is_recorded_even_when_you_give_up(self):
        """D44 #6: a refused password, then ESC at the re-prompt, left the old SSH result."""
        self.keys("good", literal=True)
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("wrong", literal=True)
        self.keys("Enter")
        self.wait_for("Login failed for 'timmy'")
        self.keys("Escape")
        self.wait_for("ssh cancelled")
        self.keys("C-u")
        self.keys("ssh:failed", literal=True)
        self.wait_for("1/6 devices")
        self.assertIn("fake-good", self.screen())

    def test_failed_connection_pauses(self):
        """... and Ctrl-C there is a key like any other: it used to quit TRuffle."""
        self.keys("dead", literal=True)
        self.keys("Enter")
        self.wait_for("Username")
        self.keys("secret", literal=True)
        self.keys("Enter")
        self.wait_for("Press any key")
        self.keys("C-c")
        self.wait_for("(exit 255)")              # the reason is also shown in the status line


if __name__ == "__main__":
    unittest.main()
