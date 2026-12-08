"""The main list as data: what is loaded, searched, marked and selected.
No curses here - App draws it and feeds it keys."""

from ..inventory import IPV4_LIKE, DataError, Device, build_devices, data_issues, read_table, typed_target
from ..results import STATUS_COLUMNS
from ..search import Fields, default_order, filter_devices, single_layout


class SwitchList(object):

    def __init__(self, cfg, store, results):
        self.cfg, self.store, self.results = cfg, store, results
        self.loaded = []               # CSV order, then your saved devices
        self.devices = []              # the same list: what the search runs over
        self.view = []                 # searched: what is on screen
        self.columns = list(cfg.columns)
        self.widths = []
        self.fields = {}               # lower-case header / label -> CSV header (for field:value)
        self.headers, self.delimiter = [], ";"     # of the CSV, for the export
        self.picked = {"name": "Name", "host": "IP"}     # the name and address columns
        self.issues = []
        self.load_error = None
        self.found = {}                # device -> (score, {column: positions}) of fuzzy words
        self.query = ""
        self.cursor = 0
        # device key -> True, in the order you marked them.  A dict, not a set: the order
        # decides the pane order, and marks survive a new search (see marked_devices).
        self.marked = {}
        self.layouts = {}              # saved pane layouts: name -> [device key, ...] (^P, @name)

    # -- loading ----------------------------------------------------------------

    def load(self):
        """(Re)read the device list.  Returns the warnings worth a message (a list)."""
        keep = self.selected()
        warns = []
        try:
            report = {}
            headers, rows = read_table(self.cfg.data, report)
            devices, columns, warns, picked = build_devices(headers, rows, self.cfg)
        except DataError as e:
            # Your own devices and a typed address still work without the list (D55).
            self.load_error = str(e)
            self.columns, self.picked = [("Name", "Name"), ("IP", "IP")], {"name": "Name", "host": "IP"}
            self.fields = Fields(["Name", "IP"], self.columns)
            # The export reads `headers`, and a saved device's values are keyed by
            # `picked`: both have to be the fallback, or Ctrl-E writes a CSV with the
            # result columns and nothing else - no name, no address (the headers of an
            # earlier good load name columns these devices do not have).
            self.headers = [h for h, _ in self.columns]
            self.loaded = []
        else:
            self.load_error = None
            self.loaded, self.columns, self.picked = devices, columns, picked
            self.headers, self.delimiter = headers, report["delimiter"]
            self.fields = Fields(headers, columns)
            self.issues = data_issues(devices, report["lines"], report["issues"], picked["name"])
        self.loaded += [self.make_device(name, host, "saved", login, user)
                        for host, name, login, user in self.store.load_saved()]
        self.layouts = self.store.load_layouts()
        self.measure()
        if keep is not None:
            keep = next((d for d in self.loaded if d.host == keep.host and d.name == keep.name), None)
        self.apply(keep)
        return warns

    def measure(self):
        self.widths = [min(40, max([len(label) + 2] + [len(d.cells[i]) for d in self.loaded]))
                       for i, (_, label) in enumerate(self.columns)]
        self.widths += [width for _, width, _ in STATUS_COLUMNS]

    def add_saved(self, host, name, login="radius", user=None, old=None):
        """A typed address was just saved - or `old`, one of yours, changed: it joins the
        list (in place of `old`), found by its name."""
        dev = self.make_device(name, host, "saved", login, user)
        if old is not None:
            self.loaded = [d for d in self.loaded if d is not old]
            if self.marked.pop(old.key, None) is not None:
                self.marked[dev.key] = True
        self.loaded.append(dev)
        self.measure()
        self.query = name
        self.apply(dev)
        return dev

    def remove_saved(self, dev):
        self.loaded = [d for d in self.loaded if d is not dev]
        self.marked.pop(dev.key, None)
        self.measure()
        self.apply()

    def make_device(self, name, host, origin, login="radius", user=None):
        """A device that is not in the CSV: your saved one, or the address you typed."""
        values = {self.picked["name"]: name, self.picked["host"]: host}
        return Device(values, host, name, [values.get(h, "") for h, _ in self.columns], origin, login, user)

    def typed_device(self, view):
        """The search as an address to connect to, or None (D55): a whole IPv4 address
        that no device has (it may still be part of one: 10.1.2.3 in 10.1.2.30), a
        hostname nothing matches, or anything with user@ in front - logged in to by hand
        as that user (D56)."""
        target = typed_target(self.query)
        if target is None:
            return None
        user, host = target
        if user is None and not IPV4_LIKE.match(host) and view:
            return None
        if any(d.host.lower() == host.lower() and d.user == user for d in self.loaded):
            return None                          # there it is already: that row is the one
        return self.make_device("%s@%s" % (user, host) if user else host, host, "typed",
                                "manual" if user else "radius", user)

    # -- what is shown ------------------------------------------------------------

    def selected(self):
        return self.view[self.cursor] if 0 <= self.cursor < len(self.view) else None

    def apply(self, keep=None):
        """The loaded devices changed: search them again.  (The F-key column sort is gone:
        nobody used it - the list keeps the CSV order, the search orders by match.)"""
        self.devices = list(self.loaded)
        self.refilter(keep)

    def refilter(self, keep=None):
        keep = keep or self.selected()
        self.found = {}
        view = filter_devices(self.devices, self.query, self.fields, self.results.states,
                              self.store.recent, self.found, marked=self.marked, layouts=self.layouts)
        view = default_order(view, self.query, self.store.recent, self.found, self.layouts)
        typed = self.typed_device(view)
        if typed is not None:
            if keep is not None and keep.origin == "typed" and keep.name == typed.name:
                typed = keep                    # the same row: a refresh keeps it selected
            view.insert(0, typed)
        self.view = view
        self.cursor = next((i for i, d in enumerate(view) if d is keep), 0)

    def set_query(self, query):
        self.query = query
        self.refilter()
        if self.view and self.view[0].origin == "typed":
            self.cursor = 0        # what you just typed - never the 10.1.2.30 that was selected

    def status_changed(self, keep=None, force=False):
        """New ping / ssh results: keep ping: / ssh: searches up to date.  force also
        covers is:recent after a session."""
        if force or "ping:" in self.query.lower() or "ssh:" in self.query.lower():
            self.refilter(keep)

    def move(self, delta):
        self.cursor = max(0, min(len(self.view) - 1, self.cursor + delta))

    def move_to(self, index):
        self.cursor = max(0, min(len(self.view) - 1, index))

    # -- saved pane layouts ---------------------------------------------------------

    def layout(self):
        """The saved layout the search is (exactly one @name), or None."""
        return single_layout(self.query, self.layouts)

    def layout_devices(self, name):
        """(the devices of a layout in its pane order, the keys no device has any more)."""
        first = {}
        for d in self.loaded:
            first.setdefault(d.key.lower(), d)
        keys = self.layouts.get(name, [])
        return ([first[k.lower()] for k in keys if k.lower() in first],
                [k for k in keys if k.lower() not in first])

    def save_layout(self, name, devices):
        self.store.save_layout(name, [d.key for d in devices])
        if not self.store.error:
            self.layouts = self.store.load_layouts()

    def forget_layout(self, name):
        self.store.forget_layout(name)
        if not self.store.error:
            self.layouts = self.store.load_layouts()
        self.refilter()

    # -- marks --------------------------------------------------------------------

    def marked_devices(self):
        """Every marked device in marking order - NOT filtered by the search, so a
        selection can be collected over several searches (D34)."""
        first = {}
        for d in self.loaded:
            first.setdefault(d.key, d)
        return [first[key] for key in self.marked if key in first]

    def toggle_mark(self, dev):
        if dev.key in self.marked:
            del self.marked[dev.key]
        else:
            self.marked[dev.key] = True
