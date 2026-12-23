# Changes

What changed, and why. Newest first. The reasoning behind the bigger calls lives in
`council/DECISIONS.md`; this file is the short version.

## Unreleased

**^N says what is actually wrong.** Three different situations shared one sentence -
"this device is in the list already" - and one of them had no device in it at all: a
hostname typed without its domain (`newsw`) stays a search by design (D55), so ^N had
nothing to save and refused it as a device that already exists. It doesn't. The three are
now three: `inventory.typed_problem` words why a search is not an address (no domain,
part of an address, a bad `user@`, a trailing dot, characters a hostname cannot have), a
row of the shared list says it is one, by name, and an address the list already has names
the device that has it.

**The save window fills itself in.** A device added by hand is a pair - an address and a
name - and it used to be two halves typed twice, with the address shown but not editable.
Both are fields now, and each fills the other: the name takes the address's first label,
the address takes the name in place of its own. The domain is kept, never guessed, because
it is the one part of an address the window has no way to know - so `newsw.lab.example`
renamed to `core-01` becomes `core-01.lab.example`, and a device at `10.1.2.3` renamed to
anything is still at `10.1.2.3`. Each field stops following the other the moment you type
in it yourself, so nothing you entered by hand is overwritten. An address typed by hand is
checked against the rule the `saved` file is read back with, in `inventory.address_problem`
- without it a row that does not pass would be dropped at the next start with nothing said.

**The command bar no longer wraps.** `ssh` is at one end and `exit` at the other, and
`(0 - 1) % 5 == 4` put them one keystroke apart: a single Left on the default selected
`exit`. The search box has no cursor to move, so Left is exactly the key a hand reaches
for after mistyping an address - and the next Enter, meant for the device just saved,
closed TRuffle and forgot the login. Left and Right clamp at the ends now; `exit` is four
deliberate presses from the default.

The save window had the same confusion one step later: for a hostname TRuffle suggests
its first label as the name, then refused its own suggestion when some other device was
called that - "sw1 is taken already", over a device you never named. It offers the whole
hostname instead, and if a name really does clash the window says it is the *name* that
belongs to another device, not the address.

## 3.0.0 — the feature review

A second pass over the merged release, from the question "what would you take out if the
only thing that mattered was the next person reading this?".

**Out:**

- `'word` in the search (exact text, no splitting). It and the fuzzy default patched each
  other from opposite sides, `*` covers what it was for, and nobody used it.
- A theme's `[overrides]` section. A theme is its thirteen roles; a derivation that is
  wrong for one theme is wrong for everyone and gets fixed in `derive()`. A file that
  still has the section is told it is ignored.
- `--pane-server-login`, a command-line flag that carried one fact to a pane - which
  account got it into the terminal server - through argparse, `pane_command` and
  `pane_main`, so the pane could print one sentence. The ticket already knows.
- Dead code: `raw_mode_visible` (the pty self-test of the cut `--check`), `Credentials.held`,
  three unused imports.
- `council/PLAN.md`. It had rotted twice, most recently listing field tests for features
  this release removed. What was genuinely open in it is in `council/KNOWLEDGE.md`.
- The options the config review retired were still fields of `Config`, where they went on
  looking like configuration. They are constants now, each in the module that uses it.
  `console_login` was a template engine with one template.

**Faster:** opening nine panes ran 51 tmux clients; it runs 10. Every pane is created in
one command sequence, and the pane titles, the session options and the theme are one batch
each. A tmux sequence stops at its first failure, so a failed batch is retried one command
at a time - an old tmux that does not know an option still gets the others.

**One place decides which login a pane uses.** It used to be worked out in six: two ask
sequences, four callables handed to the handover, the handover's own routing, the ticket,
the user each pane is told to ask for, and the message naming the panes TRuffle holds no
password for. The field bugs this release fixed were two of those disagreeing.
`credentials.pane_slot` answers it now and the rest ask. The handover takes one callable,
and reads the login when a pane fetches it rather than when the ticket is issued - a login
dropped in between used to be handed to the panes still starting.

**No more frozen screen** while the panes take their logins: it redraws every second and
says how many are left. It was one blocking call that could last the ticket lifetime.

**The bundle refuses properly.** The installer asks before putting an older version over
a newer one; with no terminal to ask on - a pipe, `cron`, `ssh server python3 ...` - that
question used to raise `EOFError`, so a refusal that was exactly right read as a broken
bundle. It now says so and exits non-zero, and `--list`, a refusal you chose and a
successful install have exit codes you can act on. A target that exists as a FILE (typing
`truffle` inside a TRuffle folder names the launcher script) is named as one instead of
failing at the first file written. `tools/make-bundle.py` has tests now - it is how
TRuffle reaches the jump host and it was the last part of it with none.

