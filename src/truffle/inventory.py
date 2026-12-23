"""The device list: a CSV file -> Device objects, plus the plausibility check."""

import csv
import io
import os
import re
import time

from . import INSTALL_DIR
from .config import valid_user

CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
IPV4_LIKE = re.compile(r"^[0-9.]+$")
HOST_RE = re.compile(r"^[A-Za-z0-9_.:%-]+$")
HOSTNAME_RE = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)+$")     # at least one dot
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]+$")                          # one label: the same, dotless
# Where a search word may be split (see search.anchored_positions).
BOUNDARY = " -_./:@"


class DataError(Exception):
    pass


def clean(value):
    """A CSV value as text for the screen: control characters become spaces."""
    return CONTROL_CHARS.sub(" ", value or "").strip()


def valid_host(host):
    """Hosts come from a shared CSV: never let one look like a command line option."""
    return bool(host) and len(host) <= 253 and not host.startswith("-") and HOST_RE.match(host) is not None


def segments_of(text):
    """The text cut at the separators, as (offset, part) - 'ab-12-s34' becomes
    (0,'ab') (3,'12') (6,'s34').  A search word may only jump between these."""
    parts, start = [], 0
    for i, ch in enumerate(text):
        if ch in BOUNDARY:
            if i > start:
                parts.append((start, text[start:i]))
            start = i + 1
    if len(text) > start:
        parts.append((start, text[start:]))
    return parts


# Who logs in at a device you saved yourself (D56): your RADIUS login, the device's local
# account (the one the console window uses), or you by hand - ssh as a user, you type the password.
DEVICE_LOGINS = ("radius", "local", "manual")


def typed_target(text):
    """(user or None, host) when the search is one address to connect to (D55): a whole
    IPv4 address or a hostname with a dot, `user@` in front if you like.  None for
    anything else - a plain word like "ber" is a search, and so is "10.1.2"."""
    text = text.strip()
    if not text or any(c.isspace() for c in text):
        return None
    user, at, host = text.rpartition("@")
    if at and not valid_user(user):
        return None
    if IPV4_LIKE.match(host):
        ok = len(host.split(".")) == 4 and address_issue(host) is None
    else:
        ok = (len(host) <= 253 and HOSTNAME_RE.match(host) is not None and not host.startswith("-")
              and any(c.isalpha() for c in host))
    return (user or None, host) if ok else None


def host_label(host):
    """The first label of a hostname - what a device is usually called.  Empty for an
    address: 10.1.2.3 is not a name, and a device at one has to be named by hand."""
    host = host or ""
    return "" if IPV4_LIKE.match(host) else host.split(".")[0]


def host_for_name(host, name):
    """`host` with its first label replaced by `name`: the address that goes with the name
    just typed, so the pair stays consistent without typing it twice.

    Only the label - the domain is kept, because that is the part the window cannot guess.
    An address is left alone: a device renamed to core-01 is still at 10.1.2.3."""
    rest = (host or "").split(".")[1:]
    if not name or not rest or IPV4_LIKE.match(host or ""):
        return host
    return ".".join([name] + rest)


def address_problem(address):
    """Why this cannot be a device's address, short enough for a window's one error line -
    or None.  The search's answer to the same question is `typed_problem`, and it is
    longer on purpose: in a window you are entering an address, not searching, so "on its
    own is a search" would be about something you are not doing."""
    address = (address or "").strip()
    if not address:
        return "Please enter an address."
    if typed_target(address) == (None, address):
        return None
    if LABEL_RE.match(address):
        return "%s needs its domain, or the device's IP" % address
    if IPV4_LIKE.match(address) and len(address.split(".")) != 4:
        return "%s is not a whole IPv4 address" % address
    return "%s cannot be used as an address" % address


