"""Security properties of the tmux-pane login handover.

Every one of these is a rule the design depends on, so they are tested rather than
assumed: only our own user, only the process tmux started, only once, only briefly.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

from support import PrivateTmux, args
from truffle import config, handover, pane, tmux
from truffle.terminal import which


class HandoverTest(unittest.TestCase):

    def setUp(self):
        self.handovers = []

    def tearDown(self):
        for h in self.handovers:
            h.close()

    def make(self, user="timmy", password="secret"):
        h = handover.Handover(lambda: (user, password))
        self.handovers.append(h)
        return h

    def ask(self, h, ticket):
        return handover.handover_request(h.path, "GET %s" % ticket)

    # -- the normal case ----------------------------------------------------

    def test_a_bound_ticket_gives_the_login_once(self):
        h = self.make()
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, os.getpid())                 # we play the pane tmux started
        answer = self.ask(h, ticket)
        self.assertTrue(answer.startswith("OK "), answer)
        self.assertIn('"password": "secret"', answer)
        self.assertIn('"user": "timmy"', answer)

    def test_only_a_console_ticket_carries_the_switch_login(self):
        """D51: the switch login (e.g. the local account) goes to console panes only -
        an ssh pane next to them never gets it."""
        h = handover.Handover(lambda: ("timmy", "secret"), lambda: ("admin", "local123"))
        self.handovers.append(h)
        ssh_ticket, console_ticket = h.issue("10.0.0.1"), h.issue("10.0.0.9", switch=True)
        h.bind(ssh_ticket, os.getpid())
        h.bind(console_ticket, os.getpid())
        ssh_answer, console_answer = self.ask(h, ssh_ticket), self.ask(h, console_ticket)
        self.assertNotIn("local123", ssh_answer)
        self.assertNotIn("switch_user", ssh_answer)
        login = json.loads(console_answer[3:])
        self.assertEqual((login["user"], login["switch_user"], login["switch_password"]),
                         ("timmy", "admin", "local123"))

    def test_a_local_terminal_server_account_goes_to_console_panes_only(self):
        """D54: a lab terminal server takes its own local account - its console panes get
        that one as THE login, an ssh pane next to them still gets yours."""
        h = handover.Handover(lambda: ("timmy", "secret"), lambda: ("timmy", "secret"),
                              lambda: ("labts", "lab123"))
        self.handovers.append(h)
        ssh_ticket, console_ticket = h.issue("10.0.0.1"), h.issue("10.0.0.9", switch=True)
        h.bind(ssh_ticket, os.getpid())
        h.bind(console_ticket, os.getpid())
        ssh_login = json.loads(self.ask(h, ssh_ticket)[3:])
        console_login = json.loads(self.ask(h, console_ticket)[3:])
        self.assertEqual((ssh_login["user"], ssh_login["password"]), ("timmy", "secret"))
        self.assertEqual((console_login["user"], console_login["password"]), ("labts", "lab123"))
        self.assertEqual(console_login["switch_user"], "timmy")

    def test_local_and_manual_device_panes(self):
        """D56: a device set to local gets the local account in place of yours, one set to
        manual only its user - the password is typed in the pane."""
        h = handover.Handover(lambda: ("timmy", "secret"), local_credentials=lambda: ("labadmin", "lab123"))
        self.handovers.append(h)
        mine, lab, manual = (h.issue("10.0.0.1"), h.issue("10.0.0.2", login="local"),
                             h.issue("10.0.0.3", login="manual", user="admin"))
        for t in (mine, lab, manual):
            h.bind(t, os.getpid())
        self.assertEqual(json.loads(self.ask(h, mine)[3:])["user"], "timmy")
        self.assertEqual(json.loads(self.ask(h, lab)[3:]), {"user": "labadmin", "password": "lab123"})
        self.assertEqual(json.loads(self.ask(h, manual)[3:]), {"user": "admin", "password": ""})
        nothing = handover.Handover(lambda: ("timmy", "secret"))
        self.handovers.append(nothing)
        ticket = nothing.issue("10.0.0.2", login="local")
        nothing.bind(ticket, os.getpid())
        self.assertEqual(self.ask(nothing, ticket), "ERR no login")     # never yours instead

    def test_no_login_held_for_a_pane_is_an_error_not_an_empty_user(self):
        h = handover.Handover(lambda: (None, None))
        self.handovers.append(h)
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, os.getpid())
        self.assertEqual(self.ask(h, ticket), "ERR no login")

    def test_manual_hands_no_switch_login(self):
        h = handover.Handover(lambda: ("timmy", "secret"), lambda: (None, None))
        self.handovers.append(h)
        ticket = h.issue("10.0.0.9", switch=True)
        h.bind(ticket, os.getpid())
        login = json.loads(self.ask(h, ticket)[3:])
        self.assertEqual((login["switch_user"], login["switch_password"]), ("", ""))

    def test_a_ticket_cannot_be_used_twice(self):
        h = self.make()
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, os.getpid())
        self.assertTrue(self.ask(h, ticket).startswith("OK "))
        self.assertEqual(self.ask(h, ticket), "ERR already used")
        self.assertTrue(any("twice" in r for r in h.take_refusals()))

    # -- the refusals -------------------------------------------------------

    def test_another_process_cannot_steal_a_ticket(self):
        """The ticket is visible in ps, so it is bound to the pane's process."""
        h = self.make()
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, 999999)                      # some other process is the real pane
        self.assertEqual(self.ask(h, ticket), "ERR wrong process")
        self.assertTrue(any("not the pane" in r for r in h.take_refusals()))

    def test_an_unknown_ticket_is_refused(self):
        h = self.make()
        self.assertEqual(self.ask(h, "0" * 32), "ERR unknown ticket")

    def test_an_expired_ticket_is_refused(self):
        h = self.make()
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, os.getpid())
        h.tickets[ticket]["created"] -= handover.TICKET_LIFETIME + 1
        self.assertEqual(self.ask(h, ticket), "ERR ticket expired")

    def test_an_unbound_ticket_is_refused_at_once(self):
        """issue() without bind() means tmux has not reported a pane yet - nobody may use
        that ticket, and the answer is immediate: no waiting, so no window in which
        anything running as us could keep asking."""
        h = self.make()
        start = time.time()
        self.assertEqual(self.ask(h, h.issue("10.0.0.1")), "ERR unbound ticket")
        self.assertLess(time.time() - start, 1.0, "an unbound ticket must be refused at once")

    def test_an_unbound_ticket_is_refused_even_when_the_parent_is_unknown(self):
        """The hole this closes: an unbound ticket has no pid, and a caller whose parent
        cannot be looked up has none either - `None == None` passed the check and the
        login went out.  A process that connects, forks and exits is exactly that case."""
        h = self.make()
        ticket = h.issue("10.0.0.1")
        parent_pid, handover.parent_pid = handover.parent_pid, lambda pid: None
        try:
            self.assertEqual(self.ask(h, ticket), "ERR unbound ticket")
        finally:
            handover.parent_pid = parent_pid
        # NOT a refusal worth showing: the pane retries on this answer (pane.fetch_login),
        # so recording it would fill the user's REFUSED line with its own retries.
        self.assertEqual(h.take_refusals(), [])
        h.bind(ticket, os.getpid())
        self.assertTrue(self.ask(h, ticket).startswith("OK "))      # still usable afterwards

    def test_the_pane_asks_again_until_its_ticket_is_bound(self):
        """The bug of 2026-12-08 ("the first one didn't get the password"): tmux starts the
        pane before TRuffle has bound its pid, and the pane asked exactly once - so it fell
        back to asking the user.  It now keeps asking for a moment."""
        h = self.make()
        ticket = h.issue("10.0.0.1")
        threading.Timer(0.3, lambda: h.bind(ticket, os.getpid())).start()
        self.assertEqual(pane.fetch_login(h.path, ticket)["user"], "timmy")

    def test_the_pane_gives_up_when_the_ticket_is_never_bound(self):
        """It must not wait for a binding that is not coming - then the user types the
        password in the pane, which is the whole point of the fallback."""
        h = self.make()
        with self.assertRaises(ValueError):
            pane.fetch_login(h.path, h.issue("10.0.0.1"), wait=0.2)

    def test_a_ticket_bound_after_the_request_is_still_refused(self):
        """We do NOT hold the request open waiting for the binding - that only widens the
        window.  The pane ASKS AGAIN instead (pane.fetch_login), which is why the same
        ticket has to work once the pid is there."""
        h = self.make()
        ticket = h.issue("10.0.0.1")
        self.assertEqual(self.ask(h, ticket), handover.ERR_UNBOUND)
        h.bind(ticket, os.getpid())                   # tmux reports the pid a moment later
        self.assertTrue(self.ask(h, ticket).startswith("OK "))   # a later, bound ask works

    def test_a_pane_keeps_asking_while_the_socket_will_not_talk(self):
        """A socket error used to be the pane's answer on the first try: nine panes land on
        that socket at once, and one connect turned away then cost that pane its login with
        no second ask.  It retries those too (user, 2026-12-11, "lost one again")."""
        h = self.make()
        ticket = h.issue("10.0.0.1")
        h.bind(ticket, os.getpid())
        missing = h.path + "-not-yet"                 # nothing listening there at all
        threading.Timer(0.3, lambda: os.symlink(h.path, missing)).start()
        self.addCleanup(lambda: os.path.lexists(missing) and os.unlink(missing))
        self.assertEqual(pane.fetch_login(missing, ticket)["user"], "timmy")

    def test_a_socket_that_stays_away_is_still_the_panes_answer(self):
        """It must not wait past the window either - the pane has a password to ask for."""
        h = self.make()
        with self.assertRaises(OSError):
            pane.fetch_login(h.path + "-never", h.issue("10.0.0.1"), wait=0.2)

    def test_no_login_to_hand_over_leaves_the_ticket_unspent(self):
        """A pane TRuffle has no login for asks the user, and the message has to name it.
        The ticket used to be spent BEFORE the lookup, so `unfetched_hosts` counted that
        pane as served and the user was told nothing (user, 2026-12-11)."""
        h = handover.Handover(lambda: ("timmy", "secret"), local_credentials=lambda: (None, None))
        self.handovers.append(h)
        ticket = h.issue("10.0.0.1", login="local")   # a device on the local account, none held
        h.bind(ticket, os.getpid())
        self.assertEqual(self.ask(h, ticket), "ERR no login")
        self.assertEqual(h.unfetched_hosts(), ["10.0.0.1"])      # named, not silently served
        self.assertTrue(h.pending)                    # and still worth waiting for

    # -- waiting for the panes ----------------------------------------------

    def test_a_dead_pane_does_not_hold_the_wait_open(self):
        """TRuffle's screen is frozen while this runs, so a pane that died before asking
        must cost a moment and not the whole ticket lifetime."""
        h = self.make()
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()                                   # its pid is now a dead one
        h.bind(h.issue("10.0.0.1"), gone.pid)
        start = time.time()
        self.assertFalse(h.wait(deadline=handover.TICKET_LIFETIME))
        self.assertLess(time.time() - start, 2)
        self.assertFalse(h.pending)

    def test_an_unbound_ticket_is_still_waited_for(self):
        """Not bound yet means TRuffle has not reported the pane, not that it is dead -
        giving up here would undo the retry the pane depends on."""
        h = self.make()
        h.issue("10.0.0.1")
        self.assertTrue(h.pending)
        self.assertFalse(h.wait(deadline=0.2))

    def test_the_hosts_that_never_fetched_are_named(self):
        """"Some panes had to ask for the password themselves" is nothing you can act on
        with nine panes open, so the message names the devices."""
        h = self.make()
        fetched, missed = h.issue("10.0.0.1"), h.issue("10.0.0.2")
        h.bind(fetched, os.getpid())
        self.assertTrue(self.ask(h, fetched).startswith("OK "))
        self.assertEqual(h.unfetched_hosts(), ["10.0.0.2"])
        h.bind(missed, os.getpid())
        self.assertTrue(self.ask(h, missed).startswith("OK "))
        self.assertEqual(h.unfetched_hosts(), [])

    # -- the files on disk --------------------------------------------------

    def test_socket_and_directory_are_private(self):
        h = self.make()
        self.assertEqual(os.stat(h.dir).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(h.dir).st_uid, os.getuid())
        self.assertEqual(os.stat(h.path).st_mode & 0o077, 0)      # nothing for group / others

    def test_close_removes_everything(self):
        h = self.make()
        path, directory = h.path, h.dir
        h.close()
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(directory))
        with self.assertRaises(OSError):                          # nobody can connect any more
            handover.handover_request(path, "GET x")

    def test_close_twice_is_harmless(self):
        h = self.make()
        h.close()
        h.close()

    # -- the password never reaches a command line --------------------------

    def test_the_pane_command_line_carries_no_password(self):
        cfg = config.load_config(args())
        cfg.config_file = None
        cfg.live.debug = cfg.live.session_log = False
        command = tmux.pane_command(cfg, "/tmp/x.sock", "a" * 32, "10.0.0.1", "sw1")
        self.assertNotIn("secret", command)
        self.assertIn("--pane", command)
        self.assertIn("a" * 32, command)             # only the ticket, which is useless alone
        console_command = tmux.pane_command(cfg, "/tmp/x.sock", "a" * 32, "10.0.0.9", "ts1", (7, "local"))
        self.assertIn("--pane-console 7 local", console_command)      # the line and the CHOICE, no login
        local = tmux.pane_command(cfg, "/tmp/x.sock", "a" * 32, "10.0.0.2", "lab-box", login="local", user="labadmin")
        self.assertIn("--pane-login local --pane-user labadmin --pane", local)
        self.assertNotIn("--pane-login", command)
        self.assertNotIn("lab123", local)

    def test_the_ticket_says_which_account_reached_the_terminal_server(self):
        """The pane names it in its note.  It used to travel as a command-line flag of its
        own - plumbing through argparse, pane_command and pane_main for one sentence."""
        h = handover.Handover(lambda: ("timmy", "secret"), server_credentials=lambda: ("labts", "lab123"))
        self.handovers.append(h)
        ticket = h.issue("10.0.0.9", switch=True)
        h.bind(ticket, os.getpid())
        self.assertEqual(json.loads(self.ask(h, ticket)[3:])["server_mode"], "local")
        plain = handover.Handover(lambda: ("timmy", "secret"))
        self.handovers.append(plain)
        ticket = plain.issue("10.0.0.9", switch=True)
        plain.bind(ticket, os.getpid())
        self.assertEqual(json.loads(self.ask(plain, ticket)[3:])["server_mode"], "radius")
        self.assertNotIn("--pane-server-login", tmux.pane_command(
            config.load_config(args()), "/tmp/x.sock", "a" * 32, "10.0.0.9", "ts1", (7, "radius")))

    def test_peer_identity_sees_this_process(self):
        """The uid / pid check is what keeps other users out - make sure it works here
        and is not silently unsupported on this platform."""
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            uid, pid = handover.peer_identity(a)
        finally:
            a.close()
            b.close()
        self.assertEqual(uid, os.getuid(), "peer uid unavailable - the handover would refuse everything")
        self.assertEqual(pid, os.getpid())


@unittest.skipUnless(which("tmux"), "tmux not installed")
class TmuxHelpersTest(unittest.TestCase):
    def setUp(self):
        self.tmux = PrivateTmux()
        self.tmux.start()
        self.addCleanup(self.tmux.stop)

    def test_sessions_list_only_ours(self):
        name = "notatrufflesession-%d" % os.getpid()
        try:
            tmux.tmux_run("new-session", "-d", "-s", name, "sleep 5")
        except (RuntimeError, OSError):
            self.skipTest("cannot start tmux here")
        try:
            self.assertNotIn(name, tmux.truffle_sessions())
        finally:
            tmux.tmux_try("kill-session", "-t", name)

    def test_tmux_try_swallows_failures(self):
        tmux.tmux_try("this-command-does-not-exist")          # must not raise

    def test_parent_pid_of_a_child(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
        try:
            self.assertEqual(handover.parent_pid(proc.pid), os.getpid())
        finally:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    unittest.main()
