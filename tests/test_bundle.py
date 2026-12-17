"""The delivery path: `tools/make-bundle.py` and the installer it writes.

This is how TRuffle reaches the jump host, and until now it was the one part of it with
no test at all.  Everything here is about the same question: when the installer decides
NOT to install, does it leave the folder exactly as it was and say so - and when it does
install, is what lands there the thing that was packed?

The bundle is built with `--out` into a temp folder, never into `dist/`: building over a
bundle that has already been sent is what the "DIFFERENT contents" check exists to stop,
and a test run must not be the thing that does it.  Building needs `git ls-files`, so the
module skips itself where there is no checkout - a TRuffle installed FROM a bundle has the
tests but not the git repository.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join("src", "truffle", "__init__.py")
HAS_CHECKOUT = os.path.isdir(os.path.join(ROOT, ".git")) and bool(shutil.which("git"))


def version_of(folder):
    """The VERSION line of the TRuffle in `folder` - the same thing the installer reads."""
    with open(os.path.join(folder, VERSION_FILE), encoding="utf-8") as f:
        for line in f:
            if line.startswith("VERSION = "):
                return line.split('"')[1]
    return None


def one_major_up(version):
    """A version the bundle under test is certainly OLDER than.  Worked out from it, not
    written down: "2.99.0" stopped being newer than the bundle the day VERSION became
    3.0.0, and three tests here quietly started testing nothing."""
    return "%d.0.0" % (int(version.split(".")[0]) + 1)


def set_version(folder, value):
    path = os.path.join(folder, VERSION_FILE)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    old = version_of(folder)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace('VERSION = "%s"' % old, 'VERSION = "%s"' % value, 1))


@unittest.skipUnless(HAS_CHECKOUT, "building a bundle needs the git checkout")
class TestTheBundle(unittest.TestCase):
    """One bundle, built once: every test here installs it somewhere of its own."""

    @classmethod
    def setUpClass(cls):
        cls.dist = tempfile.mkdtemp(prefix="truffle-bundle-dist-")
        built = subprocess.run([sys.executable, os.path.join("tools", "make-bundle.py"), "--out", cls.dist],
                               cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=120)
        out = built.stdout.decode("utf-8", "replace")
        assert built.returncode == 0, out
        cls.version = version_of(ROOT)
        cls.bundle = os.path.join(cls.dist, "truffle-bundle-%s.py" % cls.version)
        assert os.path.isfile(cls.bundle), out

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dist, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="truffle-bundle-test-")
        self.target = os.path.join(self.tmp, "install")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_bundle(self, *args, **kw):
        """The installer, as the server runs it.  answer=None is no terminal to ask on."""
        answer = kw.pop("answer", None)
        bundle = kw.pop("bundle", self.bundle)
        return subprocess.run([sys.executable, bundle] + list(args), cwd=self.tmp, timeout=120,
                              input=answer, stdin=None if answer is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def install(self, **kw):
        done = self.run_bundle(self.target, **kw)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    # -- installing ---------------------------------------------------------

    def test_a_bundle_installs_what_it_packed(self):
        done = self.install()
        self.assertEqual(version_of(self.target), self.version)
        for name in ("truffle", "data.example.csv", os.path.join("themes", "truffle.conf"),
                     os.path.join("src", "truffle", "ui", "app.py"), ".truffle-files"):
            self.assertTrue(os.path.isfile(os.path.join(self.target, name)), name)
        self.assertTrue(os.access(os.path.join(self.target, "truffle"), os.X_OK), "the launcher runs")
        self.assertIn("TRuffle %s is in" % self.version, done.stdout)

    def test_the_site_s_own_files_are_not_in_it(self):
        """`data.csv` and `truffle.conf` are the site's - gitignored, so never packed, and
        an update must not have anything to say about them."""
        listed = self.run_bundle("--list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        names = [line.split()[-1] for line in listed.stdout.splitlines() if line.strip()]
        self.assertIn("truffle", names)
        self.assertNotIn("data.csv", names)
        self.assertNotIn("truffle.conf", names)
        self.assertEqual([n for n in names if n.startswith("council/")], [])   # never shipped
        self.assertFalse(os.path.exists(self.target), "--list writes nothing")

    def test_installing_the_same_bundle_again_changes_nothing(self):
        self.install()
        again = self.install()
        self.assertIn("file(s) unchanged", again.stdout)
        self.assertNotIn("updated", again.stdout)
        self.assertEqual(version_of(self.target), self.version)

    def test_a_file_a_newer_version_dropped_is_removed(self):
        """Only files a bundle installed, which is what `.truffle-files` is for: your own
        files in the folder are not in that list and are never touched."""
        self.install()
        stale = os.path.join(self.target, "src", "truffle", "gone.py")
        mine = os.path.join(self.target, "notes.txt")
        with open(stale, "w", encoding="utf-8") as f:
            f.write("# from a version before this one\n")
        with open(mine, "w", encoding="utf-8") as f:
            f.write("my own file\n")
        manifest = os.path.join(self.target, ".truffle-files")
        with open(manifest, "a", encoding="utf-8") as f:
            f.write("src/truffle/gone.py\n")        # as if a bundle had installed that one
        again = self.install()
        self.assertFalse(os.path.exists(stale), again.stdout)
        self.assertIn("removed src/truffle/gone.py", again.stdout)
        self.assertTrue(os.path.isfile(mine), "a file the bundle did not install stays")

    # -- refusing -----------------------------------------------------------

    def test_a_newer_install_is_not_downgraded_with_no_terminal_to_ask_on(self):
        """`ssh server python3 bundle.py /srv/truffle`, a pipe, cron: there is nobody to
        answer the question.  That used to raise EOFError, so a refusal that was exactly
        right read as a broken bundle."""
        self.install()
        newer = one_major_up(self.version)
        set_version(self.target, newer)
        refused = self.run_bundle(self.target)
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn("NOTHING CHANGED", refused.stderr)
        self.assertNotIn("Traceback", refused.stderr)
        self.assertEqual(version_of(self.target), newer)

    def test_no_as_an_answer_leaves_the_newer_one_alone(self):
        self.install()
        newer = one_major_up(self.version)
        set_version(self.target, newer)
        said_no = self.run_bundle(self.target, answer="n\n")
        self.assertEqual(said_no.returncode, 0, said_no.stderr)       # a refusal you chose
        self.assertIn("Nothing changed", said_no.stdout)
        self.assertEqual(version_of(self.target), newer)

    def test_yes_installs_the_older_one_over_it(self):
        """The warning is a warning, not a lock: the version in the folder can be wrong."""
        self.install()
        set_version(self.target, one_major_up(self.version))
        said_yes = self.run_bundle(self.target, answer="y\n")
        self.assertEqual(said_yes.returncode, 0, said_yes.stderr)
        self.assertEqual(version_of(self.target), self.version)

    def test_a_file_is_not_somewhere_to_install_into(self):
        """`python3 bundle.py truffle` inside a TRuffle folder names the launcher SCRIPT,
        which is an easy thing to type on a server.  It died on the first file it wrote."""
        self.install()
        launcher = os.path.join(self.target, "truffle")
        before = open(launcher, encoding="utf-8").read()
        done = self.run_bundle(launcher)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("is a file, not a folder", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(open(launcher, encoding="utf-8").read(), before)

    def test_a_damaged_bundle_writes_nothing(self):
        """The checksum is there for a mail server that mangled the attachment.  It is not
        a signature and does not claim to be - both it and the payload are in the file."""
        damaged = os.path.join(self.tmp, "truffle-bundle-damaged.py")
        with open(self.bundle, encoding="ascii") as f:
            text = f.read()
        payload = text.index("PAYLOAD = ") + 200
        with open(damaged, "w", encoding="ascii") as f:
            f.write(text[:payload] + ("A" if text[payload] != "A" else "B") + text[payload + 1:])
        done = self.run_bundle(self.target, bundle=damaged)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("damaged", done.stdout + done.stderr)
        self.assertFalse(os.path.exists(self.target))


if __name__ == "__main__":
    unittest.main()
