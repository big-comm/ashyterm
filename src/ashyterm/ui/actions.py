# ashyterm/ui/actions.py

import os
from typing import TYPE_CHECKING, Any, List, Optional, Union

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Vte", "3.91")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Vte

from ..sessions.models import LayoutItem, SessionFolder, SessionItem
from ..utils.logger import get_logger, log_session_event
from ..utils.osc7 import parse_directory_uri
from ..utils.translation_utils import _
from ..utils.logger import log_swallowed_exception

if TYPE_CHECKING:
    from ..window import CommTerminalWindow


class WindowActions:
    """
    Handles all Gio.SimpleAction activations for the main window.
    This class isolates the action logic from the window's UI construction,
    component management, and other responsibilities.
    """

    def __init__(self, window: "CommTerminalWindow"):
        self.window = window
        self.logger = get_logger("ashyterm.ui.actions")

    def setup_actions(self) -> None:
        """Creates and registers all window-level actions."""
        actions_map = {
            "new-local-tab": self.new_local_tab,
            "close-tab": self.close_tab,
            "copy": self.copy,
            "paste": self.paste,
            "select-all": self.select_all,
            "clear-session": self.clear_session,
            "ai-assistant": self.ai_assistant,
            "configure-ai": self.configure_ai,
            "highlight-settings": self.highlight_settings,
            "ask-ai-selection": self.ask_ai_selection,
            "split-horizontal": self.split_horizontal,
            "split-vertical": self.split_vertical,
            "close-pane": self.close_pane,
            "zoom-pane": self.zoom_pane,
            "balance-panes": self.balance_panes,
            "save-output": self.save_output,
            "open-url": self.open_url,
            "copy-url": self.copy_url,
            "zoom-in": self.zoom_in,
            "zoom-out": self.zoom_out,
            "zoom-reset": self.zoom_reset,
            "connect-sftp": self.connect_sftp,
            "open-sftp-files": self.open_sftp_files,
            "edit-session": self.edit_session,
            "hide-session": self.hide_session,
            "manage-session-visibility": self.manage_session_visibility,
            "duplicate-session": self.duplicate_session,
            "rename-session": self.rename_session,
            "move-session-to-folder": self.move_session_to_folder,
            "delete-session": self.delete_selected_items,
            "edit-folder": self.edit_folder,
            "rename-folder": self.rename_folder,
            "add-session-to-folder": self.add_session_to_folder,
            "delete-folder": self.delete_selected_items,
            "cut-item": self.cut_item,
            "copy-item": self.copy_item,
            "paste-item": self.paste_item,
            "paste-item-root": self.paste_item_root,
            "add-session-root": self.add_session_root,
            "add-folder-root": self.add_folder_root,
            "toggle-sidebar": self.toggle_sidebar_action,
            "toggle-file-manager": self.toggle_file_manager,
            "toggle-search": self.toggle_search,
            "toggle-broadcast": self.toggle_broadcast,
            "show-command-manager": self.show_command_manager,
            "preferences": self.preferences,
            "shortcuts": self.shortcuts,
            "new-window": self.new_window,
            "save-layout": self.save_layout,
            "move-tab-left": self.move_tab_left,
            "move-tab-right": self.move_tab_right,
            "command-palette": self.command_palette,
            "quick-connect": self.quick_connect,
        }
        for name, callback in actions_map.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.window.add_action(action)

        restore_action = Gio.SimpleAction.new(
            "restore_layout", GLib.VariantType.new("s")
        )
        restore_action.connect("activate", self.restore_layout)
        self.window.add_action(restore_action)

        delete_action = Gio.SimpleAction.new("delete_layout", GLib.VariantType.new("s"))
        delete_action.connect("activate", self.delete_layout)
        self.window.add_action(delete_action)

        move_layout_action = Gio.SimpleAction.new(
            "move-layout-to-folder", GLib.VariantType.new("s")
        )
        move_layout_action.connect("activate", self.move_layout_to_folder)
        self.window.add_action(move_layout_action)

    def _close_sidebar_popover_if_active(self):
        """Helper to close the sidebar popover if it's active."""
        if hasattr(self.window, "sidebar_manager"):
            self.window.sidebar_manager._close_popover_if_active()

    def _hide_tooltip(self):
        """Helper to hide any visible tooltip before showing a dialog."""
        if hasattr(self.window, "ui_builder") and hasattr(
            self.window.ui_builder, "tooltip_helper"
        ):
            self.window.ui_builder.tooltip_helper.hide()

    # --- Tab and Pane Actions ---

    def new_local_tab(self, *_args: Any) -> None:
        # Inherit CWD from the active local terminal so the new tab opens there.
        working_dir = None
        active_terminal = self.window.tab_manager.get_selected_terminal()
        if active_terminal:
            terminal_id = getattr(active_terminal, "terminal_id", None)
            if terminal_id:
                info = self.window.terminal_manager.registry.get_terminal_info(
                    terminal_id
                )
                # Only use the CWD if the active terminal is a local one
                if info and info.get("type") == "local":
                    directory = parse_directory_uri(
                        active_terminal.get_current_directory_uri()
                    )
                    if directory:
                        working_dir = directory.path
                        self.logger.info(
                            f"New local tab will open in directory: {working_dir}"
                        )

        self.window.tab_manager.create_local_tab(working_directory=working_dir)

    def close_tab(self, *_args: Any) -> None:
        if self.window.tab_manager.active_tab:
            self.window.tab_manager._on_tab_close_button_clicked(
                None, self.window.tab_manager.active_tab
            )

    def split_horizontal(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            self.window.tab_manager.split_horizontal(terminal)

    def split_vertical(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            self.window.tab_manager.split_vertical(terminal)

    def close_pane(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            self.window.tab_manager.close_pane(terminal)

    def zoom_pane(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            self.window.tab_manager.pane_handler.toggle_zoom_pane(terminal)

    def balance_panes(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            self.window.tab_manager.pane_handler.balance_panes(terminal)

    def save_output(self, *_args: Any) -> None:
        terminal = self.window.tab_manager.get_selected_terminal()
        if terminal is None:
            return
        dialog = Gtk.FileDialog(
            title=_("Save Terminal Output"),
            initial_name="terminal_output.txt",
        )
        dialog.save(self.window, None, self._on_save_output_finish, terminal)

    def _on_save_output_finish(self, dialog, result, terminal):
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        if file is None:
            return
        try:
            text = self._extract_terminal_text(terminal)
            file.replace_contents(
                (text or "").encode("utf-8"),
                None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None,
            )
        except Exception as exc:
            log_swallowed_exception(exc)
            if hasattr(self.window, "toast_overlay"):
                self.window.toast_overlay.add_toast(
                    Adw.Toast(title=_("Could not save output: {}").format(exc))
                )
            return
        if hasattr(self.window, "toast_overlay"):
            self.window.toast_overlay.add_toast(
                Adw.Toast(title=_("Output saved"))
            )

    @staticmethod
    def _extract_terminal_text(terminal) -> str:
        """Read full scrollback. VTE's text API varies by version."""
        last_error: Optional[Exception] = None
        if hasattr(terminal, "get_text_format"):
            try:
                return terminal.get_text_format(Vte.Format.TEXT) or ""
            except Exception as exc:
                last_error = exc
        if hasattr(terminal, "get_text"):
            try:
                result = terminal.get_text(None, None)
                if isinstance(result, tuple):
                    return result[0] or ""
                return result or ""
            except Exception as exc:
                last_error = exc
        error = RuntimeError(_("Could not read terminal output."))
        if last_error:
            raise error from last_error
        raise error

    def move_tab_left(self, *_args: Any) -> None:
        self.window.tab_manager.move_tab_left()

    def move_tab_right(self, *_args: Any) -> None:
        self.window.tab_manager.move_tab_right()

    # --- Terminal Actions ---

    def copy(self, *_args: Any) -> None:
        self.window.tab_manager.copy_from_current_terminal()

    def paste(self, *_args: Any) -> None:
        self.window.tab_manager.paste_to_current_terminal()

    def select_all(self, *_args: Any) -> None:
        self.window.tab_manager.select_all_in_current_terminal()

    def clear_session(self, *_args: Any) -> None:
        if self.window.tab_manager.clear_current_terminal():
            self.window.toast_overlay.add_toast(
                Adw.Toast(title=_("Terminal session cleared."))
            )
        else:
            self.window.toast_overlay.add_toast(
                Adw.Toast(title=_("No active terminal to clear."))
            )

    def ai_assistant(self, *_args: Any) -> None:
        self.window._on_ai_assistant_requested()

    def configure_ai(self, *_args: Any) -> None:
        """Open the AI Assistant configuration dialog."""
        self._hide_tooltip()
        from .dialogs.ai_config_dialog import AIConfigDialog

        debug_mode = self._debug_mode_enabled()
        if debug_mode:
            self._log_modal_windows("Before AIConfigDialog")

        dialog = AIConfigDialog(self.window, self.window.settings_manager)
        dialog.connect("setting-changed", self._on_ai_setting_changed)

        if debug_mode:
            self.logger.debug("[DIALOG_DEBUG] About to present AIConfigDialog")
        dialog.present()
        if debug_mode:
            self.logger.debug("[DIALOG_DEBUG] AIConfigDialog.present() returned")

    def _debug_mode_enabled(self) -> bool:
        settings = getattr(self.window, "settings_manager", None)
        return bool(settings and settings.get("debug_mode", False))

    def _log_modal_windows(self, context: str) -> None:
        """Log all modal/transient windows for debugging."""
        modal_windows = []
        for window in Gtk.Window.list_toplevels():
            if window == self.window:
                continue
            try:
                is_modal = hasattr(window, "get_modal") and window.get_modal()
                is_visible = (
                    window.is_visible() if hasattr(window, "is_visible") else False
                )
                transient = window.get_transient_for()

                if is_modal or transient == self.window:
                    modal_windows.append(
                        {
                            "class": window.__class__.__name__,
                            "title": window.get_title()
                            if hasattr(window, "get_title")
                            else "N/A",
                            "modal": is_modal,
                            "visible": is_visible,
                        }
                    )
            except Exception as exc:
                log_swallowed_exception(exc)

        if modal_windows:
            self.logger.debug(f"[MODAL_DEBUG] {context}: {modal_windows}")
        else:
            self.logger.debug(f"[MODAL_DEBUG] {context}: No modal windows found")

    def _on_ai_setting_changed(self, dialog, key, value):
        """Handle AI setting changes from the config dialog."""
        if key == "ai_assistant_enabled":
            # Update button visibility
            self.window.ui_builder.update_ai_button_visibility()

    def highlight_settings(self, *_args: Any) -> None:
        """Open the Highlight Colors settings dialog."""
        self._hide_tooltip()
        from .dialogs.highlight_dialog import HighlightDialog

        dialog = HighlightDialog(self.window)
        dialog.present()

    def ask_ai_selection(self, *_args: Any) -> None:
        """Ask AI about the selected text in the terminal."""
        terminal = self.window.tab_manager.get_selected_terminal()
        if not terminal:
            return

        selected_text = None

        # Null-safe: Check if selection exists first
        has_selection = (
            terminal.get_has_selection()
            if hasattr(terminal, "get_has_selection")
            else False
        )

        if has_selection:
            try:
                # Import Vte to access Format enum
                import gi

                gi.require_version("Vte", "3.91")
                from gi.repository import Vte

                # Use VTE4's get_text_selected with Format.TEXT parameter
                if hasattr(terminal, "get_text_selected"):
                    selected_text = terminal.get_text_selected(Vte.Format.TEXT)
            except Exception as e:
                self.logger.debug(f"Error getting selected text: {e}")

        # Open AI panel
        self.window.ui_builder.show_ai_panel()

        # If we have selected text, set it as initial text
        if (
            selected_text
            and selected_text.strip()
            and self.window.ui_builder.ai_chat_panel
        ):
            # Format the text with a helpful prompt prefix
            initial_text = _(
                "Explain this code or command:\n\n```\n{text}\n```"
            ).format(text=selected_text.strip())
            self.window.ui_builder.ai_chat_panel.set_initial_text(initial_text)

    def open_url(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            if hasattr(terminal, "_context_menu_url"):
                url = terminal._context_menu_url
                success = self.window.terminal_manager._open_hyperlink(url)
                if success:
                    self.logger.info(f"URL opened from context menu: {url}")
                delattr(terminal, "_context_menu_url")

    def copy_url(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            if hasattr(terminal, "_context_menu_url"):
                url = terminal._context_menu_url
                Gdk.Display.get_default().get_clipboard().set(url)
                delattr(terminal, "_context_menu_url")

    def open_sftp_files(self, *_args: Any) -> None:
        """Open the remote directory of the active SSH terminal in the file manager."""
        from ..terminal.sftp_open import build_sftp_uri, launch_file_manager_for_uri

        terminal = self.window.tab_manager.get_selected_terminal()
        target = (
            self.window.terminal_manager.get_remote_file_target(terminal)
            if terminal
            else None
        )
        if target is None:
            self._toast(_("The active terminal is not connected to an SSH host."))
            return
        uri = build_sftp_uri(target)
        if launch_file_manager_for_uri(uri):
            self.logger.info(f"Opened remote files in file manager: {uri}")
            return
        self._toast(_("Could not open the file manager for {}").format(uri))

    def _toast(self, title: str) -> None:
        overlay = getattr(self.window, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast(title=title))

    def zoom_in(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            terminal.set_font_scale(terminal.get_font_scale() * 1.1)
            self.window._update_font_sizer_widget()

    def zoom_out(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            terminal.set_font_scale(terminal.get_font_scale() / 1.1)
            self.window._update_font_sizer_widget()

    def zoom_reset(self, *_args: Any) -> None:
        if terminal := self.window.tab_manager.get_selected_terminal():
            terminal.set_font_scale(1.0)
            self.window._update_font_sizer_widget()

    # --- Session Tree Actions ---

    def connect_sftp(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        selected_item = self.window.session_tree.get_selected_item()
        if isinstance(selected_item, SessionItem) and selected_item.is_ssh():
            self.window.tab_manager.create_sftp_tab(selected_item)
        else:
            self.window.toast_overlay.add_toast(
                Adw.Toast(title=_("Please select an SSH session to connect with SFTP."))
            )

    def edit_session(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionItem
        ):
            found, position = self.window.session_store.find(item)
            if found:
                self._show_session_edit_dialog(item, position)

    def manage_session_visibility(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        from .dialogs.session_visibility_dialog import SessionVisibilityDialog

        SessionVisibilityDialog(self.window).present(self.window)

    def hide_session(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        session = self.window.session_tree.get_selected_item()
        if not isinstance(session, SessionItem):
            return
        result = self.window.session_operations.set_session_hidden(session, True)
        toast = Adw.Toast(title=_("Favorito ocultado.") if result.success else result.message)
        if result.success:
            toast.set_button_label(_("Gerenciar favoritos"))
            toast.connect("button-clicked", self.manage_session_visibility)
        self.window.toast_overlay.add_toast(toast)

    def duplicate_session(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionItem
        ):
            self.window.session_operations.duplicate_session(item)
            # Tree refresh is handled automatically via AppSignals

    def rename_session(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionItem
        ):
            self._show_rename_dialog(item, True)

    def move_session_to_folder(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionItem
        ):
            from .dialogs import MoveSessionDialog

            MoveSessionDialog(
                self.window,
                item,
                self.window.folder_store,
                self.window.session_operations,
            ).present()

    def delete_selected_items(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if items := self.window.session_tree.get_selected_items():
            self._show_delete_confirmation(items)

    def edit_folder(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionFolder
        ):
            found, position = self.window.folder_store.find(item)
            if found:
                self._show_folder_edit_dialog(item, position)

    def rename_folder(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionFolder
        ):
            self._show_rename_dialog(item, False)

    def add_session_to_folder(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        if isinstance(
            item := self.window.session_tree.get_selected_item(), SessionFolder
        ):
            self._show_session_edit_dialog(
                SessionItem(name=_("New Session"), folder_path=item.path), -1
            )

    def cut_item(self, *_args: Any) -> None:
        self.window.session_tree._cut_selected_item()
        self.window.toast_overlay.add_toast(Adw.Toast(title=_("Item cut")))

    def copy_item(self, *_args: Any) -> None:
        self.window.session_tree._copy_selected_item()
        self.window.toast_overlay.add_toast(Adw.Toast(title=_("Item copied")))

    def paste_item(self, *_args: Any) -> None:
        target_path = ""
        if item := self.window.session_tree.get_selected_item():
            target_path = (
                item.path if isinstance(item, SessionFolder) else item.folder_path
            )
        self.window.session_tree._paste_item(target_path)
        self.window.toast_overlay.add_toast(Adw.Toast(title=_("Item pasted")))

    def paste_item_root(self, *_args: Any) -> None:
        self.window.session_tree._paste_item("")
        self.window.toast_overlay.add_toast(Adw.Toast(title=_("Item pasted")))

    def add_session_root(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        self._show_session_edit_dialog(SessionItem(name=_("New Session")), -1)

    def add_folder_root(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        self._show_folder_edit_dialog(SessionFolder(name=_("New Folder")), None)

    # --- Window and Application Actions ---

    def toggle_sidebar_action(self, *_args: Any) -> None:
        self.window.toggle_sidebar_button.set_active(
            not self.window.toggle_sidebar_button.get_active()
        )

    def toggle_file_manager(self, *_args: Any) -> None:
        self.window.file_manager_button.set_active(
            not self.window.file_manager_button.get_active()
        )

    def toggle_search(self, *_args: Any) -> None:
        self.window.search_button.set_active(not self.window.search_button.get_active())

    def toggle_broadcast(self, *_args: Any) -> None:
        self.window.broadcast_button.set_active(
            not self.window.broadcast_button.get_active()
        )

    def show_command_manager(self, *_args: Any) -> None:
        self._hide_tooltip()
        self.window._show_command_manager_dialog()

    def preferences(self, *_args: Any, page: str = "") -> None:
        self._hide_tooltip()
        from .dialogs import PreferencesDialog

        dialog = PreferencesDialog(self.window, self.window.settings_manager)
        dialog.connect(
            "transparency-changed",
            lambda d, v: self.window.terminal_manager.apply_settings_to_all_terminals(),
        )
        dialog.connect(
            "headerbar-transparency-changed",
            lambda d, v: self.window.terminal_manager.apply_settings_to_all_terminals(),
        )
        dialog.connect(
            "font-changed",
            lambda d, f: self.window.terminal_manager.apply_settings_to_all_terminals(),
        )
        if page:
            dialog.set_visible_page_name(page)
        GLib.idle_add(lambda: dialog.present())

    def shortcuts(self, *_args: Any) -> None:
        self._hide_tooltip()
        from .dialogs import ShortcutsDialog

        dialog = ShortcutsDialog(self.window)
        dialog.present(self.window)

    def command_palette(self, *_args: Any) -> None:
        self._hide_tooltip()
        # Toggle: close if already open
        existing = getattr(self.window, "_command_palette", None)
        if existing is not None:
            existing.close()
            self.window._command_palette = None
            return

        from .dialogs.command_palette import CommandPalette

        palette = CommandPalette(self.window)
        self.window._command_palette = palette
        palette.connect(
            "closed", lambda d: setattr(self.window, "_command_palette", None)
        )
        palette.present(self.window)

    def quick_connect(self, *_args: Any) -> None:
        self._hide_tooltip()
        from .dialogs.quick_connect_dialog import QuickConnectDialog

        dialog = QuickConnectDialog(self.window)
        dialog.present(self.window)

    def new_window(self, *_args: Any) -> None:
        if app := self.window.get_application():
            if new_window := app.create_new_window():
                new_window.present()

    def save_layout(self, *_args: Any) -> None:
        self._close_sidebar_popover_if_active()
        self.window.state_manager.save_current_layout()

    def restore_layout(self, action: Any, param: Any) -> None:
        self._close_sidebar_popover_if_active()
        layout_name = param.get_string()
        self.window.state_manager.restore_saved_layout(layout_name)

    def delete_layout(self, action: Any, param: Any) -> None:
        self._close_sidebar_popover_if_active()
        layout_name = param.get_string()
        self.window.state_manager.delete_saved_layout(layout_name)

    def move_layout_to_folder(self, action: Any, param: Any) -> None:
        self._close_sidebar_popover_if_active()
        layout_name = param.get_string()
        layout = next(
            (
                layout_item
                for layout_item in self.window.layouts
                if layout_item.name == layout_name
            ),
            None,
        )
        if layout:
            from .dialogs import MoveLayoutDialog

            MoveLayoutDialog(self.window, layout, self.window.folder_store).present()

    # --- Helper Methods for Dialogs (Moved from CommTerminalWindow) ---

    def _show_session_edit_dialog(self, session: SessionItem, position: int) -> None:
        from .dialogs import SessionEditDialog

        dialog = SessionEditDialog(
            self.window,
            session,
            self.window.session_store,
            position,
            self.window.folder_store,
            settings_manager=self.window.settings_manager,
        )
        GLib.idle_add(lambda: dialog.present())

    def _show_folder_edit_dialog(
        self, folder: Optional[SessionFolder], position: Optional[int]
    ) -> None:
        from .dialogs import FolderEditDialog

        FolderEditDialog(
            self.window,
            self.window.folder_store,
            folder,
            position,
            is_new=position is None,
        ).present()

    def _show_rename_dialog(
        self, item: Union[SessionItem, SessionFolder], is_session: bool
    ) -> None:
        item_type = _("Session") if is_session else _("Folder")
        dialog = Adw.AlertDialog(
            heading=_("Rename {type}").format(type=item_type),
            body=_('Enter new name for "{name}":').format(name=item.name),
        )
        entry = Gtk.Entry(text=item.name)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("rename", _("Rename"))
        dialog.set_default_response("rename")

        def on_response(dlg, response_id):
            if response_id == "rename":
                new_name = entry.get_text().strip()
                if new_name and new_name != item.name:
                    old_name = item.name
                    item.name = new_name
                    if is_session:
                        self.window.session_operations._save_changes()
                        log_session_event("renamed", f"{old_name} -> {new_name}")
                        # Emit signal for tree refresh
                        from ..core.signals import AppSignals

                        AppSignals.get().emit("session-updated", item.name)
                    else:
                        if isinstance(item, SessionFolder):
                            old_path = item.path
                            item.path = os.path.normpath(
                                f"{item.parent_path}/{new_name}"
                                if item.parent_path
                                else f"/{new_name}"
                            )
                            self.window.session_operations._update_child_paths(
                                old_path, item.path
                            )
                        self.window.session_operations._save_changes()
                        # Emit signal for tree refresh
                        from ..core.signals import AppSignals

                        AppSignals.get().emit("folder-updated", item.name)

        dialog.connect("response", on_response)
        dialog.present(self.window)

    def _show_delete_confirmation(
        self, items: List[Union[SessionItem, SessionFolder, LayoutItem]]
    ) -> None:
        if not items:
            return
        count = len(items)
        item = items[0]
        title, body_text = self._build_delete_text(items, count, item)

        dialog = Adw.AlertDialog(
            heading=title, body=body_text
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("delete", _("Delete"))
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dlg, response_id):
            if response_id == "delete":
                deleted_snapshots = self._execute_deletions(items)
                if deleted_snapshots and count <= 3:
                    label = (
                        _('Deleted "{name}"').format(name=items[0].name)
                        if count == 1
                        else _("Deleted {count} items").format(count=count)
                    )
                    self._show_undo_toast(label, deleted_snapshots)

        dialog.connect("response", on_response)
        dialog.present(self.window)

    def _get_item_type_name(self, item) -> str:
        """Return translated type name for a sidebar item."""
        if isinstance(item, SessionItem):
            return _("Session")
        elif isinstance(item, SessionFolder):
            return _("Folder")
        elif isinstance(item, LayoutItem):
            return _("Layout")
        return "Item"

    def _build_delete_text(self, items, count, item):
        """Build title and body text for delete confirmation dialog."""
        item_type = self._get_item_type_name(item)

        if count == 1:
            title = _("Delete {type}").format(type=item_type)
            has_children = isinstance(
                item, SessionFolder
            ) and self.window.session_operations._folder_has_children(item.path)
            if has_children:
                body_text = _(
                    'The folder "{name}" is not empty. Are you sure you want to permanently delete it and all its contents?'
                ).format(name=item.name)
            elif isinstance(item, SessionItem) and item.is_ssh():
                body_text = _('Delete "{name}" ({user}@{host}:{port})?').format(
                    name=item.name,
                    user=item.user or "root",
                    host=item.host or "?",
                    port=item.port or 22,
                )
            else:
                body_text = _('Are you sure you want to delete "{name}"?').format(
                    name=item.name
                )
        else:
            title = _("Delete Items")
            body_text = _(
                "Are you sure you want to permanently delete these {count} items?"
            ).format(count=count)
            if any(
                isinstance(it, SessionFolder)
                and self.window.session_operations._folder_has_children(it.path)
                for it in items
            ):
                body_text += "\n\n" + _(
                    "This will also delete all contents of any selected folders."
                )
        return title, body_text

    def _execute_deletions(self, items) -> list[tuple[str, Any]]:
        """Execute deletion of items and return snapshots for undo."""
        deleted_snapshots: list[tuple[str, Any]] = []
        for item_to_delete in items:
            if isinstance(item_to_delete, SessionFolder):
                self.window.session_operations.remove_folder(item_to_delete, force=True)
                deleted_snapshots.append(("folder", item_to_delete.to_dict()))
            elif isinstance(item_to_delete, SessionItem):
                self.window.session_operations.remove_session(item_to_delete)
                deleted_snapshots.append(("session", item_to_delete.to_dict()))
            elif isinstance(item_to_delete, LayoutItem):
                self.window.state_manager.delete_saved_layout(
                    item_to_delete.name, confirm=False
                )
                deleted_snapshots.append(("layout", {"name": item_to_delete.name}))
                from ..core.signals import AppSignals

                AppSignals.get().emit("request-tree-refresh")
        return deleted_snapshots

    def _show_undo_toast(self, label: str, snapshots: list[tuple[str, Any]]) -> None:
        """Show a toast with an Undo button that restores deleted items."""
        toast_overlay = getattr(self.window, "toast_overlay", None)
        if not toast_overlay:
            return

        toast = Adw.Toast(title=label, timeout=5, button_label=_("Undo"))

        def _on_undo(_toast: Adw.Toast) -> None:
            for kind, data in snapshots:
                if kind == "session":
                    restored = SessionItem.from_dict(data)
                    self.window.session_operations.add_session(restored)
                elif kind == "folder":
                    restored_folder = SessionFolder.from_dict(data)
                    self.window.session_operations.add_folder(restored_folder)

        toast.connect("button-clicked", _on_undo)
        toast_overlay.add_toast(toast)
