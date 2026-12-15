"""Tests for the ssh session relay (run_session) against tests/fake_ssh.py.

A pseudo-terminal plays the user's terminal; a thread on its other side
waits for text and types like a user would.
"""

# This module waits on real processes - real pseudo-terminals.  tests/run.py reads this.
SLOW = True
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings

from support import FAKE_SSH
from truffle import connect, session
from truffle.console import ConsoleLogin
from truffle.terminal import Notes


HANGS = "10.99.0.4"            # fake_ssh: hangs while connecting until it is killed
STALLS = "10.99.0.20"          # fake_ssh: takes the password, then nothing comes back


class User(threading.Thread):
    """Waits for each expected text, then types the answer. Records everything shown."""

    def __init__(self, fd, script):
        threading.Thread.__init__(self)
        self.daemon = True
        self.fd, self.script = fd, script
        self.transcript, self.error, self.finished = "", None, False

    def _read(self, timeout):
        if select.select([self.fd], [], [], timeout)[0]:
            try:
                data = os.read(self.fd, 4096)
            except OSError:
                return False
            if not data:
                return False
            self.transcript += data.decode("utf-8", "replace")
        return True

    def run(self):
        pos = 0
        for expect, answer in self.script:
            deadline = time.time() + 10
            while expect not in self.transcript[pos:]:
                if time.time() > deadline or not self._read(0.1):
                    self.error = "timed out waiting for %r" % expect
                    return
            pos = self.transcript.index(expect, pos) + len(expect)
            time.sleep(0.05)
            os.write(self.fd, answer.encode())
        while not self.finished and self._read(0.1):
            pass                                  # keep draining so the child never blocks


class PtyTest(unittest.TestCase):

    def setUp(self):
        # forkpty() next to the helper thread is fine here (the child execs at once)
        warnings.filterwarnings("ignore", category=DeprecationWarning)
        self.home = tempfile.mkdtemp()
        self._home = os.environ.get("HOME")
        os.environ["HOME"] = self.home            # fake_ssh's known_hosts lives here
        self.master, self.slave = pty.openpty()

    def tearDown(self):
        os.environ["HOME"] = self._home
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(self.home)

    def session(self, host, password, script=(), one_try=True, typeahead=None, user="timmy", console=None,
                argv=None):
        """argv: the whole command as TRuffle builds it (ends in -- host); default: fake ssh."""
        if argv is None:
            argv = [sys.executable, FAKE_SSH, "-l", user] + (["-o", "NumberOfPasswordPrompts=1"] if one_try else [])
            argv += ["--", host]
        user = User(self.master, list(script))
        if typeahead:
            os.write(self.master, typeahead)
        user.start()
        result = session.run_session(argv, password, in_fd=self.slave, out_fd=self.slave, console=console)
        user.finished = True
        user.join(2)
        self.assertIsNone(user.error, user.transcript)
        return result, user.transcript


class TestHighlightedSession(PtyTest):
    """Colouring is applied to what reaches the TERMINAL only.  A log full of escape
    sequences is a log nobody can grep, and it would also mean our colours had become
    part of the record of what the device said."""

    class Log(object):
        """Stands in for the session log file.  EscapeStripper hands it bytes."""

        def __init__(self):
            self.data = b""

        def write(self, data):
            self.data += data if isinstance(data, bytes) else data.encode()

        @property
        def text(self):
            return self.data.decode("utf-8", "replace")

        def flush(self):
            pass

    def shown_and_logged(self, highlight):
        """(what the terminal got, what the log got).  Not named `run`: that is
        TestCase.run, and overriding it makes every test in the class vanish."""
        argv = [sys.executable, "-c", "print('GigabitEthernet1/0/1 is up')"]
        log = self.Log()
        drain = User(self.master, [])
        drain.start()
        session.run_session(argv, None, log, in_fd=self.slave, out_fd=self.slave,
                            highlight=highlight)
        drain.finished = True
        drain.join(2)
        return drain.transcript, log.text

    def test_the_terminal_gets_colour_and_the_log_stays_plain(self):
        from truffle.highlight import Highlighter, sgr
        from truffle.theme import builtin
        colours = builtin().highlight
        shown, logged = self.shown_and_logged(Highlighter(colours))
        self.assertIn(sgr(*colours["iface"]), shown)        # coloured on screen
        self.assertIn("GigabitEthernet1/0/1 is up", logged)
        self.assertNotIn("\x1b", logged)                    # ... and plain in the log

    def test_without_it_nothing_changes(self):
        shown, logged = self.shown_and_logged(None)
        self.assertIn("GigabitEthernet1/0/1 is up", shown)
        self.assertNotIn("\x1b[38;5;", shown)
        self.assertIn("GigabitEthernet1/0/1 is up", logged)


