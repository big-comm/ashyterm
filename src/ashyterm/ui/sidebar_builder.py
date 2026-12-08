# ashyterm/ui/sidebar_builder.py
"""Sidebar construction for the main window.

The sidebar shows a session tree (the main content) with a toolbar of
action buttons on top and a search entry at the bottom. A
``Gtk.Stack`` wraps everything so the tree can be swapped with an
inline context menu when the user right-clicks.

Like :mod:`header_bar_builder`, this module takes the owning
``WindowUIBuilder`` and stores widgets back onto it so the rest of
the window can keep talking to ``builder.add_session_button``,
``builder.sidebar_search_entry``, etc.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..utils.accessibility import set_label as a11y_label
from ..utils.icons import icon_button, icon_image
from ..utils.translation_utils import _

if TYPE_CHECKING:
    from .window_ui import WindowUIBuilder


def _build_action_toolbar(builder: "WindowUIBuilder") -> Gtk.Box:
    """Build the top toolbar with add/edit/save/remove icon buttons.

    Buttons are stored on ``builder`` so click handlers wired in
    ``window.py`` can reach them.
    """
    toolbar = Gtk.Box(
        orientation=Gtk.Orientation.HORIZONTAL,
        spacing=2,
        halign=Gtk.Align.FILL,
        margin_start=6,
        margin_end=6,
        margin_top=6,
        margin_bottom=6,
        css_classes=["sidebar-toolbar"],
    )

    # (attr_name, icon, accessibility+tooltip label, extra css class or None)
    specs: list[tuple[str, str, str, str | None]] = [
        ("add_session_button", "list-add-symbolic", _("Add Session"), None),
        ("add_folder_button", "folder-new-symbolic", _("Add Folder"), None),
        ("edit_button", "document-edit-symbolic", _("Editar seleção ou gerenciar favoritos"), None),
        (
            "save_layout_button",
            "document-save-symbolic",
            _("Save Current Layout"),
            None,
        ),
        (
            "remove_button",
            "user-trash-symbolic",
            _("Remove Selected"),
            "destructive",
        ),
    ]
    for attr, icon, label, extra_class in specs:
        button = icon_button(icon)
        a11y_label(button, label)
        builder.tooltip_helper.add_tooltip(button, label)
        if extra_class:
            button.add_css_class(extra_class)
        setattr(builder, attr, button)
        toolbar.append(button)

    # Pinned: docked beside the terminal. Unpinned: overlays it, closes after use.
    toolbar.append(Gtk.Box(hexpand=True))
    builder.pin_sidebar_button = Gtk.ToggleButton()
    builder.pin_sidebar_button.set_child(icon_image("pin-symbolic"))
    builder.pin_sidebar_button.add_css_class("sidebar-pin-button")
    builder.pin_sidebar_button.add_css_class("flat")
    a11y_label(builder.pin_sidebar_button, _("Pin the sessions panel"))
    builder.tooltip_helper.add_tooltip(
        builder.pin_sidebar_button, _("Pin the sessions panel")
    )
    toolbar.append(builder.pin_sidebar_button)

    return toolbar


def _build_normal_view(builder: "WindowUIBuilder") -> Gtk.Box:
    """Build the default sidebar view (toolbar + session tree + search)."""
    normal_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    normal_view.append(_build_action_toolbar(builder))

    # Search sits above the list so filtering is the first thing reached.
    search_container = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, css_classes=["sidebar-search"]
    )
    builder.sidebar_search_entry = Gtk.SearchEntry(
        placeholder_text=_("Search sessions...")
    )
    a11y_label(builder.sidebar_search_entry, _("Search sessions"))
    builder.sidebar_search_entry.set_margin_start(6)
    builder.sidebar_search_entry.set_margin_end(6)
    search_container.append(builder.sidebar_search_entry)
    normal_view.append(search_container)

    # Session tree fills the remaining vertical space.
    scrolled = Gtk.ScrolledWindow(vexpand=True)
    scrolled.set_child(builder.session_tree.get_widget())
    scrolled.add_css_class("sidebar-session-tree")

    builder.sidebar_list_stack = Gtk.Stack(vexpand=True)
    builder.sidebar_list_stack.add_named(scrolled, "tree")
    builder.sidebar_list_stack.add_named(
        Adw.StatusPage(
            icon_name="network-server-symbolic",
            title=_("No Saved Sessions"),
            description=_(
                "Save SSH hosts, keys and jump hosts to connect with one click."
            ),
            css_classes=["compact"],
        ),
        "empty",
    )
    builder.sidebar_list_stack.add_named(
        Adw.StatusPage(
            icon_name="edit-find-symbolic",
            title=_("No Matching Sessions"),
            css_classes=["compact"],
        ),
        "no-results",
    )
    normal_view.append(builder.sidebar_list_stack)

    def update_placeholder(*_args) -> None:
        if builder.session_tree.filter_model.get_n_items() > 0:
            page = "tree"
        elif builder.sidebar_search_entry.get_text().strip():
            page = "no-results"
        else:
            page = "empty"
        builder.sidebar_list_stack.set_visible_child_name(page)

    builder.session_tree.filter_model.connect("items-changed", update_placeholder)
    builder.sidebar_search_entry.connect("search-changed", update_placeholder)
    update_placeholder()

    return normal_view


def build_sidebar(builder: "WindowUIBuilder") -> Gtk.Widget:
    """Build the complete sidebar widget.

    The sidebar is a stack with two pages: the default "normal" view
    (tree + search) and a "context-menu" placeholder that gets
    populated on demand from the tree's right-click handler.
    """
    sidebar_box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, css_classes=["sidebar-container"]
    )

    builder.sidebar_main_stack = Gtk.Stack()
    builder.sidebar_main_stack.set_transition_type(
        Gtk.StackTransitionType.SLIDE_LEFT_RIGHT
    )
    builder.sidebar_main_stack.set_transition_duration(150)
    builder.sidebar_main_stack.set_vexpand(True)

    builder.sidebar_main_stack.add_named(_build_normal_view(builder), "normal")

    # Inline context menu placeholder — the tree populates it the
    # first time a right-click request arrives.
    builder.inline_context_menu_box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0, vexpand=True
    )
    builder.inline_context_menu_box.add_css_class("inline-context-menu")
    builder.sidebar_main_stack.add_named(
        builder.inline_context_menu_box, "context-menu"
    )

    # Pages selected from the activity rail: sessions (the stack above),
    # connection history and the server monitor.
    from .widgets.history_panel import HistoryPanel
    from .widgets.monitor_panel import MonitorPanel

    builder.history_panel = HistoryPanel(builder.window.connection_history)
    builder.history_panel.connect(
        "session-activated", builder.window._on_history_session_activated
    )
    builder.monitor_panel = MonitorPanel()
    builder.sidebar_pages = Gtk.Stack(vexpand=True)
    builder.sidebar_pages.add_named(builder.sidebar_main_stack, "sessions")
    builder.sidebar_pages.add_named(builder.history_panel, "history")
    builder.sidebar_pages.add_named(builder.monitor_panel, "monitor")
    # Entries are recorded while another page is shown: refresh on show.
    builder.sidebar_pages.connect(
        "notify::visible-child-name",
        lambda stack, _p: builder.history_panel.refresh()
        if stack.get_visible_child_name() == "history"
        else None,
    )
    sidebar_box.append(builder.sidebar_pages)

    # Legacy alias: the rest of the window still refers to
    # ``sidebar_content_stack``.
    builder.sidebar_content_stack = builder.sidebar_main_stack

    return sidebar_box
