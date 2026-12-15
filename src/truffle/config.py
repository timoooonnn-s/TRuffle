"""truffle.conf -> Config.  Every option is documented in truffle.conf.example."""

import configparser
import dataclasses
import getpass
import locale
import os
import re
import shlex
import shutil
import time

from . import CONFIG_NAME, CONFIG_SECTION, INSTALL_DIR, STATE_NAME
from .theme import NAME_RE as THEME_NAME_RE, saved_theme, theme_exists

# How long TRuffle keeps the password, in minutes from when it was TYPED (D28): THE one
# number to change for the whole team (truffle.conf: password_lifetime).  600 = one working
# day, 0 = until exit.  Expiry never touches a running session or tmux pane.
PASSWORD_LIFETIME_MINUTES = 600

# How many MB of session logs the cleanup at start lets pile up (truffle.conf: log_max_mb):
# past it the oldest go.  Age alone (log_keep_days) does not stop a flood.  0 = no limit.
LOG_MAX_MB = 500

DEFAULTS = {
    "data": "data.csv",
    "columns": "Name, IP, subnet, aliases:Alias, comment",
    "user": "",
    "ssh_command": "ssh",
    "ssh_options": "",
    "session_log": "no",
    "log_dir": "",              # unset: <state_dir>/logs, so it follows state_dir
    "log_keep_days": "180",
    "log_max_mb": str(LOG_MAX_MB),
    "state_dir": "",
    "password_lifetime": str(PASSWORD_LIFETIME_MINUTES),
    "charset": "auto",
    "tmux": "yes",
    "console_hosts": "*-*-ts?-*",
    "theme": "truffle",
    "highlight": "yes",
    "highlight_command": "",    # empty: our own colouring.  e.g. "ct" for ChromaTerm
}
# Options the config review of 2026-12-06 took out: now fixed values (the Config defaults
# below) or gone with their feature.  An old truffle.conf that still sets one keeps
# working - the value is ignored, and `truffle --check` says so.
RETIRED_OPTIONS = ("data_max_age_days", "manual_user", "ssh_fallback", "connect_timeout", "ping_timeout",
                   "tmux_history", "tmux_mouse", "console_login", "console_port_base", "console_login_wait")
PATH_OPTIONS = ("data", "log_dir", "state_dir")       # relative = relative to the file that set it
CHARSET_SETTINGS = ("auto", "unicode", "ascii")


class ConfigError(Exception):
    pass


@dataclasses.dataclass
class Runtime:
    """What Ctrl-G flips while TRuffle runs - and therefore EXACTLY what a tmux pane has to
    be told on its command line.  truffle.conf is never written back, and a pane must not
    read it for any of these: a Ctrl-G change in TRuffle does not touch the file, so a pane
    that read the file would disagree with the window that started it.

    `pane_args` is what keeps the two in step: add a field here and give it a flag, and
    every pane is told about it.  Listing the flags at the call site is how one gets
    forgotten."""
    session_log: bool
    debug: bool
    charset_setting: str        # auto / unicode / ascii
    theme: str                  # themes/<theme>.conf - the one picked in Ctrl-G wins
    highlight: bool             # colours in what ssh shows (^G then c switches it)

    # field -> the `truffle --pane` flag that switches it on.  A field with a value rather
    # than an on/off (the charset, the theme) is handled in pane_args below.
    FLAGS = (("session_log", "--log"), ("debug", "--debug"), ("highlight", "--highlight"))

    @property
    def charset(self):
        """The symbol set in use: 'unicode' or 'ascii'."""
        return resolve_charset(self.charset_setting)

    def pane_args(self):
        """The arguments that tell one tmux pane what is switched on right now."""
        argv = [flag for name, flag in self.FLAGS if getattr(self, name)]
        if self.charset == "ascii":
            argv.append("--ascii")          # what TRuffle shows now, Ctrl-G included
        return argv + ["--theme", self.theme]


