"""Command palette matching: word filters, kind prefixes and grouping."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from ashyterm.terminal.tab_groups import TabGroupManager
from ashyterm.ui import command_palette_entries
from ashyterm.ui.command_palette_entries import PaletteEntry, filter_entries
from ashyterm.ui.dialogs.command_palette import _highlight_markup


def _entry(kind: str, title: str, subtitle: str = "") -> PaletteEntry:
    return PaletteEntry(kind, title, subtitle, "icon", lambda: None)


ENTRIES = [
    _entry("action", "Split Left/Right"),
    _entry("session", "lab-db", "dba@db.lab.local"),
    _entry("command", "Restart nginx", "sudo systemctl restart nginx"),
    _entry("session", "prod-api", "deploy@api.prod.example · Production"),
    _entry("session", "web-prod", "ops@web.example"),
]


def titles(query: str) -> list:
    return [e.title for e in filter_entries(ENTRIES, query)]


class CommandPaletteFilterTests(unittest.TestCase):
    def test_all_words_must_match(self):
        self.assertEqual(titles("prod deploy"), ["prod-api"])

    def test_grouped_by_kind_prefix_first(self):
        self.assertEqual(titles("prod"), ["prod-api", "web-prod"])
        self.assertEqual(titles("")[0:3], ["lab-db", "prod-api", "web-prod"])
        self.assertEqual(titles("")[-1], "Split Left/Right")

    def test_prefixes_restrict_kind(self):
        self.assertEqual(titles("> split"), ["Split Left/Right"])
        self.assertNotIn("Restart nginx", titles("@"))

    def test_match_is_case_insensitive(self):
        self.assertEqual(titles("NGINX"), ["Restart nginx"])


def test_preference_rows_indexed_once(monkeypatch) -> None:
    # Indexing builds a whole PreferencesDialog, so a second palette opening
    # must reuse the first index.
    calls = []

    def index(window):
        calls.append(window)
        return [("Scrollback Lines", "Terminal", "terminal")]

    monkeypatch.setattr(command_palette_entries, "_preference_rows", None)
    monkeypatch.setattr(command_palette_entries, "_index_preference_rows", index)
    opened = []
    build = command_palette_entries._individual_preference_entries

    build("window", opened.append)
    entries = build("window", opened.append)

    assert calls == ["window"]
    assert [e.title for e in entries] == ["Scrollback Lines"]
    entries[0].activate()
    assert opened == ["terminal"]


def _tab(title: str, connection: str = "", color: str | None = None):
    session = SimpleNamespace(tab_color=color, get_connection_string=lambda: connection)
    label = SimpleNamespace(get_text=lambda: title)
    return SimpleNamespace(
        label_widget=label, session_item=session, _is_local=not connection
    )


def _window_with_tabs(tabs: list, groups: TabGroupManager, activated: list):
    tab_manager = SimpleNamespace(
        tabs=tabs,
        active_tab=tabs[0],
        group_manager=groups,
        get_tab_id=lambda tab: str(id(tab)),
        set_active_tab=activated.append,
    )
    return SimpleNamespace(tab_manager=tab_manager)


def test_open_tabs_listed_and_activated() -> None:
    local = _tab("~/src/ashyterm")
    remote = _tab("prod-api", "deploy@api.prod.example", "rgba(255,0,0,1.00)")
    groups = TabGroupManager()
    groups.create_group("Servers", "#62a0ea", [str(id(remote))])
    activated: list = []

    entries = command_palette_entries._tab_entries(
        _window_with_tabs([local, remote], groups, activated)
    )
    found = filter_entries(entries + ENTRIES, "@ servers")

    assert [(e.kind, e.title) for e in found] == [("tab", "prod-api")]
    assert (found[0].color, found[0].tag, found[0].tag_color) == (
        "rgba(255,0,0,1.00)",
        "Servers",
        "#62a0ea",
    )
    assert (entries[0].title, entries[0].subtitle) == ("ashyterm", "~/src/ashyterm")
    assert (entries[0].note, entries[1].note) == ("Current tab", "")
    assert (entries[0].color, entries[0].tag) == ("", "")
    assert filter_entries(entries + ENTRIES, "prod")[0] is found[0]
    found[0].activate()
    assert activated == [remote]


def test_highlight_escapes_and_marks_matches() -> None:
    markup = _highlight_markup("A&B ~/Ashy/ashyterm", ["ashy"], "#3584e4")

    bold = '<span weight="bold" foreground="#3584e4">{}</span>'
    expected = "A&amp;B ~/{}/{}term".format(bold.format("Ashy"), bold.format("ashy"))
    assert markup == expected
    assert _highlight_markup("a<b", [], "#000000") == "a&lt;b"


if __name__ == "__main__":
    unittest.main()
