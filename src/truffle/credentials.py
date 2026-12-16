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

# Which slot a pane logs in with: the ONE place that answers it.  The question used to be
# re-derived wherever it came up - the console dialog's ask list, the ask sequence of
# `many`, four callables handed to the handover, the ticket, the user each pane is told to
# ask for, and the line naming the panes TRuffle holds no password for.  Six answers to a
# question with one right answer, and the field reports of 2026-12-08 and 2026-12-11 (a
# pane asking for the wrong account, a pane left at a prompt unnamed) were two of them
# disagreeing.  A device's login (DEVICE_LOGINS) picks the slot; "manual" picks none,
# which is what "you type the password at the device" means everywhere below.
DEVICE_SLOTS = {"radius": "own", "local": "local", "manual": None}
SERVER_SLOTS = {"radius": "own", "local": "server"}     # how a pane reaches a terminal server


def pane_slot(console, login, server_mode="radius"):
    """The slot a pane's OWN ssh login comes from (None = manual).  A console pane logs in
    at the terminal server, with your login or the server's own account (D54); any other
    pane logs in at the device, with whatever that device is saved as (D56)."""
    return SERVER_SLOTS[server_mode] if console else DEVICE_SLOTS[login]


def behind_slot(mode):
    """The slot TRuffle types at the device BEHIND a terminal-server line (D51)."""
    return DEVICE_SLOTS[mode]


def slots_needed(targets, mode="radius", server_mode="radius"):
    """Every slot a set of panes needs filled, so the right logins are asked for and no
    others - a lab of local accounts never asks for your RADIUS password."""
    slots = set()
    for t in targets:
        slots.add(pane_slot(t.console, t.dev.login, server_mode))
        if t.console:
            slots.add(behind_slot(mode))
    slots.discard(None)
    return slots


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

    def login(self, slot):
        """What is held in `slot` (None for a manual login, so callers can pass a slot
        straight through from `pane_slot` without asking what it is)."""
        return getattr(self, slot) if slot else None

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
