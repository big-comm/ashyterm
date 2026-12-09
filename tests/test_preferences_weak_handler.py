"""Preferences signal handlers must not keep a closed dialog alive."""

from __future__ import annotations

import gc

from gi.repository import Gio, GObject

from ashyterm.ui.dialogs.preferences_dialog import _weak_handler


class _Owner(Gio.SimpleActionGroup):
    def record(self, key: str, action: Gio.SimpleAction, parameter) -> None:
        self.calls.append((key, action.get_name(), parameter))


def _owner_with_child() -> tuple[_Owner, Gio.SimpleAction]:
    owner = _Owner()
    owner.calls = []
    # The group holds the child in C, as a GTK parent holds its widgets, where
    # Python's cycle collector cannot see the edge.
    child = Gio.SimpleAction(name="child")
    owner.add_action(child)
    child.connect("activate", _weak_handler(owner.record, "key"))
    return owner, child


def test_handler_reaches_live_owner() -> None:
    # Only a C reference holds the owner, so PyGObject may rebuild its wrapper.
    store = Gio.ListStore(item_type=GObject.Object)
    owner, child = _owner_with_child()
    store.append(owner)
    del owner
    gc.collect()

    child.activate(None)

    assert store.get_item(0).calls == [("key", "child", None)]


def test_handler_frees_closed_owner() -> None:
    owner, child = _owner_with_child()
    finalized = []
    owner.weak_ref(lambda: finalized.append(True))
    del owner, child
    gc.collect()

    assert finalized == [True]
