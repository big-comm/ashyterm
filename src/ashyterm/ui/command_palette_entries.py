# ashyterm/ui/command_palette_entries.py
"""Command palette entries and matching (the dialog widget is in ui/dialogs)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Callable, List, Optional, Set, Tuple

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib

from ..helpers import accelerator_to_label
from ..utils.logger import get_logger
from ..utils.translation_utils import _

if TYPE_CHECKING:
    from ..window import CommTerminalWindow

MAX_RESULTS = 60

# Prefixes that restrict the search to one kind of entry.
SESSION_PREFIX = "@"
ACTION_PREFIX = ">"


@dataclass
class PaletteEntry:
    kind: str  # "tab" | "session" | "layout" | "command" | "action" | "setting"
    title: str
    subtitle: str
    icon_name: str
    activate: Callable[[], None]
    accel: str = ""
    note: str = ""  # shown where the accelerator goes, for entries without one
    color: str = ""  # CSS color of the tab, shown as a dot
    tag: str = ""  # tab group name, shown as a chip in tag_color
    tag_color: str = ""

    @property
    def haystack(self) -> str:
        return f"{self.title} {self.subtitle} {self.tag}".casefold()


# Window/app actions exposed in the palette: (action_name, label, category, prefix)
PALETTE_ACTIONS = [
    ("new-local-tab", _("New Tab"), _("Tabs"), "win"),
    ("close-tab", _("Close Tab"), _("Tabs"), "win"),
    ("next-tab", _("Next Tab"), _("Tabs"), "win"),
    ("previous-tab", _("Previous Tab"), _("Tabs"), "win"),
    ("move-tab-left", _("Move Tab Left"), _("Tabs"), "win"),
    ("move-tab-right", _("Move Tab Right"), _("Tabs"), "win"),
    ("split-horizontal", _("Split Horizontally"), _("Split"), "win"),
    ("split-vertical", _("Split Vertically"), _("Split"), "win"),
    ("close-pane", _("Close Active Pane"), _("Split"), "win"),
    ("copy", _("Copy"), _("Terminal"), "win"),
    ("paste", _("Paste"), _("Terminal"), "win"),
    ("select-all", _("Select All"), _("Terminal"), "win"),
    ("clear-session", _("Clear Session"), _("Terminal"), "win"),
    ("toggle-search", _("Search in Terminal"), _("Terminal"), "win"),
    ("toggle-broadcast", _("Broadcast to All Tabs"), _("Terminal"), "win"),
    ("zoom-in", _("Zoom In"), _("Zoom"), "win"),
    ("zoom-out", _("Zoom Out"), _("Zoom"), "win"),
    ("zoom-reset", _("Reset Zoom"), _("Zoom"), "win"),
    ("ai-assistant", _("Ask AI Assistant"), _("AI"), "win"),
    ("configure-ai", _("Configure AI"), _("AI"), "win"),
    ("ask-ai-selection", _("Ask AI About Selection"), _("AI"), "win"),
    ("toggle-sidebar", _("Toggle Sessions Panel"), _("View"), "win"),
    ("toggle-file-manager", _("Toggle File Manager"), _("View"), "win"),
    ("open-sftp-files", _("Open Files (SFTP)"), _("View"), "win"),
    ("show-command-manager", _("Command Manager"), _("View"), "win"),
    ("add-session-root", _("New SSH Session"), _("Sessions"), "win"),
    ("add-folder-root", _("New Session Folder"), _("Sessions"), "win"),
    ("quick-connect", _("Quick Connect (SSH Config)"), _("Sessions"), "win"),
    ("save-layout", _("Save Layout"), _("Sessions"), "win"),
    ("new-window", _("New Window"), _("Application"), "win"),
    ("shortcuts", _("Keyboard Shortcuts"), _("Application"), "win"),
    ("highlight-settings", _("Highlight Settings"), _("Application"), "win"),
    ("about", _("About"), _("Application"), "app"),
    ("backup-now", _("Backup Now"), _("Application"), "app"),
    ("restore-backup", _("Restore Backup"), _("Application"), "app"),
    ("quit", _("Quit"), _("Application"), "app"),
]


def _action_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    app = window.get_application()
    entries = []
    for name, title, category, prefix in PALETTE_ACTIONS:
        target = window if prefix == "win" else app
        action = target.lookup_action(name) if target else None
        if action is None or not action.get_enabled():
            continue
        accels = app.get_accels_for_action(f"{prefix}.{name}") if app else []
        entries.append(
            PaletteEntry(
                kind="action",
                title=title,
                subtitle=category,
                icon_name="system-run-symbolic",
                activate=lambda t=target, n=name, p=prefix: t.activate_action(
                    n if p == "app" else f"win.{n}", None
                ),
                accel=accelerator_to_label(accels[0]) if accels else "",
            )
        )
    return entries


_PREFERENCE_PAGES = (
    ("appearance", _("Appearance"), "preferences-desktop-display-symbolic"),
    ("terminal", _("Terminal"), "utilities-terminal-symbolic"),
    ("profiles", _("Profiles & Data"), "folder-saved-search-symbolic"),
    ("advanced", _("Advanced"), "preferences-other-symbolic"),
)


def _preferences_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    """One entry per Preferences page plus one per preference row."""

    def open_page(name: str) -> None:
        window.action_handler.preferences(page=name)

    entries = [
        PaletteEntry(
            kind="setting",
            title=_("Preferences") + ": " + title,
            subtitle="",
            icon_name=icon,
            activate=lambda n=name: open_page(n),
        )
        for name, title, icon in _PREFERENCE_PAGES
    ]
    entries.extend(_individual_preference_entries(window, open_page))
    return entries


# (row title, page title, page name) of every preference row, read once.
_preference_rows: Optional[List[Tuple[str, str, str]]] = None


def _individual_preference_entries(window, open_page) -> List[PaletteEntry]:
    """One entry per preference row.

    Searching "blur" or "scrollback" then jumps to the page that holds it.
    """
    global _preference_rows
    if _preference_rows is None:
        _preference_rows = _index_preference_rows(window)
    return [
        PaletteEntry(
            kind="setting",
            title=title,
            subtitle=_("Preferences") + " › " + page_title,
            icon_name="preferences-system-symbolic",
            activate=lambda n=page_name: open_page(n),
        )
        for title, page_title, page_name in _preference_rows
    ]


def _index_preference_rows(window) -> List[Tuple[str, str, str]]:
    """Walk a throwaway PreferencesDialog for its rows.

    Building the dialog costs more than the palette itself, so this runs once
    per process rather than on every palette opening.
    """
    from .dialogs import PreferencesDialog

    found: List[Tuple[str, str, str]] = []
    try:
        dialog = PreferencesDialog(window, window.settings_manager)

        def walk(widget, page):
            if isinstance(widget, Adw.PreferencesPage):
                page = widget
            elif isinstance(widget, Adw.PreferencesRow) and page is not None:
                title = widget.get_title()
                if title:
                    found.append((title, page.get_title(), page.get_name()))
            child = widget.get_first_child()
            while child is not None:
                walk(child, page)
                child = child.get_next_sibling()

        walk(dialog, None)
        # Never presented: destroy() runs the dialog's listener cleanup.
        dialog.destroy()
    except Exception as exc:
        # The page entries still work without the per-row index.
        get_logger("ashyterm.ui.command_palette").debug(
            f"Preference row index unavailable: {exc}"
        )
    return found


def _tab_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    """The window's open tabs; activating one switches to it."""
    tab_manager = window.tab_manager
    entries = []
    for tab in tab_manager.tabs:
        session = tab.session_item
        group = tab_manager.group_manager.get_group_for_tab(tab_manager.get_tab_id(tab))
        label = tab.label_widget.get_text()
        if tab._is_local:
            # A local tab is named after its directory; the folder name tells
            # tabs apart faster than paths sharing a long prefix.
            title = PurePosixPath(label).name or label
            subtitle = label if title != label else ""
            icon_name = "utilities-terminal-symbolic"
        else:
            title = label
            subtitle = session.get_connection_string()
            icon_name = "network-server-symbolic"
        entries.append(
            PaletteEntry(
                kind="tab",
                title=title,
                subtitle=subtitle,
                icon_name=icon_name,
                activate=lambda t=tab: tab_manager.set_active_tab(t),
                note=_("Current tab") if tab is tab_manager.active_tab else "",
                color=session.tab_color or "",
                tag=group.name if group else "",
                tag_color=group.color if group else "",
            )
        )
    return entries


