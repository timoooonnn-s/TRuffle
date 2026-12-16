"""The dialog windows: login, terminal-server line, your own devices, groups, settings.  Each one draws on a
Screen, reads keys until it is done and returns what was chosen - no TRuffle state."""

import os

from ..config import valid_user
from ..console import console_user, parse_console_lines
from ..credentials import minutes_text
from ..inventory import DEVICE_LOGINS, clean
from ..state import CONSOLE_MODES, SERVER_MODES, valid_group_name
from .draw import fit, put, short_path
from .form import Entry, Err, Form, Gap, Note, Pick, Shown, WIDE_VALUE_X, wrapped


def edit_field(text, key, keep=None, limit=None):
    """A one-line text field after one key: the new text, or None when the key is not an
    edit.  A paste adds its first line only; `keep` filters what may be typed."""
    if key == "BACKSPACE":
        return text[:-1]
    if key == "CTRL_U":
        return ""
    if key == "PASTE":
        added = key.as_text(multiline=False)
    elif key is not None and len(key) == 1:
        added = key
    else:
        return None
    added = "".join(c for c in added if keep is None or keep(c))
    return (text + added)[:limit] if limit else text + added


# The sentences the save and console windows print under their fields.  They live here,
# next to login_hints(), so a test can measure every one of them against the room its
# window has without a terminal.
SAVE_LOGIN_TEXT = {"radius": "your RADIUS login, like the devices in the list",
                   "local": "the devices' local account, asked once and kept",
                   "manual": "ssh as the user below, you type the password"}
SAVE_CONSOLE_TEXT = "terminal server - the console window asks"
SAVE_NOTE = "Only for you - the device list stays as it is."


def server_login_text(server_mode, who, sep="·"):
    """The line under the console window's Terminal server field.  who: the user it logs
    in as ("timmy:7012"), or "" when no login is held yet."""
    return "%s  %s  %s" % ("your RADIUS login" if server_mode == "radius" else "its local account",
                           sep, who or "asked once and kept")


def device_login_text(mode, user, local_user=None):
    """The line under the console window's Device login field."""
    if mode == "radius":
        return "RADIUS (%s), TRuffle types it" % user
    if mode == "local":
        return ("its local account %s, TRuffle types it" % local_user if local_user
                else "its local account, asked once and kept")
    return "you log in at the device yourself"


def login_hints(lifetime=0, local_for=None, which=""):
    """The lines under the two fields of the login window.  Separate from the drawing so
    their length can be checked against the window without a terminal: every one of them
    has to fit, and the window wraps them instead of cutting them off."""
    return ["In memory only, never written to disk",
            "Forgotten %s after you typed it, or when you quit" % minutes_text(lifetime)
            if lifetime else "Forgotten when TRuffle exits",
            "Empty password: you type it at the device" if local_for
            else "Empty password: ssh asks at every login"] + ([which] if which else [])


def login_dialog(screen, user, local_for=None, error=None, server=None, local_server=None, local_device=None,
                 lifetime=0):
    """Ask user + password.  Returns (user, password or None) or None on ESC.
    local_for: the terminal server name - then it asks for a device's local account.
    server: the terminal server this RADIUS login is asked for.
    local_server: the terminal server whose OWN local account it asks for (D54).
    local_device: the same local account, for your devices set to it (D56).
    lifetime: password_lifetime in minutes, for the line that says how long it is kept."""
    entry = [user or "", ""]
    # `field` is an index into `rows`, and NOTHING else.  It used to index `entry` as well,
    # which held while the two fields happened to be rows 0 and 1; putting a blank between
    # them moved the password to row 2 and `entry[2]` took TRuffle down with it.  The rows
    # say which field they are, the way the save window's do.
    start_on_password, field = bool(entry[0]), None
    which = ("Only the device - not the terminal server in front of it." if local_for
             else "Only the terminal server, not the device behind it." if local_server
             else "Your devices set to local, and consoles that take it." if local_device
             else "For the terminal server %s." % server if server else "")
    title, subtitle = (("Local account", "device behind %s" % local_for) if local_for
                       else ("Local account", "terminal server %s" % local_server) if local_server
                       else ("Local account", local_device) if local_device
                       else ("Login", "your RADIUS login") if server
                       else ("Login", "asked once per session"))
    form = Form(screen, title, subtitle)
    keys = (("Enter", "OK"), ("Tab", "next field"), ("ESC", "cancel"))
    while True:
        # A blank BETWEEN the two fields, as the console window has between its two
        # choices: run together, a label-and-box on each line reads as one block and the
        # window looks cramped however much room is around it (user, twice).
        user_row = Entry("Username", entry[0])
        pass_row = Entry("Password", entry[1], mask=True)
        rows = [user_row, Gap(), pass_row, Err(error), Gap()]
        rows += [Note(hint) for hint in login_hints(lifetime, local_for, which)]
        if field is None or not rows[field].focus:
            field = rows.index(pass_row if start_on_password else user_row)
        form.draw(rows, field, keys)
        key = screen.read_key(-1)
        if key == "ESC":
            return None
        if key in ("TAB", "BTAB", "UP", "DOWN"):
            field = form.move(key, rows, field)
        elif key == "ENTER":
            if rows[field] is user_row:
                field = rows.index(pass_row)
            elif not valid_user(entry[0]):
                error, field = "Please enter a valid username.", rows.index(user_row)
            else:
                return entry[0], (entry[1] or None)
        else:
            at = 0 if rows[field] is user_row else 1
            edited = edit_field(entry[at], key)
            entry[at] = entry[at] if edited is None else edited


