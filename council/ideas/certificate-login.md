# Certificate / key login hosts (Linux machines and other daily hosts)

**Status: PARKED (user, 2026-12-08).** Raised in the feature review of 2026-12-06, then dropped
from the build two days later - kept here so it is not lost.

## The wish
Reach the Linux machines and other hosts used every day from the same TRuffle list as the
switches. Those hosts log in with a certificate / ssh key, not with the RADIUS password.

## What the code already has
- `session.build_ssh_argv` skips password injection when there is no password, so ssh's own
  key / certificate / agent login already works at the connect level.
- Saved devices (`Ctrl-N`) carry a login mode (`radius` / `local` / `manual`) - a fourth
  mode `key` would skip TRuffle's login dialog entirely.

## The shape discussed
- A login mode `key`: no TRuffle password, optional per-device `port` and identity file.
- Where the hosts come from: import `Host` entries from `~/.ssh/config` (the machines are
  probably defined there already), or a second list file next to the switch CSV.
- Search: per-segment prefix matching works for any hyphenated name, so non-switch names need
  no special case.
- Console / RADIUS paths do not apply to these hosts; ping and the SSH column still do.

## Open
- Whether the radius / local / manual matrix gets cut down first (review suggestion: "my login"
  plus "key" only), which would make this the second of two modes instead of a fourth.