def _session_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    entries = []
    for index in range(window.session_store.get_n_items()):
        session = window.session_store.get_item(index)
        folder = (session.folder_path or "").strip("/")
        details = [session.get_connection_string()]
        if folder:
            details.append(folder)
        entries.append(
            PaletteEntry(
                kind="session",
                title=session.name,
                subtitle=" · ".join(details),
                icon_name="computer-symbolic"
                if session.is_local()
                else "network-server-symbolic",
                activate=lambda s=session: window._on_session_activated(s),
            )
        )
        if session.is_ssh():
            entries.append(
                PaletteEntry(
                    kind="session",
                    title=_("SFTP: {name}").format(name=session.name),
                    subtitle=session.get_connection_string(),
                    icon_name="folder-remote-symbolic",
                    activate=lambda s=session: window.tab_manager.create_sftp_tab(s),
                )
            )
    return entries


def _layout_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    return [
        PaletteEntry(
            kind="layout",
            title=layout.name,
            subtitle=_("Saved layout"),
            icon_name="view-restore-symbolic",
            activate=lambda n=layout.name: window.activate_action(
                "win.restore_layout", GLib.Variant.new_string(n)
            ),
        )
        for layout in window.layouts
    ]


def _saved_command_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    from ..data.command_manager_models import get_command_button_manager

    manager = get_command_button_manager()
    return [
        PaletteEntry(
            kind="command",
            title=command.name,
            subtitle=command.command_template,
            icon_name=command.icon_name or "utilities-terminal-symbolic",
            activate=lambda c=command: window.execute_toolbar_command(c),
        )
        for command in manager.get_all_commands()
        if not manager.is_command_hidden(command.id)
    ]


