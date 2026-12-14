"""``create_ssh_tab``: what runs on the host once the SSH tab connects."""

from unittest.mock import MagicMock

import pytest

from ashyterm.window_tabs import WindowTabsMixin


@pytest.fixture
def window() -> WindowTabsMixin:
    host = WindowTabsMixin()
    host.tab_manager = MagicMock()
    host.logger = MagicMock()
    return host


@pytest.mark.parametrize(
    ("target", "command", "expected"),
    [
        ("u@h", None, None),
        ("u@h:2222/srv", None, "cd /srv"),
        ("u@h/it's", None, "cd '/it'\"'\"'s'"),
        ("u@h", "ashyterm-attach 1fa07ad9", "exec sh -c 'ashyterm-attach 1fa07ad9'"),
        ("u@h", "make && ./run", "exec sh -c 'make && ./run'"),
        (
            "u@h/srv",
            "ashyterm-attach new",
            "cd /srv && exec sh -c 'ashyterm-attach new'",
        ),
    ],
)
def test_ssh_tab_host_command(window, target, command, expected) -> None:
    window.create_ssh_tab(target, command)
    session = window.tab_manager.create_ssh_tab.call_args.args[0]
    assert session.user == "u"
    assert (
        window.tab_manager.create_ssh_tab.call_args.kwargs["initial_command"]
        == expected
    )