class SessionTest(PtyTest):

    def test_a_wrapper_from_the_config_in_quotes(self):
        """D52: `ssh_command = "ct ssh"` (Ruffy's wrapper) - the whole login, end to end,
        through the argv TRuffle builds from truffle.conf."""
        from support import args
        from truffle import config
        wrapper = os.path.join(self.home, "ct")
        with open(wrapper, "w") as f:
            f.write("#!/bin/sh\nexec \"$@\"\n")             # runs the command it is given, like ct
        os.chmod(wrapper, 0o755)
        conf = os.path.join(self.home, "t.conf")
        with open(conf, "w") as f:
            f.write('[truffle]\nssh_command = "%s %s %s"\n' % (wrapper, sys.executable, FAKE_SSH))
        cfg = config.load_config(args(config=conf))
        self.assertEqual(cfg.ssh_command, [wrapper, sys.executable, FAKE_SSH])
        argv = session.build_ssh_argv(cfg, "timmy", "10.99.0.1", inject_password=True)
        r, out = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "exit\r")], argv=argv)
        self.assertTrue(r.password_sent)
        self.assertTrue(r.started)
        self.assertFalse(r.failed)

    def relayed(self, host, user="timmy", one_try=True):
        """argv through a `ct` that runs ssh on a terminal of its own and relays it, the
        way `script`, `expect` or Python's pty.spawn do (D53): ours is raw at once."""
        wrapper = os.path.join(self.home, "ct")
        with open(wrapper, "w") as f:
            f.write("#!%s\nimport pty, sys\nsys.exit(pty.spawn(sys.argv[1:]) >> 8)\n" % sys.executable)
        os.chmod(wrapper, 0o755)
        argv = [wrapper, sys.executable, FAKE_SSH, "-l", user]
        return argv + (["-o", "NumberOfPasswordPrompts=1"] if one_try else []) + ["--", host]

    def test_a_wrapper_that_relays_ssh_gets_the_password(self):
        """D53, Ruffy's field report: through `ct ssh` the password was never typed - the
        wrapper made the terminal raw at once, which read as "session started"."""
        r, out = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "exit\r")], argv=self.relayed("10.99.0.1"))
        self.assertTrue(r.password_sent, r.events)
        self.assertTrue(r.started)
        self.assertFalse(r.failed)
        self.assertEqual(out.count("secret"), 0)

    def test_a_wrapper_that_relays_ssh_with_a_manual_login(self):
        """D56 through D53's wrapper, and the guard on D58: TRuffle holds no password, so
        you answer ssh's own prompt - and the switch's first line after that still has to
        count as the session starting.  Raw mode cannot say it here (the wrapper was raw
        from the start), and your typing must not break the detection either."""
        r, out = self.session("10.99.0.1", None, [("password: ", "secret\r"), ("FAKE-SW:1>", "exit\r")],
                              argv=self.relayed("10.99.0.1"), one_try=False)
        self.assertTrue(r.prompt_seen)
        self.assertFalse(r.password_sent)                  # you typed it, not TRuffle
        self.assertTrue(r.user_typed)
        self.assertTrue(r.started, r.events)
        self.assertFalse(r.failed)
        self.assertEqual(connect.attempt_outcome(r)[0], "ok")

    def test_a_wrapper_that_relays_ssh_and_a_wrong_password(self):
        r, _ = self.session("10.99.0.1", "wrong", argv=self.relayed("10.99.0.1"))
        self.assertTrue(r.password_sent)
        self.assertFalse(r.started)
        self.assertTrue(r.auth_failed)
        self.assertTrue(r.failed)

    def test_a_wrapper_that_relays_ssh_and_a_banner_ending_in_password(self):
        r, out = self.session("10.99.0.7", "secret", [("share your password:", "exit\r")],
                              argv=self.relayed("10.99.0.7"))
        self.assertTrue(r.started)
        self.assertFalse(r.auth_failed)
        self.assertFalse(r.failed)
        self.assertEqual(out.count("secret"), 0)

    def test_a_wrapper_that_relays_ssh_and_a_failed_connect(self):
        r, _ = self.session("10.99.0.3", "secret", argv=self.relayed("10.99.0.3"))
        self.assertFalse(r.started)
        self.assertTrue(r.failed)

    def test_plain_ssh_is_never_taken_for_a_relaying_wrapper(self):
        self.assertFalse(session.is_wrapper(["/usr/bin/ssh", "-l", "timmy", "--", "sw1"]))
        self.assertTrue(session.is_wrapper(["ct", "ssh", "-l", "timmy", "--", "sw1"]))

    def type_later(self, data, delay):
        """Type while ssh is still connecting (after run_session dropped the typeahead)."""
        timer = threading.Timer(delay, os.write, (self.master, data))
        timer.start()
        self.addCleanup(timer.cancel)

    def test_login_session_logout(self):
        r, out = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "show vlan\r"), ("you typed", "exit\r")])
        self.assertTrue(r.started)                         # ssh switched to raw mode: logged in
        self.assertTrue(r.password_sent)
        self.assertFalse(r.auth_failed)
        self.assertTrue(r.user_typed)
        self.assertEqual(r.exit_code, 255)                 # like many switches on logout ...
        self.assertFalse(r.failed)                         # ... but still a normal logout
        self.assertNotIn("secret", out)                    # the password is never echoed

    def test_wrong_password_one_try(self):
        r, out = self.session("10.99.0.1", "wrong")
        self.assertTrue(r.auth_failed)
        self.assertTrue(r.failed)

    def test_second_prompt_aborts_instead_of_retrying(self):
        r, out = self.session("10.99.0.1", "wrong", one_try=False)
        self.assertTrue(r.auth_failed)
        self.assertEqual(out.count("Permission denied, please try again."), 1)
        self.assertNotEqual(r.exit_code, 0)

    def test_permission_denied_inside_session_is_not_a_login_failure(self):
        r, _ = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "denied\r"), ("Permission denied", "exit\r")])
        self.assertFalse(r.auth_failed)
        self.assertFalse(r.failed)

    def test_later_password_prompt_is_not_answered(self):
        r, out = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "pwtest\r"), ("Enter password:", "manual\r"),
                                                      ("got", "exit\r")])
        self.assertIn("got 'manual'", out)
        self.assertNotIn("got 'secret'", out)

    def test_typeahead_is_dropped(self):
        r, _ = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "exit\r")], typeahead=b"\r\r")
        self.assertTrue(r.password_sent)
        self.assertFalse(r.auth_failed)

    def test_prompt_not_recognised_is_reported(self):
        """A stored password that never gets typed must be visible, not silent."""
        r, _ = self.session("10.99.0.1", "secret", [("FAKE-SW:1>", "exit\r")])
        self.assertFalse(r.prompt_missed)                  # normal case: the prompt was found
        result = session.SessionResult()
        result.wanted_password, result.password_sent, result.exit_code = True, False, 255
        result.started, result.typed_before_start = True, True     # typed it by hand, got in
        self.assertTrue(result.prompt_missed)
        result.password_sent = True                                 # TRuffle did type it
        self.assertFalse(result.prompt_missed)
        result.password_sent, result.started = False, False
        self.assertFalse(result.prompt_missed)                      # dead host: typing proves nothing

    def test_a_key_while_connecting_does_not_turn_a_failure_into_ok(self):
        """D44, the field report: Enter pressed while ssh waited for an unreachable switch
        made the attempt count as a session - and the SSH column said ok.  (macOS words the
        time-out "Operation timed out", which no failure pattern knew.)"""
        self.type_later(b"\r", 0.2)
        r, _ = self.session("10.99.0.6", "secret")
        self.assertTrue(r.user_typed)
        self.assertFalse(r.started)
        self.assertTrue(r.failed)
        self.assertFalse(r.prompt_missed)
        self.assertEqual(connect.attempt_outcome(r)[0], "failed")

    def test_a_banner_ending_in_password_does_not_end_the_session(self):
        """D45 review: after the login a banner line "...password:" read as a second
        password prompt - TRuffle killed the good session and wiped the password."""
        r, out = self.session("10.99.0.7", "secret", [("share your password:", "exit\r")])
        self.assertTrue(r.started)
        self.assertFalse(r.auth_failed)
        self.assertFalse(r.failed)
        self.assertEqual(out.count("secret"), 0)

    def test_typing_before_the_prompt_is_not_a_missed_prompt(self):
        """D45 review: Enter while connecting means TRuffle leaves the password to you
        (D3) - that is not "no password prompt recognised"."""
        self.type_later(b"\r", 0.2)                   # before the prompt (it comes at 0.6 s)
        r, _ = self.session("10.99.0.8", "secret", [("try again", ""), ("password: ", "secret\r"),
                                                    ("FAKE-SW:1>", "exit\r")], one_try=False)
        self.assertFalse(r.password_sent)
        self.assertTrue(r.started)
        self.assertTrue(r.prompt_seen)
        self.assertFalse(r.prompt_missed)

    def test_ctrl_c_while_connecting_is_a_failure(self):
        """D44: Ctrl-C on a hanging connect ended with exit 130 and last line '^C' - which
        no failure pattern matches, so it was recorded as ok on every platform."""
        self.type_later(b"\x03", 0.3)
        r, _ = self.session("10.99.0.4", "secret")
        self.assertEqual(r.exit_code, 130)
        self.assertTrue(r.cancelled)
        self.assertTrue(r.failed)
        state, reason = connect.attempt_outcome(r)
        self.assertEqual(state, "failed")
        self.assertIn("cancelled while connecting", reason)

    def test_ctrl_c_through_a_relaying_wrapper_is_a_failure(self):
        """The user's field report: Ctrl-C on a connect that is not going anywhere was
        recorded as ok.  Through a wrapper that relays ssh (D53) the wrapper, not ssh, is
        our child - and one that exits 0 after its ssh was interrupted made `failed` say
        no before anything else was asked."""
        self.type_later(b"\x03", 0.6)
        r, _ = self.session(HANGS, "secret", argv=self.relayed(HANGS))
        self.assertFalse(r.started)
        self.assertEqual((r.exit_code, r.signal), (0, None))      # the wrapper's own clean exit
        self.assertTrue(r.interrupt_typed)                        # what we DO know happened
        self.assertTrue(r.cancelled)
        self.assertTrue(r.failed, (r.exit_code, r.signal, r.events))
        state, reason = connect.attempt_outcome(r)
        self.assertEqual(state, "failed")
        self.assertIn("cancelled while connecting", reason)

    def test_ctrl_c_through_a_relaying_wrapper_without_a_password_is_a_failure(self):
        """The same with a manual login (D56): nothing is typed for you, so the session
        start can only come from the output - the wrapper's own lines are not it."""
        self.type_later(b"\x03", 0.6)
        r, _ = self.session(HANGS, None, argv=self.relayed(HANGS))
        self.assertFalse(r.started, r.events)        # raw mode alone is not a session here
        self.assertTrue(r.cancelled)
        self.assertTrue(r.failed, (r.exit_code, r.signal, r.events))
        state, reason = connect.attempt_outcome(r)
        self.assertEqual(state, "failed")
        self.assertIn("cancelled while connecting", reason)

    def test_ctrl_c_after_the_password_went_in_is_still_a_failure(self):
        """The switch's RADIUS server is away: TRuffle typed the password, nothing comes
        back, you press Ctrl-C.  A prompt WAS seen here, so only the interrupt itself says
        the output cannot be trusted any more - the echoed "^C" was read as the first line
        after the login (Ctrl-C and an Enter behind it, the way one presses them when
        nothing is happening: that is what completes the echoed line)."""
        self.type_later(b"\x03\r", 1.0)
        r, _ = self.session(STALLS, "secret", argv=self.relayed(STALLS))
        self.assertTrue(r.password_sent, r.events)
        self.assertTrue(r.prompt_seen)
        self.assertFalse(r.started, r.events)
        self.assertTrue(r.interrupt_typed)
        self.assertTrue(r.failed)
        self.assertIn("cancelled while connecting", connect.attempt_outcome(r)[1])

    def test_typing_into_a_connect_that_asked_nothing_is_no_session_start(self):
        """Your keystrokes come back as output.  Through a relaying wrapper a typed line
        was read as "a line after the login that is not ssh's" (D53) and made a connect
        that never answered look like a login."""
        self.type_later(b"hello\r", 0.6)
        self.type_later(b"\x03", 1.2)
        r, out = self.session(HANGS, None, argv=self.relayed(HANGS))
        self.assertIn("hello", out)                  # it was echoed back to us ...
        self.assertFalse(r.started, r.events)        # ... and proves nothing
        self.assertTrue(r.failed)

    def test_manual_login_logout_is_not_a_failure(self):
        """No stored password (or the prompt was missed): the user types it by hand, and
        the switch exits 255 on logout."""
        r, _ = self.session("10.99.0.1", None, [("password: ", "secret\r"), ("FAKE-SW:1>", "exit\r")],
                            one_try=False)
        self.assertFalse(r.password_sent)
        self.assertTrue(r.user_typed)
        self.assertEqual(r.exit_code, 255)
        self.assertFalse(r.failed)                         # a normal logout, not an error

    def test_manual_wrong_password_is_a_failure(self):
        r, _ = self.session("10.99.0.1", None, [("password: ", "nope\r")])
        self.assertTrue(r.failed)                          # not reported as "Disconnected"
        self.assertIn("Permission denied", r.last_line)

    def test_connection_timeout(self):
        r, _ = self.session("10.99.0.3", "secret")
        self.assertTrue(r.failed)
        self.assertFalse(r.password_sent)
        self.assertFalse(r.cancelled)                      # exit 255 is ssh's error, not a signal

    def test_changed_host_key_names_the_file(self):
        kh = os.path.join(self.home, ".ssh", "known_hosts")
        os.makedirs(os.path.dirname(kh))
        with open(kh, "w") as f:
            f.write("10.99.0.2 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq7ojR2h0Wq6FvDm3yPq0bqH7m1bE2VtLZmXH1H9g9k\n")
        r, _ = self.session("10.99.0.2", "secret")
        self.assertTrue(r.hostkey_changed)
        self.assertEqual(r.known_hosts, kh)


