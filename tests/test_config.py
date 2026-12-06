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

    def test_the_age_the_device_list_may_reach(self):
        self.assertEqual(config.load_config(args()).data_max_age_days, config.DATA_MAX_AGE_DAYS)
        self.assertEqual(config.DATA_MAX_AGE_DAYS, 30)
        conf = self.write("c.conf", "[truffle]\ndata_max_age_days = 0\n")      # switched off
        self.assertEqual(config.load_config(args(config=conf)).data_max_age_days, 0)
        for bad in ("-1", "3651", "soon"):
            conf = self.write("bad.conf", "[truffle]\ndata_max_age_days = %s\n" % bad)
            with self.assertRaises(config.ConfigError, msg=bad):
                config.load_config(args(config=conf))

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
        self.assertFalse(cfg.session_log)

    def test_config_file_relative_data_and_overrides(self):
        conf = self.write("my.conf", "[truffle]\ndata = lists/sw.csv\n"
                          "columns = Name, location:Where\nsession_log = yes\nuser = netadmin\n")
        cfg = config.load_config(args(config=conf))
        self.assertEqual(cfg.data, os.path.join(self.tmp, "lists", "sw.csv"))
        self.assertEqual(cfg.columns, [("Name", "Name"), ("location", "Where")])
        self.assertTrue(cfg.session_log)
        self.assertEqual(cfg.user, "netadmin")
        self.assertEqual(cfg.manual_user, "")          # the save window then offers `user` (D56)

    def test_unknown_option_and_bad_values(self):
        for body in ("[truffle]\ndatta = x\n", "[truffle]\nping_rate = lots\n",
                     "[truffle]\nsession_log = maybe\n", "[other]\n", "[truffle]\nuser = -oProxyCommand=x\n",
                     "[truffle]\nmanual_user = -lroot\n"):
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


class TestSshFallback(TempDir):
    """D61: plain ssh when `ssh_command` cannot be run at all."""

    def test_three_values_with_ask_as_the_default(self):
        self.assertEqual(config.load_config(args()).ssh_fallback, "ask")
        for body, want in (("ssh_fallback = yes\n", "yes"), ("ssh_fallback = on\n", "yes"),
                           ("ssh_fallback = no\n", "no"), ("ssh_fallback = off\n", "no"),
                           ("ssh_fallback = ask\n", "ask"), ("", "ask")):
            cfg = config.load_config(args(config=self.write("f.conf", "[truffle]\n" + body)))
            self.assertEqual(cfg.ssh_fallback, want, body)
        with self.assertRaises(config.ConfigError):
            config.load_config(args(config=self.write("f.conf", "[truffle]\nssh_fallback = maybe\n")))


class TestTmuxPanes(TempDir):
    """The two options that decide what a pane keeps and who owns the mouse."""

    def test_the_mouse_has_three_values_so_no_can_mean_off(self):
        # The user's own ~/.tmux.conf may say `set -g mouse on`, and TRuffle's sessions
        # inherit it: a yes/no option could not express "off", only "do not turn it on".
        self.assertEqual(config.load_config(args()).tmux_mouse, "keep")
        for body, want in (("tmux_mouse = yes\n", "yes"), ("tmux_mouse = on\n", "yes"),
                           ("tmux_mouse = no\n", "no"), ("tmux_mouse = off\n", "no"),
                           ("tmux_mouse = keep\n", "keep"), ("", "keep")):
            cfg = config.load_config(args(config=self.write("m.conf", "[truffle]\n" + body)))
            self.assertEqual(cfg.tmux_mouse, want, body)
        with self.assertRaises(config.ConfigError):
            config.load_config(args(config=self.write("m.conf", "[truffle]\ntmux_mouse = maybe\n")))

    def test_the_scrollback_each_pane_keeps(self):
        self.assertEqual(config.load_config(args()).tmux_history, 20000)
        cfg = config.load_config(args(config=self.write("h.conf", "[truffle]\ntmux_history = 0\n")))
        self.assertEqual(cfg.tmux_history, 0)          # 0 = leave tmux's own setting alone
        for bad in ("lots", "-1", "999999"):
            with self.assertRaises(config.ConfigError, msg=bad):
                config.load_config(args(config=self.write("h.conf",
                                                          "[truffle]\ntmux_history = %s\n" % bad)))


class TestCharset(TempDir):
    def test_setting_and_flag(self):
        self.assertEqual(config.resolve_charset("ascii"), "ascii")
        self.assertEqual(config.resolve_charset("unicode"), "unicode")
        self.assertIn(config.resolve_charset("auto"), ("ascii", "unicode"))
        self.assertEqual(config.load_config(args(ascii=True)).charset_setting, "ascii")
        with self.assertRaises(config.ConfigError):
            config.load_config(args(config=self.write("c.conf", "[truffle]\ncharset = emoji\n")))

    def test_symbol_sets_match(self):
        self.assertEqual(set(terminal.CHARSETS["ascii"]), set(terminal.CHARSETS["unicode"]))
        for value in terminal.CHARSETS["ascii"].values():
            value.encode("ascii")
        self.assertEqual(len(terminal.CHARSETS["unicode"]["box"]), 6)


if __name__ == "__main__":
    unittest.main()