def typed_problem(text):
    """Why the search is not one address to connect to or save, in words for the screen -
    or None when `typed_target` does read it as one.

    The rule and the sentence that explains it belong together.  ^N answered every one of
    these with "this device is in the list already", which is not what is wrong with any of
    them and, with no device selected at all, not even true - a hostname typed without its
    domain was refused as a device that exists (user, 2026-12-22)."""
    text = text.strip()
    if typed_target(text) is not None:
        return None
    if not text:
        return "^N saves an address you type in the search: 10.1.2.3, sw1.lab.example, admin@10.1.2.3"
    if any(c.isspace() for c in text):
        return "'%s' is a search of several words, not one address to save" % text
    user, at, host = text.rpartition("@")
    if at and not user:
        return "Nothing in front of the @ - the form is user@host, like admin@10.1.2.3"
    if at and not valid_user(user):
        return "'%s' is not a user ssh can log in as - the form is user@host, like admin@10.1.2.3" % user
    if not host:
        return "Nothing after the @ - the form is user@host, like admin@10.1.2.3"
    if host.startswith("-"):
        return "'%s' starts with '-', which ssh would read as an option of its own" % host
    if not valid_host(host):
        return ("That address is too long for a hostname - 253 characters at most" if len(host) > 253
                else "'%s' has characters a hostname or an address cannot have" % host)
    if host.endswith(".") and typed_target(text.rstrip(".")) is not None:
        # The absolute form of a name (sw1.lab.example.) is a real thing to type, and the
        # only thing wrong with it here is the dot.
        return "'%s' ends with a dot - leave it off" % host
    if IPV4_LIKE.match(host):
        if len(host.split(".")) != 4:
            return "'%s' is part of an IPv4 address - all four parts, like 10.1.2.3" % host
        # address_issue words the rest (a part over 255, leading zeros).  Its sentences are
        # written to follow a device name, so the dash it puts in front of them goes.
        return (address_issue(host) or "").lstrip("- ") or "'%s' is not a valid IPv4 address" % host
    if LABEL_RE.match(host):
        # The one the bug report was about: a hostname on its own stays a search (D55), so
        # ^N has nothing to save - say what WOULD work instead of claiming it exists.
        return ("'%s' on its own is a search - save it with its domain (%s.example.com) or by its IP"
                % (host, host))
    if not any(c.isalpha() for c in host):
        return "'%s' is neither a hostname nor a whole IPv4 address" % host
    return "'%s' is not a hostname TRuffle can use" % host


class Device(object):
    """One row of the device list.  The lower-case cells and their segments are worked
    out once here, so the search does no per-keystroke preparation.  origin: "csv", one
    of your saved devices ("saved"), or the address you typed in the search ("typed", D55);
    login: who logs in (DEVICE_LOGINS, D56) - "radius" for every CSV device; user: the ssh
    user of a "manual" one, who types the password at the device.

    A group row (@name, "group") is a Device too, because the list draws, sorts and selects
    one kind of row.  It stands for devices rather than being one, so everything that walks
    the view has to leave it out - `is_group` and `markable` are how, instead of each place
    spelling the origins out and one of them forgetting."""
    __slots__ = ("values", "host", "name", "cells", "lcells", "lsegments", "search", "origin", "login", "user")

    def __init__(self, values, host, name, cells, origin="csv", login="radius", user=None):
        self.values = values                  # every CSV column, header -> value
        self.host = host                      # the ssh / ping target
        self.name = name                      # the device name, or the host without one
        self.cells = cells                    # the visible columns, in table order
        self.origin, self.login, self.user = origin, login, user
        self.lcells = [c.lower() for c in cells]
        self.lsegments = [segments_of(c) for c in self.lcells]
        self.search = "\x00".join(self.lcells)          # \x00: a word never matches across two columns

    @property
    def is_group(self):
        """A group ROW: Enter opens it, nothing connects to it."""
        return self.origin == "group"

    @property
    def markable(self):
        """Can a mark on this row be spent?  ssh and ping need a device that is in a list:
        a typed address is not one until ^N saves it (D55), and a group row's devices are
        in the view themselves.  A mark on either only made the counters disagree."""
        return self.origin not in ("typed", "group")

    @property
    def key(self):
        """Identity for favourites, history and marks - the seam between who a device is
        and how it is displayed (D30 was an identity bug)."""
        return self.name or self.host


