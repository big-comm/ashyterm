"""ConnectionHistory persistence and the shared instance."""

from ashyterm.data.connection_history import (
    ConnectionHistory,
    get_connection_history,
)


def test_record_counts_repeats_and_persists(tmp_path):
    path = tmp_path / "history.json"
    history = ConnectionHistory(path)
    history.record("web", "10.0.0.1", "ssh")
    history.record("web", "10.0.0.1", "ssh")

    reloaded = ConnectionHistory(path)
    (entry,) = reloaded.recent()
    assert (entry.session_name, entry.count) == ("web", 2)


def test_all_windows_share_one_history():
    assert get_connection_history() is get_connection_history()
