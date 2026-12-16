"""The password lifetime and the logins TRuffle holds."""

import unittest

from support import args
from truffle import config, credentials


class TestPasswordLifetime(unittest.TestCase):
    """The password must not outlive a window left open for days."""

    def test_the_password_expires_a_fixed_time_after_it_was_typed(self):
        """Absolute, not idle: touching the window must not keep a live credential
        alive for days.  10 h = never during a working day, always gone by morning."""
        now = 1_000_000.0
        life = config.PASSWORD_LIFETIME_MINUTES
        self.assertEqual(life, 600)                                   # 10 hours
        self.assertFalse(credentials.creds_expired(now, now - 9 * 3600, life))       # same working day
        self.assertTrue(credentials.creds_expired(now, now - 11 * 3600, life))       # next morning
        self.assertFalse(credentials.creds_expired(now, now, life))
        self.assertFalse(credentials.creds_expired(now, now - 100 * 3600, 0))        # 0 = never

    def test_password_lifetime_is_configurable_and_bounded(self):
        self.assertEqual(config.load_config(args()).password_lifetime, config.PASSWORD_LIFETIME_MINUTES)
        with self.assertRaises(config.ConfigError):
            config.parse_int("1441", "password_lifetime", 0, 1440)

    def test_minutes_are_never_reported_as_a_rounded_lie(self):
        self.assertEqual(credentials.minutes_text(600), "10 h")
        self.assertEqual(credentials.minutes_text(90), "1 h 30 min")       # was reported as "2 h"
        self.assertEqual(credentials.minutes_text(60), "1 h")
        self.assertEqual(credentials.minutes_text(45), "45 min")


class TestLocalAccountForDevices(unittest.TestCase):
    """D56: your devices set to local take the switches' local account - one login, held
    next to yours, dropped alone when it was the one refused."""

    def test_what_is_held_is_named_the_same_way_everywhere(self):
        """Ctrl-G's row and the "... forgotten" message both name what is really held -
        the row used to read "held  + local account", with a dangling +."""
        c = credentials.Credentials(60)
        self.assertEqual(c.held_logins(), [])
        c.set_local("labadmin", "lab123")
        self.assertEqual(c.held_logins(), [("local", "local account", "labadmin")])
        c.set_own("timmy", "secret")
        c.set_server("labts", "lab123")
        self.assertEqual([label for _, label, _ in c.held_logins()],
                         ["RADIUS login", "local account", "terminal server account"])
        # `forget` reports in those same words, and it is what the message is built from.
        # Only the FIRST letter is raised: str.capitalize made RADIUS into "Radius".
        self.assertEqual(credentials.as_sentence(c.forget()),
                         "RADIUS login, local account and terminal server account")
        self.assertEqual(credentials.as_sentence(["local account"]), "Local account")
        self.assertEqual(credentials.join_words(["local account"]), "local account")
        self.assertEqual(credentials.join_words([]), "")

    def test_one_login_can_be_forgotten_on_its_own(self):
        """User, 2026-12-08: Ctrl-G dropped all three, so one typo meant typing all three
        again.  Each slot goes alone, and `forget` names what really went."""
        c = credentials.Credentials(60)
        c.set_own("timmy", "secret")
        c.set_local("labadmin", "typo")
        c.set_server("labts", "lab123")
        self.assertEqual(c.forget("local"), ["local account"])
        self.assertIsNone(c.local)
        self.assertIsNotNone(c.own)
        self.assertIsNotNone(c.server)
        self.assertEqual(c.last_local_user, "labadmin")          # pre-filled when it is asked again
        self.assertEqual(c.forget("local"), [])                  # already gone: nothing went
        self.assertEqual(c.forget(), ["RADIUS login", "terminal server account"])
        self.assertEqual(c.held_logins(), [])

    def test_the_rows_that_drop_a_login_name_the_user_it_logs_in_as(self):
        """Which one you mistyped is the question Ctrl-G has to answer, so each row carries
        its slot (for the key) and its user name (to tell them apart)."""
        c = credentials.Credentials(60)
        self.assertEqual(c.held_logins(), [])
        c.set_server("labts", "lab123")
        c.set_own("timmy", "secret")
        self.assertEqual(c.held_logins(), [("own", "RADIUS login", "timmy"),
                                           ("server", "terminal server account", "labts")])

    def test_refused_it_goes_alone(self):
        c = credentials.Credentials(60)
        c.set_own("timmy", "secret")
        c.set_local("labadmin", "lab123")
        c.forget_login(c.local)                        # it was refused
        self.assertIsNone(c.local)
        self.assertIsNotNone(c.own)
        self.assertEqual(c.last_local_user, "labadmin")

    def test_a_pane_failure_on_a_radius_device_keeps_the_local_accounts(self):
        """D54's rule both ways round: the RADIUS password that failed went, and used to
        take the switches' local account and the terminal server's with it."""
        c = credentials.Credentials(60)
        c.set_own("timmy", "wrong")
        c.set_local("labadmin", "lab123")
        c.set_server("labts", "lab123")
        self.assertTrue(c.forget_if_older(c.own.typed_at))
        self.assertIsNone(c.own)
        self.assertIsNotNone(c.local)
        self.assertIsNotNone(c.server)

    def test_expiry_names_exactly_what_it_dropped(self):
        """Each login expires on its own clock, so a just-typed local account survives
        the password typed ten hours ago - and `expire` says what really went."""
        c = credentials.Credentials(60)
        c.set_own("timmy", "secret")
        c.set_local("labadmin", "lab123")
        c.local.typed_at = c.own.typed_at + 59 * 60
        self.assertEqual(c.expire(c.own.typed_at + 61 * 60), ["RADIUS login"])
        self.assertIsNone(c.own)
        self.assertIsNotNone(c.local)

    def test_a_pane_failure_drops_only_it(self):
        c = credentials.Credentials(60)
        c.set_own("timmy", "secret")
        c.set_local("labadmin", "lab123")
        self.assertFalse(c.forget_if_older(c.local.typed_at - 1, "local"))
        self.assertTrue(c.forget_if_older(c.local.typed_at, "local"))
        self.assertIsNone(c.local)
        self.assertIsNotNone(c.own)


class TestTerminalServerAccount(unittest.TestCase):
    """D54: a lab terminal server's own local account, held next to yours."""

    def test_held_and_forgotten_with_the_others(self):
        c = credentials.Credentials(600)
        self.assertEqual(c.held_logins(), [])
        c.set_server("labts", "lab123")
        self.assertEqual([slot for slot, _, _ in c.held_logins()], ["server"])
        self.assertEqual(c.last_server_user, "labts")
        c.set_own("timmy", "secret")
        c.forget()                                   # Ctrl-G p: everything goes
        self.assertIsNone(c.server)
        self.assertEqual(c.last_server_user, "labts")   # pre-filled next time

    def test_it_expires_like_the_password(self):
        c = credentials.Credentials(60)
        c.set_server("labts", "lab123")
        self.assertEqual(c.expire(c.server.typed_at + 61 * 60), ["terminal server account"])
        self.assertIsNone(c.server)

    def test_a_pane_failure_drops_only_the_account_it_used(self):
        c = credentials.Credentials(600)
        c.set_own("timmy", "secret")
        c.set_server("labts", "wrong")
        self.assertFalse(c.forget_if_older(c.server.typed_at - 5, "server"))     # typed again since
        self.assertTrue(c.forget_if_older(c.server.typed_at + 1, "server"))
        self.assertIsNone(c.server)
        self.assertIsNotNone(c.own)                  # your RADIUS password was not the wrong one


if __name__ == "__main__":
    unittest.main()