def save_dialog(screen, address, name, login, user, saved=False, error=None, is_console=lambda name: False):
    """One of your own devices (D55, D56): its name and who logs in - your RADIUS login,
    the devices' local account, or manual (ssh as `user`, you type the password).  Up /
    Down / Tab move, Left / Right change the login, typing on it edits the name.  saved:
    it is in your list already, ^D forgets it.  A name is_console() calls a terminal
    server has no login line - the console window asks who logs in there.  Returns
    (name, login, user or None), "forget", or None on ESC."""
    li = DEVICE_LOGINS.index(login) if login in DEVICE_LOGINS else 0
    entry = {"name": name, "user": user or ""}
    field = None                               # set to the Name row once the rows exist
    form = Form(screen, "Device" if saved else "Save device", "your own list")
    while True:
        console = is_console(clean(entry["name"]))
        login = "radius" if console else DEVICE_LOGINS[li]
        manual = login == "manual"
        name_row = Entry("Name", entry["name"])
        login_row = Pick("Login", login, focus=not console,
                         hint=SAVE_CONSOLE_TEXT if console else SAVE_LOGIN_TEXT[login])
        user_row = Entry("User", entry["user"]) if manual else None
        rows = [Shown("Address", address), Gap(), name_row, Gap(), login_row]
        rows += ([Gap(), user_row] if user_row else []) + [Err(error), Gap(), Note(SAVE_NOTE)]
        # rows.index, not a literal 1: the index of the Name row is a fact about the list
        # built three lines up, and a row added above it would have moved the focus to the
        # wrong place without a word.
        if field is None or not rows[field].focus:    # its row is not there this frame
            field = rows.index(name_row)
        keys = [("Enter", "save")] + ([] if console else [("Tab", "next"), (screen.sym["lr"], "login")])
        keys += ([("^D", "forget")] if saved else []) + [("ESC", "cancel")]
        form.draw(rows, field, keys)

        key = screen.read_key(-1)
        if key == "ESC":
            return None
        if key == "CTRL_D" and saved:
            return "forget"
        if key in ("LEFT", "RIGHT") and rows[field] is login_row:
            li = (li + (-1 if key == "LEFT" else 1)) % len(DEVICE_LOGINS)
        elif key in ("TAB", "BTAB", "UP", "DOWN"):
            field = form.move(key, rows, field)
        elif key == "ENTER":
            if not clean(entry["name"]):
                error, field = "Please enter a name.", rows.index(name_row)
            elif manual and not valid_user(entry["user"]):
                error, field = "Please enter the user ssh logs in as.", rows.index(user_row)
            else:
                return clean(entry["name"]), login, entry["user"] if manual else None
        else:
            # typing on the login row goes to the name, like on the console window's (D54)
            on_user = rows[field] is user_row
            which = "user" if on_user else "name"
            edited = edit_field(entry[which], key, limit=64)
            if edited is not None:
                field = field if on_user else rows.index(name_row)
                entry[which], error = edited, None