def build_entries(window: "CommTerminalWindow") -> List[PaletteEntry]:
    entries = _tab_entries(window) + _session_entries(window) + _layout_entries(window)
    try:
        entries.extend(_saved_command_entries(window))
    except Exception as exc:
        # Saved commands are optional; the palette still works without them.
        get_logger("ashyterm.ui.command_palette").debug(
            f"Saved commands unavailable: {exc}"
        )
    entries.extend(_action_entries(window))
    entries.extend(_preferences_entries(window))
    return entries


_KIND_ORDER = {
    "tab": 0,
    "session": 1,
    "layout": 2,
    "command": 3,
    "action": 4,
    "setting": 5,
}


def query_terms(query: str) -> Tuple[Optional[Set[str]], List[str]]:
    """The kinds a prefix restricts the query to, and its casefolded words."""
    query = query.strip()
    kinds = None
    if query.startswith(SESSION_PREFIX):
        kinds, query = {"tab", "session", "layout"}, query[1:]
    elif query.startswith(ACTION_PREFIX):
        kinds, query = {"action", "setting"}, query[1:]
    return kinds, query.casefold().split()


def filter_entries(entries: List[PaletteEntry], query: str) -> List[PaletteEntry]:
    """Every word of the query must match; grouped by kind, title prefixes first."""
    kinds, terms = query_terms(query)
    matched = []
    for index, entry in enumerate(entries):
        if kinds and entry.kind not in kinds:
            continue
        if all(term in entry.haystack for term in terms):
            prefix = bool(terms) and entry.title.casefold().startswith(terms[0])
            matched.append((_KIND_ORDER[entry.kind], not prefix, index, entry))
    matched.sort(key=lambda item: item[:3])
    return [item[3] for item in matched[:MAX_RESULTS]]
