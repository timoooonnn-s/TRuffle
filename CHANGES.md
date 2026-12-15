# Changes

What changed, and why. Newest first. The reasoning behind the bigger calls lives in
`council/DECISIONS.md`; this file is the short version.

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
  its own column plumbing through `SwitchList`, and bought back nine columns of the footer
  when it went.
- **`truffle --check`.** A second, worse version of what the help page's Setup block
  already shows. That block gained the three things only `--check` had said: which `ssh`
  actually runs, which column became the name and which the address, and the data check's
  own warnings.

### Fixed

Found by reading the code against itself, and by driving the screens in tests:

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

### Known and deliberate

- **8 colours in PuTTY.** PuTTY's default `TERM=xterm` reports 8 however many the window
  can draw — curses goes by terminfo. Set Terminal-type string to `xterm-256color`
  (Connection → Data) for the full theme. The 8-colour fallback stays for that reason.
- **The password lifetime does not tick** while you are attached to tmux or inside an ssh
  session — nothing runs to expire it. `TMUX-SECURITY.md` has the threat model.
- **80×24 is the floor.** Everything fits there, padding included. Below it the windows give
  up the padding first, then wrap, and the key row is the last thing to go.