def console_dialog(screen, cfg, servers, mode, user, local_user, others=0, server_mode="radius",
                   server_user=None):
    """Which line of each terminal server, and the two logins - the server's own (D54) and
    the device behind the line (D47).  servers: [(name, lines typed last time), ...].  Up /
    Down / Tab move, Left / Right change the login in focus (on a line: the device login,
    as before D54); digits type the lines ("3 7 12", "3-5").  An empty line field means
    the server's own command line.  Returns ([[line, ...] per server], mode, server_mode)
    or None on ESC."""
    texts = [text for _, text in servers]
    mi = CONSOLE_MODES.index(mode) if mode in CONSOLE_MODES else 0
    si = SERVER_MODES.index(server_mode) if server_mode in SERVER_MODES else 0
    n, many = len(servers), len(servers) > 1
    field = lines_field = 0
    error = None
    form = Form(screen, "Consoles" if many else "Console",
                "%d terminal servers" % n if many else servers[0][0], width=74)
    keys = (("Enter", "connect"), ("Tab", "next"), (screen.sym["lr"], "login"), ("ESC", "cancel"))
    while True:
        mode, server_mode = CONSOLE_MODES[mi], SERVER_MODES[si]
        parsed = [parse_console_lines(cfg, text)[0] for text in texts]      # [] = the server itself
        first = next((ls[0] for ls in parsed if ls), None)
        ts_user = user if server_mode == "radius" else server_user
        who = (console_user(cfg, ts_user, first) if ts_user and first else
               "%s:<port>" % ts_user if ts_user else "")
        panes = sum(len(ls) for ls in parsed if ls) + others
        if error:
            info = Err(error)
        elif panes > 1:
            info = Note("%d tmux panes%s, the same two logins for all consoles"
                        % (panes, " (%d of them ssh)" % others if others else ""))
        elif not any(parsed):
            info = Note("No line: ssh to the terminal server's own CLI. A line is its port: 12 -> %d"
                        % (cfg.console_port_base + 12))
        else:
            info = Note("Line = the port on the terminal server: 12 -> %d. Several: 3 7 12"
                        % (cfg.console_port_base + 12))
        rows = [Entry(name if many else "Lines", texts[i], value_x=WIDE_VALUE_X, field_width=23,
                      extra="%d panes" % len(parsed[i]) if parsed[i] and len(parsed[i]) > 1 else "")
                for i, (name, _) in enumerate(servers)]
        # The two logins, in the order they happen (D47); the terminal server's is a choice
        # since D54 - lab terminal servers have a local account instead of RADIUS.
        # A blank between them, not just under the pair: each is a choice with its own
        # sentence, and run together the four lines read as one block of four.
        server_pick = Pick("Terminal server", server_mode, value_x=WIDE_VALUE_X,
                           hint=server_login_text(server_mode, who, screen.sym["sep"]))
        rows += [Gap(), server_pick, Gap(),
                 Pick("Device login", mode, value_x=WIDE_VALUE_X,
                      hint=device_login_text(mode, user, local_user)),
                 Gap(), info]
        form.draw(rows, field, keys)

        key = screen.read_key(-1)
        if key == "ESC":
            return None
        if key in ("LEFT", "RIGHT"):
            step = -1 if key == "LEFT" else 1
            # The row itself, not its label: comparing the text meant the heading was
            # written twice and a reworded one would have changed which choice the arrow
            # keys moved, silently.
            if rows[field] is server_pick:
                si = (si + step) % len(SERVER_MODES)
            else:
                mi = (mi + step) % len(CONSOLE_MODES)
        elif key in ("TAB", "DOWN", "BTAB", "UP"):
            field = form.move(key, rows, field)
            if field < n:
                lines_field = field
        elif key == "ENTER":
            chosen = []
            for i, text in enumerate(texts):
                lines, why = parse_console_lines(cfg, text)
                if lines is None:
                    field = lines_field = i
                    error = ("%s: %s" % (servers[i][0], why)) if many else why
                    break
                chosen.append(lines)
            else:
                return chosen, CONSOLE_MODES[mi], SERVER_MODES[si]
        else:
            edited = edit_field(texts[lines_field], key, keep=lambda c: c.isdigit() or c in " ,-", limit=40)
            if edited is not None:
                field = lines_field          # typing on a login row goes back to the lines
                texts[field], error = edited, None