**Names and seams.** `ui/switchlist.py` is `ui/devicelist.py` and `SwitchList` is
`DeviceList` - D59 renamed everything a reader sees and left the identifiers, which meant
translating at the file name. `^N` and `^E` (your own devices and groups, 130 lines of
dialog flow) left `app.py` for `ui/own.py`. The settings window is a `Form` like every
other window instead of doing its own column and height arithmetic.

**Why 3.0.0 and not 2.8.1.** A 2.8.0 bundle was built on 2026-12-16, before this pass,
and left the repository. Two different bundles must never share a file name (D22) -
whoever installs one cannot tell which they got - so a tree that is no longer that 2.8.0
needs a number of its own. A major one, because this release TAKES THINGS OUT: a search
prefix, a theme section, a pane flag, and a `truffle.conf` that still sets the retired
options is told so rather than obeyed.

Upgrading a 2.8.0 install with the 3.0.0 bundle was tried end to end: no downgrade
warning, `src/truffle/ui/switchlist.py` removed and `devicelist.py` / `own.py` in its
place, `data.csv` and `truffle.conf` untouched.

## 2.8.0 — the swish merge

swish was an alternative version of TRuffle with features added and removed. This release
is the two of them as one codebase. Nothing was taken on the grounds that it was newer:
each feature was read in both, and the better one kept.

### Taken from swish

- **Themes.** A theme is a file of thirteen colour roles in `themes/`, and the program
  derives the forty-odd screen colours from them. `^G` then the arrow keys switches one,
  and your choice is remembered per user. Four ship: `truffle`, `moss`, `orchid`, `paper`.
  `themes/README.md` is about writing your own.
- **Colour in what ssh shows.** Interfaces, up/down, addresses and VLANs, in the theme's
  colours. `^G c` switches it. The session log always stays plain.
- **Reaching a terminal server's own CLI.** A console window with no line number now sshes
  to the server itself, not just to a line behind it.

### Taken from TRuffle, against swish's version

- **Ping stays batched.** swish pinged one host at a time; TRuffle pings the whole view in
  threads, into the PING column. That is the version that is useful with 400 devices.
- **`^Q` stays the console key.** swish made it a global quit. Console lines have no
  `exit`, and `^Q` is how you get out of one.
- **Traceroute is gone.** Removed on request: it answered a question nobody was asking at
  a switch prompt.

### Cut

- **Export (`^E`, CSV/TSV out).** It wrote the list you could already see to a file, needed
  its own column plumbing through the device list, and bought back nine columns of the footer
  when it went.
- **`truffle --check`.** A second, worse version of what the help page's Setup block
  already shows. That block gained the three things only `--check` had said: which `ssh`
  actually runs, which column became the name and which the address, and the data check's
  own warnings.

### Fixed

Found by reading the code against itself, and by driving the screens in tests:

- An **empty PING or SSH column still took its full width** from the device names. The two
  are a fixed 10 and 12 wide and `fit_widths` shrinks whatever column is widest, which is
  the name: at 80 columns the table has 61 to divide and the columns wanted 75, so 22 of it
  went to showing nothing and a four-segment name came out as `ab-01-s…` — the same eight
  characters on every row, with the switch number and the unit inside the ellipsis. A column
  with nothing to say now gives up its width and its gap, and the names fit whole; one
  result brings it back, and a batch ping writes "wait" before it tries any host, so that
  happens as the ping starts rather than when the first answer lands.
- An escape sequence split across a read boundary was painted into as text, so a device's
  own colours bled into the rest of the line.
- `ESC[0;31m` — "reset, then red", and extremely common — was read as a plain reset, so the
  device's red never appeared at all.
- A theme whose `brand` was the terminal's own colour drew an **invisible cursor** in every
  field of every window: a block with no background to be a block on.
- A theme you picked and then deleted won for ever: every start said "not found" and the
  site's `theme =` was ignored for that user from then on.
- A full field put the cursor on the window frame.
- Five of the six themes that shipped gave two roles the same colour — a selected row drawn
  exactly like a dialog window, an error that looked like the title. A test now says so for
  every theme in the folder.
- Nothing made the highlighter's patterns and the theme's colours for them agree: adding a
  pattern would have been a `KeyError` raised on connect.