@dataclasses.dataclass
class Config:
    """The settings as the config files set them - read once and then left alone.
    What Ctrl-G flips while TRuffle runs lives in `live` (Runtime), never here."""
    live: "Runtime"             # what can change while TRuffle runs
    files: list                 # the config files that were read, in order
    data: str                   # the device list
    columns: list               # [(CSV header, table label)]
    user: str
    ssh_command: list
    ssh_options: list
    log_dir: str                # unset in truffle.conf: <state_dir>/logs
    log_keep_days: int          # session logs older than this are deleted at start, 0 = never
    log_max_mb: int             # past this the oldest session logs go at start, 0 = no limit
    state_dir: str
    password_lifetime: int      # minutes, 0 = until TRuffle exits
    tmux: bool
    console_hosts: list         # lower-case name patterns of terminal servers
    highlight_command: list     # [] = our own colouring, else e.g. ChromaTerm: ct
    # Fixed since the config review (2026-12-06) - no longer in truffle.conf:
    connect_timeout: int = 10           # seconds for a device to answer the ssh connection
    ping_timeout: int = 1               # seconds for a ping reply
    tmux_history: int = 20000           # scrollback lines per TRuffle tmux pane
    console_login: str = "{user}:{port}"    # the terminal-server login: timmy + line 12 -> timmy:7012
    console_port_base: int = 7000
    console_login_wait: int = 240       # seconds for a device behind a terminal server to answer
    retired: list = dataclasses.field(default_factory=list)    # retired options truffle.conf still sets
    config_file: str = None     # --config FILE, passed on to tmux panes
    started: float = dataclasses.field(default_factory=time.time)   # logs since then are "this session's"

    @property
    def debug_log(self):
        return os.path.join(self.state_dir, "debug.log")


def resolve_charset(setting):
    """auto -> unicode when the terminal speaks UTF-8, else ascii.  Needs setlocale() first."""
    if setting != "auto":
        return setting
    encoding = (locale.getpreferredencoding(False) or "").lower().replace("-", "").replace("_", "")
    return "unicode" if encoding == "utf8" else "ascii"


def parse_bool(value, option):
    v = value.strip().lower()
    if v in ("1", "yes", "true", "on"):
        return True
    if v in ("", "0", "no", "false", "off"):
        return False
    raise ConfigError("%s: expected yes or no, got '%s'" % (option, value))


def parse_int(value, option, lo, hi):
    try:
        n = int(value)
    except ValueError:
        raise ConfigError("%s: expected a number, got '%s'" % (option, value))
    if not lo <= n <= hi:
        raise ConfigError("%s: must be between %d and %d" % (option, lo, hi))
    return n


def parse_columns(spec):
    """'Name, aliases:Alias' -> [('Name', 'Name'), ('aliases', 'Alias')]"""
    columns = []
    for part in spec.split(","):
        key, _, label = part.partition(":")
        key, label = key.strip(), label.strip()
        if key:
            columns.append((key, label or key))
    if not columns:
        raise ConfigError("columns: at least one column is required")
    return columns


def valid_user(user):
    """A user name that cannot pass for an ssh option.  ':' is allowed (terminal servers)."""
    return bool(user) and not user.startswith("-") and re.match(r"^[^\s\x00-\x1f\x7f@]+$", user) is not None


def default_user():
    try:
        return getpass.getuser()          # already looks at $LOGNAME, $USER, ... first
    except Exception:
        return ""


def own_colouring(cfg):
    """Do WE colour what ssh shows?  Only when it is switched on and nothing else is doing
    the job: a `highlight_command` wraps ssh and colours the same stream, and two
    colourisers on one stream fight.  The rule was written out twice in connect.py, once
    in each direction."""
    return bool(cfg.live.highlight and not cfg.highlight_command)


def external_colouring(cfg):
    """... or does a `highlight_command` do it instead?"""
    return bool(cfg.live.highlight and cfg.highlight_command)


def highlight_problem(cfg):
    """None when the colouring can run, else what to tell the user.  Our own always can;
    a highlight_command has to be on PATH, and a site that set one and never installed it
    should be told rather than losing the colours silently."""
    if not cfg.highlight_command or shutil.which(cfg.highlight_command[0]):
        return None
    return "highlight_command: %s is not installed - colours in ssh output are off" % cfg.highlight_command[0]


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, STATE_NAME, CONFIG_NAME)


def read_config_files(paths):
    """Merge the [truffle] sections of the files that exist.  Returns (raw values, the
    folder each path option was set in, files read, retired options that were set)."""
    raw, bases, read, retired = dict(DEFAULTS), {}, [], []
    for path in paths:
        if not os.path.isfile(path):
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            with open(path, encoding="utf-8-sig") as f:
                parser.read_file(f, source=path)
        except (configparser.Error, OSError, UnicodeDecodeError) as e:
            raise ConfigError("cannot read %s: %s" % (path, e))
        if not parser.has_section(CONFIG_SECTION):
            raise ConfigError("%s: missing the [%s] section" % (path, CONFIG_SECTION))
        for key, value in parser.items(CONFIG_SECTION):
            if key in RETIRED_OPTIONS:
                retired.append("%s: %s" % (path, key))
                continue
            if key not in DEFAULTS:
                raise ConfigError("%s: unknown option '%s'" % (path, key))
            raw[key] = value.strip()
            if key in PATH_OPTIONS:
                bases[key] = os.path.dirname(os.path.abspath(path))
        read.append(path)
    return raw, bases, read, retired


