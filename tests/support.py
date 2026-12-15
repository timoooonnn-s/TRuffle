"""Shared test helpers.  Importing this puts src/ on the path, so `import truffle` works.

Run from the repository root:  python3 tests/run.py fast   (about 3 seconds)
                              python3 tests/run.py        (everything, about 4 minutes)
"""
import atexit
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import curses  # noqa: E402

import truffle  # noqa: E402
from truffle import config as _config  # noqa: E402

LAUNCHER = os.path.join(ROOT, "truffle")
FAKE_SSH = os.path.join(ROOT, "tests", "fake_ssh.py")

# NEITHER config file of this machine may reach a test.  TempDir redirects
# XDG_CONFIG_HOME, but `truffle.conf` in the INSTALL folder - the repository root while
# the tests run from it - was still read: a developer's own `ssh_command = "ct ssh"` in it
# failed the argv and --check tests, and on the server the site's real settings would.
# The install folder is an empty directory for the whole run instead.
CLEAN_INSTALL = tempfile.mkdtemp(prefix="truffle-tests-install-")
truffle.INSTALL_DIR = _config.INSTALL_DIR = CLEAN_INSTALL
os.environ["XDG_CONFIG_HOME"] = os.path.join(CLEAN_INSTALL, "xdg")
atexit.register(shutil.rmtree, CLEAN_INSTALL, True)


def args(**kw):
    """What argparse would hand load_config, with `kw` overriding it.

    Built from the REAL parser rather than a hand-written dict: a new command-line option
    used to break every test that calls this, because the dict did not have it and
    load_config reads it by name.  Taking the defaults from cli.parse_args means a new
    option arrives here already set to whatever the program itself defaults it to."""
    from truffle import cli as _cli
    base = vars(_cli.parse_args([]))
    unknown = set(kw) - set(base)
    if unknown:                          # a typo in a test should fail the test, not pass silently
        raise AssertionError("args(): no such option: %s" % ", ".join(sorted(unknown)))
    base.update(kw)
    return types.SimpleNamespace(**base)


def log_cfg(tmp):
    """The parts of a Config the log functions read."""
    state = os.path.join(tmp, "st")
    return types.SimpleNamespace(log_dir=os.path.join(tmp, "logs"), state_dir=state, log_keep_days=180,
                                 log_max_mb=0, debug_log=os.path.join(state, "debug.log"))


class PrivateTmux(object):
    """A tmux server of the tests' own (D44).  The tests used to run on the default
    server and closed every truffle-* session in it - the live switch logins of a real
    TRuffle included.  TMUX_TMPDIR moves the socket, and TMUX is dropped so a test run
    from inside tmux cannot reach the outer server either; TRuffle and its panes
    inherit both, so they land on the private server too."""

    def start(self):
        self.dir = tempfile.mkdtemp(prefix="truffle-tmux-")
        self.saved = dict((k, os.environ.get(k)) for k in ("TMUX_TMPDIR", "TMUX", "TMUX_PANE"))
        os.environ["TMUX_TMPDIR"] = self.dir
        os.environ.pop("TMUX", None)
        os.environ.pop("TMUX_PANE", None)

    def stop(self):
        subprocess.run(["tmux", "kill-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.dir, ignore_errors=True)


class TempDir(unittest.TestCase):
    """A private temp dir, and no real user config read."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = dict(os.environ)
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp, "xdg")   # ignore the real user config

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp)

    def write(self, name, content, mode="w", encoding="utf-8"):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if "b" in mode:
            with open(path, mode) as f:
                f.write(content)
        else:
            with open(path, mode, encoding=encoding, newline="") as f:
                f.write(content)
        return path


class FakeScr(object):
    """A curses window that keeps what was written, so a dialog can be DRIVEN in a test -
    keys in, text out - with no terminal.  The dialog windows do real arithmetic to decide
    what goes where and what to give up on a short screen, and that arithmetic was never
    covered: every bug in it was found by a user on their own screen."""

    def __init__(self, height=24, width=100, keys=()):
        self.h, self.w = height, width
        self.keys = list(keys)
        self.cells = [[" "] * width for _ in range(height)]
        self.frames = []                 # the screen as text, one entry per refresh

    # -- what curses gives a caller ------------------------------------------
    def getmaxyx(self):
        return self.h, self.w

    def addstr(self, y, x, text, attr=0):
        if not 0 <= y < self.h:
            raise curses.error("off screen")
        for i, ch in enumerate(text):
            if not 0 <= x + i < self.w:
                raise curses.error("off screen")
            self.cells[y][x + i] = ch

    def insstr(self, y, x, text, attr=0):
        self.addstr(y, x, text, attr)

    def chgat(self, *a, **kw):
        pass

    def clear(self):
        self.cells = [[" "] * self.w for _ in range(self.h)]

    # The main view erases rather than clears (clear() forces a full repaint on a real
    # terminal, which flickers).  Without this, nothing that draws the LIST could be
    # driven here at all - which is why nothing was, until App was.
    erase = clear

    def keypad(self, on):
        pass

    def timeout(self, ms):
        pass

    def refresh(self):
        self.frames.append(self.lines())

    def get_wch(self):
        if not self.keys:
            raise AssertionError("the dialog asked for a key and the test had none left")
        key = self.keys.pop(0)
        if key == "__NOINPUT__":
            raise curses.error("no input")
        return key

    # -- what a test asks it -------------------------------------------------
    def lines(self):
        return [("".join(row)).rstrip() for row in self.cells]

    def text(self):
        return "\n".join(self.lines())

    def frame(self, n=-1):
        return self.frames[n]

    def row_with(self, needle, frame=-1):
        """The whole line a piece of text landed on, in one drawn frame."""
        for line in self.frames[frame]:
            if needle in line:
                return line
        return None


def fake_screen(height=24, width=100, keys=(), theme=None):
    """A real Screen drawing on a FakeScr, so dialogs run exactly as they do for real."""
    from truffle.ui.screen import Screen
    scr = FakeScr(height, width, keys)
    return Screen(scr, "ascii", theme), scr


@contextlib.contextmanager
def fake_app(cfg, height=24, width=100, keys=()):
    """A real App on a FakeScr - the whole main screen, keys in and text out.

    App was the one thing no test ever built, and so `ui/listview.py` - the table, the
    scrollbar, the column widths - was only ever exercised by hand.  Two calls in its
    constructor want a terminal that curses has initialised: `flushinp` and the escape
    that turns bracketed paste on.  They are stubbed for the duration and put back."""
    from truffle.ui.app import App
    from truffle.ui import screen as screen_mod
    flushinp, paste = curses.flushinp, screen_mod.terminal.bracketed_paste
    curses.flushinp = lambda: None
    screen_mod.terminal.bracketed_paste = lambda on: None
    try:
        scr = FakeScr(height, width, keys)
        yield App(scr, cfg), scr
    finally:
        curses.flushinp = flushinp
        screen_mod.terminal.bracketed_paste = paste


class FakeWin(object):
    """Feeds a character stream to read_key the way curses would."""

    def __init__(self, text):
        self.buf = list(text)

    def timeout(self, ms):
        pass

    def get_wch(self):
        if not self.buf:
            raise curses.error("no input")
        return self.buf.pop(0)
