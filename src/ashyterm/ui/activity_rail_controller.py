# ashyterm/ui/activity_rail_controller.py
"""Wires the activity rail to the sidebar pages, file manager and AI panel.

The rail owns no state: the header's (now hidden) sidebar/file-manager buttons
and the AI panel keep it, and the rail mirrors them back via ``_sync``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..utils.translation_utils import _
from .widgets.activity_rail import ActivityRail

if TYPE_CHECKING:
    from .window_ui import WindowUIBuilder

_PAGE_KEYS = ("sessions", "history", "monitor")


class ActivityRailController:
    def __init__(self, builder: "WindowUIBuilder") -> None:
        self.builder = builder
        self._syncing = False
        self.rail = self._build_rail()
        self.toggle_button = builder.rail_toggle_button
        self.toggle_button.connect(
            "toggled", lambda b: self.set_visible(b.get_active())
        )

        builder.toggle_sidebar_button.connect("toggled", lambda *_a: self._sync())
        builder.flap.connect("notify::show-sidebar", lambda *_a: self._sync())
        builder.sidebar_pages.connect(
            "notify::visible-child-name", lambda *_a: self._sync()
        )
        builder.file_manager_button.connect("toggled", lambda *_a: self._sync())
        # Every window starts with the side bar closed
        self.set_visible(False)
        self._sync()

    def _build_rail(self) -> ActivityRail:
        builder = self.builder
        rail = ActivityRail()
        rail.add_item(
            "sessions",
            "network-server-symbolic",
            _("Sessions"),
            _("Sessions Panel"),
            lambda active: self._on_page_toggled("sessions", active),
            shortcut_action="toggle-sidebar",
        )
        rail.add_item(
            "sftp",
            "folder-symbolic",
            _("Files"),
            _("File Manager"),
            lambda active: builder.file_manager_button.set_active(active),
            shortcut_action="toggle-file-manager",
        )
        rail.add_item(
            "snippets",
            "utilities-terminal-symbolic",
            _("Commands"),
            _("Command Manager"),
            lambda active: (
                active
                and builder.window.activate_action("win.show-command-manager", None)
            ),
            momentary=True,
            shortcut_action="show-command-manager",
        )
        rail.add_item(
            "history",
            "view-history-symbolic",
            _("History"),
            _("Connection History"),
            lambda active: self._on_page_toggled("history", active),
        )
        rail.add_item(
            "monitor",
            "utilities-system-monitor-symbolic",
            _("Monitor"),
            _("Server Monitor"),
            lambda active: self._on_page_toggled("monitor", active),
            use_bundled=False,
        )
        rail.add_spacer()
        rail.add_item(
            "ai",
            "ai-assistant-symbolic",
            _("AI"),
            _("Ask AI Assistant"),
            self._on_ai_toggled,
            use_bundled=True,
            shortcut_action="ai-assistant",
        )
        return rail

    # -- public API -------------------------------------------------------

    def update_ai_visibility(self) -> None:
        """AI lives in the rail only; the header button just owns state."""
        enabled = bool(self.builder.settings_manager.get("ai_assistant_enabled", False))
        self.rail.set_item_visible("ai", enabled)
        self.builder.ai_assistant_button.set_visible(False)

    def set_visible(self, visible: bool) -> None:
        """Show/hide the rail."""
        builder = self.builder
        self.rail.set_visible(visible)
        if self.toggle_button.get_active() != visible:
            self.toggle_button.set_active(visible)
        # The header buttons the rail replaces stay hidden: they only own state.
        for button in (
            builder.toggle_sidebar_button,
            builder.file_manager_button,
            builder.command_manager_button,
        ):
            button.set_visible(False)
        self.update_ai_visibility()
        builder.tooltip_helper.add_tooltip(
            self.toggle_button,
            _("Hide Side Bar") if visible else _("Show Side Bar"),
        )

    # -- internals --------------------------------------------------------

    def _sidebar_shown(self) -> bool:
        return self.builder.flap.get_show_sidebar()

    def _on_page_toggled(self, page: str, active: bool) -> None:
        if self._syncing:
            return
        builder = self.builder
        pages = builder.sidebar_pages
        if active:
            pages.set_visible_child_name(page)
            if not builder.toggle_sidebar_button.get_active():
                builder.toggle_sidebar_button.set_active(True)
        elif pages.get_visible_child_name() == page:
            builder.toggle_sidebar_button.set_active(False)
        self._sync()

    def show_page(self, page: str) -> None:
        """Open a sidebar page (used by the status bar's metric items)."""
        self._on_page_toggled(page, True)

    def _on_ai_toggled(self, active: bool) -> None:
        if self._syncing:
            return
        if active != self.builder.is_ai_panel_visible():
            self.builder.window._on_ai_assistant_requested()
        self._sync()

    def _sync(self) -> None:
        """Mirror panel state (sidebar page, file manager, AI) onto the rail."""
        builder = self.builder
        self._syncing = True
        try:
            shown = self._sidebar_shown()
            page = builder.sidebar_pages.get_visible_child_name()
            for key in _PAGE_KEYS:
                self.rail.set_active(key, shown and page == key)
            self.rail.set_active("sftp", builder.file_manager_button.get_active())
            self.rail.set_active("ai", builder.is_ai_panel_visible())
        finally:
            self._syncing = False
        controller = getattr(builder.window, "status_controller", None)
        if controller is not None:
            controller.set_monitor_active(
                self._sidebar_shown()
                and builder.sidebar_pages.get_visible_child_name() == "monitor"
            )

    def sync(self) -> None:
        self._sync()
