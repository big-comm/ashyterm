# tests/test_terminal_directory.py
import os

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")

import pytest  # noqa: E402

from ashyterm.terminal.manager import TerminalManager  # noqa: E402
from ashyterm.utils.osc7_tracker import get_osc7_tracker  # noqa: E402

LATIN1_DIR = os.fsdecode(b"/tmp/a\xe7\xe3o")


class _Terminal:
    terminal_id = 7

    def __init__(self, uri, polled):
        self._uri = uri
        if polled is not None:
            self._last_polled_cwd = polled

    def get_current_directory_uri(self):
        return self._uri


class _Registry:
    def __init__(self, terminal_type):
        self.terminal_type = terminal_type

    def get_terminal_info(self, terminal_id):
        return {"type": self.terminal_type}


class _ManualSsh:
    def __init__(self, target):
        self.target = target

    def get_ssh_target(self, terminal_id):
        return self.target


@pytest.mark.parametrize(
    ("uri", "polled", "ssh_target", "path"),
    [
        ("file://host/etc", "/usr", None, "/etc"),
        (None, "/usr/share", None, "/usr/share"),
        (None, "/tmp/c#d?e 100%20", None, "/tmp/c#d?e 100%20"),
        (None, LATIN1_DIR, None, LATIN1_DIR),
        (None, "/usr/share", "user@host", None),
        (None, None, None, None),
        ("file://server/srv/www", "/home/user", None, "/home/user"),
        ("file://server/srv/www", "/home/user", "user@server", "/srv/www"),
    ],
)
def test_directory_falls_back_to_polled_cwd(uri, polled, ssh_target, path):
    """Guards: regression: a local shell that reports no OSC 7 reverted its tab
    to the session name and was saved without a directory."""
    manager = TerminalManager.__new__(TerminalManager)
    manager.osc7_tracker = get_osc7_tracker()
    manager.manual_ssh_tracker = _ManualSsh(ssh_target)
    manager._cached_hostname = "host"
    manager.registry = _Registry("local")
    directory = manager.terminal_directory(_Terminal(uri, polled))
    assert (directory.path if directory else None) == path


def test_remote_directory_dropped_after_ssh_ends(monkeypatch):
    """Guards: regression: after a manual ssh ended, the tab kept the
    directory the remote shell reported until a local one came."""
    import ashyterm.terminal.manager as manager_module

    monkeypatch.setattr(manager_module, "_sync_manual_ssh_drop_impl", lambda manager, terminal: None)
    manager = TerminalManager.__new__(TerminalManager)
    manager.osc7_tracker = get_osc7_tracker()
    manager.manual_ssh_tracker = _ManualSsh("user@server")
    manager._cached_hostname = "host"
    manager.registry = _Registry("local")
    monkeypatch.setattr(manager, "_update_title", lambda terminal: None)
    terminal = _Terminal("file://server/srv/www", "/home/user")

    manager._on_manual_ssh_state_changed(terminal)
    assert manager.terminal_directory(terminal).path == "/srv/www"

    manager.manual_ssh_tracker.target = None
    manager._on_manual_ssh_state_changed(terminal)
    assert manager.terminal_directory(terminal).path == "/home/user"

    terminal._uri = "file://host/tmp"
    assert manager.terminal_directory(terminal).path == "/tmp"


@pytest.mark.parametrize("uri", ["file://host/home/user", "file:///home/user", "file://localhost/home/user"])
def test_local_directory_kept_after_ssh_ends(monkeypatch, uri):
    import ashyterm.terminal.manager as manager_module

    monkeypatch.setattr(manager_module, "_sync_manual_ssh_drop_impl", lambda manager, terminal: None)
    manager = TerminalManager.__new__(TerminalManager)
    manager.osc7_tracker = get_osc7_tracker()
    manager.manual_ssh_tracker = _ManualSsh(None)
    manager._cached_hostname = "host"
    manager.registry = _Registry("local")
    monkeypatch.setattr(manager, "_update_title", lambda terminal: None)
    terminal = _Terminal(uri, None)

    manager._on_manual_ssh_state_changed(terminal)

    assert manager.terminal_directory(terminal).path == "/home/user"


def test_ssh_tab_keeps_remote_directory():
    manager = TerminalManager.__new__(TerminalManager)
    manager.osc7_tracker = get_osc7_tracker()
    manager.manual_ssh_tracker = _ManualSsh(None)
    manager._cached_hostname = "host"
    manager.registry = _Registry("ssh")

    directory = manager.terminal_directory(_Terminal("file://server/srv/www", None))

    assert directory.path == "/srv/www"
