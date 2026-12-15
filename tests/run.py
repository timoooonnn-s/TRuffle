#!/usr/bin/env python3
"""Run TRuffle's tests.

    python3 tests/run.py            everything - what a release is checked with
    python3 tests/run.py fast       the ones that answer in seconds
    python3 tests/run.py slow       only the ones that drive real processes
    python3 tests/run.py theme ui   only modules whose name contains one of these

Why the split exists.  Three modules - test_session, test_ui_tmux, test_burst - drive
real pseudo-terminals, a real curses UI in real tmux sessions, and nine panes logging in
at once.  They take about four minutes between them and the other sixteen modules take
about five SECONDS.  Those three cover the part of TRuffle that matters most and could
only be made fast by faking the thing they exist to test, so they stay as they are - but
running them on every edit means the tests get run less, which is worse than either.

A module says it is slow itself, with SLOW = True at the top, so a new slow module is
marked where it is written rather than listed here.  `fast` checks that: a module it ran
that took longer than FAST_SECONDS fails the run, with the line to add.
"""

import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FAST_SECONDS = 3.0           # a "fast" module that takes longer than this is not fast


def modules():
    """Every test module, as (name, is it slow)."""
    found = []
    for entry in sorted(os.listdir(HERE)):
        if not entry.startswith("test_") or not entry.endswith(".py"):
            continue
        name = entry[:-3]
        source = open(os.path.join(HERE, entry), encoding="utf-8").read()
        found.append((name, "\nSLOW = True" in source))
    return found


def chosen(argv):
    names = [a for a in argv if a not in ("fast", "slow")]
    want_fast, want_slow = "fast" in argv, "slow" in argv
    picked = []
    for name, slow in modules():
        if want_fast and slow:
            continue
        if want_slow and not slow:
            continue
        if names and not any(n in name for n in names):
            continue
        picked.append((name, slow))
    return picked


def main(argv):
    picked = chosen(argv)
    if not picked:
        print("No test module matched %s" % " ".join(argv) or "")
        return 2
    sys.path.insert(0, HERE)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
    loader, runner = unittest.TestLoader(), unittest.TextTestRunner(verbosity=1)
    failed, ran, slow_but_unmarked = 0, 0, []
    started = time.time()
    for name, slow in picked:
        suite = loader.loadTestsFromNames([name])
        at = time.time()
        print("\n== %s ==" % name)
        result = runner.run(suite)
        took = time.time() - at
        ran += result.testsRun
        failed += len(result.failures) + len(result.errors)
        if not slow and took > FAST_SECONDS:
            slow_but_unmarked.append((name, took))
    print("\n%d tests in %d module%s, %.1fs%s"
          % (ran, len(picked), "" if len(picked) == 1 else "s", time.time() - started,
             "" if not failed else " - %d FAILED" % failed))
    for name, took in slow_but_unmarked:
        print("\n%s took %.1fs and is not marked slow.  Put this at the top of "
              "tests/%s.py:\n\n    SLOW = True\n" % (name, took, name))
    return 1 if failed or slow_but_unmarked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
