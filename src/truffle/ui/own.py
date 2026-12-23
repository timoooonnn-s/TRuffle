"""Your own devices and your groups: ^N and ^E.

Neither touches the shared device list - a saved device and a group live in the state
folder, and only you see them (D55).  They are dialog flows, each a loop of "ask, check
the answer, write it, say what happened", which is why they are not in app.py with the
key dispatch and the event loop: the main screen's job is to read a key and draw a frame.
"""

from ..console import is_console_name
from ..inventory import host_label, typed_problem
from ..tmux import MAX_PANES
from .dialogs import group_dialog, save_dialog, saved_picker


class Own(object):
    """^N and ^E, over the device list and the state folder they both write to."""

    def __init__(self, cfg, screen, lst, store):
        self.cfg, self.screen, self.list, self.store = cfg, screen, lst, store

    def message(self, *args, **kw):
        self.screen.message(*args, **kw)

    def device(self):
        """^N: save the address you typed in the search to your own list - or, on one of
        yours, change its name and login or forget it (D55, D56).  The shared device list
        is never written."""
        lst, dev = self.list, self.list.selected()
        if dev is not None and dev.is_group:
            self.message("^N is for a device - ^E lists your groups and forgets @%s" % dev.name)
            return
        if dev is None or dev.origin == "csv":
            # Two different refusals, and one sentence used to answer both: "this device is
            # in the list already".  With nothing selected there is no device and nothing in
            # the list, and the one message said a hostname typed without its domain was
            # already there (user, 2026-12-22).  Say which of the two it is.
            problem = typed_problem(lst.query)
            if dev is None:                      # nothing is selected: what was typed is the answer
                self.message(problem or typed_problem(""), error=True, seconds=12)
            elif problem is None:                # a real address, and the list has it
                self.message("%s is in the device list already, as %s - ^N is for an address that is not"
                             % (lst.query.strip(), dev.name), error=True, seconds=10)
            else:                                # ^N pressed on a row of the list
                self.message("%s is in the device list - ^N saves addresses of your own, not the ones in it "
                             "(10.1.2.3, sw1.lab.example, admin@10.1.2.3)" % dev.name, error=True, seconds=10)
            return
        saved = dev.origin == "saved"
        # a hostname suggests its first label, an address nothing
        name = dev.name if saved else host_label(dev.host)
        # ...unless some other device is called that: the suggestion would be refused the
        # moment you pressed Enter, over a device you never named, and the whole hostname
        # is the obvious second choice.
        if not saved and name and name != dev.host and self.named(name, dev) is not None:
            name = dev.host
        login, user, error = dev.login, dev.user or self.cfg.user, None
        while True:
            choice = save_dialog(self.screen, dev.host, name, login, user, saved, error,
                                 lambda name: is_console_name(self.cfg, name))
            if choice is None:
                self.message("Nothing changed" if saved else "Not saved")
                return
            if choice == "forget":
                self.forget_device(dev)
                return
            address, name, login, picked = choice
            user = picked or user              # the User line keeps what you typed in it
            taken = self.named(name, dev)
            if taken is None:
                break
            # Which field is wrong, in the window's own words: the NAME is another device's,
            # the address is fine.  "sw1 is taken already" was read as the address being
            # refused - the more so because TRuffle suggested that name itself.
            error = "%s is another device's name (%s) - change it." % (
                name, "one of yours" if taken.origin == "saved" else "in the list")
        # `address`, not dev.host: the window's Address is a field, and the whole point of
        # it is that what comes back may not be what went in.
        self.store.save_device(address, name, login, picked, old=dev.name if saved else None)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        lst.add_saved(address, name, login, picked, old=dev if saved else None)
        how = {"radius": "your login", "local": "the local account", "manual": "manual as %s" % picked}[login]
        if saved:
            self.message("Changed %s (%s, %s)" % (name, address, how), seconds=10)
        else:
            self.message("Saved %s (%s, %s) to your devices - only you see it, ^N on it changes or forgets it"
                         % (name, address, how), seconds=10)

    def named(self, name, dev=None):
        """The device of that name - any of them, yours or the list's - or None.  `dev` is
        the one being saved, which is not a clash with itself."""
        return next((d for d in self.list.loaded
                     if d is not dev and d.key.lower() == name.lower()), None)

    def groups(self):
        """^E: with 2+ marks, save them as a group (one tmux pane per device); otherwise
        `saved_list`, everything you saved."""
        lst = self.list
        marked = lst.marked_devices()
        if len(marked) < 2:
            self.saved_list()
            return
        if len(marked) > MAX_PANES:
            self.message("A group opens one tmux pane per device - %d at most, %d are marked"
                         % (MAX_PANES, len(marked)), error=True, seconds=10)
            return
        name, error = lst.group() or "", None
        while True:
            name = group_dialog(self.screen, [d.name for d in marked], name, list(lst.groups), error)
            if name is None:
                self.message("Group not saved")
                return
            taken = next((n for n in lst.groups if n.lower() == name.lower()), None)
            if taken is None or self.screen.confirm("Replace group", "@%s exists - replace it?" % taken):
                name = taken or name
                break
            error = "@%s exists - pick another name" % taken
        lst.save_group(name, marked)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        self.message("Saved group @%s: %d devices - ^E lists your groups, Enter on @%s opens them all"
                     % (name, len(marked), name), seconds=12)

    def rows(self):
        """What ^E lists: your groups, then your own devices.  (kind, name, detail) rows -
        a group's detail is its devices, a device's is its address."""
        lst = self.list
        return ([("group", name, ", ".join(keys)) for name, keys in lst.groups.items()]
                + [("device", d.name, d.host) for d in lst.loaded if d.origin == "saved"])

    def saved_list(self):
        """^E without marks: the groups and devices you saved.  Enter shows one, Del
        forgets it.  Neither was findable before without knowing it was there."""
        lst = self.list
        at = 0
        while True:
            rows = self.rows()
            at = next((i for i, (kind, name, _) in enumerate(rows)
                       if kind == "group" and name == lst.group()), at)
            choice = saved_picker(self.screen, rows, at)
            if choice is None:
                return
            what, kind, name = choice
            at = [(k, n) for k, n, _ in rows].index((kind, name))
            if what == "open":          # into the search: a group as @name, a device by name
                lst.set_query(("@" if kind == "group" else "") + name)
                if kind == "group":
                    self.message("Group @%s: %d devices - Enter opens them all in tmux"
                                 % (name, len(lst.group_devices(name)[0])), seconds=10)
                return
            if kind == "group":
                self.forget_group(name)
            else:
                self.forget_device(next(d for d in lst.loaded if d.origin == "saved" and d.name == name))
            if self.store.error:
                return

    def forget_group(self, name):
        lst = self.list
        if not self.screen.confirm("Forget group", "Delete the group @%s?" % name,
                                   detail=["  %s" % ", ".join(lst.groups[name])[:200],
                                           "  the devices stay where they are"]):
            self.message("Nothing deleted")
            return
        lst.forget_group(name)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        if lst.group() is None and lst.query.strip().lower() == "@" + name.lower():
            lst.set_query("")
        self.message("Group @%s deleted" % name)

    def forget_device(self, dev):
        if not self.screen.confirm("Forget saved device", "Remove %s (%s) from your devices?" % (dev.name, dev.host),
                                   detail=["  only from your own list - the device list stays as it is"]):
            self.message("Nothing removed")
            return
        self.store.forget_device(dev.name)
        if self.store.error:
            self.message(self.store.error, error=True, seconds=10)
            return
        self.list.remove_saved(dev)
        self.message("Removed %s from your devices" % dev.name)
