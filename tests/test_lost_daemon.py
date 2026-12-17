# tests/test_lost_daemon.py
import signal
from types import SimpleNamespace

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Vte", "3.91")

import pytest  # noqa: E402

from ashyterm.ptyd.attach import DAEMON_LOST  # noqa: E402
from ashyterm.ptyd.shell import daemon_lost  # noqa: E402
from ashyterm.terminal.manager import TerminalManager  # noqa: E402
from ashyterm.utils.osc7 import OSC7Info  # noqa: E402

# Raw wait statuses as waitpid(2) gives them: the signal in the low bits, an
# exit code in the second byte.
KILLED_BY_LOST = int(DAEMON_LOST)
KILLED_BY_HUP = int(signal.SIGHUP)
EXITED_ZERO = 0 << 8
EXITED_LOST_NUMBER = int(DAEMON_LOST) << 8


@pytest.mark.parametrize(
    ("session", "status", "lost"),
    [
        ("ab12cd34", KILLED_BY_LOST, True),
        ("ab12cd34", EXITED_ZERO, False),
        ("ab12cd34", EXITED_LOST_NUMBER, False),
        ("ab12cd34", KILLED_BY_HUP, False),
        (None, KILLED_BY_LOST, False),
    ],
)
def test_daemon_lost_reads_wait_status(session, status, lost):
    assert daemon_lost(SimpleNamespace(_ptyd_session=session), status) is lost


class _Lifecycle:
    def __init__(self):
        self.closing = []

    def mark_terminal_closing(self, terminal_id):
        self.closing.append(terminal_id)
        return False


def _manager(monkeypatch, spawned):
    manager = TerminalManager.__new__(TerminalManager)
    manager.lifecycle_manager = _Lifecycle()
    manager.logger = SimpleNamespace(warning=lambda message: None)
    manager.registry = SimpleNamespace(get_terminal_info=lambda terminal_id: {})
    manager._highlight_proxies = {}
    manager.spawner = SimpleNamespace()
    monkeypatch.setattr(manager, "_resolve_working_directory", lambda path: path)
    monkeypatch.setattr(
        manager, "terminal_directory", lambda terminal: OSC7Info("host", "/srv", "/srv")
    )
    monkeypatch.setattr(
        manager, "_spawn_local", lambda *args: spawned.append(args)
    )
    return manager


def test_lost_daemon_restarts_session_in_tab(monkeypatch):
    """Guards: recovery: a tab whose daemon went away starts its session again
    from the saved screen instead of closing; losing it again soon closes it."""
    spawned = []
    manager = _manager(monkeypatch, spawned)
    resets = []
    terminal = SimpleNamespace(
        _ptyd_session="ab12cd34",
        _ptyd_reattach={"id": "ab12cd34"},
        reset=lambda *clear: resets.append(clear),
    )

    manager._on_child_exited(terminal, KILLED_BY_LOST, "Local", 7)

    assert manager.lifecycle_manager.closing == []
    assert terminal._ptyd_restore == "ab12cd34"
    assert terminal._ptyd_reattach is None
    assert resets == [(True, True)]
    (restart,) = spawned
    assert restart[0] is terminal and restart[2:4] == (7, "/srv")

    manager._on_child_exited(terminal, KILLED_BY_LOST, "Local", 7)
    assert manager.lifecycle_manager.closing == [7]
    assert len(spawned) == 1


def test_shell_exit_closes_tab(monkeypatch):
    spawned = []
    manager = _manager(monkeypatch, spawned)
    terminal = SimpleNamespace(_ptyd_session="ab12cd34")

    manager._on_child_exited(terminal, EXITED_ZERO, "Local", 7)

    assert manager.lifecycle_manager.closing == [7]
    assert spawned == []


@pytest.mark.parametrize(("session", "closing"), [("ab12cd34", []), (None, [7])])
def test_eof_leaves_kept_tab_to_child_exit(monkeypatch, session, closing):
    """Guards: regression: VTE's eof (no status) closed a tab whose session
    was being started again after its daemon went away."""
    manager = _manager(monkeypatch, [])

    manager._on_eof(SimpleNamespace(_ptyd_session=session), "Local", 7)

    assert manager.lifecycle_manager.closing == closing


def test_closed_tab_not_restarted(monkeypatch):
    spawned = []
    manager = _manager(monkeypatch, spawned)
    terminal = SimpleNamespace(_ptyd_session="ab12cd34", _closed_by_user=True)

    manager._on_child_exited(terminal, KILLED_BY_LOST, "Local", 7)

    assert manager.lifecycle_manager.closing == [7]
    assert spawned == []


def test_unavailable_daemon_clears_session(monkeypatch):
    """Guards: regression: a tab that got a plain shell kept the dead
    session's id and pid, read for its directory and closed with it."""
    from ashyterm.ptyd import shell

    def unavailable():
        raise OSError("no daemon")

    monkeypatch.setattr(shell, "is_flatpak", lambda: False)
    monkeypatch.setattr(shell, "ensure_daemon", unavailable)
    terminal = SimpleNamespace(_ptyd_session="ab12cd34", _ptyd_shell_pid=4242, _ptyd_reattach=None)

    command = shell.persistent_shell_command(["/bin/bash"], {}, "/", terminal, False)

    assert command == ["/bin/bash"]
    assert terminal._ptyd_session is None and terminal._ptyd_shell_pid is None
