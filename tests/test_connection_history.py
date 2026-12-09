"""ConnectionHistory persistence, keys and the shared instance."""

from ashyterm.data.connection_history import (
    ConnectionHistory,
    get_connection_history,
)
from ashyterm.ui.widgets.history_panel import format_relative_time


def test_record_counts_repeats_and_persists(tmp_path):
    path = tmp_path / "history.json"
    history = ConnectionHistory(path)
    history.record("web", "10.0.0.1", "ssh")
    history.record("web", "10.0.0.1", "ssh")

    (entry,) = ConnectionHistory(path).recent()
    assert (entry.session_name, entry.count) == ("web", 2)


def test_ssh_sftp_and_folders_are_separate_entries(tmp_path):
    history = ConnectionHistory(tmp_path / "history.json")
    history.record("web", "10.0.0.1", "ssh", "prod")
    history.record("web", "10.0.0.1", "sftp", "prod")
    history.record("web", "10.0.0.2", "ssh", "lab")

    assert len(history.recent()) == 3
    history.remove(("web", "prod", "sftp"))
    assert {(e.kind, e.folder_path) for e in history.recent()} == {
        ("ssh", "prod"),
        ("ssh", "lab"),
    }


def test_listeners_hear_every_change(tmp_path):
    history = ConnectionHistory(tmp_path / "history.json")
    calls = []
    history.add_listener(lambda: calls.append(1))
    history.record("web", "10.0.0.1", "ssh")
    history.remove(("web", "", "ssh"))
    history.clear()
    assert len(calls) == 3


def test_all_windows_share_one_history():
    assert get_connection_history() is get_connection_history()


def test_relative_time_uses_plural_forms():
    assert format_relative_time(0, now=30) == "just now"
    assert format_relative_time(0, now=60) == "1 minute ago"
    assert format_relative_time(0, now=180) == "3 minutes ago"
    assert format_relative_time(0, now=3600) == "1 hour ago"
    assert format_relative_time(0, now=2 * 86400) == "2 days ago"