def read_text(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise DataError("cannot read %s: %s" % (path, e.strerror or e))
    # UTF-8 (with or without BOM) first, then what Excel on Windows writes.  latin-1
    # last: cp1252 cannot decode five byte values.
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def data_age(path):
    """(whole days since the device list was last written, that time), or (None, None).

    The list is a hand-run export: when nobody runs it any more, nothing in TRuffle looks
    different - every device is still there, just older than the network.  The file's
    mtime is the only sign, so it is read once per load and shown where it is noticed."""
    try:
        written = os.stat(path).st_mtime
    except OSError:
        return None, None
    return max(0, int((time.time() - written) // 86400)), written


def days_text(days):
    """'today', '1 day', '43 days' - never '1 days'."""
    return "today" if days == 0 else "1 day" if days == 1 else "%d days" % days


def days_ago(days):
    """'today', '1 day ago', '43 days ago' - never 'today ago'."""
    return "today" if days == 0 else "%s ago" % days_text(days)


def detect_delimiter(header_line):
    best, count = ";", 0
    for d in (";", ",", "\t", "|"):
        c = header_line.count(d)
        if c > count:
            best, count = d, c
    return best


def read_table(path, report=None):
    """(headers, rows of {header: value}); the delimiter is guessed from the header line,
    blank and '#' lines are skipped.  `report` receives the delimiter, each row's CSV
    line and field-count problems."""
    if not os.path.isfile(path):
        hint = ""
        if os.path.isfile(os.path.join(INSTALL_DIR, "data.example.csv")):
            hint = " - copy data.example.csv to data.csv to start"
        raise DataError("device list not found: %s%s" % (path, hint))
    text = read_text(path)
    # The header line by the same rule the reader below uses - blank and '#' lines are
    # skipped.  A comment above the header used to decide the delimiter: one comma in it
    # beat a ';' header, and the list then had "no 'IP' column".
    first = next((line for line in text.splitlines()
                  if line.strip() and not line.lstrip().startswith("#")), None)
    if first is None:
        if text.strip():
            raise DataError("device list has no header line, only blank and '#' lines: %s" % path)
        raise DataError("device list is empty: %s" % path)
    delimiter = detect_delimiter(first)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    headers, rows = None, []
    report = {} if report is None else report
    report.update(delimiter=delimiter, lines=[], issues=[])
    try:
        for record in reader:
            if not any(cell.strip() for cell in record) or record[0].lstrip().startswith("#"):
                continue
            if headers is None:
                headers = unique_headers(record)
                continue
            rows.append(dict((h, clean(record[i]) if i < len(record) else "") for i, h in enumerate(headers)))
            report["lines"].append(reader.line_num)
            if len(record) != len(headers):
                report["issues"].append("line %d: %d fields, the header has %d%s" % (
                    reader.line_num, len(record), len(headers),
                    " (a '%s' inside a value?)" % delimiter if len(record) > len(headers) else ""))
    except csv.Error as e:
        raise DataError("%s, line %d: %s" % (path, reader.line_num, e))
    if headers is None:
        raise DataError("device list has no header line: %s" % path)
    return headers, rows


def unique_headers(record):
    """Header names, cleaned; an empty one is named columnN, a repeated one gets a '_'."""
    headers, seen = [], set()
    for i, h in enumerate(record):
        h = clean(h) or "column%d" % (i + 1)
        while h.lower() in seen:
            h += "_"
        seen.add(h.lower())
        headers.append(h)
    return headers


def find_header(headers, wanted):
    wanted = wanted.strip().lower()
    return next((h for h in headers if h.lower() == wanted), None)


def build_devices(headers, rows, cfg):
    """(devices, columns [(header, label)], warnings, picked {"name": h, "host": h}).
    The column LABELLED Name / IP in `columns` is the name / ssh target, before any header
    called so (D30) - that is what makes an Infoblox export work with one config line."""
    warns = []
    columns, by_label = [], {}
    for key, label in cfg.columns:
        h = find_header(headers, key)
        if h is None:
            warns.append("column '%s' not found in the device list" % key)
        else:
            columns.append((h, label))
            by_label.setdefault(label.strip().lower(), h)

    host_h = by_label.get("ip")
    for alt in ("ip", "host", "hostname", "address", "ip address"):
        host_h = host_h or find_header(headers, alt)
    if host_h is None:
        raise DataError("no 'IP' column in the device list (found: %s)"
                        "  - label one with  columns = <header>:IP" % ", ".join(headers))
    name_h = by_label.get("name") or find_header(headers, "name")
    if name_h is None:
        # Said out loud: silently, a SUBNET first column gave a whole subnet one identity.
        name_h = headers[0]
        warns.append("no 'Name' column: using '%s' as the device name"
                     " - set it with  columns = <header>:Name" % name_h)
    # Under two columns found: `columns` is for another list - show name and address (D32).
    if len(columns) < 2:
        if columns:
            warns.append("only %d of the configured columns exist in this list, so the table "
                         "falls back to the device name and its address - set 'columns' to "
                         "match your list" % len(columns))
        columns = [(name_h, "Name"), (host_h, "IP")]

    devices = []
    for row in rows:
        host = row.get(host_h, "")
        devices.append(Device(row, host, row.get(name_h, "") or host, [row.get(h, "") for h, _ in columns]))
    return devices, columns, warns, {"name": name_h, "host": host_h}


def name_hint(devices, name_header):
    """Which other column could be the hostname?  Guessing wrong once cost a round trip,
    so the warning names the candidates: filled in, not an address, not a date."""
    for d in devices[:20]:
        found = [h for h, v in d.values.items()
                 if v and h != name_header and " " not in v and not IPV4_LIKE.match(v)]
        if found:
            return (" Columns that do have a value here: %s. Point 'Name' at the right one:"
                    "  columns = %s:Name" % (", ".join(found[:4]), found[0]))
    return " Point 'Name' at the column that holds the hostname:  columns = <header>:Name"


def address_issue(host):
    """Why this host cannot be used as an address, or None."""
    if not host:
        return "has no IP"
    if not valid_host(host):
        return "has an unusable IP/host '%s'" % host
    if IPV4_LIKE.match(host):
        parts = host.split(".")
        if len(parts) != 4 or not all(p and int(p) <= 255 for p in parts):
            return "- '%s' is not a valid IPv4 address" % host
        if any(len(p) > 1 and p.startswith("0") for p in parts):
            return "- '%s' has leading zeros (ping may read them as octal)" % host
    return None


def data_issues(devices, lines, issues=(), name_header=None):
    """Plausibility checks for the device list -> warnings with CSV line numbers."""
    out = list(issues)
    names, hosts, nameless = {}, {}, []
    for d, line in zip(devices, lines):
        # An empty name column shows an empty NAME cell while the device itself falls back
        # to its IP, so the row looks half-broken without anything saying why.
        if name_header and not d.values.get(name_header, ""):
            nameless.append(line)
        problem = address_issue(d.host)
        if problem:
            out.append("line %d: '%s' %s" % (line, d.name, problem))
        names.setdefault(d.name.lower(), []).append(line)
        if d.host:
            hosts.setdefault(d.host, []).append("%s (line %d)" % (d.name, line))
    if nameless:
        out.append("%d row(s) have nothing in the name column '%s' (line%s %s%s) - their NAME "
                   "column stays empty and they fall back to the IP.%s"
                   % (len(nameless), name_header, "" if len(nameless) == 1 else "s",
                      ", ".join(str(n) for n in nameless[:8]), ", ..." if len(nameless) > 8 else "",
                      name_hint(devices, name_header)))
    for name, where in names.items():
        if len(where) > 1:
            out.append("name '%s' appears %d times: lines %s" % (name, len(where), ", ".join(map(str, where))))
    for host, who in hosts.items():
        if len(who) > 1:
            out.append("IP %s is used %d times: %s" % (host, len(who), ", ".join(who)))
    return out
