"""TRuffle: Device Manager - a curses manager for network devices for use over plain SSH sessions.

Python 3.8+, standard library only (R1).  The `truffle` file next to `src/` starts it.

How the package is cut, from the bottom up - a module only imports the ones above it:

    colour        the colour maths: the xterm cube, blending, contrast
    theme         a theme file -> every colour the program draws with
    config        truffle.conf -> Config         Runtime     what Ctrl-G flips while it runs
    inventory     the device list (CSV) -> Device
    search        the search language
    results       PING / SSH results in memory   state        the per-user files (locked)
    credentials   the password and how long it is kept
    terminal      the plain terminal outside curses
    ping          ping, its verdict, ping several at once
    highlight     colours in what ssh shows
    session       ssh in a pseudo-terminal       console      the terminal-server login
    logs          session and debug logs         connect      one ssh attempt and its outcome
    handover      the login for tmux panes       tmux         tmux sessions and panes
    pane          what runs inside one tmux pane
    ui/           the curses screens
    cli           the command line

`colour` and `theme` sit ABOVE config on purpose: config validates the theme name and reads
the one you picked, and tmux and highlight need a theme too, so a theme cannot live in ui/.

Renaming the program: everything structural is in the block of constants below, plus the
`truffle` launcher, the `src/truffle` folder and the BANNER in ui/theme.py.  The product
name in messages and docstrings is prose - change it by hand, for tone.
"""

import os

VERSION = "2.8.0"           # bump before building a bundle

# -- the name, in one place ----------------------------------------------------
NAME = "truffle"                        # the lower-case program name: files, dirs, prefixes
TITLE = "TRuffle: Device Manager"       # the top bar and --check
CREDIT = "by Timmy & Ruffy"

CONFIG_NAME = NAME + ".conf"            # truffle.conf
CONFIG_SECTION = NAME                   # its [truffle] section
STATE_NAME = NAME                       # ~/.config/truffle, ~/.local/state/truffle
TMUX_PREFIX = NAME + "-"                # tmux session names: truffle-143000
TMUX_OPTION = "@" + NAME + "-"          # tmux session options: @truffle-sync
RUNTIME_PREFIX = NAME + "-"             # the handover's 0700 directory
EXPORT_PREFIX = NAME + "-export-"       # truffle-export-20261215-143000.csv

def private_dir(path):
    """Create `path`, and anything above it that we create on the way, 0700 - so nobody
    else can even LIST it.

    os.makedirs applies its `mode` to the last component only; everything above it gets
    the umask default.  A fresh install therefore left ~/.local/state/truffle at 0755 with
    a 0700 logs folder inside, which kept the logs private but not their NAMES - every
    device someone had a session with, and when, readable by anyone on the box.

    A directory that is already there keeps the mode it has.  A log folder an
    administrator put somewhere deliberate, with a mode they chose, is their decision."""
    missing, at = [], os.path.abspath(path)
    while not os.path.isdir(at):
        missing.append(at)
        parent = os.path.dirname(at)
        if parent == at:
            break
        at = parent
    os.makedirs(path, mode=0o700, exist_ok=True)
    for folder in missing:
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass                # someone else owns it, or it went away: not ours to fix


# The install folder: the one holding the `truffle` launcher, truffle.conf and data.csv.
INSTALL_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
LAUNCHER = os.path.join(INSTALL_DIR, NAME)               # what tmux panes and the recorder run
THEME_DIR = os.path.join(INSTALL_DIR, "themes")          # themes/<name>.conf
