"""Colours in what ssh shows: interfaces, up/down, IP and MAC addresses, VLANs - in the
theme's own colours, so a session looks like the rest of TRuffle.

The device's output is not ours.  Three rules keep this honest:

  - Nothing is ever written INSIDE an escape sequence the device sent.  The stream is cut
    on its escape sequences first and only the plain runs between them are matched, so a
    pattern can never land in the middle of one and turn it into something else.
  - The device's own colours are passed through, and what it had set is put back after a
    highlighted word, rather than a blanket reset.  A device that turns on bold for a
    block keeps it.
  - The session log never sees any of this.  run_session writes the coloured stream to the
    terminal and the plain one to the log, which is what makes a log worth keeping.

A line still arriving is held back for a few milliseconds so a pattern is not cut in half
by a read boundary; `flush` puts out whatever has not ended in a newline (a prompt, the
echo of what you are typing) so the terminal never looks stuck."""

import re

# Everything the device may send that is not text: CSI, the string sequences (OSC and
# friends), charset selection, and the two-character sequences a network CLI uses.
#
# A string sequence may be ended by BEL *or* by ST (ESC \).  Matching only BEL meant an
# ESC]0;...ESC\ window title was read as plain text, so a title containing "down" had a
# colour written into the middle of it - the one thing this module says it never does.
ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]"
                    r"|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)"
                    r"|\x1b[()][0-9A-Za-z]"
                    r"|\x1b[=>78]")
# The start of a sequence whose end has not arrived yet, at the very end of a chunk.
PARTIAL = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*|[\]PX^_][^\x07\x1b]*\x1b?|[()]|)$")

# class -> pattern.  The first that matches wins, so order matters: "administratively
# down" has to come before "down", and a MAC before an IPv6 address.
PATTERNS = [
    ("down", r"\b(?:administratively down|err-disabled|errdisable|notconnect|down|disabled"
             r"|failed|failure|error|denied|unreachable|timeout|timed out|invalid|reject(?:ed)?)\b"),
    ("warn", r"\b(?:warning|flapping|blocking|listening|learning|half-duplex|degraded|partial"
             r"|standby|suspended|inactive|dormant)\b"),
    ("up", r"\b(?:up|connected|established|enabled|forwarding|full-duplex|active|success(?:ful)?)\b"),
    ("mac", r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b|\b(?:[0-9a-f]{4}\.){2}[0-9a-f]{4}\b"),
    # IPv6 before IPv4: a v4-mapped tail would otherwise be coloured on its own.
    ("ip", r"(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}(?:/\d{1,3})?"
           r"|(?:[0-9a-f]{1,4}:){1,7}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})?(?:/\d{1,3})?"
           r"|\b(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?\b"),
    ("vlan", r"\b(?:vlan\s?|vl)\d+\b"),
    ("iface", r"\b(?:(?:[a-z]+-)?[a-z]*(?:ethernet|gigabit|channel)[a-z]*"
              r"|gi|te|tw|fo|hu|fa|eth|et|po|lo|tu|ae|mgmt|xe-|ge-|et-)\d+(?:[/:.]\d+)*\b"),
]
MATCH = re.compile("|".join("(?P<%s>%s)" % kv for kv in PATTERNS), re.IGNORECASE)

# Undo exactly what a highlight turns on - foreground, background, bold, dim, underline,
# reverse - and nothing else, so anything the device set that we do not use survives.
RESET = "\x1b[39;49;22;24;27m"
SGR = re.compile(r"\x1b\[([0-9;]*)m$")
FLAGS = {"b": "1", "d": "2", "u": "4", "r": "7"}


def sgr(fg, bg, flags):
    """A theme colour as the escape sequence that turns it on.  Empty for a colour that is
    the terminal's own with no attributes - there is nothing to say."""
    codes = [FLAGS[f] for f in flags if f in FLAGS]
    codes += ["38;5;%d" % fg] if fg >= 0 else []
    codes += ["48;5;%d" % bg] if bg >= 0 else []
    return "\x1b[%sm" % ";".join(codes) if codes else ""


class Highlighter(object):
    """Colours one session's output.  One per session: it holds the tail of a line that
    has not arrived yet and whatever the device last set."""

    def __init__(self, colours):
        self.start = dict((name, sgr(*colours[name])) for name, _ in PATTERNS)
        self.text = sgr(*colours["text"])    # the theme's colour for everything else, or ""
        self.pending = b""                   # the start of a line still arriving
        self.device = ""                     # the colours the device itself has set

    def begin(self):
        return self.text.encode()

    def end(self):
        return RESET.encode() if self.text else b""

    def feed(self, data):
        """What to put on the terminal: the lines that have ended, coloured."""
        data = self.pending + data
        cut = data.rfind(b"\n") + 1
        # An escape sequence can straddle a read boundary just as a word can.  Hold back
        # from the start of one whose end has not arrived, or the rest of it would be
        # treated as text and painted into.
        head = data[:cut].decode("utf-8", "surrogateescape")
        partial = PARTIAL.search(head)
        if partial:
            cut = len(head[:partial.start()].encode("utf-8", "surrogateescape"))
        self.pending = data[cut:]
        return self.colour(data[:cut])

    def flush(self):
        """Nothing more came: the rest of the line as it stands, so a prompt appears."""
        data, self.pending = self.pending, b""
        return self.colour(data)

    def after(self, escape):
        """The device's own sequence, passed through - and remembered, so a highlight in
        the middle of a block the device coloured can put the block's colour back."""
        found = SGR.match(escape)
        if not found:
            return escape
        codes = found.group(1).split(";")
        # A reset is only a reset when it says nothing else.  `ESC[0;31m` is extremely
        # common and means "reset, then red": treating it as a plain reset put the theme's
        # text colour on straight after it, so the device's red never appeared at all.
        if codes[0] in ("", "0") and len(codes) == 1:
            self.device = ""                 # the device reset: nothing of its own is set
            return escape + self.text        # ... so the theme's text colour goes back on
        if codes[0] in ("", "0"):
            self.device = escape             # a reset AND a colour: only the colour stands
        else:
            self.device += escape
        if len(self.device) > 256:           # a device that never resets: keep the latest
            self.device = escape
        return escape

    def colour(self, data):
        """Colour one chunk, leaving the device's escape sequences exactly as they are."""
        if not data:
            return data
        text, out, at = data.decode("utf-8", "surrogateescape"), [], 0
        for escape in ESCAPE.finditer(text):
            out.append(self.paint(text[at:escape.start()]))
            out.append(self.after(escape.group()))
            at = escape.end()
        out.append(self.paint(text[at:]))
        return "".join(out).encode("utf-8", "surrogateescape")

    def paint(self, text):
        if not text:
            return text
        back = RESET + self.device + self.text      # what the device had, then our text
        return MATCH.sub(lambda m: self.start[m.lastgroup] + m.group() + back, text)


def highlighter(theme, on):
    """A Highlighter for this theme, or None when the colouring is switched off."""
    return Highlighter(theme.highlight) if on else None
