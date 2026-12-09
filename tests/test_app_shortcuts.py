"""Every configured shortcut reaches its action at startup."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

from ashyterm.app import CommTerminalApp
from ashyterm.settings.config import DefaultSettings


def test_configured_shortcuts_applied() -> None:
    shortcuts = DefaultSettings.get_defaults()["shortcuts"]
    applied: dict[str, list[str]] = {}
    app = SimpleNamespace(
        settings_manager=SimpleNamespace(get=lambda key, default: shortcuts),
        set_accels_for_action=applied.__setitem__,
        logger=None,
    )

    CommTerminalApp._update_window_shortcuts(cast(CommTerminalApp, app))

    expected = {
        f"{'app' if name == 'quit' else 'win'}.{name}": [accel] if accel else []
        for name, accel in shortcuts.items()
    }
    expected["win.zoom-in"].append("<Control>equal")
    assert applied == expected
    assert applied["win.command-palette"] == ["<Control><Shift>p"]