class SessionOutcomeTest(unittest.TestCase):
    """The rules the SSH column is built from, on a SessionResult alone."""

    def result(self, **kw):
        r = session.SessionResult()
        r.exit_code, r.last_line = 143, ""        # SIGTERM, as Ctrl-Q sends it
        for key, value in kw.items():
            setattr(r, key, value)
        return r

    def test_ctrl_q_before_the_session_started_is_not_a_successful_login(self):
        """`console_closed` short-circuited `failed` without asking `started`, so Ctrl-Q
        on a terminal server while ssh was still connecting wrote ssh: ok and put the
        device in is:recent.  It is a cancel, like Ctrl-C while connecting."""
        early = self.result(console_closed=True, started=False)
        self.assertTrue(early.failed)
        self.assertTrue(early.cancelled)
        self.assertEqual(connect.attempt_outcome(early)[0], "failed")
        self.assertIn("cancelled while connecting", connect.attempt_outcome(early)[1])

    def test_ctrl_q_after_the_session_started_is_a_logout(self):
        """How a console session ends (D51): exit 255 from the terminal server included."""
        for code in (0, 255, 143):
            closed = self.result(console_closed=True, started=True, exit_code=code)
            self.assertFalse(closed.failed, code)
            self.assertFalse(closed.cancelled, code)
            self.assertEqual(connect.attempt_outcome(closed)[0], "ok", code)


