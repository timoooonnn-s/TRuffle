# Writing a theme

A theme is **a name, three characters and thirteen colours**. Everything else — the
selected-row version of every colour, the dialog windows, the banner, the tmux session's
borders and status line, the colours in what ssh shows, the 8-colour version for PuTTY's
default `xterm`, and the no-colour version — is worked out from those thirteen.

```bash
cp themes/truffle.conf themes/mine.conf
```

Change the numbers, start TRuffle, press `Ctrl-G` and pick it with `←` `→`. The screen
changes as you move, and the one you leave it on is remembered for the next start.

## The thirteen

| Role | What it is for |
|---|---|
| `brand` | the program name, headings, key hints, window titles |
| `accent` | a second accent — IP addresses in ssh output |
| `text` | normal text |
| `dim` | hints, ages, anything quiet |
| `line` | rules and frames |
| `select` | the selected row — **needs a background** |
| `mark` | a marked device's `+` |
| `match` | the letters your search matched |
| `ok` | ping up, ssh ok |
| `bad` | ping down, ssh failed, error messages |
| `warn` | a check still running |
| `panel` | a dialog window — **needs a background** |
| `field` | an input field — **needs a background** |

Think about what a colour is *for*, not where it is drawn. `ok` is every "this worked"
on every screen, so you set green once.

## The format

```ini
[theme]
name = Orchid                 ; shown in Ctrl-G
order = 2                     ; where it sits in the list
about = violet and plum       ; the line under the name
rule   = ─                    ; the horizontal rule
marker = ▌                    ; the selected-row marker
prompt = ♥                    ; the mark on the command row

[colours]                     ; [colors] works too
brand  = 177 - b              # <fg> [bg] [flags]; anything after a # is a comment
text   = -   -                # - is the terminal's own colour
select = 231 91  b
```

- Colours are **xterm-256 numbers**, 0–255, or `-` for the terminal's own colour.
- Flags are `b` bold, `d` dim, `u` underline, `r` reverse.
- `-` as a background is what makes a theme work on a light *and* a dark terminal: the
  cell keeps whatever background the user set in PuTTY.
- The three symbols may be any single character. One outside ASCII - Orchid's `♥` - is
  used only where the terminal can draw it: on an ASCII terminal (`charset = ascii`, or
  `--ascii`) that role falls back to the plain set, so the heart becomes `>` rather than
  a row of `?`. Pick the most widely drawn glyph you can: `♥` is in every PC and Unicode
  terminal font, where `❤` is an emoji and comes out double-width or blank.

Leave a role out and the built-in theme's is used, so a half-finished theme still runs.

## Changing something that was derived

You cannot, and that is the point: a theme is its thirteen roles. If a derived colour is
wrong for your theme it is probably wrong for everyone, so say so and it gets fixed in
`derive()` once, instead of being worked around in every theme file. (There used to be an
`[overrides]` section. Nobody used one; a file that still has it is told it is ignored.)

## Checking it

```bash
python3 tests/run.py fast test_theme
```

That checks every theme in this folder: that it loads, that nothing in it is ignored
silently, that **every colour the program will draw stays readable on the background it
ends up on** — at least a 3:1 contrast ratio — and that no two roles were given the same
colour. A theme that fails is a theme someone cannot read, so it fails the build rather
than shipping.

The same-colour check is there because five of the six themes that first shipped failed
it. A role that duplicates another is a thing the theme can no longer say: `moss` drew a
selected row exactly like a dialog window, and `graphite` gave the brand, a marked device
and an error the same magenta, so a failure looked like the title.

If a role you chose is itself hard to read, that check will not save you: TRuffle does not
override a colour you picked on purpose. It only makes sure the forty it worked out from
yours are readable.

## How the derivation works

`src/truffle/colour.py` does the colour maths — blending, lightening, contrast ratios,
and the nearest of the 8 colours an old terminal has. `src/truffle/theme.py` uses it to
turn the thirteen roles into the forty-odd names the screen draws with.

Two rules are worth knowing, because they are why you do not have to think about them:

- **Anything that lands on a background it was not chosen for is contrast-checked** and
  moved away from that background until it can be read. Your `match` colour is named once
  and has to work both on the terminal's own background and on the selected row.
- **A grey background has no equivalent in 8 colours.** Rather than paint it blue, it
  becomes the terminal's own background plus the attribute that marked it — reverse or
  underline — which is what a terminal with no colours at all shows anyway.
