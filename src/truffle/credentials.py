"""The logins TRuffle holds in memory: your own, a device's local account (for the console
behind a terminal server, and for your saved devices without RADIUS: D56), and a terminal
server's own local account (lab terminal servers without RADIUS, D54).  Never written
anywhere, gone when TRuffle exits."""

import time


def creds_expired(now, entered_at, minutes):
    """Typed more than `minutes` ago (0 = never)?  Absolute, not idle time (D28)."""
    return bool(minutes) and now - entered_at > minutes * 60


def join_words(words):
    """'RADIUS login', 'RADIUS login and local account', 'RADIUS login, local account and
    ...' - what the messages that name the held logins read like out loud."""
    if not words:
        return ""
    if len(words) == 1:
        return words[0]
    return "%s and %s" % (", ".join(words[:-1]), words[-1])


def as_sentence(words):
    """join_words with the first letter raised, and ONLY that one: str.capitalize lowers
    every other, which turned "RADIUS login forgotten" into "Radius login forgotten"."""
    text = join_words(words)
    return text[:1].upper() + text[1:]


def minutes_text(minutes):
    """'10 h', '1 h 30 min', '45 min' - never a rounded-off lie like '2 h' for 90."""
    if minutes >= 60 and minutes % 60 == 0:
        return "%d h" % (minutes // 60)
    if minutes > 60:
        return "%d h %d min" % (minutes // 60, minutes % 60)
    return "%d min" % minutes


# The logins TRuffle can hold: attribute -> what every message calls it.  Everything that
# reports or drops them walks this, instead of naming the three one by one three times over.
SLOTS = (("own", "RADIUS login"),
         ("local", "local account"),
         ("server", "terminal server account"))


class Login(object):
    """One user name and password (None = you type it at the prompt), and when it was typed."""

    def __init__(self, user, password):
        self.user, self.password = user, password
        self.typed_at = time.time()


class Credentials(object):
    """`own` logs you in everywhere; `local` is a device's local account (consoles, and
    saved devices set to it); `server` a terminal server's local account.  Each expires
    `lifetime` minutes after it was typed (0 = when TRuffle exits)."""

    def __init__(self, lifetime):
        self.lifetime = lifetime
        self.own = None
        self.local = None
        self.server = None
        self.last_user = ""            # pre-filled in the login dialog after a wipe
        self.last_local_user = ""
        self.last_server_user = ""

    def set_own(self, user, password):
        self.own = Login(user, password)
        self.last_user = user

    def set_local(self, user, password):
        self.local = Login(user, password)
        self.last_local_user = user

    def set_server(self, user, password):
        self.server = Login(user, password)
        self.last_server_user = user

    def held_logins(self):
        """[(slot, label, user)] of what is held right now, in SLOTS order - for the
        Ctrl-G rows that drop one of them."""
        return [(slot, label, getattr(self, slot).user)
                for slot, label in SLOTS if getattr(self, slot) is not None]

    @property
    def held(self):
        return bool(self.held_logins())

    def forget(self, slot=None):
        """Drop the login in `slot`, or every one of them.  Returns the names of what
        went: one mistyped login used to cost you all three (user, 2026-12-08)."""
        gone = []
        for name, label in SLOTS:
            if (slot is None or slot == name) and getattr(self, name) is not None:
                setattr(self, name, None)
                gone.append(label)
        return gone

    def forget_login(self, login):
        """Drop this one login, whichever slot it sits in - it was refused."""
        for slot, _ in SLOTS:
            if getattr(self, slot) is login:
                setattr(self, slot, None)

    def forget_if_older(self, stamp, slot="own"):
        """A tmux pane reported a wrong login at `stamp`: forget the one in `slot` if it
        was typed before that - then it was THIS one that failed.  Only that slot goes:
        the other logins were not the ones refused (D54, D56).  True if forgotten."""
        login = getattr(self, slot)
        if login is not None and stamp >= login.typed_at:
            setattr(self, slot, None)
            return True
        return False

    def expire(self, now=None):
        """Forget what is older than the lifetime - each login on its own clock.  Returns
        the names of what really went."""
        now = time.time() if now is None else now
        gone = []
        for slot, label in SLOTS:
            login = getattr(self, slot)
            if login is not None and creds_expired(now, login.typed_at, self.lifetime):
                setattr(self, slot, None)
                gone.append(label)
        return gone
