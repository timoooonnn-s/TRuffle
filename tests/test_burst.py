"""Stress reproduction: 9 panes at once, and 6 panes then 9 - does any pane lose its login?

Run from the tests/ directory:  python3 -m unittest test_burst -v
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ui_tmux import TmuxHarness, tmux          # noqa: E402

ROUNDS = int(os.environ.get("BURST_ROUNDS", "3"))


class BurstTest(TmuxHarness):
    """Nine devices that all take "secret" (fake_ssh's default branch)."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.tmp, "data.csv"), "w") as f:
            f.write("Name;IP;subnet;aliases;comment\n")
            for i in range(9):
                f.write("burst-%d;10.99.0.%d;lab;Burst switch;\n" % (i, 30 + i))
        self.start()

    def new_session(self, known, timeout=20):
        """The session TRuffle has just started - not one already running (6 then 9)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            fresh = [n for n in self.our_sessions() if n not in known]
            if fresh:
                return fresh[0]
            time.sleep(0.2)
        self.fail("TRuffle never started a new tmux session:\n%s" % self.screen())

    def open_panes(self, count, password=True):
        """Mark `count` burst devices and connect; returns the session it opened."""
        known = set(self.our_sessions())
        self.keys("C-u")
        self.keys("burst-", literal=True)
        self.keys("Home")                      # from the top: Tab walks down from the cursor
        if count < 9:
            for _ in range(count):
                self.keys("Tab")
        else:
            self.keys("C-a")
        self.wait_for("%d marked" % count)
        self.keys("Enter")
        if password:
            self.wait_for("Username")
            self.keys("secret", literal=True)
            self.keys("Enter")
        session = self.new_session(known)
        deadline = time.time() + 40
        while time.time() < deadline and len(self.panes(session)) < count:
            time.sleep(0.2)
        self.assertEqual(len(self.panes(session)), count, "tmux did not make %d panes" % count)
        return session

    def pane_texts(self, session):
        return [tmux("capture-pane", "-p", "-t", p) for p in self.panes(session)]

    def check_all_logged_in(self, session, count, where):
        """Every pane got its login from TRuffle - nobody had to type one."""
        deadline = time.time() + 40
        while time.time() < deadline:
            texts = self.pane_texts(session)
            if sum("FAKE-SW:1>" in t for t in texts) == count:
                break
            time.sleep(0.3)
        texts = self.pane_texts(session)
        lost = [t for t in texts if "Could not get the login" in t or "ssh will ask you" in t]
        self.assertEqual(lost, [], "%s: a pane did not get its login:\n%s" % (where, "\n--\n".join(lost)))
        asked = [t for t in texts if "password:" in t and "FAKE-SW:1>" not in t]
        self.assertEqual(asked, [], "%s: a pane sits at a password prompt:\n%s" % (where, "\n--\n".join(asked)))
        self.assertEqual(sum("FAKE-SW:1>" in t for t in texts), count,
                         "%s: only %d of %d panes got in" % (where, sum("FAKE-SW:1>" in t for t in texts), count))

    def leave(self, session):
        """Back to TRuffle and close the session, as you would before the next connect."""
        tmux("kill-session", "-t", "=" + session)
        self.wait_for("TRuffle", timeout=20)

    def test_nine_panes_at_once(self):
        for round_ in range(ROUNDS):
            session = self.open_panes(9, password=(round_ == 0))
            self.check_all_logged_in(session, 9, "round %d" % round_)
            self.leave(session)

    def test_six_left_running_then_nine(self):
        """The 6 panes stay OPEN - back to TRuffle by detaching, then straight on to 9.
        Two live sessions, 15 panes: the user's own sequence (2026-12-11)."""
        six = self.open_panes(6)
        self.check_all_logged_in(six, 6, "the six")
        tmux("detach-client", "-s", six)                 # back to TRuffle, six still running
        self.wait_for("TRuffle", timeout=20)
        nine = self.open_panes(9, password=False)
        self.check_all_logged_in(nine, 9, "the nine, with six still open")
        self.check_all_logged_in(six, 6, "the six, after the nine opened")
        tmux("kill-session", "-t", "=" + six)
        self.leave(nine)

    def test_six_then_nine_panes_fast(self):
        """The user's own sequence (2026-12-11): 6 panes, then straight on to 9."""
        for round_ in range(ROUNDS):
            session = self.open_panes(6, password=(round_ == 0))
            self.check_all_logged_in(session, 6, "round %d, the six" % round_)
            self.leave(session)
            session = self.open_panes(9, password=False)
            self.check_all_logged_in(session, 9, "round %d, the nine" % round_)
            self.leave(session)


if __name__ == "__main__":
    unittest.main()