def row_text(value, extra, room=None, more="\u2026"):
    """One settings row's right-hand side: the value, and after it the extra - a path
    shortened to `room` from its end, anything else as it is."""
    if not extra:
        return value
    return "%s  %s" % (value, short_path(extra, room, more) if os.path.isabs(extra) else extra)


def settings_window(screen, rows):
    """Draw the settings window once and return the key pressed.  rows are
    (key, label, value, extra); a value of "on" is highlighted.  An `extra` that is an
    absolute path is written with `~` for $HOME and, if the column is still too narrow,
    kept from its END - the log directory is the one value in here that says nothing at
    all when it is cut from the right."""
    scr, th, sym = screen.scr, screen.th, screen.sym
    # max(40, ...) here once won over the screen it had to fit in, and below 36 columns the
    # window was drawn wider than the terminal with its right frame off the edge.
    room = max(10, scr.getmaxyx()[1] - 6)
    # The key column is as wide as the widest key, +1 so the label clears it.  It used to
    # be a hard-coded 4, and the theme row's key IS four ("<> t"), so that row alone came
    # out as "<> tTheme" - at every width, 80 and 100 included.
    key_w = max(len(key) for key, _, _, _ in rows)
    label_x = 3 + key_w + 1
    # As wide as the longest row needs (paths with $HOME as ~), between 56 and 96 columns,
    # and never wider than the screen.  8: the two gaps and the right margin.
    texts = [row_text(value, extra) for _, _, value, extra in rows]
    label_w = min(34, max(len(label) for _, label, _, _ in rows))
    width = min(room, max(56, min(96, label_x + 8 + label_w + max(len(t) for t in texts))))
    # A narrow screen pays from the labels.  Every column is then clamped to the window:
    # a floor that wins over the room actually available is exactly how the frame came to
    # be drawn through, so there is no floor here that the width cannot overrule.
    label_x = min(label_x, max(3, width - 5))
    # The value keeps thirteen columns: with only the frame reserved the labels ate the
    # column the log path needs, and at thirteen `short_path` can still start its tail at
    # a folder boundary ("…/logs" rather than "…logs"), which is the whole point of it.
    label_w = max(0, min(label_w, width - label_x - 15))
    value_x = min(label_x + label_w + 2, max(0, width - 3))
    budget = max(0, width - value_x - 3)
    note = wrapped("Not saved - put it in truffle.conf to keep it", width - 6)
    if len(rows) + 7 + len(note) - 1 > scr.getmaxyx()[0]:
        note = [fit(note[0], width - 6, sym["more"]).rstrip()]
    y0, x0 = screen.draw_window("Settings", "for this TRuffle only", len(rows) + 7 + len(note) - 1, width)
    for i, (key, label, value, extra) in enumerate(rows):
        y = y0 + 2 + i
        put(scr, y, x0 + 3, fit(key, max(0, width - 4), sym["more"]), th.win_key)
        put(scr, y, x0 + label_x, fit(label, label_w, sym["more"]).rstrip(), th.win_label)
        text = row_text(value, extra, max(0, budget - len(value) - 2), sym["more"])
        put(scr, y, x0 + value_x, fit(text, budget, sym["more"]).rstrip(),
            th.win_key if value == "on" else th.win_hint)
    for i, line in enumerate(note):
        # fit(): `wrapped` will not wrap below ten columns, so on a narrower window its
        # lines come back wider than the window and ran past the right frame.
        put(scr, y0 + len(rows) + 3 + i, x0 + 3,
            fit(line, max(0, width - 6), sym["more"]).rstrip(), th.win_hint)
    screen.draw_keys(y0 + len(rows) + 4 + len(note), x0 + 3, (("ESC", "close"),), right=x0 + width - 2)
    scr.refresh()
    return screen.read_key(-1)


GROUP_NOTE = "^P lists what you saved; @name in the search finds a group too. Enter opens them all in tmux."
# What `saved_picker` says when you have saved nothing at all: the two ways to put
# something in it, because an empty window that only says "empty" teaches nobody.
SAVED_EMPTY = ("Nothing saved yet.", "",
               "A group is a set of devices you open together, one tmux pane each:",
               "mark 2 or more with Tab, then ^P.",
               "",
               "A device of your own is an address that is not in the list:",
               "type it in the search, then ^N.")
