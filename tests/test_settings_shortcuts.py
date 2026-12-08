"""Saved shortcuts of removed actions must not block saving settings."""

from ashyterm.settings.manager import SettingsManager


def test_removed_action_shortcut_dropped(tmp_path):
    # "show-command-guide" has no action; its accelerator is the palette's.
    settings = SettingsManager(settings_file=tmp_path / "settings.json")
    settings._settings["shortcuts"]["show-command-guide"] = "<Control><Shift>p"

    settings._merge_with_defaults()

    shortcuts = settings.get("shortcuts")
    assert "show-command-guide" not in shortcuts
    assert shortcuts["command-palette"] == "<Control><Shift>p"
    assert settings.validator.validate_shortcuts(shortcuts) == []