def resolve_path(value, base):
    """~ is expanded; a relative path is relative to `base`, NEVER the current directory
    (D7) - otherwise it depends on where truffle happened to be started."""
    return os.path.normpath(os.path.join(base, os.path.expanduser(value)))


def command_words(value, program=False):
    """A command line from truffle.conf as argv words, split like a shell does.

    A value wrapped in quotes as a whole - `ssh_command = "ct ssh"` - is how many config
    formats write a value with a space, and it means the same as without the quotes: it
    used to become ONE program called "ct ssh", which does not exist (D52).  Only a
    program that really has a space in its path stays one word."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" and value[0] not in value[1:-1]:
        inner = value[1:-1].strip()
        if not (program and any(c.isspace() for c in inner) and shutil.which(inner)):
            value = inner
    return shlex.split(value)


def load_config(args):
    """Defaults <- truffle.conf next to the launcher <- ~/.config/truffle/truffle.conf
    <- --config FILE <- command line."""
    paths = [os.path.join(INSTALL_DIR, CONFIG_NAME), user_config_path()]
    if args.config:
        if not os.path.isfile(args.config):
            raise ConfigError("config file not found: %s" % args.config)
        paths.append(args.config)
    raw, bases, files, retired = read_config_files(paths)

    data = resolve_path(raw["data"] or DEFAULTS["data"], bases.get("data", INSTALL_DIR))
    if args.data:
        data = os.path.abspath(os.path.expanduser(args.data))     # typed on the command line: the CWD is meant
    state_home = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    state_dir = (resolve_path(raw["state_dir"], bases.get("state_dir", INSTALL_DIR)) if raw["state_dir"]
                 else os.path.join(state_home, STATE_NAME))
    # Unset, the session logs live in the state folder: XDG_STATE_HOME and `state_dir`
    # then move them too.  The old hard-coded default moved the state and left the logs
    # behind in ~/.local/state/truffle/logs.
    log_dir = (resolve_path(raw["log_dir"], bases.get("log_dir", INSTALL_DIR)) if raw["log_dir"]
               else os.path.join(state_dir, "logs"))
    user = raw["user"] or default_user()
    if user and not valid_user(user):
        raise ConfigError("user: '%s' is not a valid user name" % user)
    try:
        ssh_command = command_words(raw["ssh_command"], program=True) or ["ssh"]
        ssh_options = command_words(raw["ssh_options"])
    except ValueError as e:
        raise ConfigError("ssh_command/ssh_options: %s" % e)
    charset = "ascii" if args.ascii else (raw["charset"] or "auto").lower()
    if charset not in CHARSET_SETTINGS:
        raise ConfigError("charset: use auto, unicode or ascii")
    try:
        highlight_command = shlex.split(raw["highlight_command"])
    except ValueError as e:
        raise ConfigError("highlight_command: %s" % e)

    # The theme you picked in Ctrl-G beats truffle.conf: the file is the site's default,
    # the state folder holds your choice.  --theme beats both (and is how a pane is told).
    # A theme you picked beats truffle.conf - but only while it still exists.  A theme
    # that was deleted or renamed used to win for ever: every start said "not found" and
    # the site's `theme =` was ignored for that user from then on.
    remembered = saved_theme(state_dir)
    if remembered and not theme_exists(remembered):
        remembered = ""
    theme = (args.theme or remembered or raw["theme"] or DEFAULTS["theme"]).lower()
    if not THEME_NAME_RE.match(theme):
        raise ConfigError("theme: '%s' is not a theme name (letters, digits, - and _)" % theme)

    return Config(
        live=Runtime(
            session_log=args.log or parse_bool(raw["session_log"], "session_log"),
            debug=args.debug,
            charset_setting=charset,
            theme=theme,
            highlight=args.highlight or parse_bool(raw["highlight"], "highlight"),
        ),
        files=files,
        data=data,
        columns=parse_columns(raw["columns"]),
        user=user,
        ssh_command=ssh_command,
        highlight_command=highlight_command,
        ssh_options=ssh_options,
        log_dir=log_dir,
        log_keep_days=parse_int(raw["log_keep_days"], "log_keep_days", 0, 3650),
        log_max_mb=parse_int(raw["log_max_mb"], "log_max_mb", 0, 1000000),
        state_dir=state_dir,
        password_lifetime=parse_int(raw["password_lifetime"], "password_lifetime", 0, 1440),
        tmux=parse_bool(raw["tmux"], "tmux"),
        console_hosts=[p.lower() for p in re.split(r"[\s,]+", raw["console_hosts"]) if p],
        retired=retired,
        config_file=args.config,
    )
