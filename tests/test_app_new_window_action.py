"""Tests for the app.new-window action that GNOME Shell docks rely on."""

import configparser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from ashyterm.app import CommTerminalApp

DESKTOP_FILE = (
    Path(__file__).resolve().parent.parent
    / "usr/share/applications/org.communitybig.ashyterm.desktop"
)


def _fake_app() -> SimpleNamespace:
    return SimpleNamespace(
        create_new_window=MagicMock(return_value="window"),
        _arg_parser=MagicMock(),
        logger=MagicMock(),
    )


def test_new_window_action_creates_and_presents_window():
    app = _fake_app()

    CommTerminalApp._on_new_window_action(app, None, None)

    app.create_new_window.assert_called_once_with()
    app._arg_parser.present_window_and_request_focus.assert_called_once_with(
        "window"
    )


def test_new_window_action_logs_failure_instead_of_raising():
    app = _fake_app()
    app.create_new_window.side_effect = RuntimeError("boom")

    CommTerminalApp._on_new_window_action(app, None, None)

    app._arg_parser.present_window_and_request_focus.assert_not_called()
    app.logger.error.assert_called_once()


def test_desktop_file_names_the_action_new_window():
    # GNOME Shell docks hide their own "New Window" item only when the
    # desktop file exposes an action with this exact id; otherwise the
    # menu would list it twice.
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str
    parser.read(DESKTOP_FILE, encoding="utf-8")

    actions = parser["Desktop Entry"]["Actions"].strip(";").split(";")
    assert "new-window" in actions
    assert parser.has_section("Desktop Action new-window")
    assert "--new-window" in parser["Desktop Action new-window"]["Exec"]