# The marks the search and the device list already use for the two kinds.
SAVED_MARKS = {"group": "@", "device": "*"}


def saved_picker(screen, rows, at=0):
    """^P with no marks: what you saved - your groups (@) and your own devices (*), in
    one window, because neither was findable without knowing it was there (user,
    2026-12-08).  rows: [(kind, name, detail), ...], kind "group" or "device".  Returns
    ("open" | "delete", kind, name), or None on ESC."""
    scr, th, sym = screen.scr, screen.th, screen.sym
    at = max(0, min(at, len(rows) - 1))
    while True:
        h, w = scr.getmaxyx()
        bw = min(76, w - 6)
        if not rows:
            lines = [line for text in SAVED_EMPTY for line in wrapped(text, bw - 6)]
            y0, x0 = screen.draw_window("Yours", "", len(lines) + 5, bw)
            for i, line in enumerate(lines):
                # fit(): `wrapped` stops wrapping at ten columns and these then came back
                # wider than the window, over its right frame.
                put(scr, y0 + 2 + i, x0 + 3, fit(line, max(0, bw - 6), sym["more"]).rstrip(),
                    th.win_label if i == 0 else th.win_hint)
            screen.draw_keys(y0 + len(lines) + 3, x0 + 3, (("ESC", "close"),), right=x0 + bw - 2)
            scr.refresh()
            if screen.read_key(-1) != "RESIZE":
                return None
            continue
        shown = max(1, min(len(rows), h - 8))
        top = max(0, min(at - shown + 1, len(rows) - shown)) if at >= shown else 0
        name_w = min(24, max(len(name) for _, name, _ in rows) + 2)
        groups = sum(1 for kind, _, _ in rows if kind == "group")
        y0, x0 = screen.draw_window("Yours", "%d group%s, %d device%s"
                                    % (groups, "" if groups == 1 else "s",
                                       len(rows) - groups, "" if len(rows) - groups == 1 else "s"),
                                    shown + 5, bw)
        for i, (kind, name, detail) in enumerate(rows[top:top + shown]):
            y, selected = y0 + 2 + i, top + i == at
            # "@ber-core  ber-core-01, ber-core-02" or "*sw1  10.1.2.3"
            text = "%s  %s" % (fit(SAVED_MARKS[kind] + name, name_w, sym["more"]), detail)
            put(scr, y, x0 + 2, " " + fit(text, bw - 6, sym["more"]) + " ",
                th.field if selected else th.win_hint)
        screen.draw_keys(y0 + shown + 3, x0 + 3, (("Enter", "show"), ("Del", "forget"), ("ESC", "close")),
                         right=x0 + bw - 2)
        scr.refresh()
        key = screen.read_key(-1)
        if key == "ESC":
            return None
        kind, name, _ = rows[at]
        if key == "ENTER":
            return ("open", kind, name)
        # Not Backspace: it means "back" in every other window of TRuffle, and here it
        # offered to delete what was selected instead.
        if key == "DELETE":
            return ("delete", kind, name)
        if key in ("UP", "BTAB"):
            at = (at - 1) % len(rows)
        elif key in ("DOWN", "TAB"):
            at = (at + 1) % len(rows)


def group_dialog(screen, devices, name="", existing=(), error=None):
    """Save the marked devices as a group (^P): ask its name.  devices: their names
    in pane order; existing: the groups you have.  Returns the name, or None on ESC."""
    form = Form(screen, "Save group", "%d devices, in this pane order" % len(devices))
    while True:
        name_row = Entry("Name", name, prefix="@")
        rows = [Note(", ".join(devices)), Gap(), name_row, Err(error), Gap()]
        if existing:
            rows.append(Note("Yours: " + ", ".join(existing)))
        rows.append(Note(GROUP_NOTE))
        form.draw(rows, rows.index(name_row), (("Enter", "save"), ("ESC", "cancel")))
        key = screen.read_key(-1)
        if key == "ESC":
            return None
        if key == "ENTER":
            if not valid_group_name(name):
                error = "Letters, digits and - _ . only, up to 32 - it follows the @ in the search."
            else:
                return name
        else:
            edited = edit_field(name, key, keep=valid_group_name, limit=32)
            if edited is not None:
                name, error = edited, None
