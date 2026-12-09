# ashyterm/ui/sidebar_manager.py

from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from ..sessions.models import SessionFolder, SessionItem
from ..utils.accessibility import set_label as a11y_label
from ..utils.icons import set_button_icon
from ..utils.logger import get_logger
from ..utils.tooltip_helper import get_tooltip_helper
from ..utils.translation_utils import _

if TYPE_CHECKING:
    from ..sessions.tree import SessionTreeView
    from ..settings.manager import SettingsManager
    from ..window import CommTerminalWindow
    from .window_ui import WindowUIBuilder


class SidebarManager:
    """
    Manages the state and interactions of the main window's sidebar,
    including the docked or overlay split view, search, and sizing.
    """

    def __init__(self, window: "CommTerminalWindow", ui: "WindowUIBuilder"):
        self.window = window
        self.settings_manager: "SettingsManager" = window.settings_manager
        self.session_tree: "SessionTreeView" = window.session_tree
        self.logger = get_logger("ashyterm.ui.sidebar")

        # Get widgets from the UI builder
        self.split = ui.flap
        self.sidebar_box = ui.sidebar_box
        self.toggle_sidebar_button = ui.toggle_sidebar_button
        self.pin_sidebar_button = ui.pin_sidebar_button
        self._updating_pin = False
        self._updating_toggle = False
        self._switching_mode = False
        self.search_entry = ui.sidebar_search_entry
        self.add_session_button = ui.add_session_button
        self.add_folder_button = ui.add_folder_button
        self.edit_button = ui.edit_button
        self.save_layout_button = ui.save_layout_button
        self.remove_button = ui.remove_button

        self._connect_signals()
        self.initialize_state()

    def _connect_signals(self):
        """Connects signals for all widgets managed by this class."""
        self.toggle_sidebar_button.connect("toggled", self._on_toggle_sidebar)
        self.pin_sidebar_button.connect("toggled", self._on_pin_toggled)
        self.split.connect("notify::show-sidebar", self._on_show_sidebar_changed)

        sidebar_key_controller = Gtk.EventControllerKey.new()
        sidebar_key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        sidebar_key_controller.connect("key-pressed", self._on_sidebar_key_pressed)
        self.sidebar_box.add_controller(sidebar_key_controller)

        # Buttons go through methods that first close an unpinned overlay
        self.add_session_button.connect("clicked", self._on_add_session_clicked)
        self.add_folder_button.connect("clicked", self._on_add_folder_clicked)
        self.edit_button.connect("clicked", self._on_edit_selected_clicked)
        self.save_layout_button.connect("clicked", self._on_save_layout_clicked)
        self.remove_button.connect("clicked", self._on_delete_selected_clicked)

        # Search
        self.search_entry.connect("search-changed", self._on_search_changed)
        search_key_controller = Gtk.EventControllerKey.new()
        search_key_controller.connect("key-pressed", self._on_search_key_pressed)
        self.search_entry.add_controller(search_key_controller)


    def _close_popover_if_active(self):
        """Close an unpinned overlay before a dialog, so the dialog is not covered."""
        if self.split.get_collapsed() and self.split.get_show_sidebar():
            self.split.set_show_sidebar(False)

    def close_if_unpinned(self) -> None:
        """Hide the sessions panel after opening a session when the pin is off."""
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _on_add_session_clicked(self, button):
        self._close_popover_if_active()
        self.window.action_handler.add_session_root(None, None)

    def _on_add_folder_clicked(self, button):
        self._close_popover_if_active()
        self.window.action_handler.add_folder_root(None, None)

    def _on_save_layout_clicked(self, button):
        self._close_popover_if_active()
        self.window.action_handler.save_layout(None, None)

    def _on_delete_selected_clicked(self, button):
        self._close_popover_if_active()
        self.window.action_handler.delete_selected_items(None, None)

    def _on_edit_selected_clicked(self, _button):
        """
        Determines the type of the selected item and calls the appropriate
        action handler method, closing the popover first.
        """
        self._close_popover_if_active()
        item = self.session_tree.get_selected_item()
        if isinstance(item, SessionItem):
            self.window.action_handler.edit_session()
        elif isinstance(item, SessionFolder):
            self.window.action_handler.edit_folder()
        elif item is None:
            self.window.action_handler.manage_session_visibility()

    def initialize_state(self):
        """Sets the initial state of the sidebar based on settings."""
        auto_hide = self.settings_manager.get("auto_hide_sidebar", True)
        self.handle_auto_hide_change(auto_hide, is_initial_setup=True)
        self._width_tries = 0
        GLib.timeout_add(50, self._apply_width_when_mapped)

    def handle_auto_hide_change(
        self, auto_hide_enabled: bool, is_initial_setup: bool = False
    ):
        """Pin off overlays the terminal. Pin on docks the panel beside it."""
        was_open = self.split.get_show_sidebar()
        self._switching_mode = True
        try:
            self.split.set_collapsed(bool(auto_hide_enabled))
            if auto_hide_enabled:
                self.split.set_show_sidebar(False if is_initial_setup else was_open)
            else:
                visible = was_open or self.settings_manager.get_sidebar_visible()
                if is_initial_setup:
                    visible = self.settings_manager.get_sidebar_visible()
                self.split.set_show_sidebar(bool(visible))
                if (
                    self.split.get_show_sidebar()
                    and not self.settings_manager.get_sidebar_visible()
                ):
                    self.settings_manager.set_sidebar_visible(True)
        finally:
            self._switching_mode = False
        if (
            not is_initial_setup
            and self.split.get_collapsed()
            and self.split.get_show_sidebar()
        ):
            GLib.idle_add(self._focus_first_item)
        self._sync_pin_button()
        self._update_sidebar_button_icon()

    def _on_pin_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating_pin:
            return
        pinned = button.get_active()
        auto_hide = not pinned
        if self.settings_manager.get("auto_hide_sidebar", True) == auto_hide:
            self._sync_pin_button()
            return
        self.settings_manager.set("auto_hide_sidebar", auto_hide)

    def _sync_pin_button(self) -> None:
        pinned = not bool(self.settings_manager.get("auto_hide_sidebar", True))
        if self.pin_sidebar_button.get_active() != pinned:
            self._updating_pin = True
            self.pin_sidebar_button.set_active(pinned)
            self._updating_pin = False
        tooltip = (
            _("Unpin the sessions panel") if pinned else _("Pin the sessions panel")
        )
        get_tooltip_helper().add_tooltip(self.pin_sidebar_button, tooltip)
        a11y_label(self.pin_sidebar_button, tooltip)

    def _on_toggle_sidebar(self, button: Gtk.ToggleButton) -> None:
        """Show or hide the sessions panel in both pin states."""
        if self._updating_toggle:
            return
        self.split.set_show_sidebar(button.get_active())

    def _on_show_sidebar_changed(self, _split, _param) -> None:
        shown = self.split.get_show_sidebar()
        if self.toggle_sidebar_button.get_active() != shown:
            self._updating_toggle = True
            self.toggle_sidebar_button.set_active(shown)
            self._updating_toggle = False
        self._update_sidebar_button_icon()
        if self._switching_mode:
            return
        if not self.split.get_collapsed():
            if self.settings_manager.get_sidebar_visible() != shown:
                self.settings_manager.set_sidebar_visible(shown)
        if shown:
            self.update_sidebar_sizes()
            if self.split.get_collapsed():
                GLib.idle_add(self._focus_first_item)
            return
        if self.split.get_collapsed():
            self.search_entry.set_text("")
            self.session_tree.clear_search()
        self._transfer_focus_to_terminal()

    def _transfer_focus_to_terminal(self) -> None:
        """Give focus back to the active terminal after the panel closes."""
        tab_manager = self.window.tab_manager
        terminal = tab_manager.get_selected_terminal()
        if terminal is not None:
            tab_manager._schedule_terminal_focus(terminal)

    def _on_sidebar_key_pressed(self, _, keyval, _keycode, state) -> bool:
        if (
            keyval == Gdk.KEY_Escape
            and self.split.get_collapsed()
            and self.split.get_show_sidebar()
        ):
            self.split.set_show_sidebar(False)
            return Gdk.EVENT_STOP

        shortcut_string = self.settings_manager.get_shortcut("toggle-sidebar")
        if not shortcut_string:
            return Gdk.EVENT_PROPAGATE

        success, parsed_keyval, parsed_mods = Gtk.accelerator_parse(shortcut_string)
        if success:
            event_mods = state & Gtk.accelerator_get_default_mod_mask()
            event_keyval_lower = Gdk.keyval_to_lower(keyval)
            if event_keyval_lower == parsed_keyval and event_mods == parsed_mods:
                self.split.set_show_sidebar(not self.split.get_show_sidebar())
                return Gdk.EVENT_STOP

        return Gdk.EVENT_PROPAGATE

    def _on_search_changed(self, search_entry: Gtk.SearchEntry) -> None:
        search_text = search_entry.get_text().lower()
        if not search_text:
            self.session_tree.clear_search()
        else:
            self.session_tree.set_filter_text(search_text)

    def _on_search_key_pressed(self, _, keyval, *args) -> bool:
        if keyval == Gdk.KEY_Down:
            tree_widget = self.session_tree.get_widget()
            if tree_widget:
                tree_widget.grab_focus()
                # Select the first item
                if self.session_tree.filter_model.get_n_items() > 0:
                    self.session_tree.selection_model.select_item(0, True)
            return Gdk.EVENT_STOP
        elif keyval == Gdk.KEY_Up:
            tree_widget = self.session_tree.get_widget()
            if tree_widget:
                tree_widget.grab_focus()
                # Select the last item
                n_items = self.session_tree.filter_model.get_n_items()
                if n_items > 0:
                    self.session_tree.selection_model.select_item(n_items - 1, True)
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _update_sidebar_button_icon(self) -> None:
        set_button_icon(self.toggle_sidebar_button, "computer-symbolic")
        get_tooltip_helper().add_tooltip(
            self.toggle_sidebar_button, _("Sessions Panel")
        )

    def _focus_first_item(self):
        """Focus on the first item in the session tree for keyboard navigation."""
        tree_widget = self.session_tree.get_widget()
        if tree_widget:
            tree_widget.grab_focus()
            # Select the first item if nothing is selected
            if self.session_tree.selection_model.get_selection().get_size() == 0:
                if self.session_tree.filter_model.get_n_items() > 0:
                    self.session_tree.selection_model.select_item(0, True)
        return False

    def update_sidebar_sizes(self):
        """Apply the compact pixel width. The fraction property is a ratio."""
        if not self.split.get_show_sidebar():
            return
        self._set_split_width(self._preferred_sidebar_width())

    def _preferred_sidebar_width(self) -> int:
        # Same width as the overlay mode (the split view's max_sidebar_width), so
        # pinning the panel does not shrink it.
        return 340

    def _set_split_width(self, width: int) -> None:
        width = max(220, min(int(width), 340))
        total = self.split.get_width()
        if total <= width:
            return
        self.split.set_sidebar_width_fraction(width / total)

    def _apply_width_when_mapped(self) -> bool:
        self._width_tries += 1
        total = self.split.get_width()
        target = self._preferred_sidebar_width()
        if total <= target:
            return self._width_tries < 40
        current = int(round(self.split.get_sidebar_width_fraction() * total))
        if abs(current - target) > 8:
            self._set_split_width(target)
            return self._width_tries < 40
        return GLib.SOURCE_REMOVE