class ConsoleSessionTest(PtyTest):
    """A terminal server (10.99.0.9 in fake_ssh) and the switch on the serial line behind it."""

    TS, QUIT = "10.99.0.9", "\x11"

    def console(self, line, password="secret", script=(), mode="radius", user="timmy", pw="secret"):
        login = ConsoleLogin(None if mode == "manual" else user, None if mode == "manual" else pw,
                             mode, wait=20, quiet=0.3, wake=0.6, notes=Notes(colors=False))
        return self.session(self.TS, password, script, user="timmy:70%02d" % line, console=login)

    def test_both_logins_typed_then_ctrl_q_after_logout(self):
        r, out = self.console(1, script=[("FAKE-CON:1>", "show\r"), ("you typed: show", "exit\r"),
                                         ("goes back to TRuffle", self.QUIT)])
        self.assertTrue(r.password_sent)
        self.assertTrue(r.console_closed)
        self.assertFalse(r.failed)                      # Ctrl-Q is how a console session ends
        self.assertFalse(r.switch_refused)
        self.assertNotIn("secret", out)
        self.assertIn("username typed (radius)", r.events)

    def test_a_console_left_logged_in_gets_nothing_typed(self):
        """Enter shows a CLI prompt, not a login prompt: typing the username and the
        password there would put them into the switch's CLI."""
        r, out = self.console(2, script=[("TRuffle typed nothing", "show\r"), ("you typed: show", self.QUIT)])
        self.assertNotIn("you typed: timmy", out)
        self.assertNotIn("you typed: secret", out)
        self.assertNotIn("username typed (radius)", r.events)
        self.assertTrue(r.console_closed)

    def test_a_refused_switch_login_is_typed_once_then_yours(self):
        r, out = self.console(3, script=[("refused the radius login", "admin\r"), ("Password: ", "local123\r"),
                                         ("FAKE-CON:1>", self.QUIT)])
        self.assertTrue(r.switch_refused)
        self.assertFalse(r.auth_failed)                 # the terminal server took the password
        self.assertEqual(out.count("Login incorrect"), 1)

    def test_the_local_account(self):
        r, out = self.console(3, mode="local", user="admin", pw="local123", script=[("FAKE-CON:1>", self.QUIT)])
        self.assertFalse(r.switch_refused)
        self.assertNotIn("Login incorrect", out)

    def test_a_slow_radius_answer_is_waited_for(self):
        r, out = self.console(4, script=[("FAKE-CON:1>", self.QUIT)])
        self.assertFalse(r.switch_refused)
        self.assertNotIn("over to you", out)

    def test_manual_types_nothing_at_the_switch(self):
        r, out = self.console(1, mode="manual", script=[("Login: ", "timmy\r"), ("Password: ", "secret\r"),
                                                        ("FAKE-CON:1>", self.QUIT)])
        self.assertNotIn("username typed", " ".join(r.events))
        self.assertTrue(r.console_closed)

    def test_wrong_terminal_server_password(self):
        r, _ = self.console(1, password="wrong")
        self.assertTrue(r.auth_failed)
        self.assertTrue(r.failed)


@unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen not installed")
class RemoveHostKeyTest(unittest.TestCase):
    def test_remove_and_not_found(self):
        tmp = tempfile.mkdtemp()
        try:
            kh = os.path.join(tmp, "known_hosts")
            subprocess.check_call(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", os.path.join(tmp, "k")])
            with open(os.path.join(tmp, "k.pub")) as f:
                key = " ".join(f.read().split()[:2])
            with open(kh, "w") as f:
                f.write("10.99.0.2 %s\n" % key)
            self.assertTrue(connect.remove_host_key("10.99.0.2", kh)[0])
            self.assertFalse(connect.remove_host_key("10.99.0.2", kh)[0])            # already gone
            self.assertFalse(connect.remove_host_key("10.99.0.2", os.path.join(tmp, "missing"))[0])
        finally:
            shutil.rmtree(tmp)


class WrapperFallbackTest(PtyTest):
    """D61: when `ssh_command` cannot be RUN, fall back to the plain ssh TRuffle would
    normally use.  `ct` is chromaterm - pip-installed, so in the field it goes missing from
    a jump host's PATH and the only thing the fallback costs is the colours."""

    def result(self, **kw):
        """A SessionResult with just the fields the decision reads."""
        r = session.SessionResult()
        r.exit_code, r.last_line = 255, ""
        for key, value in kw.items():
            setattr(r, key, value)
        return r

    def test_a_wrapper_that_cannot_be_run_is_recognised_through_a_real_pty(self):
        """The signature the fallback keys on, taken from an exec that really failed -
        not from a hand-built result that could drift away from reality."""
        missing = os.path.join(self.home, "no-such-ct")
        argv = [missing, "ssh", "-l", "timmy", "--", "10.99.0.1"]
        r, _ = self.session("10.99.0.1", "secret", argv=argv)
        self.assertEqual(r.exit_code, 127)
        self.assertFalse(r.started)
        self.assertFalse(r.password_sent)                 # nothing reached any device
        self.assertTrue(r.last_line.startswith(session.CANNOT_RUN), r.last_line)
        self.assertIn(missing, r.last_line)
        self.assertTrue(session.wrapper_could_not_run(argv, r))

    def test_a_wrapper_with_a_broken_shebang_counts_too(self):
        """Chromaterm in a venv that was deleted: the file is there and executable, its
        interpreter is not - exec fails exactly as it does for a missing file."""
        ct = os.path.join(self.home, "ct-broken-venv")
        with open(ct, "w") as f:
            f.write("#!/no/such/venv/bin/python3\nprint('never runs')\n")
        os.chmod(ct, 0o755)
        argv = [ct, "ssh", "-l", "timmy", "--", "10.99.0.1"]
        r, _ = self.session("10.99.0.1", "secret", argv=argv)
        self.assertEqual(r.exit_code, 127)
        self.assertTrue(session.wrapper_could_not_run(argv, r), r.last_line)

    def test_what_never_counts_as_the_wrappers_fault(self):
        """The whole point of the narrow rule.  Each of these is about the DEVICE or about
        you, and a second connect would be wrong - a refused password most of all: it would
        be a second password attempt, which NumberOfPasswordPrompts=1 exists to prevent."""
        ct = ["ct", "ssh"]
        cases = [
            ("a refused password", self.result(exit_code=255, auth_failed=True, password_sent=True,
                                               last_line="Permission denied (publickey).")),
            ("a password sent, then exec-looking noise", self.result(
                exit_code=127, password_sent=True, last_line=session.CANNOT_RUN + "x")),
            ("a session that started", self.result(exit_code=127, started=True,
                                                   last_line=session.CANNOT_RUN + "x")),
            ("Ctrl-C while connecting", self.result(exit_code=130, interrupt_typed=True,
                                                    last_line="^C")),
            ("a connection that timed out", self.result(exit_code=255,
                                                        last_line="ssh: connect to host ... timed out")),
            ("the wrapper's own refusal", self.result(exit_code=1,
                                                      last_line="ct: not logged in - run ct login")),
            ("a host key that changed", self.result(exit_code=255, hostkey_changed=True,
                                                    last_line="Host key verification failed.")),
        ]
        for label, r in cases:
            self.assertFalse(session.wrapper_could_not_run(ct, r), label)
        # ... and plain ssh has nothing to fall back TO, whatever it says
        plain = self.result(exit_code=127, last_line=session.CANNOT_RUN + "ssh: no such file")
        self.assertFalse(session.wrapper_could_not_run(["ssh"], plain))
        self.assertTrue(session.not_plain_ssh(["ct", "ssh"]))
        self.assertTrue(session.not_plain_ssh(["/opt/my tools/ssh"]))     # D52's space exception
        self.assertFalse(session.not_plain_ssh(["ssh"]))

    def test_the_fallback_argv_is_the_plain_ssh_with_the_same_options(self):
        """Only `ssh_command` is dropped.  `ssh_options` are ssh's own - a ProxyCommand or
        a KexAlgorithms for an old switch has nothing to do with the wrapper."""
        from support import args
        from truffle import config
        conf = os.path.join(self.home, "f.conf")
        with open(conf, "w") as f:
            f.write('[truffle]\nssh_command = "ct ssh"\nssh_options = -o KexAlgorithms=+x\n')
        cfg = config.load_config(args(config=conf))
        with_ct = session.build_ssh_argv(cfg, "timmy", "10.0.0.1", inject_password=True)
        plain = session.build_ssh_argv(cfg, "timmy", "10.0.0.1", inject_password=True,
                                       command=session.PLAIN_SSH)
        self.assertEqual(with_ct[:2], ["ct", "ssh"])
        self.assertEqual(plain[0], "ssh")
        self.assertEqual(with_ct[2:], plain[1:])              # everything else identical
        self.assertIn("-o", plain)
        self.assertIn("KexAlgorithms=+x", plain)

    def flow(self, exit_code=127, last_line=None):
        """ssh_flow with run_session stubbed: what it DECIDES, without a connection.
        Returns (the argv of every attempt, the notes written, the last result)."""
        from support import args
        from truffle import config
        conf = os.path.join(self.home, "s.conf")
        with open(conf, "w") as f:
            f.write('[truffle]\nssh_command = "ct ssh"\n')
        cfg = config.load_config(args(config=conf))
        tries, said = [], []

        def fake_run_session(argv, password=None, log=None, console=None, **kw):
            tries.append(argv)
            r = session.SessionResult()
            r.exit_code = exit_code
            r.last_line = (session.CANNOT_RUN + "/usr/bin/ct: [Errno 2] No such file or directory"
                           if last_line is None else last_line)
            if len(tries) > 1:                 # the fallback attempt gets in
                r.exit_code, r.started, r.last_line = 0, True, "FAKE-SW:1>"
            return r

        class FakeNotes(object):
            def say(self, *lines):
                said.extend(lines)

            def ask(self, *lines):
                raise AssertionError("the fallback asks nothing any more: %r" % (lines,))

        old = connect.run_session
        connect.run_session = fake_run_session
        try:
            result = connect.ssh_flow(cfg, "sw1", "10.0.0.1", "timmy", "secret",
                                      FakeNotes(), lambda r: None)
        finally:
            connect.run_session = old
        return tries, said, result

    def test_a_wrapper_that_cannot_run_connects_with_plain_ssh_without_asking(self):
        tries, said, result = self.flow()
        self.assertEqual(len(tries), 2)
        self.assertEqual(tries[0][:2], ["ct", "ssh"])
        self.assertEqual(tries[1][0], "ssh")
        self.assertTrue(any("ct could not be run" in line for line in said), said)
        self.assertEqual(connect.attempt_outcome(result),
                         ("ok", "connected with plain ssh - ct could not be run"))

    def test_a_failed_connection_is_never_retried(self):
        """The fallback must not turn a refused password into a second attempt."""
        tries, _, _ = self.flow(exit_code=255, last_line="Permission denied (publickey,keyboard-interactive).")
        self.assertEqual(len(tries), 1)


if __name__ == "__main__":
    unittest.main()
