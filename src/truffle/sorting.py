"""Sorting the device list by a column: F1, F2, ... (ascending -> descending -> off)."""

import re

from .results import STATUS_RANK


def natural_key(text):
    """'sw2' < 'sw10', '10.0.1.2' < '10.0.1.10'."""
    key = []
    for i, part in enumerate(re.split(r"([0-9]+)", text.lower())):
        if i % 2:
            key.append((0, int(part), ""))
        elif part:
            key.append((1, 0, part))
    return key


def next_sort(sort_col, sort_desc, col):
    """Pressing a column's sort key: ascending -> descending -> off (original order)."""
    if sort_col != col:
        return col, False
    if not sort_desc:
        return col, True
    return None, False


def sort_devices(devices, col, desc, status=()):
    """col indexes the visible columns, then the status columns (status holds one
    {host: state} per status column; problems sort first).  Empty values always go last.

    A col past the last status column is no sort at all: the column it named is gone,
    which happens when the device list is reloaded with fewer columns than the sort was
    set on.  It used to be an IndexError on the next draw, i.e. TRuffle died."""
    if col is None or not devices:
        return list(devices)
    visible = len(devices[0].cells)
    if col >= visible + len(status):
        return list(devices)
    if col >= visible:
        states = status[col - visible]

        def value(d):
            return states.get(d.host, "")
        key = lambda d: STATUS_RANK.get(value(d), 9)
    else:
        def value(d):
            return d.cells[col]
        key = lambda d: natural_key(value(d))
    filled = [d for d in devices if value(d) != ""]
    empty = [d for d in devices if value(d) == ""]
    return sorted(filled, key=key, reverse=desc) + empty
