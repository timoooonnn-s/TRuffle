"""truffle.conf -> Config: defaults, overrides, paths, bad values."""

import os
import unittest

from support import args, TempDir
import truffle
from truffle import config, terminal


class TestConfig(TempDir):
    def test_data_on_the_command_line_expands_the_home_directory(self):
        os.environ["HOME"] = self.tmp
        self.assertEqual(config.load_config(args(data="~/sw.csv")).data, os.path.join(self.tmp, "sw.csv"))

    def test_relative_log_and_state_dirs_follow_the_config_file(self):
        """D44 #8: they used to depend on the directory truffle was started from."""
        conf = self.write("site/c.conf", "[truffle]\nlog_dir = logs\nstate_dir = st\n")
        cfg = config.load_config(args(config=conf))
        self.assertEqual(cfg.log_dir, os.path.join(self.tmp, "site", "logs"))
        self.assertEqual(cfg.state_dir, os.path.join(self.tmp, "site", "st"))

    def test_a_retired_option_is_ignored_and_named_not_refused(self):
        """The config review (2026-12-06) took options out.  An existing truffle.conf that
        still sets one must keep starting TRuffle - --check names the line to delete."""
        conf = self.write("old.conf", "[truffle]\ndata_max_age_days = 30\ntmux_mouse = yes\n"
                                      "ssh_fallback = no\nconnect_timeout = 99\n")
        cfg = config.load_config(args(config=conf))
        self.assertEqual(cfg.retired, ["%s: %s" % (conf, k) for k in
                                       ("data_max_age_days", "tmux_mouse", "ssh_fallback", "connect_timeout")])
        self.assertEqual(cfg.connect_timeout, 10)          # the fixed value, not the old setting
        self.assertEqual(config.load_config(args()).retired, [])

    def test_the_logs_follow_the_state_folder(self):
        """log_dir was hard-coded to ~/.local/state/truffle/logs: XDG_STATE_HOME or
        state_dir moved the state and left the session logs behind."""
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp, "xdgstate")
        cfg = config.load_config(args())
        self.assertEqual(cfg.state_dir, os.path.join(self.tmp, "xdgstate", "truffle"))
        self.assertEqual(cfg.log_dir, os.path.join(cfg.state_dir, "logs"))
        conf = self.write("site/c.conf", "[truffle]\nstate_dir = st\n")
        moved = config.load_config(args(config=conf))
        self.assertEqual(moved.log_dir, os.path.join(self.tmp, "site", "st", "logs"))
        # log_dir still wins where it is set, relative to its own config file
        both = config.load_config(args(config=self.write("site/b.conf",
                                                         "[truffle]\nstate_dir = st\nlog_dir = l\n")))
        self.assertEqual(both.log_dir, os.path.join(self.tmp, "site", "l"))

    def test_no_config_file_of_this_machine_is_read_in_a_test(self):
        """The install folder's truffle.conf used to reach the tests: `ssh_command =
        "ct ssh"` in a developer's own copy failed the argv and --check tests, and the
        site's settings would do the same on the server (tests/support.py)."""
        self.assertEqual(config.load_config(args()).files, [])
        self.assertEqual(config.load_config(args()).ssh_command, ["ssh"])

    def test_defaults_resolve_data_next_to_script(self):
        cfg = config.load_config(args())
        self.assertEqual(cfg.data, os.path.join(truffle.INSTALL_DIR, "data.csv"))
        self.assertFalse(cfg.live.session_log)

    def test_config_file_relative_data_and_overrides(self):
        conf = self.write("my.conf", "[truffle]\ndata = lists/sw.csv\n"
                          "columns = Name, location:Where\nsession_log = yes\nuser = netadmin\n")
        cfg = config.load_config(args(config=conf))
        self.assertEqual(cfg.data, os.path.join(self.tmp, "lists", "sw.csv"))
        self.assertEqual(cfg.columns, [("Name", "Name"), ("location", "Where")])
        self.assertTrue(cfg.live.session_log)
        self.assertEqual(cfg.user, "netadmin")

    def test_unknown_option_and_bad_values(self):
        for body in ("[truffle]\ndatta = x\n", "[truffle]\nping_rate = lots\n",
                     "[truffle]\nsession_log = maybe\n", "[other]\n", "[truffle]\nuser = -oProxyCommand=x\n",
                     "[truffle]\nlog_max_mb = lots\n", "[truffle]\nlog_max_mb = -1\n"):
            conf = self.write("bad.conf", body)
            with self.assertRaises(config.ConfigError, msg=body):
                config.load_config(args(config=conf))


class TestSshCommand(TempDir):
    """D52: Ruffy's `ssh_command = "ct ssh"` became ONE program called "ct ssh"."""

    def cfg(self, line):
        return config.load_config(args(config=self.write("c.conf", "[truffle]\n%s\n" % line)))

    def test_a_wrapper_with_or_without_quotes(self):
        for value in ('ct ssh', '"ct ssh"', "'ct ssh'", '  "ct ssh"  '):
            self.assertEqual(self.cfg("ssh_command = %s" % value).ssh_command, ["ct", "ssh"], value)
        self.assertEqual(self.cfg('ssh_command = "ct" ssh').ssh_command, ["ct", "ssh"])

    def test_a_program_with_a_space_in_its_path_stays_one_word(self):
        folder = os.path.join(self.tmp, "my tools")
        os.makedirs(folder)
        program = os.path.join(folder, "ssh")
        with open(program, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(program, 0o755)
        self.assertEqual(self.cfg('ssh_command = "%s"' % program).ssh_command, [program])
        self.assertEqual(self.cfg('ssh_command = "%s" -v' % program).ssh_command, [program, "-v"])

    def test_options_quoted_as_a_whole_and_quotes_inside(self):
        self.assertEqual(self.cfg('ssh_options = "-o KexAlgorithms=+x -o HostKeyAlgorithms=+ssh-rsa"').ssh_options,
                         ["-o", "KexAlgorithms=+x", "-o", "HostKeyAlgorithms=+ssh-rsa"])
        # a quoted part INSIDE the value is still one word, as in a shell
        self.assertEqual(self.cfg('ssh_options = -o "ProxyCommand=ssh -W %h:%p jump"').ssh_options,
                         ["-o", "ProxyCommand=ssh -W %h:%p jump"])
        self.assertEqual(self.cfg('ssh_options = "-oProxyCommand=ssh -W %h:%p jump" -v').ssh_options,
                         ["-oProxyCommand=ssh -W %h:%p jump", "-v"])
        self.assertEqual(self.cfg("ssh_options =").ssh_options, [])
        with self.assertRaises(config.ConfigError):
            self.cfg('ssh_command = "ct ssh')                           # an unclosed quote is an error


class TestCharset(TempDir):
    def test_setting_and_flag(self):
        self.assertEqual(config.resolve_charset("ascii"), "ascii")
        self.assertEqual(config.resolve_charset("unicode"), "unicode")
        self.assertIn(config.resolve_charset("auto"), ("ascii", "unicode"))
        self.assertEqual(config.load_config(args(ascii=True)).live.charset_setting, "ascii")
        with self.assertRaises(config.ConfigError):
            config.load_config(args(config=self.write("c.conf", "[truffle]\ncharset = emoji\n")))

    def test_symbol_sets_match(self):
        self.assertEqual(set(terminal.CHARSETS["ascii"]), set(terminal.CHARSETS["unicode"]))
        for value in terminal.CHARSETS["ascii"].values():
            value.encode("ascii")
        self.assertEqual(len(terminal.CHARSETS["unicode"]["box"]), 6)


if __name__ == "__main__":
    unittest.main()