- An unbound handover ticket was handed the login when the parent lookup failed, because
  `None != None` let the pid check pass.
- A ticket was spent before the login was looked up, so a pane left to ask for the password
  itself was counted as served and never named.
- One mistyped login cost you all three.
- `Ctrl-R` after the device list went away still reported the data problems of the load
  before it, naming devices that are no longer there.
- Cutting `--check` took the only place that printed the data-check findings with it, while
  the main screen went on counting them: "3 warnings in the device list", with nowhere to
  read what they were. They are a section of the help page now.
- The bundle's installer still ended with `Check: ./truffle --check`.
- The dialog windows were cramped at any screen size: content began on the line under the
  title bar and the key row sat on the bottom frame.
- `.gitignore` matched `truffle.conf` at any depth, so `themes/truffle.conf` — the default
  theme — was silently not committed. The bundle had the same bug.
- `moss` painted an IP address and the word "up" the same colour in ssh output, because
  its `accent` and its `ok` were both 150. The theme check compared a curated list of role
  pairs and that pair was not on it; the highlight colours are all shown in one stream, so
  they are now checked for being distinct outright, which needs no list.
- `accent` was documented as "a second accent". It has exactly one use: IP addresses in
  ssh output. Tuning it for the screen did nothing at all.
- A broken anchor in the README, and a documented `truffle --logs` that never existed.

### Restructured

- `theme.py` and `ui/theme.py` were a daily guess at which was which. The second is
  `ui/palette.py`, named after the class it exists for.
- `app.py` (868 lines, and growing) is 648: the drawing half is `ui/listview.py`.
- `Config` is the file; `Runtime` is what `^G` flips while it runs. They were one class.
- One dialog layout (`ui/form.py`) in place of each window drawing its own frame.
- The program's name is in one place.

### Tests

415, in two groups. `python3 tests/run.py fast` is the 324 that run in four seconds and is
what you run while working; the rest drive real ssh, real tmux and real sockets and take
four minutes. `python3 tests/run.py` runs both.

New: every shipped theme is checked for two roles sharing a colour and for a title that
collapses into the body text; the README's own links are checked against its headings.

And the main screen itself. `App` was the one thing no test had ever built, so the table,
the scrollbar and the column widths were only ever checked by looking at them. It is now
driven with seeded key sequences at four screen sizes, and again while the window is
resized between keystrokes — because `put()` clips instead of raising, which is what keeps
a narrow screen readable and also what hides a layout bug. Two invariants are asserted:
nothing raises, and the selected row is actually among the rows drawn.

### Measured, and left alone

The colour derivation was looked at with a view to cutting it down, on the grounds that it
had grown to around 570 lines and that some of it was tuned by trial. That was measured
rather than argued, and the measurement said the opposite: `readable()` — the part that
moves a derived colour away from the background it ends up on — is not a rescue path that
rarely fires. It corrects **10 of `truffle`'s 44 screen colours, and 5 of `paper`'s**.
Without it `paper` draws matched search letters on the selected row at a contrast ratio of
**1.37:1**, which is invisible.

The alternative is for themes to state those colours instead of deriving them: about ten
more roles, so a theme file goes from thirteen lines to twenty-three, every shipped and
custom theme needs rewriting, and whoever writes one does the contrast arithmetic by hand —
which is the job this release removed. So the thirteen roles stay.

What was actually available was a deduplication: `derive()` worked out the same answer
several times over (`win_title`, `win_label`, `win_key` and the tmux status key are one
colour, walked for contrast four times), and twenty-three palette names were written out
one per line where three values and two loops say it. Every derived colour of every theme
is byte-for-byte what it was.

Worth knowing: **what ssh shows is the simplest part of all of it.** Those eight colours
come straight off the roles with no arithmetic anywhere — there was nothing there to trim,
and nothing there at risk.

### Known and deliberate

- **8 colours in PuTTY.** PuTTY's default `TERM=xterm` reports 8 however many the window
  can draw — curses goes by terminfo. Set Terminal-type string to `xterm-256color`
  (Connection → Data) for the full theme. The 8-colour fallback stays for that reason.
- **The password lifetime does not tick** while you are attached to tmux or inside an ssh
  session — nothing runs to expire it. `TMUX-SECURITY.md` has the threat model.
- **80×24 is the floor.** Everything fits there, padding included. Below it the windows give
  up the padding first, then wrap, and the key row is the last thing to go.
