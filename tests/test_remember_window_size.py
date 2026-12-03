"""Dialogs reopen at the size they closed with."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ashyterm.settings import manager as settings_module
from ashyterm.settings.manager import SettingsManager
from ashyterm.ui.dialogs.base_dialog import remember_window_size


def test_window_opens_at_stored_size_and_stores_new_one(tmp_path, monkeypatch):
    settings = SettingsManager(settings_file=tmp_path / "settings.json")
    settings.set("rule_edit_dialog_width", 640, save_immediately=False)
    settings.set("rule_edit_dialog_height", 480, save_immediately=False)
    monkeypatch.setattr(settings_module, "get_settings_manager", lambda: settings)

    window = Gtk.Window()
    remember_window_size(
        window, "rule_edit_dialog_width", "rule_edit_dialog_height", 900, 700
    )
    assert window.get_default_size() == (640, 480)

    monkeypatch.setattr(window, "get_width", lambda: 700)
    monkeypatch.setattr(window, "get_height", lambda: 500)
    window.emit("close-request")
    assert settings.get("rule_edit_dialog_width") == 700
    assert settings.get("rule_edit_dialog_height") == 500
