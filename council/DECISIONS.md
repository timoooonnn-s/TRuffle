# Decisions

Each entry records who proposed it, who objected, and the outcome.

## D1: Name: **TRee-Li** (2026-10-02) - SUPERSEDED by D31
Spelled **TRee-Li**: T + R for Timmy and Ruffy. "Tree" fits a network tool, and "-Li" keeps the V-Li family name.
The command was `tree-li` (`tree` already exists on Linux, so the hyphenated name didn't collide).

*Left as it was written, because a decision log that gets rewritten is worth nothing. The project
was renamed to **TRuffle** on 2026-10-05; see [D31](#d31-renamed-to-truffle-user-2026-10-05).*

## D2: Python 3, standard library only, one executable file
- Target: RHEL with Python 3.11. Tested with Python 3.8, 3.9, 3.11 and 3.14. RHEL 9's default `python3` is 3.9, so 3.8+ compatibility is required.
- No pip, no venv. To install, copy one file.
- Rejected: Bash + whiptail (no live search table, no password injection), Go (needs libraries and a toolchain).

## D3: SSH through the system `ssh` binary in a pseudo-terminal (`pty`)
- The tool watches for the password prompt and types the password once. After that it relays I/O transparently.
- The password lives only in process memory. It never goes to disk, argv or env, and it's gone when the tool exits.
- Credentials are asked lazily, on the first `ssh` of a session. The username is pre-filled with the Linux user and can be edited.
- Leaving the password empty means the tool never types it, and ssh asks as usual (key users, testing).
- *Warden:* `passphrase` prompts (SSH key) and MFA/other prompts are **never** auto-answered.
- *Warden:* `NumberOfPasswordPrompts=1`. If a second password prompt appears, the attempt is aborted, the stored password is wiped and the user is asked again. This prevents locking out a TACACS/RADIUS account across 700 switches.

## D4: Host keys
- `StrictHostKeyChecking=accept-new`: new switches are accepted silently.
- When a stored key has changed (device replaced), TRuffle asks y/N and then runs `ssh-keygen -R`. It never removes a key silently (*Warden*).

## D5: After disconnect, return to the menu
- After a normal logout the main screen comes back immediately.
- When ssh itself fails (exit code 255: timeout, refused, unreachable), the error stays on screen until a key is pressed (*Operator*).
- `ServerAliveInterval` makes dead sessions come back on their own.

## D6: UI follows V-Li
- Same order of elements: title, command bar, search, table, status line.
- Same commands: `ssh · ping · traceroute · batch ping · details · help · exit`. Same keys.
- `traceroute` runs `traceroute` if it's installed, otherwise `tracepath` (the server only has tracepath).
- `batch ping` writes UP/DOWN into a `Ping` column, which is sortable.
- *Critic/Operator:* TRuffle parses escape sequences itself, so F1–F6 work in PuTTY's default mode too. `Tab` cycles the sort column as a backup.
- Only ASCII is used for the UI chrome. PuTTY line-drawing characters break with UTF-8, so there are none.

## D7: Data & config
- Same CSV format as V-Li. The delimiter is auto-detected. UTF-8 (including a BOM) is accepted, with a fallback to cp1252 (Excel on Windows).
- The data path is resolved relative to the config file or the script, **never the CWD** (V-Li bug).
- Shared defaults live in `truffle.conf` next to the script. Personal overrides go in `~/.config/truffle/truffle.conf`.
- Visible columns are configurable, so future CSV columns (e.g. location) can be added without code changes.

## D8: Session logging: optional, off by default
- Turned on with the `--log` flag or `session_log = yes`.
- Logs are per user, in `~/.local/state/truffle/logs`, with modes 0700/0600. Never in the shared directory (*Warden*).

## D9: Normal logout vs. failure (Operator + Critic, 2026-10-02)
- Many switches end the session with ssh exit code 255 ("closed by remote host"), so the exit code alone can't tell a normal logout from a failure.
- Rule: if the user typed anything after the login, it was a session. TRuffle returns to the menu immediately and shows "Disconnected".
- If the user never typed anything and the exit code is non-zero, it was a connection failure. TRuffle waits for a key so the error stays readable, and also shows it in the status line.

## D10: Repository hygiene (Warden)
- `data.csv` and `truffle.conf` are git-ignored. The real inventory never goes to GitHub; `data.example.csv` and `truffle.conf.example` are shipped instead.
- `.gitattributes` forces LF line endings, because the repo travels through Windows and a CRLF shebang breaks.

## D11: Visual redesign (user choices, 2026-10-02)
- **Layout:** slim top bar (brand left, user and count right), thin rules, command **tabs** (the active tab has a blue background), a `›` search prompt, an uppercase table header with its own rule, and a footer with key hints. Messages replace the hints for a few seconds.
- **Colours:** a broad range of blues (256-colour palette: 17-117). The terminal's own foreground is used for body text, so light terminal themes still work. 8-colour fallback for PuTTY's default `TERM=xterm`; attributes only without colour.
- **Popups:** full screen, same top bar and footer frame. ping/traceroute show a running / done / exit status.
- **Switch list:** `● up` / `● down` coloured dots, a `▌` selection marker, a scrollbar for long lists.
- *Critic:* Unicode only for characters in common Windows fonts, and an automatic ASCII fallback (`charset`, `--ascii`). Python's C-locale coercion reports UTF-8 even under `LANG=C`, so the manual switch is the real escape hatch.
- *Operator:* the login dialog draws its own block cursor instead of relying on the terminal cursor (PuTTY often hides that).

## D12: Search syntax, favourites, history (2026-10-02)
- Search terms: `word`, `field:value` (any CSV column or table label, `field:` = empty), `ping:up|down|wait|none`, `is:fav`, `is:recent`, and `-term` to negate. Unknown `x:y` is treated as plain text, so IPv6 addresses (`fe80::1`) keep working (*Critic*).
- The favourite key is **Ctrl-F**, not `*`: every printable key belongs to the search (*Operator*).
- Without a chosen sort column, favourites are pinned on top and `is:recent` orders newest first. Choosing a sort column (F1-F6) always wins, because otherwise "sort by Ping" would be confusing (*Operator*).
- Stored per user in `~/.local/state/truffle/{favorites,recent}`: mode 0600, atomic writes, re-read before every write (two TRuffle windows of the same user don't overwrite each other), history capped at 200. Only successful logins are recorded (*Warden*).

## D13: Dialog windows and the TRuffle palette (user request, 2026-10-02)
- First version (dark navy panel, strong grey-out, drop shadow) was rejected as too dark.
- Now: the screen behind a dialog only **fades a bit** (grey 246), there is **no shadow**, and the window is a **lighter mid-blue panel** with a thin rounded **frame** that carries the title (`╭─ Login · asked once per session ─╮`). The input fields are pale blue, and the active one is the lightest.
- The whole UI uses one blue palette with several shades (the user's choice), defined in `STYLE.md`. Light shades carry text on dark terminals; strong shades are backgrounds (tab, selection bar, panel).
- Small, obvious highlights stay bright and off-palette on purpose: the favourite star is orange (214) and ping status is green/red.
- `draw_window()` is generic, so future dialogs look the same.
- 8 colours: blue panel, cyan frame, white hint text, white/cyan input fields, background faded to bright blue.
- Rule: no third-party brand names in the project.

## D14: Sorting can be switched off (user feedback, 2026-10-02)
- Problem: once sorted, there was no way back. The list was re-sorted in place, so the CSV order was lost.
- Now: the same F-key cycles ascending ▲ → descending ▼ → off. `Tab`/`Shift-Tab` go through all columns and then "off". `ESC` with an empty search also switches sorting off. "Off" shows the CSV order again, favourites pinned on top (*Operator*).
- The loaded CSV order is kept separately (`App.loaded`), so "off" is exact, not "whatever the last sort left behind" (*Critic*).

## D15: Second review round (2026-10-02)
- **Kept on purpose (user):** `←` on "ssh" wraps around to "exit". The user sees it as a feature.
- **ESC order** is now search → batch ping → sort, so clearing a search never kills a running batch ping. The footer only offers "ESC cancels" while the search is empty, and hides the batch counter once cancelled.
- A fresh login shows up in `is:recent` at once. A ping result (single or batch) re-sorts a Ping-sorted list and updates `ping:` searches (`ping_changed()`).
- A ping closed early still counts as "up" if a reply already came back.
- Consolidated: ping states are stored as the words shown and searched (`up`/`down`/`wait`; the three translation tables are gone); stdlib `textwrap` replaces the hand-written word wrapper; the hidden search aliases (`is:favs`, `is:star`, `is:history`, ...) are gone. Only the documented `is:fav` / `is:recent` remain.

## D16: Fuzzy search and SSH check (user request, 2026-10-02)
- **Fuzzy search, fzf-style (user's choice):** plain words match when their letters appear in order within one visible column. A substring always outranks a scattered match; word starts and adjacent letters score higher. Without a sort column, the best matches come first (favourites win ties). Matched letters are underlined.
  - `'word` forces an exact match.
  - Excludes (`-word`), `field:value` and status filters stay exact. A fuzzy exclude would hide far too much (*Critic*).
- **SSH check (user's choice: separate column, inside batch ping):** TCP connect to `ssh_port` (22) and wait for the server's `SSH-` greeting. If the server waits for the client, TRuffle sends its own greeting first. Results: `open`, `closed` (refused), `no answer` (timeout, unreachable, no SSH greeting). No login, no password (*Warden*); the switch only logs a short connection.
  - Ping and SSH run as separate tasks in the same worker pool, so a host with ICMP filtered can still show `ssh open`.
  - `ssh:no` matches "no answer" but not unchecked hosts (`none`), because status filters treat `none` specially (*Critic*).
- Sorting by PING/SSH puts problems first.

## D17: Review round 3 + data check, export, saved results, mouse (2026-10-02)
- **Fixes:**
  - Single ping: a finished ping counts by its exit code, and runs with `LC_ALL=C`. On a German server " bytes from " didn't match, so every ping showed "down".
  - SSH check: accepts pre-banner lines (RFC 4253) and uses one overall deadline, including a time-limited DNS lookup.
  - The SSH port comes from `ssh -G` (`ssh_options`, `~/.ssh/config`).
  - A cancelled batch restores earlier results and doesn't block a new batch. Without `ping`, the batch checks SSH only.
  - A lone `'` or `-` while typing is ignored.
  - The state is `no-answer`, one word, so it's searchable.
  - Highlighting is skipped when lower-casing changes a cell's length. Dead `BatchCheck.hosts` removed.
- **Bundle (*Warden*):** only git-tracked files are packed. Untracked files are listed and never shipped. Without git, an allow-list is used.
- **Data check:** field-count mismatches with line numbers, duplicate names and IPs, missing or invalid IPs, leading zeros. Shown in `--check`, plus a hint at startup.
- **Export (`Ctrl-E`):** the current view with all CSV columns plus Ping/SSH and their times, to a new file (0600, UTF-8 with BOM for Excel, the list's own delimiter) in `export_dir` (default `~`).
- **Saved check results:** `~/.local/state/truffle/status`, merged per host (newest wins), restored at startup with a hint. `wait` is never saved.
- **Mouse** (stdlib curses, on by default, `mouse = no` to switch off):
  - click selects, double-click runs (300 ms window), a header click sorts, the wheel scrolls
  - switched off during ssh sessions
  - *Operator:* text selection then needs Shift; documented in the README troubleshooting table
  - wheel-down needs ncurses mouse v2 (RHEL 8+); older builds only scroll up

## D18: traceroute removed (user, 2026-10-03)
- The command, `trace_command` and the `--check` line are gone. An old `truffle.conf` that still sets `trace_command` keeps working: the option is silently ignored (`OBSOLETE`).

## D19: Slimmed down + --debug (user, 2026-10-03)
- **Removed:** Tab/Shift-Tab sorting (F-keys, ESC and header clicks cover it), `TREELI_DATA`, `--user`, and the `delimiter` / `host_column` / `name_column` settings (auto-detection covers them). Old configs that still set these keep working (`OBSOLETE`).
- **`--debug`** appends one report per login to `state_dir/debug.log` (0600): the command, the prompts seen, typed/not typed, exit code, last line, and the output before the login. Never the password or the session. Built for field problems like the Universal 4300 case.
- **Bundle:** `council/` is never shipped. It stays in this workspace only. A checkout that got it from an older bundle loses it on the next update.

## D20: SSH test removed, batch ping made quiet (user, 2026-10-03)
- The active SSH test is gone: it caused noise that the network monitoring noticed. That removes `ssh_check`, the DNS helper, `ssh -G` port detection, the `ssh_port` / `ssh_check_timeout` settings and their tests.
- The **SSH column stays**, now passive: it records the outcome of your **real** ssh attempts (`ok` / `failed`, the reason in details, saved with time). Zero extra traffic. `ssh:failed` search, sortable, exported.
- **Batch ping (ICMP only)** is rate-limited: at most `ping_rate` (20) pings started per second, replacing `ping_workers`. 700 switches take about 35 s (before: about 2 s at about 320/s). Cancel restores earlier results, including pings that were waiting for their slot.
- The removed settings are listed in `OBSOLETE`, so old config files keep working.

## D21: Process hardening + credit (2026-10-03)
- From the handover security review, the parts that apply to TRuffle as it is: **no core dumps** (`RLIMIT_CORE=0`), and on Linux **`PR_SET_DUMPABLE=0`**, so other processes of the same user can't attach or read `/proc/<pid>/mem`, where the stored password lives. Root still can. ssh and ping children are unaffected, because exec resets this.
- The **tmux pane feature is NOT built.** It's parked in `council/ideas/tmux-panes.md` with option 1, the hardening and the Warden's concern about forgotten background sessions.
- Credit **"by Timmy & Ruffy"**: small, in Steel, bottom right of the footer (when no batch progress is shown there) and on the help screen.

## D22: Review round 4 - fixes, --check as a gate, version discipline (2026-10-03)
- **Crash fix (*Architect*):** the batch-ping rate limiter could call `time.sleep()` with a negative value when a worker was descheduled between the loop condition and the argument. The `ValueError` killed the thread, printed a traceback over the curses screen and left hosts stuck in `wait`. Reproduced deterministically, now `max(0.0, ...)`.
- **`user_typed` simplified (*Critic*):** it used to be set only when a password had already been sent. If the prompt was never recognised and the user typed the password by hand, a normal logout (exit 255 on most switches) was then reported as a failure. Any keystroke now counts, which is both simpler and correct.
- **Prompt-not-recognised hint:** `SessionResult.prompt_missed` is true when a password was stored, the switch answered, and no prompt was ever matched. TRuffle now says so instead of silently doing nothing. It stays false for connection failures, where no prompt could appear. This is the Universal 4300 failure shape made visible.
- **`--check` is a gate (*Operator*):** exit 0 = fine, 1 = data warnings, 2 = cannot run. It also lists obsolete options from an old config, which were silently ignored before, and prints the state directory.
- **Version discipline (*Warden*):** `VERSION` is 1.1.0 and must be bumped per bundle. `make-bundle.py` refuses to overwrite an existing bundle with different contents (`--force` overrides), and the extractor refuses to downgrade without a confirmation. Previously every bundle was called `truffle-bundle-1.0.0.py`.
- **Help page is data (`help_sections`)**, rendered by `show_help` and checked by tests: every command must be documented and no removed feature may still be advertised. The stale "ping + SSH check" line got through exactly because nothing tested this.
- **Cleanup:** dead `delimiter` parameter on `read_table`, the double refilter in `connect()`, the defensive `getattr(args, "debug")` (the test helper now mirrors the real parser), the `--debug` help text that hardcoded the state path, and stray blank lines.
- **Session logging stays** (user's call) - it is the only feature with no demonstrated user, revisit later.

## D23: tmux panes built on the `tmux-version` branch (2026-10-03)
- Not merged. The user wants to try it before deciding; `main` is untouched.
- **Mark with `Tab`** (right-click too), `+` in the list, "N marked" in the top bar. With 2+ marked, ssh opens one tmux session with one pane per switch (max 9), all logging in at once - the user's call: a mistyped password is their problem, as when using tmux by hand.
- **Back out:** `Ctrl-b d`. **Back in:** `Ctrl-T`. Logging out of the last pane ends the session and TRuffle picks the results up by itself.
- **Handover (option 1)** with all the hardening from the idea doc: private 0700 directory, 0600 socket, kernel uid *and* pid check, one-time ticket bound to the pane tmux started, 15 s lifetime, socket deleted once the logins are out.
- **Results go through the status file, not the socket** - simpler, survives long sessions, and lets the socket close early. The DONE protocol is gone.
- *Warden:* `N tmux` in the top bar while sessions live, and they are named again on exit. `synchronize-panes` is forced off so one command can never go to every switch.
- Works on Linux (`SO_PEERCRED`) and macOS (`LOCAL_PEERCRED` / `LOCAL_PEERPID`), both verified.
- 14 security tests in `tests/test_handover.py`; 80 tests overall on Python 3.8 / 3.9 / 3.14.

## D24: tmux hardening after the first real use (2026-10-03)
User feedback: "Ctrl-T is a bit buggy" and "Ctrl-b & does not close the session for me (Swiss German layout)".
- **Ctrl-T had four faults**, all now fixed: it trusted a session list cached for up to 3 s (so it could attach to a session that had just ended), `attach_session` returned an exception object nobody looked at, a failed attach left curses and came straight back with no message, and a successful switch inside tmux said nothing at all. It now asks tmux for the live list, checks the session exists, reports every outcome, and names the sessions still running.
- **Closing without a tmux key:** `Ctrl-K` in TRuffle closes the sessions after a y/n window. Keyboard layouts make `Ctrl-b &` unreliable, and binding a tmux key ourselves would change the user's global tmux config, so the action belongs in TRuffle. The tmux status bar now advertises `exit` per pane instead of `&`.
- **Handover: one thread per connection.** The accept loop was serial with a 5 s timeout, so a single client that connected and said nothing blocked every other pane from fetching its login - measured: the second pane timed out completely. The `parent_pid()` lookup (which runs `ps` on macOS) also no longer happens while holding the lock. Single use is still exact, re-checked under the lock.
- **Session names could collide** inside one second (`truffle-HHMMSS`); `free_session_name()` now suffixes.
- **A half-built session is killed** if a `split-window` fails, instead of being left behind.
- Sessions are created with the real terminal size, not tmux's detached default of 80x24.
- **`win_text` did not exist** in the palette and only crashed when the new confirm window opened. `TestTheme` now checks every `th.<name>` in the source, the dynamically built status styles and the MONO fallback against the palette - that class of bug must not reach a user again.

## D25: Standing rules written down: dependencies and target platform (user, 2026-10-04)
The user stated two rules that had been implicit since D2. They now live in
[COUNCIL.md](COUNCIL.md#standing-rules) as **R1** and **R2**, so every future proposal is measured against them
instead of re-arguing them:
- **R1 - as few dependencies as possible.** Standard library first, then a tool already on the server, then a
  vendored file we own, then (only with a named benefit) an external package. "Easier, more secure, or another
  clear benefit" is the test; "nicer" is not. The cost side is concrete: on a locked-down RHEL box every
  `pip install` is a ticket, and TRuffle's promise is "copy one file".
- **R2 - RHEL Linux is the target, macOS is only a test bench.** Local testing happens on macOS, so macOS
  support is a convenience and never the yardstick. Platform-split code states both paths, Linux first; the
  supported Pythons are the ones RHEL ships (3.8/3.9 up, RHEL 9's `python3` is 3.9); a macOS-only feature is
  not built.

## D26: Review round 5 - crash, the unreported pane login failure, honest counters (2026-10-04)
Seven findings and six smaller observations from a full review of the `tmux-version` branch. 92 tests.
- **Crash (*Architect*):** `UserState.save_status` walked the live ping dict while a cancelled batch ping's
  worker threads were deleting hosts from that same dict (`BatchPing._restore`), so a single ping right after
  an `ESC` could raise `RuntimeError: dictionary changed size during iteration` over the curses screen. Same
  class as the D22 rate-limiter crash. Now iterates a snapshot. Reproduced deterministically and kept as a
  threaded regression test.
- **A tmux pane's login failure never reached TRuffle (*Warden*).** `ideas/tmux-panes.md` step 5 promised the
  stored password is wiped on a login failure; D23 moved results to the status file and the wipe was quietly
  lost with the DONE protocol. So one mistyped password was spent on up to 9 panes **and then kept**, costing
  another failed auth on the next single ssh - exactly the TACACS+/RADIUS lockout D3 exists to prevent.
  Panes now report it through the state directory (`authfail`, 0600), TRuffle picks it up within 3 s while the
  sessions are still running, drops the password and says so. Sub-second timestamps: a pane can fail inside
  the same second the password was typed, and a whole-second stamp looked *older* than the password it
  belonged to - found by the end-to-end test, not by reading.
- **"N marked" lied (*Operator*).** The top bar counted every mark; `ssh` and `batch ping` act only on marks
  in the current view. Mark 3, search so one stays visible, and the bar said "3 marked" while `ssh` opened a
  single session to the *selected* row, which need not be marked at all. The bar now shows what will be used:
  `1 marked (+2 hidden)`.
- **A bad IP on the selected row blocked a multi-switch ssh.** The `valid_host` gate ran before the single/
  multi decision. The marked switches are now handled first; the selected row only has to be usable when it
  is the one being connected to.
- **`Ctrl-K` / `Ctrl-T` could touch another TRuffle window's sessions (*Warden*).** The fallback to "any
  `truffle-*` session" stays - it is how an orphaned session is recovered - but both now say so and ask first.
- **Idle password timeout built (*Warden*, the condition from `ideas/tmux-panes.md` risk 5).** Background tmux
  sessions exist on this branch, so the "mandatory if" is met. `password_timeout = 15` minutes, `0` = never.
  Idle means no keypress in TRuffle; a switch session and a return from tmux both count as use, and tmux panes
  running in the background deliberately do **not**.
- **Help page and README named the wrong `ESC` chain** (the marks step was missing). D22 made the help page
  data so this drift gets caught, but the test only checked commands - it now checks the `ESC` entry itself.
- **Observations fixed:** a pane faster than tmux's pane-pid report is waited for instead of refused
  (`BIND_GRACE`, still never answering an unbound ticket); `--ascii` is passed on to panes; two exports in the
  same second no longer collide (`-2`, `-3`); `Ctrl-C` saves finished ping results instead of dropping them;
  a bare `ping:` / `ssh:` now means "not checked", consistent with an empty `location:`; and with `tmux = no`
  the refusal explains what marks still do (limit batch ping) instead of being a dead end.
- **New end-to-end tests:** two marked switches really do share one login through the handover (and no pane
  command line carries the password), and a pane that cannot log in really does make TRuffle forget it.
- **The dropped-password notice leads its line.** `connect_many`'s closing message used to overwrite it, and
  once both were in one message the right-hand truncation cut off the half that mattered. Per D22's version
  discipline, `VERSION` is now **1.2.1-tmux**.

## D27: PuTTY and Tabby field-tested (user + Ruffy, 2026-10-04)
Milestone 2's open client test is done: **Tabby** tested by the user, **PuTTY** tested and approved by Ruffy,
the second engineer. Both fine, so the D6/D11 bets (own escape-sequence parser for PuTTY's `ESC[11~` F-keys,
ASCII-only chrome, 8-colour fallback, the dialog drawing its own block cursor) hold up against real clients.
Still open: the batch ping and the ssh pass over the **full ~700-switch inventory**, which needs the inventory.

## D28: Password lifetime, bracketed paste, latency, failure reasons (user, 2026-10-04)

### Password: 10 hours, absolute, and it never touches a session
The 15-minute idle timeout from D26 was wrong for this team and is replaced. The user's input:
devices are secured, no engineer uses another's machine, and the **switches themselves drop an idle
session after 900 s** (now in [KNOWLEDGE.md](KNOWLEDGE.md) section 6). A tight timeout priced in a threat
that does not exist here.
- **`password_lifetime = 600` (10 hours), measured from when the password was TYPED**, not from the last
  keypress. Idle time was the wrong clock: a window someone pokes once a morning would keep a live
  credential alive for weeks, while an absolute lifetime always expires and costs at most one re-entry
  per day. `0` = never.
- **One variable:** `PASSWORD_LIFETIME_MINUTES` at the top of `truffle`, with the reasoning next to it, is
  the single place to change if the team argues for longer or shorter. The config option defaults to it.
- **Expiry only deletes the password inside TRuffle** (user's explicit requirement). A switch session you
  are sitting in is never interrupted - the check only runs while TRuffle has the screen - and tmux panes
  keep running and stay logged in. Nothing in the workspace is touched.
- `password_timeout` goes into `OBSOLETE`, so a config written in the last two days keeps working.
- *Warden:* accepted. With a 900 s switch timeout and per-user accounts, the residual case this covers is
  narrow (TRuffle parked inside tmux for days), and the cost is near zero. Honest limit: Python cannot wipe
  a string from memory, so this shrinks the usable window, not the theoretical one.

### Bracketed paste (idea B, built)
Terminals paste by *typing* at the application, so a copied switch name with its trailing newline arrived
as `ENTER` - which ran `ssh` on whatever row the filter happened to put first. Now TRuffle enables
bracketed paste (`ESC[?2004h`), and everything between the terminal's `ESC[200~`/`ESC[201~` markers is
treated as text: control characters are dropped, so a pasted tab cannot mark a switch and a pasted newline
cannot start a connection. Line breaks become spaces in the search (all terms must match, so a pasted list
visibly matches nothing); in the login dialog only the first line is taken, so a pasted password gets no
newline. The mode is switched off before the terminal is handed to ssh or tmux and on again afterwards.
*Critic:* timing-based paste detection was rejected - over a laggy link it misfires both ways. A terminal
that does not support the mode never sends the markers, so nothing changes there. **Open:** PuTTY support
still to be confirmed by Ruffy; until then this is a Tabby-only improvement.

### Latency (idea D, built)
`ping_once` threw its output away and kept only the exit code. It now runs with **`LC_ALL=C`** (the single
ping already did - without it, D17's German-server bug returns) and parses `time=`. The value gets its
**own 6-wide sortable `MS` column**, because the point is finding the outlier in 700 rows, which sorting
inside the PING column could never do. Sorting it puts the **slowest first**, consistent with the state
columns putting problems first; unknown values go last. Batch ping also reports the measured range.
Stated plainly in help and README: one packet is one number, **not** packet loss and not jitter - getting
loss would mean 4x the traffic and fight D20's quietness.

### Why a ssh attempt failed (idea F, built)
`ssh_reason` was an in-memory dict, filled only by `connect()`, shown only in `details`, lost on exit and
never written by panes. "failed" alone is useless in a report: `Connection timed out`, `Permission denied`
and `no matching key exchange method` are three different tickets. The reason is now saved with the result,
so it survives a restart, panes contribute theirs, `details` shows it (wrapped onto its own line rather
than clipped at the screen edge), and `Ctrl-E` exports an "SSH reason" column - so `ssh:failed` + `Ctrl-E`
produces a list someone else can act on.
- **Status file:** `host TAB kind TAB state TAB time` gains an optional **5th** detail field (the ms for a
  ping, the reason for a ssh attempt). `load_status` accepts **4 or 5**, and a result with no detail is
  still written with 4 - so an older TRuffle sharing the state directory keeps reading what it can instead
  of dropping the whole file. A second file was rejected: one file already merges by time.

### Also
- The `MS` column makes sorting `F1`-`F8`; `TestSearchSort` now derives its indices from `STATUS_KINDS`
  instead of hardcoding them, so adding a column can never again make a test silently sort the wrong one.
- **[TMUX-SECURITY.md](../TMUX-SECURITY.md)** written for the other engineers: the handover explained from
  first principles (what a Unix socket is, why `/run/user/<uid>` is private, why the kernel's peer check
  cannot be faked, why the ticket in `ps` is deliberately not the secret), the attacker table, the honest
  limits, and the fact that background sessions - bounded by the 900 s switch timeout - were always the
  bigger exposure than the password. It ships with the tool, unlike `council/`.
- `VERSION` 1.2.2-tmux. 102 tests.

## D29: Review round 6 - mouse out, settings page in, 11 findings fixed (2026-10-04)
A full review of the 695 lines added in round 5. Eleven findings, four of them bugs in code written
that same day. 108 tests.

### The two that mattered
- **An oversized paste put the newlines back (*Architect*).** `read_paste` stopped consuming at its
  cap **without draining to the `ESC[201~` end marker**, so everything past 1024 characters stayed in
  the input queue and was read as ordinary keys. Measured on a 200-line paste: **87 leaked `ENTER`
  presses**, each running ssh on the selected switch. Strictly worse than having no bracketed paste,
  because the user now trusts pasting. The cap now limits what is **kept**, never what is consumed,
  with a hard `HUGE_PASTE` stop so a terminal that never ends a paste cannot hang us.
- **The terminal kept our paste mode after exit.** `bracketed_paste(False)` existed only in the
  ssh/tmux hand-off; neither `run()` nor `main()` ever switched it off, so quitting left DECSET 2004
  enabled and later pastes in an unaware shell arrived wrapped in literal `200~`. Now switched off at
  the end of `run()` **and** in a `finally` around `curses.wrapper`, so a failed startup cannot leak it.

### Data correctness
- **Stale latency survived a host going down.** `save_status` copied `self.detail` and only overwrote
  the hosts still in `self.rtt`, so a switch that stopped answering kept yesterday's ms and showed
  `● down  1.20` after a restart - and the export said the same. One `App.save_detail()` now rebuilds
  the ping details from `self.rtt`, which removes a duplicated three-line block at the same time.
- **A 0.0 ms reading sorted as "never measured".** `sort_devices` split rows on truthiness, and `0.0`
  is falsy, so a real measurement landed with the unmeasured hosts while `draw()` still printed it.
  Now `!= ""`. *Tester:* the first regression test for this **passed on the broken code too** - with
  only one other measured host the two orders coincide. The test now puts an unmeasured host first in
  CSV order, which is what actually tells the behaviours apart. A test that cannot fail is worse than
  no test.

### Mouse support removed (user, 2026-10-04)
Reversing D17's mouse decision. It was the one feature that **made something done constantly worse in
exchange for something done rarely**: while TRuffle held the mouse, PuTTY and Tabby needed Shift to
select text, so copying an IP out of the list - the most common action in the tool - got worse, in
exchange for clicking a row instead of pressing a key that is already under your finger. Gone with it:
`mousemask`/`mouseinterval`, the `MOUSE` dict and button constants, `App.click()`, the whole `spans`
bookkeeping threaded through `draw()`, the wheel handling in `show_text`, the `mouse` option and the
README troubleshooting row that existed only to explain the damage. The user: "haven't used it that
much."

### Settings page: Ctrl-G (user request)
Every setting was judged on one question: *would you want to flip this in the middle of a day?* Five
were: **session log**, **debug log**, **tmux mode**, **screen symbols**, and "forget the password
now". Those are the settings page. Columns, ping rate, paths and the password lifetime are set once
in `truffle.conf` and stay there.
- **Session-only on purpose.** Writing them back would rewrite `truffle.conf` with configparser and
  destroy its comments, and "just for now" is the whole point of the screen. It says so on screen.
- ***Operator:* `Ctrl-G`, not `Ctrl-O`.** `Ctrl-O` was built first and silently did nothing: `^O` is
  the tty **discard** character (`VDISCARD`), which the terminal driver eats before curses sees it,
  because `cbreak()` clears `ICANON` but not `IEXTEN`. `^U`/`^W`/`^R` are `ICANON`-only, which is why
  those have always worked. Caught by driving the real UI, not by reading the code. Recorded in
  [KNOWLEDGE.md](KNOWLEDGE.md).

### Cut, and why
- **Old-config back-compat (`OBSOLETE`) deleted** (user: "No need to keep stuff for old configs").
  The tool has only ever run on one or two test machines and `truffle.conf` is git-ignored, so the
  entire population of old config files is those machines. A retired option is now a hard startup
  error that names itself, which `--check` also reports - a ten-second fix instead of a permanent
  carrying cost. **Kept** on purpose: `load_status` still accepts 4 **or** 5 fields, because that is
  tolerant parsing of files the test machines already have, not back-compat theatre.
- **`BIND_GRACE` deleted** - my own over-engineering from D26. The race it closed was theoretical
  (Python startup is ~50 ms, `bind()` lands microseconds after `tmux_run` returns), the fallback was
  already graceful, and the 2 s wait widened the window in which anything could ask while pushing
  macOS towards the client's 5 s timeout. An unbound ticket is refused at once again.
- **`parent_pid` no longer runs on every handover request:** `expected not in (pid, parent_pid(pid))`
  built the tuple eagerly, forking `ps` on macOS even when the pid already matched.

### Smaller
- `set_or_clear()` replaces four copies of "store it unless it is empty". Not used for `self.rtt`,
  where `0.0` is a real value and only `None` clears - the same trap as the sort bug.
- One `App.results()` now maps kind to dict; `column_results()` (drawing/sorting, STATUS_COLUMNS
  order) and `word_results()` (what the status file saves) derive from it, so adding a column cannot
  make `reload_status` raise. The old `status()`/`states()` pair was a mix-up waiting to happen.
- `minutes_text()`: `password_lifetime = 90` used to report "typed 2 h ago".
- The `MS` column and its header are right-aligned, so magnitudes line up without sorting.
- `VERSION` 1.3.0-tmux (mouse removed and the config contract changed - not a patch release).

## D30: The column label decides the job (user's Infoblox export, 2026-10-05)
The first real inventory export arrived - an Infoblox network export - and TRuffle showed a single
column with the **subnet** address in it. Two separate causes, one of them a silent data bug:
- `columns` defaults to `Name, IP, subnet, aliases:Alias, comment`. In that export the only header
  that matched anything was `SUBNET`, so the table had one column showing the network address
  (`198.51.100.0`), not the host address (`192.0.2.98`, which sits in `ADDRESS`).
- Worse: the switch **name** fell back to `headers[0]` **silently**, which in this export is `SUBNET`.
  Two switches in one subnet therefore shared an identity - so favourites, history and the duplicate
  check were all keyed on the subnet. The export has exactly that case (`cd-34-s56-r1` and
  `cd-34-s56-r2` are both in `198.51.100.0`).

**Decision: the label in `columns` picks the column.** The column labelled `Name` is the switch name,
the one labelled `IP` is the ssh target; the old header-name search stays as the fallback. So the
user's whole setup is one config line and no code change:

```ini
columns = PRIMARY_DN_CODE:Name, ADDRESS:IP
```

- *Architect:* this reuses something that already exists instead of adding an option. **D19 removed
  `name_column` / `host_column`** on the grounds that auto-detection covered them; this export proves
  it does not, but re-adding two options would reverse D19 for a case the labels already express.
- *Critic:* the label must win over a same-named header, otherwise you could never point TRuffle at a
  different column in a list that happens to have its own `Name`. Tested.
- *Operator:* the silent fallback is the real fault. It now **warns and names the fix**
  (`no 'Name' column: using 'SUBNET' as the switch name - set it with columns = <header>:Name`), and
  `--check` prints `switch name` and `ssh target` outright - the one thing you could not see from the
  table was which column was doing which job.
- The other twelve Infoblox columns are left in the file on purpose: they are searchable
  (`vlan_id:2301`), listed by **details**, and ready for the location and comment EAs the user says
  are coming, which then only need adding to `columns`.
- `build_devices` returns a 4th value (`picked`) so `--check` can report it. 111 tests.
- Not built, offered: a data check that the hostname matches the site pattern `xx-xx-sxx-xx`. Waiting
  for the user - it is easy to add and easy to get wrong if the pattern has exceptions.

## D31: Renamed to **TRuffle** (user, 2026-10-05)
The user's call, no debate needed. **TRee-Li → TRuffle**, and the command is now `truffle`.
The name still carries the **T** and **R** of Timmy and Ruffy that D1 was built on - and "Ruffy"
sits inside "TRuffle" - so the origin survives the rename. `CREDIT` ("by Timmy & Ruffy") is unchanged.

**What moved:**
- `tree-li` → `truffle`, `tree-li.conf` → `truffle.conf`, config section `[tree-li]` → `[truffle]`
- state and logs: `~/.local/state/tree-li` → `~/.local/state/truffle`, personal config
  `~/.config/tree-li/` → `~/.config/truffle/`
- tmux sessions `tree-li-HHMMSS` → `truffle-HHMMSS`; the handover directory prefix with them
- exports `tree-li-export-*.csv` → `truffle-export-*.csv`; bundles `truffle-bundle-<version>.py`;
  the bundle manifest `.tree-li-files` → `.truffle-files`
- `tests/test_tree_li.py` → `tests/test_truffle.py`; `tree_li_sessions()` → `truffle_sessions()`
- the palette colour **TRee Blue** → **Truffle Blue** (`STYLE.md`, and the CSS variables
  `--treeli-*` → `--truffle-*`)
- a new 5-row ASCII banner reading TRuffle, generated in the same figlet style; the README shows
  the exact same art the help screen draws, so the two cannot drift

**Deliberately NOT renamed:**
- **`V-Li`** - that is the separate, real reference tool (seismicindustries/switch-manager), not us.
- **`TREELI_DATA`** in D19 - an environment variable that was *removed*. Renaming it would make that
  decision record describe something that never existed.
- **D1 itself**, restored to what it actually said and marked superseded. A log that is rewritten to
  match the present is not a log.

**What this breaks, on purpose** (D28's reasoning: the tool has only ever run on one or two test
machines, so a loud break is cheaper than carrying compatibility):
- an existing `tree-li.conf` is not read any more - rename it to `truffle.conf` and change the
  section header to `[truffle]`. A wrong section name is a clear startup error.
- favourites, history and saved ping/SSH results live under the old state directory. Either
  `mv ~/.local/state/tree-li ~/.local/state/truffle` or let them be re-created empty.
- tmux sessions started by the old binary keep their `tree-li-` names until they end; the new one
  neither lists nor closes them. `tmux ls` and `tmux kill-session` still reach them by hand.

**Also in this round:** every trace of the user's real inventory was removed from the repository -
no company name, no real hostnames, no real internal subnets. The Infoblox examples in `README.md`,
`council/` and the tests now use invented names in the same `xx-xx-sxx-xx` shape and RFC 5737
documentation addresses (`192.0.2.x`, `198.51.100.x`), so the tests still prove exactly what they did
(including two switches sharing one subnet). `data.csv` stays git-ignored.

**One thing to check before rollout (*Researcher*):** a `truffle` command already exists in the wild
(the Ethereum/Solidity development framework, installed via npm). It is very unlikely to be on a
RHEL switch-management server, but `command -v truffle` on the target box is a five-second check that
D1 explicitly did for `tree`, and is worth repeating here.

## D32: Two field bugs: cancelled ping, and a list whose columns don't fit (user, 2026-10-05)

### A cancelled ping reported the switch as DOWN
Reported from the field: pressing `ESC` while a ping ran recorded **down** although replies were
on the screen. Reproduced in one run (two replies received, verdict `down`).
Cause: `ESC` makes `show_text` call `ProcStream.stop()`, which SIGTERMs ping, so `returncode` is
`-15` and `stream.done` becomes true. The `stream.done` branch then decided by exit code and the
"a reply already came back" rule from **D15** - which sat in the `elif` below it - was never reached.

While reproducing it, a **second, older bug** in the same test surfaced: a router answering
*Destination Net Unreachable* makes ping print `76 bytes from <router>: ...`, so the `" bytes from "`
test used since D17 read an ICMP **error** as a successful reply. On macOS that ping even exits **0**,
so neither the text nor the exit code is proof. An unreachable host was reported **up**.

**Decision: the parsed round-trip time is the only proof of a reply.** Only a real echo reply carries
`time=`, which `parse_rtt` already reads (and `LC_ALL=C` already guarantees). New pure function
`ping_verdict(ms, done, killed, started)`:
- a time -> **up**, whatever the exit code says (so a cancelled-but-answered ping is up, and `0.0 ms`
  counts - it is a measurement, not a missing value);
- no time, and the ping **ran to the end by itself** -> **down**;
- anything else - cancelled before a reply, or ping could not start at all -> **no verdict**, and the
  previous result is left untouched. "ping is not installed" is not a statement about a switch.
- `ProcStream` gained `killed` (we signalled it) and `started` (it never ran), because the exit code
  alone cannot distinguish those.
- `ping_once` now returns **the ms or None** instead of `(bool, ms)` - the two were redundant, and the
  bool was the thing that was wrong. Batch ping follows the same rule, which also fixes the
  unreachable-host-reported-up case there.
- *Tester:* all four single-ping outcomes plus the ICMP-error text are tested, and the tests were
  checked to fail against the old logic.

### A list whose columns don't fit showed only subnets
Also reported: with the real Infoblox export the table showed **only** network addresses, and in
another attempt the NAME column was recognised but **empty**. Two different causes, both now handled
rather than guessed at:
- **Only one configured column existed.** The default `columns` line matched just `subnet` in that
  export, so the table was one column of *network* addresses. Fewer than two resolved columns now
  falls back to the switch **name and its address** with a warning, because a table that cannot show
  what you connect to is not worth drawing. *Critic:* this does override an explicit one-column
  `columns` line; accepted, because the warning says so and a deliberate single-column table is not a
  real use case.
- **Rows with an empty name column.** `d.name` falls back to the IP, but the NAME *cell* comes from
  `columns`, so the row looked half-broken with nothing explaining it. `data_issues` now reports
  "N row(s) have nothing in the name column 'X' (lines ...)".
- **`--check` now prints `headers found` and the first switch's resolved name and ssh target.** The
  whole confusion existed because that mapping was invisible; one command now answers it.
- Deliberately **not** done: adding `primary_dn_code` to the header auto-detection. It would make this
  one vendor's export work with no config, but the cause of the user's report is not yet confirmed and
  a vendor field name in a generic tool is a poor trade on a guess. Offered if they want it.

`VERSION` 1.3.2-tmux. 120 tests.

## D33: The empty NAME column was a renamed header (user's server, 2026-10-05)
`truffle --check` on the real 843-switch export answered D32's open question in one command:

```
headers found: SUBNET, MASK, VLAN_ID, PRIMARY_DN_CODE, CREATION_DATE, Default-GW, Name,
               WINS-Server, BootP_NextServer, BootP_BootFile, MAC_ADDRESS, RFC_MAC_ADDRESS, IP
first switch : name ''  ssh to '...'
```

Two headers had been renamed in the CSV: `ADDRESS` -> `IP` (correct, and it worked) and
**`Name-Server` -> `Name`** (wrong). `Name-Server` is Infoblox's DNS-name-server field and is empty in
this export; the hostname only ever lives in `PRIMARY_DN_CODE`. So `Name` resolved perfectly and was
empty for all 843 rows, and every switch fell back to its IP. Nothing was broken in TRuffle.

- **The diagnostics from D32 did their job** - `headers found`, `first switch : name ''` and the
  nameless-rows warning together made it obvious. Worth noting as evidence that spending code on
  *making a failure legible* beats spending it on guessing.
- **But "it is empty" was not enough.** The warning now names the likely column: *"Columns that do have
  a value here: PRIMARY_DN_CODE. Point 'Name' at the right one: columns = PRIMARY_DN_CODE:Name"*.
  Candidates are the headers that are filled in, contain no space and are not IP-like, so the mask, the
  VLAN and the creation date are not offered. That turns a round trip into a copy-paste.
- **Standing rule (*Operator*, now in [KNOWLEDGE.md](KNOWLEDGE.md)): do not rename headers in the
  export.** It is regenerated from Infoblox each time, so every rename is manual work that must be
  repeated and can be got wrong - as it was. The mapping belongs in `columns`, in one place, where
  `--check` prints it.
- **The default `columns` line was left alone.** Pointing it at Infoblox headers would make
  `data.example.csv` - a hand-written example in the generic shape - stop matching its own tool, so the
  site-specific mapping stays a config file (D7's design). Offered to the user as an alternative, with
  the example file updated to match, if they would rather have zero config per machine.

`VERSION` 1.3.3-tmux. 121 tests.

## D34: Patterns, OR in the search, and marks that survive a search (user, 2026-10-05)
Three things asked for while working the real 843-switch list. All three built.

### Patterns: `*` and `?`
A word containing `*` or `?` is a shell-style pattern matched against a **whole** visible column.
Whole-value matching is the point: the site scheme is `xx-xx-sxx-ROLE`, and `*-l1` finds
`ab-12-s34-l1` while **not** matching `ab-12-s34-l11` - something neither fuzzy nor substring
matching can do. `??-??-s??-w3` checks the whole pattern. Patterns work in `field:value` too
(`name:*-l1`).
- **Names are FQDNs, so the part before the first dot is tried as well.** Without that, every role
  filter would have to be written `*-l1.*`. Addresses are deliberately *not* split that way, or
  `19?` would match `192.0.2.98` through its leading octet - tested.
- *Honest correction:* the first prototype shown to the user claimed `*-l1*` excludes `l11`. It does
  not - the trailing `*` swallows `1.example.net`. The annotation was wrong, the output in the same
  message already showed `l11` in the result, and it was only caught when the test was written.
  Patterns are documented with the short form `*-l1`, and a test asserts that `*-l1*` *does* catch
  `l11` so the documentation cannot drift back into the wrong claim.
- No highlighting for pattern matches (the underline stays a fuzzy-match feature); a pattern match
  is all-or-nothing, so there is nothing partial to point at.

### OR inside one term: `a|b`
The user would have written `w3 w4` and expected "either". **Space has to stay AND** - it is what
makes narrowing an 843-row list work (`ab-* s34 -ping:down`) - so OR is written inside a single
term: `w3|w4`, `*-w3|*-w4`, `ping:up|wait`.
- An alternative with no `field:` prefix **inherits the first one's**, so `ping:up|wait` means
  up-or-wait and not "ping:up, or the word wait somewhere". Same for `name:*-w4|*-l1`.
- A negated group excludes every alternative: `-*-w3|*-w4` = NOT (w3 OR w4).
- Excluded plain words stay exact (D16 still holds); a *pattern* stays a pattern even when negated,
  because it is already precise.
- With several fuzzy alternatives the best-scoring one supplies the ranking and the underline.
- Half-typed terms (`|`, `w3|`, `|w3`, `'`, `-`) filter nothing, so the list does not flash empty
  while typing.

### Marks survive a new search (*reverses part of D26*)
"Search, select two, search again, select two more - I want to connect to four."
`marked_devices()` filtered by the current view, so only the visible marks were used. It now returns
**every** marked switch, in the order you marked them, and `self.marked` became an ordered dict
because that order decides the pane order.
- **This supersedes D26's "N marked (+N hidden)" counter.** That fix made the *counter* honest about
  the behaviour; the user's report says the *behaviour* was wrong. With nothing excluded any more the
  counter is just "4 marked", and `marked_label()` is deleted along with its test. Worth recording:
  the review finding was right that the two disagreed, and wrong about which one to change.
- **`is:marked`** added, because a selection you cannot see is a selection you cannot trust - it is
  the way to review what you have collected across several searches.
- `ESC` (empty search) still clears the marks; `batch ping` still prefers the marks when there are
  any, and now means all of them.

`VERSION` 1.4.0-tmux (new search syntax and a changed selection behaviour). 127 tests.

## D35: ping and batch ping merged, CSV export removed (user, 2026-10-05)

### One ping command
`batch ping` is gone from the command bar. **`ping`** now does the obvious thing:
- **nothing marked** -> `ping -c 4` on the selected switch, live output, as before;
- **2 or more marked** -> all of them at once, no live output, straight into the PING / MS columns.

The user's framing, which settled the design: *"It's just to check if the connection to one or
multiple devices fails, to check if they actually still are reachable."* So the sweep follows the
**marks**, and the old "ping every switch in the current filtered list" is gone with it - watching the
whole fleet is a different tool's job and never was TRuffle's.
- *Rejected after the user corrected me:* a `Ctrl-A` "mark everything in this search" key. I added it
  on the assumption that a 843-switch sweep still had to be reachable in two keystrokes. It does not,
  so the key was removed again. Noted because it is the second time an assumption about scale, not a
  request, drove a feature.
- **ESC order changed: search -> running ping -> marks -> sort.** With marks now required for a sweep,
  the marks are *always* set while one runs, so clearing them first made the footer's "ESC cancels"
  a promise that took two presses to keep - reproduced live, the sweep sat at 0% while the message
  said "Marks cleared". The cancel branch also tests `not cancelled`, matching the footer: workers can
  sit in an in-flight ping for `ping_timeout + 5` seconds after a cancel, and ESC must not be stuck on
  that branch meanwhile.

### CSV export removed
`Ctrl-E`, `export_csv()`, `free_path()`, `App.export()`, the `export_dir` option, the README section
and the tests are gone. Not needed.
- The help page test now refuses to let "batch ping", "ctrl-e" or "export" reappear in the help, the
  same guard D22 added after a stale "ping + SSH check" line survived a removal.
- *Consequence worth recording:* the persisted ssh failure reason (D32) was justified largely by
  "search `ssh:failed`, press `Ctrl-E`, hand someone the list with reasons". It now only shows one
  switch at a time in **details**. Still useful, but narrower than what it was built for - raised with
  the user rather than silently kept.

`VERSION` 1.5.0-tmux (a command removed and another's behaviour changed). 124 tests.

## D36: MS column, rate limiting and other leftovers removed (user, 2026-10-05)
Review round 7, after D35 narrowed ping to "do these switches still answer".

### The MS column is gone
With ping defined as a reachability check and fleet watching handed to another tool, a latency column
had no job left. Removed: the column, `App.rtt`, `format_rtt()`, `parse_float()`, the round-trip detail
in the status file, `App.save_detail()`, and the numeric branches in `draw()` and `sort_devices()`.
- **`parse_rtt` was NOT removed** - it is load-bearing. The `time=` field is still the only proof that a
  real echo reply came back (D32: a router's *Destination Net Unreachable* also prints "bytes from" and
  on macOS exits 0). It is now `ping_replied(text) -> bool`, which is all anyone needed, and
  `ping_verdict` takes that bool instead of a number.
- `ping_once` returns a plain bool again. It returned the ms and every caller only tested
  `is None` - the exact "value nobody reads" that round 6 flagged elsewhere.
- With no numeric column, `STATUS_COLUMNS` loses its `numeric` flag, `STATE_KINDS` collapses into
  `STATUS_KINDS`, and `word_results()` collapses into `results()`.

### Rate limiting removed (finding 3)
`ping_rate`, the rate-limit sleep loop and the worker-pool sizing derived from it existed to keep a
700-switch sweep quiet (D20). The sweep is now the handful you marked, so there was nothing to spread
out - 9 hosts at 20/s was 0.45 s of pointless spacing, and the "about N s" estimate was always 1.
One thread per host (capped at 16), and the estimate is gone from the message.
- The cancel check moved to **after** the ping and under the lock, so a ping already in flight restores
  the previous result instead of overwriting it. The test now uses a slow fake ping so it actually
  exercises that, which the old timing-based test no longer could.

### Fixes
- **ping decided on raw marks, ssh on resolved ones** (finding 2). Both now use the marks that resolve
  to a switch with a usable address, so a mark left over from a switch that has left the list cannot
  send a single ping down the several-at-once path. `start_batch(devices)` takes the resolved list
  instead of re-deriving it.
- **`Tab` now refilters when the query contains `is:marked`** (finding 5). The list *is* the marks
  there, so an unmarked row has to leave it; the next row slides up under the cursor, which is what you
  want when pruning a selection. Outside such a search nothing changes.
- **The ssh failure reason stays persisted** (finding 6). The export it was partly built for is gone,
  but surviving a restart is the whole point of the passive SSH column, and tmux panes still report
  their reason that way. What *was* removed is the ms half of the detail plumbing, so the 5th status
  field now carries one thing only.

### Process note, worth more than the code
The crash this round was mine and the **119 tests did not catch it**. My edit helper is all-or-nothing:
one batch aborted on its last block, so two fixes were silently never written while a third was - and
`execute()` called `start_batch()` with the wrong arity. Nothing failed, because no test can reach
`execute()` without curses. Only driving the real UI found it.
Two lessons: a "FAIL: 0 occurrences" line means *the whole batch was discarded*, and the UI path has no
automated coverage below the tmux end-to-end tests. The end-to-end run is the only thing standing
between `execute()` and a traceback over the user's screen.

`VERSION` 1.6.0-tmux. 119 tests.

## D37: A ping line left behind in the switch list (user, 2026-10-05)
Reported: cancelling a single-switch ping after ~3 replies leaves a line of the ping output stuck in
the switch list.

**Not reproducible here.** Six variations were tried - reachable and unreachable host, 60x12 / 84x16 /
200x50, cancelling at 1.2 s and 2.6 s, closing with `ESC` and with `q` - and every screen came back
clean. Ruled out by reading the code as well: ping's output goes to a pty
(`stdout=slave, stderr=slave`) and never to the real terminal, so a stray line cannot be the ping
writing past us.

**What the evidence points at instead.** `tmux capture-pane` shows what *curses believes* the screen
is, so an artifact that survives there would be a drawing bug - and none did. An artifact only the user
sees is the terminal and curses disagreeing, which is what happens when an update is dropped or mangled
on a laggy link: curses sends only the *difference*, so it never rewrites a cell it thinks is already
correct. `Ctrl-L` is the standing cure, which fits "stuck".

**The asymmetry that makes this specific to popups.** Coming back from an ssh session force-clears
(`resume_curses` -> `sync_size` -> `scr.clear()`). Closing a full-screen view (ping / details / help)
did not - it left the next frame to the diff. So the one path with no full repaint is exactly the one
the user reported. `show_text` now ends with `scr.clear()`, doing automatically what `Ctrl-L` does by
hand. One repaint when a popup closes; nothing else changes.

**Confirmed by the user (2026-10-05):** `Ctrl-L` does clear it, on **macOS**. And the **RHEL** build -
older, still has `batch ping` - does **not** show the bug at all. So the mechanism is settled: the
terminal and curses disagree, and forcing the repaint is the cure. `show_text` now makes exactly the
call `Ctrl-L` makes, at the moment the problem happens.

**The one thing this does NOT prove.** The RHEL build differs from the current one in *two* ways at
once - older code **and** a different platform - so "RHEL is fine" does not clear the newer code. What
tips it towards the platform: almost nothing changed in the popup drawing path between those versions
(the mouse wheel branch went, that is all), while the curses libraries differ by five years -
macOS here is **ncurses 6.0 (20150808)**, RHEL 9 ships a newer 6.x.
The test that would disentangle it is free: when RHEL is finally updated, watch whether the line ever
appears there. If it does, the cause is in our code after all and the repaint is only hiding it.

**Stakes, so nobody over-invests later:** R2 - RHEL is the target, macOS is the test bench. This bug
lives only on the bench. The fix is one call and makes popup-close consistent with ssh-return, which
already cleared, so it is worth having either way.

`VERSION` 1.6.1-tmux.

## D38: Cut-down review - dead code and doubled logic out (user, 2026-10-07)
The user asked whether lines could go without losing a feature, a security fix or anything still
needed, and approved every item per category. `truffle` 3,536 -> 3,469 lines (about 2.5% of the
code), tests -18 lines. The comments were left alone on purpose (they carry the D-numbers and the
"why"); only comments that were wrong were fixed. Each cut was first applied alone to a fresh copy
and run against the whole suite.

### Dead code (removing it changes nothing)
- the `coding: utf-8` line (Python 3 reads source as UTF-8); `App.headers` / `App.delimiter`, only
  ever read by the CSV export that D35 removed; `except InterruptedError` in `_write_all`, which
  Python has not raised since 3.5 (PEP 475 retries `os.write` itself - checked with a signal);
  `tmux_run`'s `**kw`, which no caller passed; the "is now newer than the stamp" test in
  `note_auth_failure`, always true unless the clock runs backwards; a second `select-layout tiled`
  right after the loop that already tiles.
- *Researcher:* `bracketed_paste(False)` at the end of `run()` is gone. D29 put it there **and** in a
  `finally` around `curses.wrapper`; the `finally` already covers every way out, including the normal one.

### Doubled logic, now in one place
- `App.sessions` was a copy of `App.my_sessions`, pruned in the same two places. Only `my_sessions` is left.
- `run_session` re-implemented `clean_output()` to find the last line (equal on 200,000 random outputs).
- `filter_devices` built the same `exact_term(...)` call three times; the known-field and excluded-word
  branches did the same thing and are merged, branch order unchanged.
- the login dialog had four copies of `if field == 0: user ... else: pw ...`; it edits `entry[field]` now.
- `main()` hardened the process and set the locale twice (pane and normal path); once now, after `--check`.
- smaller: `show_help`'s two single-use inner helpers, the batch dedup loop (`dict.fromkeys`), the
  `kept` counter in `read_paste` (always `len(out)`), `BatchPing.done` (always the sum of `counts`),
  `ping_verdict`'s two-step "down" test, and `connect()` building the host-key reason by hand although
  `ssh_failure_reason()` returns exactly that string.
- *Warden:* `Handover.close` uses `shutil.rmtree` on its private 0700 directory instead of removing
  the socket and the directory one by one. Only our uid can write there, so the two are the same.
  The D29 paste drain and the paste reset in the login dialog are untouched.

### One behaviour change (*Critic*, accepted)
`execute()` checked the marks twice, for ping before "is a row selected?" and for ssh after it. So:
mark two switches, type a search that matches nothing, press Enter on ssh -> "No switch selected",
while ping in the same state worked. Both now use one check before the selected row is looked at,
which is what D26 meant ("the selected row only has to be usable when it is the one being connected
to"). *Tester:* new end-to-end test, checked to FAIL on the old code.

### A security line that did nothing (*Warden*)
`pane_main` set `password = None` after the login, but the same password stayed in `login` (the parsed
reply) and `answer` (the raw one). A pane waiting at "Press any key to close this pane" held it the whole
time. All three are dropped now. Same honest limit as before: Python cannot wipe the bytes.

### Same length, cleaner
`str()` conversions and a comment left over from the MS column (D36); `refilter()` / `start_batch()` use
`App.results()` and `draw()` uses `known_field()` instead of repeating them; stale comments (the "ping
rate" setting, the footer sketch, the `*-l1*` docstring form D34 found misleading); `default_user()`'s
`$USER` fallback, which `getpass.getuser()` had already tried.

### Looked at and kept
macOS paths (R2), the 4-or-5-field status lines (D29), the latin-1 CSV fallback (cp1252 cannot decode
five byte values - checked), the paste reset in the login dialog (else a pasted password outlives a
forgotten one), `attach_session`'s existence check (D24), `device_key()` (the seam between identity and
display name - D30 was an identity bug), the attribute list in `__init__`.

### Tests, tool, docs
Duplicated helpers and one duplicated session test merged, `contextlib.redirect_stdout` instead of
swapping stdout by hand, stale test names and docstrings fixed; `make-bundle.py` hashes once. README:
four lines that described removed things (mouse, ping rate, ignored old options, a garbled sentence)
now match the code. `VERSION` 1.6.2-tmux. 119 tests.

## D39: Search split only at the separators (user, 2026-10-09)
Reported from the real 843-switch inventory: searching `w4` returned both `xx-xx-sxx-w4` and
`wx-x4-sxx-xx`. The old fzf-style matching let a word scatter anywhere, so the `w` at position 0 and
the `4` inside the segment `x4` counted as a hit - scoring 7 against 1034 for the real one, yet still shown.
- **New rule (user's choice):** a word written together is found anywhere in a column; otherwise it may be
  split **only at the separators** `-` `.` `_` `/` `:` `@` and space. Inside a segment the letters must be
  contiguous. `anchored_positions()` covers the word with chunks: the first may sit anywhere inside a
  segment, every later one must start at the beginning of a later segment.
- Keeps what people liked: `bc01` -> `ber-core-01`, `ab12` -> `ab-12-s34-w4`, `12s`, `ab-s34`.
  Drops what was too loose: `w4` on `wx-x4-sxx-xx`, `a4` on `ab-12-s34-w4`, `cr01` on `ber-core-01`.
- **No fallback** when nothing matches (user's choice): an empty list is honest, a silent loosening is not.
- Separators typed in the word are stripped first, so `ab-s34` behaves like `ab` + `s34` across segments.
- **Speed:** the segments are computed once per switch at load (`Device.lsegments`), plus an early-out when
  a letter is missing from the cell outright. 843 switches filter in 1-4 ms per keystroke, faster than the
  old scattered matching (~10 ms once the naive version recomputed segments per keystroke).

## D40: tmux panes go live, plus review round 9 (user, 2026-10-09)
**The several-switches-at-once feature (D23) is no longer experimental.** The user tried it, and it
goes live. `VERSION` drops the `-tmux` suffix that marked the experimental branch: **1.7.0**, a minor
release because the search rule changed (D39) since 1.6.2-tmux. The README, `TMUX-SECURITY.md` and
the idea notes no longer call it experimental or unmerged. *Warden:* `TMUX-SECURITY.md` still says
honestly that the ~80 handover lines have had one reviewer - going live does not make that review
happen - and that `tmux = no` turns the handover off.

The entry about the search rule was first numbered D25, a number already taken by the standing
rules; it is D39 now.

### Review round 9 (cut-down, approved by the user)
- The search stripped the separators from a word twice and ran its "a letter is missing" early-out
  outside `fuzzy_match`, which then searched the cell again. One place now, with a `str.translate`
  table: same results and underlines, same speed (0.91 vs 0.96 ms per keystroke on 843 switches).
- `check_sessions()` repeated the alive-and-prune lines of `live_sessions()`; it calls it now.
- With `tmux = no` and 2+ marks, ssh said "ssh takes the selected one" and connected to nothing.
  The message now says what is true: ESC (empty search) clears the marks to ssh to one switch.
  *Operator:* fixing the text, not the behaviour - silently ignoring marks would surprise more.
- `check()` named a local `clean`, shadowing the module's `clean()`; renamed.
- `TestSearchSort` built devices by hand, a copy of `build_devices()` the search change already had to
  patch once; it uses `build_devices()` now.
- Docs: "batch ping" (gone since D35) in the README tips; the separators listed as `- . _` in the README
  and help screen, while the code also splits at `/ : @`.
- Still open, offered: `TMUX-SECURITY.md` says the caller may be the pane process "or its parent" (the
  code accepts a direct *child*), promises the socket folder is always in RAM under `/run/user/<uid>`
  (without `XDG_RUNTIME_DIR` it falls back to `/tmp`), and counts 14 tests; the idea notes still mention
  right-click marking and `Ctrl-b l`.

## D41: The session log reaches tmux panes that are already running (user, 2026-10-13)
The user's case: panes logged in, then "I want the output of these show commands on file before the
migration". Until now the session log was decided when a connection started, so that meant closing
and reopening every pane. Now: `Ctrl-b d`, `Ctrl-G` -> `l`, `Ctrl-T`, and every pane of this TRuffle's
tmux sessions writes its own log from then on; `l` again stops it.
- **tmux's own `pipe-pane`**, not our relay: a pane's ssh is never touched or restarted (R1: a tool
  already on the server). TRuffle asks `list-panes` for `#{pane_pipe}`, so a pane already recorded is
  never given a second file, and it only touches panes it opened itself (`App.panes`, keyed by pane id -
  the pane title is not trusted for the name, a switch can set it).
- **One mechanism.** Panes no longer log through `ssh_flow`; otherwise switching off could not stop them
  and switching on would write twice. A pane started with the log on calls `pipe-pane` on itself
  (`$TMUX_PANE`) **before it shows anything**. *Tester:* the first version did that from TRuffle after
  `open_panes` and the end-to-end test showed empty logs - the fake switch's banner was on screen before
  the pipe started. A fast real switch could do the same.
- *Warden:* TRuffle creates every log file 0600 in the 0700 log folder; the recorder (`truffle --log-sink
  FILE`, hidden, reads no config) only appends and refuses a file that does not exist, so a wrong path
  cannot produce a readable log. tmux pipes only what a pane SHOWS, never what is typed, so the password
  (ssh does not echo it) is not in it - checked end to end. The command tmux runs through its shell is
  built with `shlex.quote`.
- Recording keeps going after TRuffle quits, until the pane closes - the panes outlive TRuffle too.
- **Not built:** the same for a single (non-tmux) session. While you are in it, TRuffle's screen cannot
  be reached; it would need a hotkey inside the session that TRuffle intercepts, which takes that key
  away from the switch. Offered to the user rather than built.

### Review of the feature, same day: nine findings, all fixed
- **Ctrl-G "off" lost against truffle.conf.** A pane re-read `truffle.conf`, so with `session_log = yes`
  there it recorded although the user had just switched the log off. A pane now takes the log and the
  screen symbols only from what TRuffle passes it.
- **A failed log hid behind a success message.** "Session log on - recording 0 panes" overwrote the
  error. `record_panes` returns its error and the message leads with it (cut off at the right edge
  otherwise - found by the end-to-end test). Stopping counts only panes tmux actually stopped.
- *Warden:* **the recorder creates the file itself** (0600, `O_NOFOLLOW`), so a `pipe-pane` that fails or
  is a no-op (`-o`, pane already recorded) leaves no empty log behind. TRuffle checks the folder is
  writable first, so that error still reaches the screen. This reverses "the sink never creates a file".
- An escape sequence cut in two by a read reached the log as garbage. `EscapeStripper` holds it back
  until its end arrives - now used by every session log, the single-session one had the same flaw.
- Sessions TRuffle cannot reach (another window's, or from before a restart) are named in the message
  instead of silently skipped. `App.panes` is kept per session and dropped with it, so a tmux pane id
  reused after a server restart cannot pick up an old switch name.
- A pane whose handover failed now shows that note after its recording started, so it is in the log.
- One `SCRIPT` constant instead of three copies of the script path. The test harness's own tmux session
  is no longer called `truffle-*`, which TRuffle counted as one of its own.

`VERSION` 1.8.0 (new feature). 133 tests.

## D42: Terminal servers, and where the log files are (user, 2026-10-20)

**Prototype, on the branch `terminal-server`. Not yet tried on a real terminal server.**
The discussion is in [ideas/terminal-server.md](ideas/terminal-server.md).

### Terminal servers
- A terminal server is recognised by **name** (`console_hosts = *-*-ts?-*`, the search's own
  patterns). `ssh` on one opens a small dialog: the **line** (12 -> `timmy:7012`, from
  `console_login = {user}:{port}` and `console_port_base = 7000`) and the **switch login**:
  `radius` / `local` / `manual`. The last line and login per terminal server are remembered in the
  state folder, as a suggestion only - the lines get re-cabled (user: "option A, no inventory work").
- **Two logins in one session.** The existing "second password prompt = wrong password, kill ssh"
  rule would have killed the session at the switch's own prompt. `ConsoleLogin` is a small state
  machine next to `run_session` (ts -> quiet -> login -> user -> pass -> watch), testable without a
  pty: Enter wakes the line once the terminal server is quiet, then username and password, each only
  at a prompt it recognises.
- *Warden:* **nothing is typed blindly.** A console can still be logged in from the last person;
  typed into a CLI the password would land in its history, its syslog and on other people's screens.
  No login prompt after two Enters -> TRuffle types nothing and hands over. A refused switch login is
  typed **once**; the password is kept (the terminal server has just accepted it - user's choice),
  you log in by hand. Any key from you ends the automation, as before.
- *Researcher:* a switch that cannot reach its RADIUS server takes minutes (user: "2-3 minutes").
  `console_login_wait = 240`; after 8 s without an answer TRuffle says why.
- The **local account** is asked once and kept in memory with the same `password_lifetime`;
  `Ctrl-G p` and exit forget both. The top bar shows `local: <user>` while it is held.
- **`Ctrl-Q` ends a console session.** Logging out of the switch only brings back its `Login:`
  prompt; TRuffle then says "Logged out? Ctrl-Q goes back to TRuffle" - only when the prompt comes
  BACK, never at the first one. Ctrl-Q and not Ctrl-]: AltGr on a Swiss keyboard (user). The key is
  taken away from the switch only in console sessions. The connect note warns that Ctrl-Q while
  logged in leaves the console logged in for the next person.
- The **SSH** column of a terminal server is whether the terminal server let you in. Terminal servers
  open one at a time, not in tmux panes. The template is in `truffle.conf` only and goes through
  `str.replace` with `{user}` / `{port}` - never `str.format`, never the CSV (same rule as
  ssh-profiles).
- *Tester:* the fake ssh got a terminal server (10.99.0.9) with four lines: a normal switch, a console
  left logged in, a switch that only takes its local account, and a slow RADIUS. The fake's password
  prompt now turns echo off **before** the prompt, like ssh - the old order echoed a password typed
  fast enough, which only the console test noticed.

### Where the log files are
- User: "I can't really read the full path in TRuffle." The footer now names the **file** only;
  **`Ctrl-G f`** lists every log written since TRuffle started, grouped by folder; at **exit** the same
  list is printed with full paths to the shell; **`truffle --logs`** prints the folder and the newest
  files. Found by modification time in `log_dir` plus `debug.log`, so tmux pane logs (written by the
  recorder, not by TRuffle) are included. A second TRuffle window logging at the same time shows up too.

`VERSION` 1.9.0 (new feature). 155 tests.

## D43: A 900-device list, result ages, and Ruffy's resize bug (user, 2026-10-20)

### Scrolling a long list
- *Measured first* (900 devices, 15 columns, 9 shown, 160x45): one redraw costs 0.7 ms of Python and
  a scroll step ~420 bytes - ncurses already scrolls instead of repainting, and a search keystroke is
  2-5 ms. Nothing per key grows with the list. The cost was **one frame per key repeat**: holding an
  arrow over ssh queued a redraw per repeat, and the list kept running after you let go.
- **Queued keys are handled before the next draw** (`App.run`, up to `KEY_BATCH = 30`): 100 key
  repeats in one burst went from 42 KB to 14 KB of output, and the list stops where you let go.
  Capped so the screen still moves while you hold the key.

### The age of a PING / SSH result
- Two colleagues, independently: a result without a time says little. The cell now carries its age:
  `● down now`, `● ok 2h`, `● failed 3d` (hours up to two days). Older than a day
  (`STALE_SECONDS`) the result is **faded** - it is history, not state. The age is dropped before the
  word when a narrow terminal squeezes the column; the exact time stays in details.
- Relative age, not a timestamp column: it answers "can I trust this?" at a glance and costs 4
  characters instead of a column. The columns grew from 6 / 8 to 10 / 12.

### Resize (Ruffy, PuTTY not full-window)
- *Found:* resizing worked until the **first ssh session**, then never again. `run_session` sets a
  Python SIGWINCH handler and puts back what Python believes was there (`SIG_DFL`) - ncurses installed
  its own handler from C, which Python can neither see nor restore. So ncurses never heard of a resize
  again and never sent `KEY_RESIZE`.
- *Fix:* `read_key` asks the terminal for its size every `RESIZE_POLL_MS` (one `ioctl`) and applies a
  change itself (`resizeterm`), so it no longer depends on any signal handler - this covers the
  dialogs too, which wait with no timeout. `confirm()` redraws on a resize instead of reading it as
  "no", and `Ctrl-L` re-reads the size as well.
- *Tester:* an end-to-end test resizes the tmux window after an ssh session; it fails without the fix.

`VERSION` 1.10.0. 159 tests.

## D44: Review round 10 - the SSH column lied, and the tests kill live sessions (user, 2026-10-20)
A full review of `truffle` and `tests/` (4,256 + 2,114 lines), not just the diff. Each finding was checked
against D1-D43 first; one that goes against an earlier decision says which. **Status: all 13 fixed the
same day (user: "fix all the findings"), see D45.**  The tmux UI tests were not run for the review itself
(see finding 2).

*Council for this round:* the Researcher's seat was replaced by a **Platform** seat (R2: RHEL first,
Python 3.8, the macOS/Linux split paths) - a review has no open research questions, a broken R2 is the
bigger risk. The Drafter's seat is held by the review lead.

### Bugs
1. **The SSH column says `ok` for connections that never happened** (*Critic*, the user's field report:
   9+ unreachable switches, two showed `ok`). *Reverses D22's "any keystroke counts", tightens D9.*
   `SessionResult.failed` takes any keystroke as proof of a session. Reproduced with real ssh to
   192.0.2.1: **Ctrl-C while ssh hangs -> exit 130, last line `^C` -> `ok` on every platform**; Enter
   while it hangs, then macOS's "Operation timed out" (not in `SSH_FAILURE`) -> `ok`. The same verdict
   drives `touch()` (is:recent, "Last connected"), "Disconnected from X" and a wrong "no password prompt
   recognised" note - main screen, panes and terminal servers alike. Fix the cause: only a keystroke
   *after authentication* makes it a session; a signal exit before that is a failure. Not another regex.
2. **The tmux UI tests kill the user's real sessions** (*Tester*). They run on the default tmux server and
   `tearDown` kills every `truffle-*` session - live switch logins included, on the Mac or the RHEL box.
   Give the tests their own tmux server (`TMUX_TMPDIR` / `-L`).
3. **A switch name from the shared CSV is tmux-format-expanded** (*Warden*; D41's "built with
   `shlex.quote`" is incomplete). `pipe-pane` expands `#{...}` / `##` / `#(...)` before the shell runs.
   Shown on tmux 3.7c: `#{pane_id}` in a name became `%0` in the log header; `#(...)` did not execute
   there, RHEL's tmux 2.7 / 3.2a is untested. Keep CSV text out of the tmux command line.
4. **Pane results are lost on Ctrl-K** (*Critic/Operator*). A pane saves its result only at its very end,
   and a failure first waits at "Press any key" - so closing the session records none of the failures,
   and the column keeps an older (possibly wrong) `ok`. Save the result as soon as it is known.
5. **Batch ping says DOWN when ping could not run** (*Critic*, against D32). `ping_once` returns False on an
   error or timeout and the batch records `down`; the single ping uses `ping_verdict` and would not. Reuse it.
6. **A wrong password on the main screen is never recorded** (*Operator*). `connect()` re-asks without
   `set_status`; ESC at the re-prompt leaves the old `ok`. A pane records the same refusal as `failed`.
7. **The status file has no lock** (*Architect*). Load-merge-replace from several processes loses a writer's
   results when two overlap. `fcntl.flock` (stdlib, Linux + macOS).
8. **Relative `log_dir` / `state_dir` follow the CWD** (*Platform*), which D7 rules out for `data`.

### Structure
9. **The session outcome is derived in three places** (`connect`, `connect_console`, `pane_main`), and the
   credential retry loop twice - findings 1 and 6 are drift between those copies. One `outcome()`, one
   `record_ssh()`.
10. **D43's resize poll works around the cause** (*revises D43*): `run_session` replaces ncurses' SIGWINCH
    handler. Poll the size inside `run_session` instead and ncurses keeps its own; `read_key`'s poll and the
    double repaint per resize go away.
11. **Pasted text travels through a global** (`PASTE`), which every caller must remember to reset.
12. **`Config` is an attribute bag**; `cfg.charset` only exists after `main()`. A declared dataclass.
13. **One 4,256-line file, a ~1,350-line `App`** (*reverses D2 as a development format, not as a delivery
    format*). Develop as a package, ship one file with the stdlib `zipapp` - R1-clean, and `make-bundle.py`
    already shows a build step is acceptable. The user decides; nothing is built.

## D45: Review round 10 fixed - TRuffle split into a package (user, 2026-10-20)
The user approved every D44 finding and opened the structure: "split it up, clean, maintainable - how you
split it is your decision".  `VERSION` **2.0.0** (new layout, and the SSH column means something else now).

### The layout (*Architect*, reverses D2 as a development format - not as a delivery format)
- `truffle` is a 10-line launcher; the code is the package **`src/truffle/`**, one module per job, and
  `src/truffle/__init__.py` maps them.  Dependencies only point down: `ui/` -> actions -> session / tmux
  -> results / inventory.  Nothing below `ui/` imports curses, so all of it is tested without a terminal.
- Delivery is unchanged: the folder with `./truffle`, and `tools/make-bundle.py` still makes ONE text file
  of it.  No zipapp: the bundle already is the one-file transport, and a binary zip does not survive the
  mail/Windows path the bundle was built for (Milestone 1d).  R1 holds: standard library only.
- The old `App` (about 1,350 lines) is now: `ui/devicelist.py` (the list as data: load, search, sort,
  marks), `ui/app.py` (drawing and keys), `ui/actions.py` (what ssh does), `ui/screen.py` (frame,
  messages, windows, viewer), `ui/dialogs.py`, `ui/pages.py`.  Credentials (`credentials.py`), results
  (`results.Results`, one object instead of three parallel dicts) and tmux sessions (`tmux.PaneSessions`)
  are their own classes.
- `Config` is a dataclass: every field is declared; `charset` and `debug_log` are properties (#12).
- Tests follow the modules (`tests/test_<module>.py`, shared helpers in `tests/support.py`).

### How the findings were fixed
1. **SSH status (the field report).** A session counts as started only when ssh switches the terminal to
   **raw mode** - it does exactly that once logged in, never at a password or host-key prompt - read
   from TRuffle's side of the pty.  No keystroke guessing and no longer an error-text list deciding it.
   Ctrl-C while connecting = `failed` ("cancelled while connecting", no extra "press a key").  *Platform:*
   termios on a pty master acts on the slave on Linux (kernel `tty_mode_ioctl`) and macOS (tested); the
   debug log records "session started" - **to be confirmed on RHEL with `--debug`.**  Tests: Enter + the
   macOS time-out wording, Ctrl-C on a hanging connect, both end to end too - checked to FAIL on the old code.
2. **Tests on a private tmux server** (`support.PrivateTmux`: own `TMUX_TMPDIR`, `TMUX` dropped).
3. **tmux formats:** every `#` in the pipe-pane command is doubled (`##` is tmux's literal `#`).
4. **Pane results** are written before any "press a key"; end-to-end test with Ctrl-K.
5. **Ping verdict** uses the exit code too: down only for "ran and heard nothing" (Linux 1, macOS 2, or a
   macOS 0 without a reply); anything else is no verdict, and the batch summary counts those.
6. **A refused password** is recorded as `failed` ("login refused") before asking again.
7. **One lock** (`fcntl.flock`) around every read-change-write of the state files.  Measured: 8 writers in
   parallel kept 40 of 120 results without it, 120 of 120 with it.
8. **Relative `log_dir` / `state_dir`** are relative to the config file that set them, like `data`.
9. **One outcome path:** `connect.attempt_outcome` / `record_attempt`, used by the main screen and panes.
10. **Resize at the cause:** `run_session` polls the window size and never touches SIGWINCH, so ncurses keeps
    its own handler; `read_key`'s 200 ms poll and the double repaint are gone (*revises D43*).
11. **No `PASTE` global:** `read_key` returns a `Paste` key that carries its text.
12. / 13. see the layout above.

### Also
- Ctrl-L is on the help page; the SSH column's meaning is in the help page and README.
- `make-bundle.py` reads `VERSION` from `src/truffle/__init__.py` and recognises 1.x installs.  An OLD
  bundle run over a 2.0 install cannot read the new version and will not warn about the downgrade.
- 166 tests (Python 3.8 and 3.14), incl. the tmux end-to-end runs.  The package is 4,873 lines against
  4,256 before: module headers and docstrings, not repeated code.

## D46: Review of 2.0 fixed, and the package cut down (user, 2026-10-20)
A second full review of the package found 13 findings; all are fixed, each with a test:
- **The state lock is best effort**: a filesystem that refuses locks (NFS without a lock manager)
  saves unlocked instead of crashing TRuffle.
- **`truffle --check` self-tests the session detection** ("ssh results : ok / NOT RELIABLE"), so the RHEL
  question of D45 #1 answers itself on the box.
- **Password prompts are watched only until the session starts**: a banner ending in "password:" after
  the login no longer kills a good session and wipes the password.  "Permission denied" counts as a
  refused login only before the session started.
- Typing before the prompt is no longer reported as "no password prompt recognised"; Ctrl-C at a
  "Press any key" is a key, not a quit; the host-key question comes after the result is saved;
  `--data ~/x.csv` expands again; a failing login handover, a failing log header and sessions that
  ended while another action looked are handled.

### Cut down (user's choice: shorter help page, comments trimmed, cleanups - no other feature cut)
- **Help page** short: keys, search syntax, commands, the essentials of tmux and terminal servers.
  The README explains the rest.
- **Comments and docstrings** trimmed to the why plus the D-number - *reverses D38's "comments are left
  alone"*: the stories behind them live here, in the decision log.
- Cleanups without behaviour change: one text-field editor for both dialogs, single-use helpers inlined.
- `src/truffle` 4,928 -> 4,657 lines (with the fixes of this round).  Against the 4,256 of the single
  file, the rest is what 29 modules cost (imports, module headers) plus the D44 / D45 fixes.
- 176 tests, Python 3.8 and 3.14.

## D47: The terminal server's login is always RADIUS - and now the screen says so (user, 2026-10-21)
*Superseded in part by D54: lab terminal servers have a local account instead, so the terminal
server's login is a choice again.*
- User: "The terminal server itself ALWAYS has a working RADIUS, there is no local alternative."
  The code already did exactly that - the terminal server always got your own login, only the
  switch behind it followed `radius` / `local` / `manual` (checked end to end: `timmy:7003` +
  the RADIUS password to the terminal server, `admin` to the switch). What was missing was the
  screen saying it: one generic "Login" window, and a "Switch login" choice that read like it
  could be the whole login.
- The console window now lists both logins in the order they happen: **Terminal server - RADIUS,
  always · timmy:7012** (not a choice), then **Switch login ‹ radius / local / manual ›**.
- The login window asked for a terminal server is titled "your RADIUS login" and says "For the
  terminal server ..., always RADIUS."; the local-account window says "Only the switch - the
  terminal server always takes RADIUS."; the connect note has a line for each login.
- No behaviour change. 176 tests.

## D48: Ping results lost when the window was closed (user, 2026-10-21)
- User: after a restart, `ping:up` / `ping:down` found nothing for switches pinged in the
  previous session. *Not reproducible with a clean quit:* the status file is read at start and
  the search reads the same results the PING column shows (checked on the user's own list too).
- *Found:* the user closes the terminal or kills the tmux session instead of quitting (said so in
  the console discussion). That is a SIGHUP, whose default kills TRuffle on the spot. Lost were
  (a) a single ping still on screen - its verdict was only recorded when the window closed - and
  (b) a batch ping still running - saved only when the whole batch was done. Reproduced both:
  no status file afterwards, so the restarted TRuffle had nothing to filter on.
- *Fix:* SIGHUP exits like SIGTERM (`sys.exit`), `App.run` saves a batch's finished pings in a
  `finally`, and a single ping records its verdict in a `finally` around its window - the replies
  that came are a verdict. Hosts with no answer yet keep their previous result, as on ESC.
- *Tester:* an end-to-end test pings with the window open, kills the tmux session, restarts and
  searches `ping:up`; it fails on 2.0.0.

## D49: Searching a renamed column (user, 2026-10-21)
- User: a column whose CSV header is "cursed" is renamed to `LOCATION` in `columns`, and searching
  for it "doesn't really realize what I want" - `LOCATION xx` found nothing, and a shorter field
  name did not work either. `LOCATION:xx` itself worked in every reproduction (also typed into the
  real UI); the user's exact value is still to be seen.
- **The start of a column's name is a field:** `loc:` = `LOCATION`, when only one column fits.
  Labels from `columns` are asked first - with a 15-column export, `loc` also starts
  `local_contact`, and the name you chose is the one you mean. Spaces, `_` and `-` are left out
  when comparing, so `site_name:` reaches "Site Name". Two columns fitting = plain text, as before;
  one letter is never a field.
- **A field value matches like a plain word** as well as by containing it: `name:bc01` finds
  `ber-core-01` like `bc01` does. A field now only narrows the search, it never makes it stricter.
  Excluded (`-location:x`) and `'`exact values stay plain text (D16).
- **A space where the colon belongs** (`LOCATION berlin`) finds nothing, as it should, but the empty
  list now says "LOCATION is a column - did you mean LOCATION:berlin ?".

## D50: Feature review - cut, kept, and four things added (user, 2026-10-25)
The first feature review ([REVIEW-features.md](REVIEW-features.md)): every feature ranked against
how TRuffle is actually used (two daily users, two learning; ssh, search, ping, tmux, session
logging, terminal servers daily; favourites never). Council: Drafter, Operator, Critic, Warden and a
**Newcomer** seat for the two engineers learning it.

### Cut
- **Favourites** (`Ctrl-F`, the `*` column, "pinned on top", `is:fav`, the `favorites` file). Never used
  in three weeks, and its ordering rule made the list order harder to predict. `is:recent` does the job
  by itself. An old `favorites` file is simply ignored. The `+` of a mark moved into the star's column.
- **`Ctrl-G` `t` and `c`** (tmux on/off, cycling the screen symbols): set in `truffle.conf` only.
- **The console idea for down switches (M3): dropped.** The user: below 10 locations have console
  servers, most in the data centre, where the first two name blocks hardly vary - "rather useless with
  our naming concept". Nothing built.
- `truffle bc01` from the shell: not needed.

### Kept, on purpose
- **The bundle** - the server reaches only the internal git, and big changes travel as a bundle.
- **The tmux login handover**, **`is:recent`** ("I see the vision behind it"), the search language
  (only the README changed: the four basics first, then "all of it").

### Added
- **`Ctrl-A` marks every device of the current view**; again = unmark them. *Partly reverses D35*, which
  removed the same key on a scale *assumption* - this time the user did the sweep (by holding `Tab`).
  Marks from other searches stay. *Warden:* ssh still opens at most 9 panes; **ping asks first above 200
  devices** (`PING_CONFIRM`), with the expected time.
- **`Ctrl-E` exports the current view** - *reverses D35's "not needed"*: the sweep showed how many dead
  hosts the IPAM carries, and that list has to reach its owners. Every CSV column + Ping / Ping checked /
  SSH last try / SSH tried / SSH reason, the list's own delimiter, UTF-8 with BOM, 0600, never over an
  existing file, to `~/truffle-export-<date>-<time>.csv` (user's choice: the home folder). *Warden:* a
  cell starting with `=` `+` `@` gets a `'` - the IPAM and a switch's ssh output are not trusted to
  stay out of Excel's formulas. The help-page test no longer bans "export".
- **The ESC hint**: the footer's first hint says what the next `ESC` does (`clear search`, `cancel ping`,
  `clear 12 marks`, `clear sort`) - one `escape_step()` decides both, so they cannot drift apart.
- **Log cleanup**: session logs not written for **`log_keep_days = 180`** days are deleted at start
  (user: "not too low" - logs were taken ~5 times, before migrations, "if shit hits the fan"); `0` = never.
  Only files named like a session log, directly in `log_dir`, plain files (a symlink stays). Keeping one
  = moving it out. `debug.log` rotates to `debug.log.1` over 1 MB. `--check`, `--logs` and `Ctrl-G` `f`
  say the rule; the exit list now names exports too.
- **"Device" instead of "switch"** in every text about the list: the title is **"TRuffle: Device
  Manager"**, "29/29 devices", "No device matches". Texts about the switch behind a terminal server keep
  "switch" - there it is one. Code names (`SwitchList`) stay.
  *(2026-12-16: they did not. The feature review moved them after all - `ui/switchlist.py` is
  `ui/devicelist.py` and `SwitchList` is `DeviceList`, because a reader who has been told the thing
  is a device everywhere else has to translate at the file name. The handover's `switch_user` /
  `switch_password` keys stay: they name the switch BEHIND a terminal server, where D59 says
  "switch" is the right word.)*

### Parked
- Sorting PING / SSH beyond `F12` (today 7 columns), and **device-group settings** (was per-device ssh
  profiles) for load balancers and other types, if they come - both in the ideas list.
- **PLAN.md** cut down to what is open; the finished milestones live here.

`VERSION` 2.1.0. 194 tests.

## D51: Several consoles at once, also next to ssh panes (user, 2026-10-25)
User: "Consoles can be multiple, also for setup procedures and lab work - especially there you'd like
multiple sessions at once."  D42 had kept terminal servers out of tmux; that was a scoping choice for
the first version, not a limit, and the idea file said so.

### The user's choices
1. **Which lines:** several lines of one terminal server in its window (`3 7 12`, `3-5`), AND lines of
   several terminal servers - "if tmux for console, then the right way". Several marked terminal
   servers get one window with a lines field each.
2. **One switch login for all consoles**; a switch that refuses it is the user's to type by hand.
3. **The local account may travel through the handover** - to console panes only.
4. **A loud `Ctrl-K` warning** when console panes are among the sessions.
5. *Asked by the user:* why not ssh and console panes in one session?  *Drafter:* no good reason - it
   was a simplification, and with choice 1 it comes almost free. So **marks may mix** switches and
   terminal servers: one tmux session, an ssh pane per switch, a console pane per line.

### How
- `parse_console_lines` (order kept, each line once, ranges up to 100); the console choice remembers
  a list of lines - old single-line entries still read.  One dialog for one or many terminal servers.
- One line of one unmarked terminal server still runs in this window, as before; anything more opens
  panes.  Panes are `PaneTarget`s (a device, or a device + line); the 9-pane cap is shared, and what is
  left out is named.
- `pane_command` adds `--pane-console LINE LOGIN` - the line and the choice, never an account.  The pane
  runs the same `ConsoleLogin` as the main screen; `Ctrl-Q` closes a console pane.
- *Warden:* `Handover.issue(host, switch=True)` marks a console pane's ticket; only such an answer
  carries `switch_user` / `switch_password` - an ssh pane in the same session never gets the local
  account (tested). TMUX-SECURITY.md has the paragraph.
- *Warden/Operator:* killing a console pane leaves the switch console logged in. `Ctrl-K` then says so
  in capitals, names the console panes, and asks "Close anyway?".  TRuffle still never types `logout`
  itself (D42: it cannot know what is on the line).
- *Tester:* end to end with the fake terminal server - two lines of one server in two panes (titles,
  the loud `Ctrl-K`, the remembered lines), and a switch + a terminal-server line with the local account
  (the fake's line 3 takes only that account, so reaching its prompt proves it arrived).

Code: +304 / -134 lines, net **+170** (estimated 200-240; the old one-server dialog was replaced, not extended).  Tests +116.  `VERSION` 2.2.0.  200 tests.

## D52: `ssh_command = "ct ssh"` - quotes around a whole value (Ruffy, 2026-10-27)
- Field report: Ruffy wanted the team wrapper `ct ssh` as the ssh command. Written into the Python code
  it worked; in `truffle.conf` "it breaks with the empty space".  *Reproduced:* `ssh_command = ct ssh`
  works, but `ssh_command = "ct ssh"` - the way many config formats want a value with a space - became
  ONE program called `ct ssh`: `--check` said `ssh : NOT FOUND` and every connection failed.
- *Fix:* `config.command_words` - a value wrapped in quotes **as a whole** means the same as without
  them, for `ssh_command` and `ssh_options`.  Quotes *inside* a value still group words like a shell
  (`-o "ProxyCommand=ssh -W %h:%p jump"`).  The one exception: a program that really has a space in its
  path (`"/opt/my tools/ssh"`, found as one file) stays one word.
- *Tester:* config cases for both options, the path-with-a-space exception, an unclosed quote, and a
  whole login through a `ct`-style wrapper from a quoted config value; all checked to fail on 2.2.0.
- `VERSION` 2.2.1.

## D53: `ct ssh` - a wrapper that relays ssh on a terminal of its own (Ruffy, 2026-10-27)
- Field report after D52: with `ssh_command = ct ssh` the password was never typed, and Enter gave an
  error.  *Reproduced* with a wrapper built on Python's `pty.spawn` (like `script` or `expect`): the
  wrapper switches TRuffle's terminal to **raw mode at once**, before ssh asks for anything.  Since
  D45 raw mode means "session started", so TRuffle stopped watching for the password prompt; Enter
  then sent an empty password -> `Permission denied`.  A wrapper that only `exec`s ssh never showed it.
- *Fix (session.py):* when `ssh_command` is not ssh itself and the terminal turns raw **before any
  password prompt** while a password waits to be typed, raw mode says nothing for this session.  The
  prompt is still answered once (D3); the session counts as started at the first whole line after
  the login that is neither a password prompt nor one of ssh's failures.  Plain `ssh` is untouched.
- *Limit, accepted:* a relaying wrapper with key login and a stored password counts as started only
  once you have typed something.  `--debug` names the case ("relays ssh").
- *Tester:* login, wrong password (auth failed, password never typed twice), a banner ending in
  "password:" and a failed connect, all through a relaying `ct`; they hang on 2.2.0 (the password is
  never typed).  `VERSION` stays 2.2.1 (not released yet).

## D54: A terminal server's own local account (user, 2026-10-28)
- User: "Let me pick a local login for the terminal server itself too. Some lab terminal servers don't
  have the RADIUS login but a local account."  Reverses D47's "always RADIUS" for those servers.
- The console window: **Terminal server ‹ radius / local ›** above **Switch login**. `↑` `↓` / `Tab`
  move between the lines and the two logins, `←` `→` change the one in focus (on a line still the
  switch login - the habit since D42).  Typing digits on a login row goes back to the lines.
- `local` asks for the terminal server's account once ("Local account · terminal server ..."), kept in
  memory like the others (`Credentials.server`: same lifetime, `Ctrl-G` `p`, `ts local:` in the top
  bar).  It is sent as `<account>:70NN`, through the same `console_login` template.
- Your RADIUS login is asked only where something takes it: the terminal server (`radius`), the switch
  (`radius`) or an ssh pane.  A lab with local accounts everywhere never asks for it.
- A wrong password drops **only the login that failed**: the terminal server's account, not yours.  In
  tmux, a pane's failure on a terminal server reached with its local account drops that account
  (`Actions.local_servers`), never your RADIUS password.
- Remembered **per terminal server** with its lines (a 4th field in `console`; rows from before read as
  `radius`).  In the window it is one for all, like the switch login (D51); mixing a lab and a RADIUS
  terminal server in one tmux session is rare - open them one after the other.
- tmux: the console pane's ticket carries the terminal server's account **in place of** yours; an ssh
  pane never gets it (TMUX-SECURITY.md).  `--pane-server-login local` only tells the pane which one,
  for its note.  A ticket with no login at all answers `ERR no login` - the pane then asks ssh.
- *Tester:* the saved choice (old rows too), the held account (expiry, forget, a pane failure drops only
  it), the handover (console ticket only), the pane command, and three tmux UI runs against a fake
  terminal server with a local account `labts` (one line + your login at the switch; local accounts
  only - your login never asked; two console panes).  All fail on 2.2.1.
- `VERSION` **2.3.0**.

## D55: Addresses that are not in the list (user, 2026-10-29)
- User: "Add the option to manually type and maybe also save an IP, if it isn't in the inventory. I'd
  like this for on the go changes."  Asked and decided by the user: typed **in the search** (no extra
  window), saved to **your own list** (never `data.csv`), and besides IPv4 also **hostnames with a dot**
  and **`user@address`**.  Not IPv6.
- *Typed:* when the whole search is one address (`inventory.typed_target`: a full IPv4 address, or a
  hostname with a dot; `user@` in front if you like), the list gets a row of its own **on top, selected
  on every keystroke** - typing `10.1.2.3` while `10.1.2.30` was selected must never connect there.  No
  row when the address is in the list (that device is the row); a hostname only when nothing matches
  (`sw1.lab` is more likely a search).  `ssh`, `ping`, `details` work; `Tab` refuses (save it first).
- *Saved:* `Ctrl-N` asks a name (unique against the list and your devices) and writes
  `~/.local/state/truffle/saved` (`host TAB name [TAB user]`, 0600, the state lock).  Saved devices join
  the list with a `*`, are found by name and by `is:saved`, can be marked, and survive a restart - also
  when the CSV cannot be read.  `Ctrl-N` on one forgets it (asks first).  Not `Ctrl-S`: the tty driver
  eats it (XON/XOFF), like `Ctrl-O` (D29).  Rows TRuffle cannot use are skipped, never fixed up.
- *`user@`:* that user's own login, asked once **per user** and kept like yours (`Credentials.others`,
  same lifetime, `Ctrl-G` `p`); your own user name reuses your login.  A wrong one drops only that login.
  In tmux the pane of a saved `user@` device gets that login on its ticket in place of yours
  (`Handover(account_credentials=)`, `--pane-user` for the fallback), and a pane's failure there drops
  only that login (`Actions.account_hosts`).  A terminal server refuses `user@`: its logins are in the
  console window (D51, D54).
- *Tester:* the address rules (searches that must stay searches), the saved file (replace, forget, bad
  rows), the list (on top even inside 10.1.2.30, no row for a listed address, `is:saved`, marks, no
  CSV), the held logins, the handover, and two tmux UI runs: type -> connect -> save -> restart ->
  forget, and `labadmin@` alone and as a saved pane next to a normal switch.
- `VERSION` **2.4.0**.

## D56: Your own devices without RADIUS - local account or manual login (user, 2026-11-03)
- User: "Add devices that don't have radius configured.  An alternative way of using another set of
  credentials (local login) for those switches I want.  No extra steps for the normal login."  Asked and
  decided by the user: chosen **in the save window**, with the **console's switch local account**, for
  **your saved devices only** (`data.csv` devices always RADIUS) - and "also give me the option to
  manually log in", **like the console window: radius / local / manual**.
- *The window:* `Ctrl-N` gets **Login ‹ radius / local / manual ›** below the name (`←` `→`, typing on it
  edits the name, like D54's).  `manual` shows a **User** line, pre-filled from the new `manual_user` in
  `truffle.conf` (else `user`) - the user's "editable line, with a default in the cfg file".  `Ctrl-N` on
  one of yours opens it again to **change** name and login; **`Ctrl-D`** there forgets it (asks first) -
  `Ctrl-N` alone no longer forgets, a double press must not delete.
- *local:* `Credentials.local`, the same account as for the switch behind a terminal server - asked once
  ("Local account", "Your devices set to local - and consoles ..."), kept, `local:` in the top bar,
  `Ctrl-G` `p`.  A wrong one drops only it, also from a tmux pane (`Actions.local_hosts`).
- *manual:* ssh `-l USER`, no password: ssh asks and you type it.  TRuffle asks and keeps nothing; a
  manual login cannot fail as "wrong password" (nothing was sent).
- *`user@`* (the user: "user@ gives the manual user"): `admin@10.1.2.3` is a manual login as admin, typed
  or saved.  D55's per-user logins (`Credentials.others`, `account_credentials`, `ask_account`) are gone.
- *tmux:* the ticket carries the device's login - yours, the local account in its place, or for manual
  only the user (`Handover.issue(login=, user=)`); `--pane-login` / `--pane-user` for the fallback and
  the pane's note.  The own login is asked only when a `radius` device or a console needs it.
- *Terminal servers* (user: "when I enter a device that matches the terminal server pattern, I don't want
  that window"): a name that matches `console_hosts` - checked while you type it - hides the Login line
  and saves `radius`; the console window asks who logs in (D51, D54).
- *Saved file:* `host TAB name TAB login [TAB user]`; 2.4.0's `host TAB name [TAB user]` still loads
  (radius, or manual as that user).
- *Tester:* the saved file (logins, rename, bad rows, 2.4.0 rows), the local account (dropped alone, pane
  failure), the handover (local, manual, no local held = `ERR no login`, never yours), `manual_user`, the
  list (typed `user@` = manual, a changed device keeps its mark), and three tmux UI runs: save -> restart
  -> `Ctrl-D`; `local` alone then marked next to a normal switch (each pane its login); `labadmin@`
  manual with ssh's own prompt -> saved -> changed to radius.
- `VERSION` **2.5.0**.

## D57: Review round 11 fixed, and how old the device list is (user, 2026-11-09 / 11-17)
A full review of `src/truffle/`, `tests/`, `tools/make-bundle.py` and D1-D56 - not just the diff.  Every
finding was checked against the decision log first; what turned out to be decided already is listed at the
end of this entry, not fixed.  **Status: all of it fixed the same day** (user: "fix all the bugs"), and
30 tests added - 15 for the fixes, 15 for the feature below.  Every new test was verified by re-breaking
the code it covers and watching it fail, so none of them is a test of nothing: 237 tests -> 267, green on
Python 3.14.7 / tmux 3.8 / macOS 27.  The three that failed before the round were finding 5 itself.

### The nine bugs no decision covered
1. **An unbound ticket could be answered with the login** (*Warden*; the hole inside D29's "refused at
   once, never waited for", and it contradicted TMUX-SECURITY.md's "another program running as you:
   practically no").  `pid != expected and parent_pid(pid) != expected` - with no pid reported yet
   `expected` is `None`, and a parent lookup that fails returns `None` too, so `None != None` was false and
   the check passed.  Reproduced on macOS with a real fork: `OK {"user": ...}`.  An unbound ticket is now
   refused before the pid check, by its own name (`ERR unbound ticket`), and a caller with no pid at all
   with it.  TMUX-SECURITY.md says so where it explains the process check.
2. **`Ctrl-Q` while ssh was still connecting was recorded as a login that worked** (against D45's rule that
   only a session that STARTED can be judged).  `console_closed` short-circuited `failed` without asking
   `started`, so a terminal server that never answered got `ssh: ok` and a place in `is:recent`.  It is a
   cancel now, like `Ctrl-C` while connecting (`cancelled` covers it, so no "press a key" either).
3. **The CSV delimiter was guessed from a `#` comment line** above the header: one comma in it beat a `;`
   header, and the list then had "no 'IP' column" although nothing was wrong with it.  The guess now skips
   blank and `#` lines, exactly as the reader below it does.  A file of only comments says "no header line".
4. **A switch name from the shared CSV was tmux-format-expanded in the pane title** - the same class as D44
   finding 3, which was fixed for `pipe-pane` only.  `select-pane -T` expands formats too, so `sw
   #{pane_id}` stood on the pane border as `sw %0`.  One `format_text()` doubles every `#` for both, and a
   test asks the real tmux what `#{pane_title}` gives back.
5. **The tests read the machine's own `truffle.conf`** (*Tester*).  They isolate `~/.config` but not the
   INSTALL folder's config - the repository root while they run from it.  Ruffy's `ssh_command = "ct ssh"`
   in it failed `test_ssh_argv` and both `--check` tests, and the site's settings would do the same on the
   server.  The install folder is an empty directory for the whole run now, and the tmux UI tests - which
   start the real launcher - set every option they depend on in their own config file.
6. **`Ctrl-A` marked the typed-address row** (D55: `Tab` refuses it, and neither ssh nor ping can use it),
   so the top bar and the ESC hint counted one mark more than there were: 4 counted, 3 usable.
7. **9 panes at most, but all the marks were cleared** - including the ones the same message had just
   reported as NOT opened, so the rest could not be opened with the next Enter.  `many()` / `with_consoles()`
   return the device keys they opened; only those marks are spent, and the note says "still marked".
8. **Inside tmux the hints were wrong and the way out was a trap.**  TRuffle in tmux switches the client
   instead of attaching, so `Ctrl-b d` - what the status bar, the footer and the help page all said -
   detaches the whole client, and with tmux's default `detach-on-destroy` logging out of the last pane did
   the same.  `back_key()` says `Ctrl-b L` there, and the pane session gets `detach-on-destroy off`.
9. **A rebuilt bundle reported "DIFFERENT contents"** for the same files: the checksum covers the gzip
   stream, which carries the build time - and it has to stay the payload's checksum, because that is what
   the extractor verifies.  So the timestamps go instead: `mtime = 0` in the tar members and in the gzip
   header.  Two builds two seconds apart, with source mtimes touched in between, now say "already up to
   date"; the bundle still verifies and lists its files.

### The four smaller points
- **The logs did not follow the state folder:** `log_dir` was hard-coded to `~/.local/state/truffle/logs`,
  so `XDG_STATE_HOME` or a `state_dir` of your own moved the state and left the session logs behind.  Unset
  it is `<state_dir>/logs` now - the same path as before by default.
- **Only the last pane login failure was seen:** `authfail` held one line, so of two panes failing with two
  different logins between two polls only one login was dropped.  It keeps the last 20 lines (under the
  state lock), and TRuffle acts on every one since its last look.
- **A pane's RADIUS failure dropped the local accounts too** (against D54's "only the login that failed").
  `forget_if_older` drops ours alone now; `expire()` no longer takes the others with it either, where it
  would have made its own "password forgotten" message a lie.
- **`pipe-pane -o` does not mean "never twice"** - it TOGGLES, and closes an existing pipe.  It is safe
  only because `#{pane_pipe}` is checked first; the docstring says so instead of the opposite.

### How old the device list is (user's choice from the review's shortlist, 11-17)
The list is a hand-run Infoblox export.  When nobody runs it any more, nothing in TRuffle looks wrong -
every device is still there, the list is just older than the network.  The file's own date is the only
sign, so TRuffle reads it on every load (`Ctrl-R` included) and shows it where it is noticed:
- **`data_max_age_days = 30`** in `truffle.conf` (0 = never mention it): one number for the whole team,
  like `password_lifetime`.  On by default - off by default would have left the silent failure silent,
  which was the point.  The threshold is the last good day: 30 is still fine, 31 is old.
- Past it the top bar carries **`list 43d old`** for as long as it is true, and TRuffle says it once at
  startup with the date the file was written.  Re-exporting the list and `Ctrl-R` clears both.
- **`truffle --check`** prints `list written` every time, and a stale list is a warning, so the exit code
  is 1 and a cron check can gate on it (C3's exit codes finally have a use).
- The **help** page's Setup block names the date whatever the setting is - the one place the fact is always
  there, including with the check switched off.
- *Tester:* the age off the file's mtime (0, 1, 2, 43, 400 days, no file), the words for it ("1 day", never
  "today ago"), the option and its bounds, the three `--check` lines with their exit codes, the threshold
  edge (30 vs. 31), a reload that picks up a new export, and a tmux UI run: a 43-day-old `data.csv` ->
  the startup message and the top bar -> append a device -> `Ctrl-R` -> the note is gone.

### Found, but decided - not fixed
An unbound ticket refused at once without waiting (D29), `-` not escaped in the export, one mark alone
ignored by ssh and ping (D35/D36), pane results before "press a key" and the second-prompt kill (D3, D45),
and TMUX-SECURITY.md's `/run/user` wording (open in D40).

### The rest of the feature shortlist
- **The login matrix is frozen:** three held credentials, three logins for saved devices, two for terminal
  servers, a ticket variant for each - D55 was half replaced by D56 within five days and neither is
  field-tested (the boxes in PLAN.md are open).  Nothing is added there until they are ticked.
- **Running inside tmux as a supported case** is half done with finding 8; what is left is `Ctrl-T` from
  inside tmux and the top bar saying you are in it.
- **Clipboard copy (M8) stays out:** since the mouse was removed, selecting text works natively, and
  PuTTY's OSC 52 support is weak.  M7 ("down since") untouched.
- `VERSION` **2.6.0**.

## D58: `ok` for a connect that never happened, through `ct ssh` (user, 2026-11-17)
User, from the field: "When I cancel an ssh connection while it's not loading with Ctrl-C, it gets checked
as ssh ok. But it actually can't know."  Right on both counts, and it is D44 #1 again - this time not
through a keystroke but through the **wrapper** (`ssh_command = ct ssh`, D52/D53).  Reproduced in the test
harness against a relaying `ct`, two separate causes:
- **Exit 0 from the wrapper.**  `ct` relays ssh on a terminal of its own; Ctrl-C kills the ssh *inside* it,
  and the wrapper exits **0** (`pty.spawn` returns the signal in the wait status, `>> 8` makes that a 0).
  TRuffle's own child is the wrapper, so `failed` saw exit 0, said "fine" before asking anything else, and
  the SSH column got `ok` plus a place in `is:recent`.  `cancelled` missed it too: the signal never
  reached us, so only the keystroke was left to go on.
- **Raw mode with no password held.**  D53 reads an early raw mode as "the wrapper relays ssh, take the
  session start from the output" - but only `if wrapper and armed`.  With a manual login (D56) nothing is
  armed, so the wrapper's raw mode was taken as the session start itself, before the connect had even
  happened.  Whether `ct` relays has nothing to do with whether WE hold a password; `armed` is gone from
  that check.

### The rule, stated once
- **A session that never STARTED is never `ok`** - on no exit code at all.  Exit 0 is a logout only for a
  session TRuffle saw start; before that it is a statement about the wrapper, not about the device.  The
  cost is named and accepted: where TRuffle cannot see a session start it now says `failed` instead of
  `ok` (`truffle --check` reports exactly that as `ssh results: NOT RELIABLE`).  Wrong-but-visible beats
  the dangerous direction of D44 #1 - a dead switch sitting in the list as `ok`.
- **Your own keystrokes are not the switch's output.**  They are echoed back, so after you type into a
  connect that has asked you nothing, or press Ctrl-C / Ctrl-\ before a session exists, the output can no
  longer show a session start (`output_can_start`).  A bare `hello` typed into a hanging connect was read
  as "a line after the login that is not ssh's" (D53), and so was a `^C` with an Enter behind it.
- **The keystroke counts, not only the signal** (`interrupt_typed`): a cancel the wrapper swallowed is
  still a cancel, so the reason reads "cancelled while connecting" and there is no pointless "press any
  key" afterwards.

### Not changed
The exit-255-is-a-logout rule (D9), Ctrl-Q as a console logout once a session started (D57 #2), and
`started` from raw mode for plain ssh (D45) all stay exactly as they were.

- *Tester:* `tests/fake_ssh.py` got **10.99.0.20** - takes the password, then nothing comes back (a switch
  whose RADIUS server is away), so a cancel after the password can be tested at all.  Five new tests
  through a relaying `ct`: Ctrl-C with a password held, Ctrl-C with a manual login, Ctrl-C after the
  password went in, a typed line into a connect that asked nothing - and, as the guard on the `armed`
  change, a manual login that WORKS through the wrapper, which must still come out `ok`.  The plain-ssh
  Ctrl-C test of D44 is unchanged.  Each of the five pieces of the fix was re-broken on its own to confirm
  its test fails without it.  272 tests, green.
- `VERSION` stays **2.6.0**: no bundle of it has been built yet, so by the version rule (D22) this is the
  same undelivered release.

## D59: The rename finished, and the texts that did not fit (user, 2026-11-17)
Three field reports in one go, and "check the whole repository for mistakes like that.  be brutally
honest."  All three were real, and the sweep found more of the same kind.

### The rename (finishes B3 of D50)
User: "We renamed the tool Device Manager.  Some spots still say Switch.  There are other devices behind
a terminal server than just switches, that's why we did a rename."
- **25 user-visible texts** still said switch - the console window's **`Switch login`** row above all,
  plus the console notes ("The switch refused the ... login"), the `Ctrl-K` warning, the pane notes, the
  details page and the save window's `local` line.  What is in the list, or behind a terminal server, is a
  **device**; a switch is only the most common kind.
- Kept on purpose: the **verb** ("ssh switched the terminal to raw mode"), **V-Li: Switch Manager** (its
  real name), `tests/fake_ssh.py` (it really does play a switch), and the examples that are about switches
  - old switch firmware, the `w3` / `w4` naming scheme, `data.example.csv` and the sample rows built on it.
- *Decided by the user in this round:* the pass covers **README and `truffle.conf.example`** (not
  TMUX-SECURITY.md), and in the code **docstrings and comments only** - no identifier moves, so
  `SwitchList`, `switchlist.py`, `switch_login()` and the handover's `switch_user` / `switch_password`
  keys keep their names.  *(The first three were renamed in the feature review of 2026-12-16 -
  `DeviceList` in `ui/devicelist.py`, and `switch_login` became `held_login`; the ticket keys stay.)*  69 comments and docstrings were rewritten with `tokenize`, which only ever
  touches comment and docstring tokens, so no identifier could be hit by accident.  `data.example.csv`
  stays as it is.
- Found while reading: the README's **`--check` sample output** still showed `switch name :` and
  `first switch :`, labels the program stopped printing at the rename.

### What did not fit (user: "the scalability fails")
User: "when I add a host, the message from the local account doesn't fit on my macbook's screen".
Reproduced at 80x24, and then every hint in every window was measured against the room it has:
- **Three were cut on every screen, however wide** - the local-account line by 7 characters, the
  terminal-server one by 6, the save window's `local` line by 3 - and two more sat within two columns of
  the edge.  Cut with `[:n]`, so the text simply stopped mid-word with nothing to show it had.
- **The window subtitle was never clamped at all.**  A saved name may be 64 characters (the save window's
  own limit); the title line then ran over the window's top-right corner and on across the screen.
- **The key row had no width budget either**: at 46 columns `Enter save  Tab next  ←→ login  ESC cancel`
  ran straight through the right border.
- Now: the login window **wraps** its hints and grows for them (and drops its last hint rather than its
  key row on a short screen); every one-line hint that still has to be cut is marked with `…`; the
  subtitle is cut inside the frame; and the key row drops the hints in the **middle**, because the first
  (what the window does) and the last (`ESC`) are the two you cannot do without.
- *Decided by the user:* fix the key row and **state the real minimum** rather than making every window
  fit 40x10.  README: the list draws from 40x10, the windows show all their text from about 80x16.

### The password line
User: "somewhere, I read a message about where and how long the password is kept & it was formulated
really weird.  sounded like the password does only get kept in the memory when truffle is closed."
It was the login window: **"Kept in memory only · forgotten when TRuffle exits"** - which reads exactly
as the user read it, and was also **wrong**: it ignored `password_lifetime` (600 by default), so the
window promised something else than D28's rule.  The window is given the lifetime now and says it in two
lines: "In memory only, never written to disk" / "Forgotten 10 h after you typed it, or when you quit".
The help page and `truffle --check` say the same sentence.

### More of the same class, from the sweep
- **"Marked the 1 devices of this view"** - and the same missing plural in the list reload, the export and
  the help page's device count; `log_keep_days = 1` gave "deleted after 1 days".  The project's own idiom
  (`"" if n == 1 else "s"`) was simply missing in five places.
- **`Ctrl-G`'s password row** said "Forget the stored password now" while the key drops *every* login
  held, and printed `held  + local account` - a dangling `+` - when only the local account was there.  One
  vocabulary now covers all of it: `Credentials.held_names()` plus `join_words()`, used by the row and by
  the message afterwards ("Password and local account forgotten (you asked)").
- The help page's **SSH column** line still said "Ctrl-C while connecting = failed"; after D58 the rule is
  what TRuffle SAW, so it reads "ok = TRuffle saw you logged in; stopped while connecting = failed".

- *Tester:* six new tests - the login window's hints as data (every one fits the widest window, every one
  survives wrapping at 40 columns with no word lost, and the password line for 0 / 90 / 600 minutes),
  `held_names` / `join_words`, and two tmux UI runs: a 64-character name that must stay inside the window
  frame, and a 46-column screen where every window row must still have both of its borders.  Each one was
  re-broken to confirm it fails without its fix.  278 tests, green.
- `VERSION` stays **2.6.0**: still nothing built or delivered (D22's rule, as in D58).

### Still cut: the save and console windows (second report, 2026-11-18)
User, on a manually added host: "I still have this issue ... With the local account.  On my macbook 14"
screen it says 'the devices' local account, asked once - kept'.  This looks cut off."
The round above fixed the **login** window (wraps, grows, marks a cut) and the subtitle and key row of
every window.  It did not fix the two windows that put a sentence in a second column:
- **Save window** (`^N`, and every manually typed address): the line under `Login` starts at column 15 of
  a window at most 66 wide, so it had 48 columns.  `local` needs 45 - it fit at 80 columns and was cut
  from **68 columns down**, reproduced at 64: "the devices' local account - asked once…".  The sentence
  also read as if it had been cut even when it was whole, so it is one now: **"the devices' local
  account, asked once and kept"**.
- **Console window**: both login lines start at column 21 of a window at most 74 wide, leaving 50
  columns, and all four of their texts are 41-43 long - cut on **every terminal under 80 columns**, which
  includes the 74-wide default of many terminals.  Same for its `Line = the port ...` line (67 long,
  budget `bw - 6`): cut under 74.
- Now both windows do what the login window does: `wrapped()` returns the lines a sentence needs, the
  window **grows** by them (`bh` is computed from the wrapped blocks, and every row below shifts with
  them), and only a screen too **short** to grow falls back to a cut marked with `…`.  Verified at 80,
  74, 64 and 56 columns and on a 14-row screen.
- `wrapped()` wraps with `break_on_hyphens=False`: a device or account name (`ber-core-ts1-a`) must not
  be torn apart at its hyphens.  A name longer than the window is still broken rather than drawn over the
  frame - that is the one case where a word is split.
- *Why it was missed:* the earlier round measured the texts the **login** window draws (which is why
  `login_hints()` exists as data) and then only the window frames of the others.  The save and console
  sentences lived inline in the drawing code, where nothing could measure them.  They are data now too -
  `SAVE_LOGIN_TEXT`, `SAVE_CONSOLE_TEXT`, `SAVE_NOTE`, `server_login_text()`, `device_login_text()` - and
  a test walks all of them, including the ones built from a login name.
- *Tester:* four new tests, each re-broken to confirm it fails without its fix: every save / console
  sentence fits the widest window; every one survives wrapping at 40 columns with nothing lost and
  nothing past the frame; and two tmux UI runs - the save window at 64 columns, where the whole
  local-account sentence must be on screen with no `…`, and the console window at 56, where both login
  sentences must be.

### The settings window's log path (same round, found while reading)
`Ctrl-G` showed the session log's directory as **`on  /var/folders/4n/7ktpb9t…`** at every width - its
value column is `window width - 46`, about 28 columns at 80.  A path is the one value in that window you
cannot guess from its first half, and it was cut from the **right**, which keeps the part that says
nothing.  The same window was also **56 columns wide on a 46-column screen**: its right border was off
the screen, which nobody had noticed because no test opened it on a narrow one.
- `draw.short_path()`: `$HOME` as `~`, and when it still does not fit, the **end** kept, marked with a
  leading `…` and started at a folder boundary where one is near - `…/by-user/timmy/logs`.  The usual
  `~/.local/state/truffle/logs` (27) now fits whole.
- The window is **as wide as its longest row needs**, between 56 and 96 columns and never wider than the
  screen; a screen too narrow for that pays from the **label** column (down to 10, cuts marked), not
  from the value.  Its "Not saved - ..." line wraps like the other windows' sentences.
- `f`'s hint went from "f shows the full paths" to **`f: paths`** so the row fits the narrowest window;
  the key is on the row anyway, and `f` itself prints every path in full.
- *Tester:* three new tests, each re-broken to confirm it fails without its fix: `short_path` at every
  width from 4 up (nothing longer than its room, always a tail of the real path, `…` whenever something
  was dropped), a settings row shortening a path but not a hint, and a tmux run that reads the
  `Session log` row - the end of a deep log path must be on it, and at 46 columns every row of the
  window must still have both of its borders.

## D60: Getting text out of a tmux pane (user, 2026-12-05)
- User: "in tmux (with or without truffle) its hard to copy something because the cursor doesn't scroll
  back in the terminal like it normally would." Asked for brutal honesty.
- *The honest half first:* nothing can fix it the way it was asked. tmux is a full-screen program and
  takes the terminal's **alternate screen** (`infocmp xterm`: `smcup=\E[?1049h`), so PuTTY, Tabby and
  Ghostty only ever hold the one screenful tmux shows. TRuffle's own ncurses screen does the same. No
  setting here or in tmux can hand a terminal's scrollbar tmux's buffer. What is left: keep more history,
  reach it from inside tmux, and get a whole dump out as a **file**.
- Measured, not assumed (tmux 3.8): `mouse` and `history-limit` are **session** options, `set-clipboard`
  is a **server** option. `history-limit` set after `new-session` applies to the pane that already exists
  on 3.x (4002 lines retained in the probe), an older tmux only to later panes - so it is set **before**
  the splits, and panes 2-9 get it either way.
- `Ctrl-G` `s` -> `PaneSessions.save_scrollback`: `capture-pane -p -J -S -` per pane of our sessions, one
  file each, named and placed like a session log. `Ctrl-G` `f`, the list at exit and the log cleanup pick
  them up without knowing about them. The user's answer to "what do you copy" was "a whole screenful or
  a config dump", and for that a file beats any clipboard.
- `tmux_history` (20000) and `tmux_mouse` on TRuffle's own sessions. **`tmux_mouse` has three values, not
  yes/no:** the user's own `~/.tmux.conf` says `set -g mouse on`, which TRuffle's sessions inherit, so a
  bare "not yes" could not express *off* and the option would have looked broken. `keep` / `yes` / `no`.
- **TRuffle deliberately does not touch `set-clipboard`:** it is server-scoped, so setting it would change
  every tmux session on the jump host. It belongs in the user's own config, and as `external` rather than
  `on` - `on` lets a program *inside* a pane set the clipboard, so a logged-in device's output could
  overwrite what you copied. `tmux.conf.example` ships it with that reasoning.
- Read the user's real `~/.tmux.conf` instead of guessing, which changed the diagnosis: it has **no
  `history-limit`** (every pane stuck on tmux's 2000-line default - the actual cause), two
  `copy-pipe-and-cancel "pbcopy"` binds that **lose the selection silently on the RHEL jump host** (no
  pbcopy there; `tmux.conf.example` uses `if-shell "command -v pbcopy"` with
  `copy-selection-and-cancel` as the fallback), and `bind-key s setw synchronize-panes` - stock tmux's
  "pick a session" key, one keystroke from typing into nine logged-in switches, which is why
  `synchronize-panes off` is set on every session TRuffle opens.
- *Tester:* a tmux run that marks two switches, scrolls 200 lines past the pane, then `Ctrl-G` `s`: the
  line that has left the visible pane is in the written file, mode 0600, `_scrollback` in the name, the
  header names the device, the password appears nowhere, and `Ctrl-G` `f` lists both files.

## D61: `ssh_command` cannot be run -> the plain ssh instead (user, 2026-12-06)
- User: "When a user enters an alternatative ssh command in his config (like I did for ct ssh) and
  something doesn't work with the connection, fall back to normal ssh that truffle normally would use."
- *Asked first, because "something doesn't work" is three different things.* The user chose the narrow
  trigger and a question before it happens. Then they said what `ct` is: **chromaterm**, a colourizer -
  which removed the one worry that had made the question worth asking (a wrapper that is a mandated jump
  or audit path, where going direct would be a silent policy bypass and would send the password down a
  route nobody configured). With chromaterm the fallback costs **the colours and nothing else**.
- *The trigger is "the program never ran", not "the connection failed".* `wrapper_could_not_run`: exec
  failed in the child - exit 127 with TRuffle's own `CANNOT_RUN` marker, no session, no password sent.
  That is how chromaterm breaks in the field: pip-installed, so missing from another jump host's PATH or
  left behind in a deleted venv. A bad shebang counts too (the venv's python is gone).
- *What must never trigger it, and why:* a **refused password** - a second attempt is exactly what
  `NumberOfPasswordPrompts=1` exists to prevent, and the wrapper plainly worked if it reached a prompt;
  **Ctrl-C** - you said stop, and through a relaying wrapper that already looks like exit 0 (D53); a
  **time-out** - that is the device or the route; a **session that started and then died** - the wrapper
  did its job. Each is a case in the tester.
- `CANNOT_RUN` is a constant shared by `_spawn` (which writes it) and the check (which reads it), so the
  two cannot drift. `is_wrapper` (does it relay ssh? D53) and `not_plain_ssh` (is there anything to fall
  back from?) are different questions and now different functions - `/opt/my tools/ssh` is a real ssh
  that is not the one on the PATH.
- `ssh_fallback = ask` (default) / `yes` / `no`. `yes` exists because one tmux pane per device would
  otherwise ask the same question nine times for a cosmetic wrapper. Only `ssh_command` is dropped;
  `ssh_options` are ssh's own and are kept.
- A login that went this way **says so**: `Results` keeps the reason on a successful attempt too, the
  details page labels the field `note` instead of `why it failed` when the state is not a failure, and the
  CSV export carries it. A login that did not happen the way `truffle.conf` says must not look like any
  other.
- `truffle --check` now reports a missing wrapper as a **warning** (exit 1) rather than "cannot run"
  (exit 2) while the fallback is on, and names the ssh it would use instead. Verified on the author's own
  machine, where `ct` is configured and not installed.
- *Tester:* the signature taken from an exec that really failed through a pty (not a hand-built result);
  a broken shebang; a seven-case table of what is never the wrapper's fault; the fallback argv keeping
  `ssh_options`; and `ssh_flow`'s own branching with `run_session` stubbed - ask/yes, ask/no, `yes`
  without a question, `no` never, and a refused password never retried on any setting.
