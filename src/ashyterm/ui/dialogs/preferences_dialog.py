# ashyterm/ui/dialogs/preferences_dialog.py

from types import MethodType
from typing import Any, Callable, cast

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, GObject, Gtk, Pango

from ...ptyd.shell import KEEP_SCREEN_SETTING
from ...settings.manager import SettingsManager
from ...settings.scrolling import SCROLL_MODES
from ...utils.logger import get_logger
from ...utils.translation_utils import _
from ...utils.accessibility import set_label as a11y_label
from ...utils.sound import (
    NOTIFICATION_SOUNDS,
    SOUND_NONE,
    play_notification_sound,
)
from .base_dialog import create_mapped_combo_row


def _weak_handler(method: MethodType, *leading: Any) -> Callable[..., Any]:
    """Callback calling `method` with `leading` first, holding its dialog weakly.

    A child widget's handler holding the dialog strongly forms a cycle through
    GObject that Python never collects, so every closed dialog stayed in memory.
    """
    # A GObject weak reference, not weakref: PyGObject drops the Python wrapper
    # of a live object and rebuilds it on demand, which kills a weakref early.
    dialog = cast(GObject.Object, method.__self__).weak_ref()
    function = method.__func__
    return lambda *args: function(dialog(), *leading, *args)


class PreferencesDialog(Adw.PreferencesWindow):
    """Enhanced preferences dialog with comprehensive settings management."""

    __gsignals__ = {
        "transparency-changed": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "headerbar-transparency-changed": (
            GObject.SignalFlags.RUN_FIRST,
            None,
            (float,),
        ),
        "font-changed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "setting-changed": (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
    }

    def __init__(self, parent_window, settings_manager: SettingsManager):
        super().__init__(
            title=_("Preferences"),
            transient_for=parent_window,
            modal=False,
            hide_on_close=False,
            default_width=900,
            default_height=680,
            search_enabled=True,
        )
        self.add_css_class("ashyterm-dialog")
        self.logger = get_logger("ashyterm.ui.dialogs.preferences")
        self.settings_manager = settings_manager

        # The settings manager holds this listener weakly, so it ends with the dialog.
        self.settings_manager.add_change_listener(self._on_external_setting_change)

        self._setup_appearance_page()
        self._setup_terminal_page()
        self._setup_profiles_page()
        self._setup_advanced_page()
        self.logger.info("Preferences dialog initialized")

    def _on_external_setting_change(self, key: str, _old_value, new_value) -> None:
        """Handle settings changes from external sources."""
        if key == "font" and hasattr(self, "font_button"):
            self.font_button.set_label(str(new_value))

    def _create_switch_row(
        self,
        title: str,
        subtitle: str,
        setting_key: str,
        default_value: bool = False,
    ) -> Adw.SwitchRow:
        """Create a standard switch row bound to a setting.

        Args:
            title: Row title
            subtitle: Row subtitle/description
            setting_key: Settings key to bind to
            default_value: Default value if setting not found

        Returns:
            Configured Adw.SwitchRow
        """
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.set_active(self.settings_manager.get(setting_key, default_value))
        row.connect(
            "notify::active",
            _weak_handler(self._on_switch_row_changed, setting_key),
        )
        return row

    def _setup_appearance_page(self) -> None:
        page = Adw.PreferencesPage(
            name="appearance",
            title=_("Appearance"),
            icon_name="preferences-desktop-display-symbolic",
        )
        self.add(page)

        font_group = Adw.PreferencesGroup()
        page.add(font_group)

        font_row = Adw.ActionRow(
            title=_("Terminal Font"),
        )
        # Use a standard button instead of FontButton for better stability
        self.font_button = Gtk.Button()
        self.font_button.set_valign(Gtk.Align.CENTER)
        a11y_label(self.font_button, _("Select terminal font"))
        current_font = self.settings_manager.get("font", "Monospace 10")
        self.font_button.set_label(current_font)
        self.font_button.connect("clicked", _weak_handler(self._on_select_font_clicked))

        font_row.add_suffix(self.font_button)
        font_row.set_activatable_widget(self.font_button)
        font_group.add(font_row)

        self.spacing_spin = Adw.SpinRow.new_with_range(0.8, 2.0, 0.05)
        self.spacing_spin.set_title(_("Line Spacing"))
        self.spacing_spin.set_value(self.settings_manager.get("line_spacing", 1.0))
        self.spacing_spin.connect(
            "notify::value", _weak_handler(self._on_line_spacing_changed)
        )
        font_group.add(self.spacing_spin)

        misc_group = Adw.PreferencesGroup()
        page.add(misc_group)

        transparency_row = Adw.ActionRow(
            title=_("Terminal Transparency"),
        )
        self.transparency_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self.transparency_scale.set_value(self.settings_manager.get("transparency", 0))
        self.transparency_scale.set_draw_value(True)
        self.transparency_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.transparency_scale.set_hexpand(True)
        a11y_label(self.transparency_scale, _("Terminal Transparency"))
        self.transparency_scale.connect(
            "value-changed", _weak_handler(self._on_transparency_changed)
        )
        transparency_row.add_suffix(self.transparency_scale)
        transparency_row.set_activatable_widget(self.transparency_scale)
        misc_group.add(transparency_row)

        headerbar_transparency_row = Adw.ActionRow(
            title=_("Headerbar Transparency"),
        )
        self.headerbar_transparency_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self.headerbar_transparency_scale.set_value(
            self.settings_manager.get("headerbar_transparency", 0)
        )
        self.headerbar_transparency_scale.set_draw_value(True)
        self.headerbar_transparency_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.headerbar_transparency_scale.set_hexpand(True)
        a11y_label(self.headerbar_transparency_scale, _("Headerbar Transparency"))
        self.headerbar_transparency_scale.connect(
            "value-changed", _weak_handler(self._on_headerbar_transparency_changed)
        )
        headerbar_transparency_row.add_suffix(self.headerbar_transparency_scale)
        headerbar_transparency_row.set_activatable_widget(
            self.headerbar_transparency_scale
        )
        misc_group.add(headerbar_transparency_row)

        bold_bright_row = self._create_switch_row(
            _("Use Bright Colors for Bold Text"),
            "",
            "bold_is_bright",
            default_value=True,
        )
        misc_group.add(bold_bright_row)

        auto_hide_sidebar_row = Adw.SwitchRow(
            title=_("Auto-Hide Sessions Panel"),
            subtitle=_("Hide panel when activating sessions"),
        )
        auto_hide_sidebar_row.set_active(
            self.settings_manager.get("auto_hide_sidebar", False)
        )
        auto_hide_sidebar_row.connect(
            "notify::active",
            _weak_handler(self._on_switch_row_changed, "auto_hide_sidebar"),
        )
        misc_group.add(auto_hide_sidebar_row)

        text_blink_row = Adw.ComboRow(
            title=_("Blinking Text"),
        )
        text_blink_row.set_model(Gtk.StringList.new([_("When focused"), _("Always")]))
        text_blink_row.set_selected(self.settings_manager.get("text_blink_mode", 0))
        text_blink_row.connect(
            "notify::selected", _weak_handler(self._on_text_blink_mode_changed)
        )
        misc_group.add(text_blink_row)

        tab_alignment_row = Adw.ComboRow(
            title=_("Tab Alignment"),
        )
        tab_alignment_row.set_model(Gtk.StringList.new([_("Left"), _("Center")]))
        current_alignment = self.settings_manager.get("tab_alignment", "center")
        selected_index = 0 if current_alignment == "left" else 1
        tab_alignment_row.set_selected(selected_index)
        tab_alignment_row.connect(
            "notify::selected", _weak_handler(self._on_tab_alignment_changed)
        )
        misc_group.add(tab_alignment_row)

        # Icon Theme Strategy - Performance optimization for GTK4 startup
        icon_theme_row = Adw.ComboRow(
            title=_("Icon Theme"),
        )
        icon_theme_row.set_model(
            Gtk.StringList.new([_("Ashy Icons (Bundled)"), _("System Icons")])
        )
        current_strategy = self.settings_manager.get("icon_theme_strategy", "ashy")
        icon_strategy_index = 0 if current_strategy == "ashy" else 1
        icon_theme_row.set_selected(icon_strategy_index)
        icon_theme_row.connect(
            "notify::selected", _weak_handler(self._on_icon_theme_changed)
        )
        misc_group.add(icon_theme_row)

        # Headerbar buttons behavior when maximized
        # (for KDE Plasma Active Window Control / Borderless Maximized Windows)
        headerbar_buttons_row = Adw.ComboRow(
            title=_("Window Buttons When Maximized"),
            subtitle=_("For KDE Plasma panel integration"),
        )
        headerbar_buttons_row.set_model(
            Gtk.StringList.new(
                [
                    _("Auto-detect"),
                    _("Always hide"),
                    _("Never hide"),
                ]
            )
        )
        current_btn_setting = self.settings_manager.get(
            "hide_headerbar_buttons_when_maximized", "auto"
        )
        btn_setting_map = {"auto": 0, "always": 1, "never": 2}
        headerbar_buttons_row.set_selected(btn_setting_map.get(current_btn_setting, 0))
        headerbar_buttons_row.connect(
            "notify::selected", _weak_handler(self._on_headerbar_buttons_mode_changed)
        )
        misc_group.add(headerbar_buttons_row)

    def _setup_terminal_page(self) -> None:
        page = Adw.PreferencesPage(
            name="terminal",
            title=_("Terminal"),
            icon_name="utilities-terminal-symbolic",
        )
        self.add(page)

        # Behavior group at the top of Terminal page
        behavior_group = Adw.PreferencesGroup()
        page.add(behavior_group)

        # Launch Behavior setting
        instance_behavior_row = create_mapped_combo_row(
            title=_("Launch Behavior"),
            value_map=["new_tab", "new_window", "focus_existing"],
            display_strings=[
                _("Open a new tab"),
                _("Open a new window"),
                _("Focus existing window"),
            ],
            current_value=self.settings_manager.get("new_instance_behavior", "new_tab"),
            on_change=_weak_handler(self._on_setting_changed, "new_instance_behavior"),
            subtitle=_("Action when the application is launched while already open"),
        )
        behavior_group.add(instance_behavior_row)

        cursor_group = Adw.PreferencesGroup()
        page.add(cursor_group)

        cursor_shape_row = Adw.ComboRow(
            title=_("Cursor Shape"),
        )
        cursor_shape_row.set_model(
            Gtk.StringList.new([_("Block"), _("I-Beam"), _("Underline")])
        )
        cursor_shape_row.set_selected(self.settings_manager.get("cursor_shape", 0))
        cursor_shape_row.connect(
            "notify::selected", _weak_handler(self._on_cursor_shape_changed)
        )
        cursor_group.add(cursor_shape_row)

        cursor_blink_row = Adw.ComboRow(
            title=_("Cursor Blinking"),
        )
        cursor_blink_row.set_model(
            Gtk.StringList.new([_("Follow System"), _("On"), _("Off")])
        )
        cursor_blink_row.set_selected(self.settings_manager.get("cursor_blink", 0))
        cursor_blink_row.connect(
            "notify::selected", _weak_handler(self._on_cursor_blink_changed)
        )
        cursor_group.add(cursor_blink_row)

        scrolling_group = Adw.PreferencesGroup()
        page.add(scrolling_group)

        scroll_mode_row = Adw.ComboRow(title=_("Scroll Mode"))
        scroll_mode_row.set_model(
            Gtk.StringList.new([_("Automatic"), _("Custom"), _("System")])
        )
        current_scroll_mode = self.settings_manager.get(
            "terminal_scroll_mode", "automatic"
        )
        selected_scroll_mode = (
            SCROLL_MODES.index(current_scroll_mode)
            if current_scroll_mode in SCROLL_MODES
            else 0
        )
        scroll_mode_row.set_selected(selected_scroll_mode)
        scroll_mode_row.connect(
            "notify::selected", _weak_handler(self._on_terminal_scroll_mode_changed)
        )
        scrolling_group.add(scroll_mode_row)

        scrollback_spin = Adw.SpinRow.new_with_range(0, 100000, 1000)
        scrollback_spin.set_title(_("History Limit"))
        scrollback_spin.set_subtitle(_("0 for unlimited"))
        scrollback_spin.set_value(self.settings_manager.get("scrollback_lines", 10000))
        scrollback_spin.connect(
            "notify::value", _weak_handler(self._on_scrollback_changed)
        )
        scrolling_group.add(scrollback_spin)

        mouse_scroll_spin = Adw.SpinRow.new_with_range(1, 500, 1)
        mouse_scroll_spin.set_title(_("Mouse Scroll Sensitivity"))
        mouse_scroll_spin.set_subtitle(_("Lower is slower"))
        mouse_scroll_spin.set_value(
            self.settings_manager.get("mouse_scroll_sensitivity", 30.0)
        )
        mouse_scroll_spin.connect(
            "notify::value", _weak_handler(self._on_mouse_scroll_sensitivity_changed)
        )
        scrolling_group.add(mouse_scroll_spin)

        touchpad_scroll_spin = Adw.SpinRow.new_with_range(1, 500, 1)
        touchpad_scroll_spin.set_title(_("Touchpad Scroll Sensitivity"))
        touchpad_scroll_spin.set_subtitle(_("Lower is slower"))
        touchpad_scroll_spin.set_value(
            self.settings_manager.get("touchpad_scroll_sensitivity", 50.0)
        )
        touchpad_scroll_spin.connect(
            "notify::value", _weak_handler(self._on_touchpad_scroll_sensitivity_changed)
        )
        scrolling_group.add(touchpad_scroll_spin)

        scroll_on_insert_row = self._create_switch_row(
            _("Scroll on Paste"),
            "",
            "scroll_on_insert",
            default_value=True,
        )
        scrolling_group.add(scroll_on_insert_row)

        copy_on_select_row = self._create_switch_row(
            _("Copy on Selection"),
            _("Auto-copy selected text to the clipboard"),
            "copy_on_select",
            default_value=False,
        )
        scrolling_group.add(copy_on_select_row)

        osc52_row = self._create_switch_row(
            _("Allow OSC 52 Clipboard Copy"),
            _(
                "Let local and remote terminal apps write to the clipboard; "
                "reopen tabs after enabling"
            ),
            "osc52_clipboard_enabled",
            default_value=True,
        )
        scrolling_group.add(osc52_row)

        paste_warning_row = self._create_switch_row(
            _("Warn Before Risky Paste"),
            _(
                "Confirm when the clipboard has multiple lines or "
                "risky commands (sudo, curl | sh, rm -rf…)"
            ),
            "paste_warning_enabled",
            default_value=True,
        )
        scrolling_group.add(paste_warning_row)

        kinetic_spin = Adw.SpinRow.new_with_range(0, 100, 5)
        kinetic_spin.set_title(_("Kinetic Scrolling"))
        kinetic_spin.set_subtitle(_("Touchpad momentum intensity (0 = off)"))
        kinetic_raw = self.settings_manager.get("kinetic_scrolling", 50)
        if isinstance(kinetic_raw, bool):
            kinetic_raw = 50 if kinetic_raw else 0
        kinetic_spin.set_value(int(kinetic_raw))
        kinetic_spin.connect(
            "notify::value", _weak_handler(self._on_kinetic_scrolling_changed)
        )
        scrolling_group.add(kinetic_spin)

        # Notifications group
        notifications_group = Adw.PreferencesGroup(title=_("Notifications"))
        page.add(notifications_group)

        cmd_notify_spin = Adw.SpinRow.new_with_range(0, 600, 5)
        cmd_notify_spin.set_title(_("Long Command Notification"))
        cmd_notify_spin.set_subtitle(
            _(
                "Notify when a background command takes longer than this (seconds, 0 = off)"
            )
        )
        cmd_notify_spin.set_value(
            self.settings_manager.get("long_command_threshold", 30)
        )
        cmd_notify_spin.connect(
            "notify::value", _weak_handler(self._on_long_cmd_threshold_changed)
        )
        notifications_group.add(cmd_notify_spin)

        self._add_tab_attention_rows(notifications_group)

        shell_group = Adw.PreferencesGroup()
        page.add(shell_group)
        self._setup_shell_group(shell_group)

    def _add_tab_attention_rows(self, group: Adw.PreferencesGroup) -> None:
        """Sound + color for the background-tab attention flash."""
        sound_values = [SOUND_NONE, *NOTIFICATION_SOUNDS]
        # Keyed by the bundled file name; unknown names degrade to a title-cased
        # label so adding a sound never leaves the row blank.
        sound_labels = {
            "pop": _("Pop"),
            "blip": _("Blip"),
            "double": _("Double Beep"),
            "pluck": _("Pluck"),
            "rise": _("Rising"),
            "settle": _("Falling"),
            "success": _("Success"),
            "chime": _("Chime"),
            "bell": _("Bell"),
            "soft": _("Soft Bell"),
        }
        displays = [_("None")] + [
            sound_labels.get(name, name.title()) for name in NOTIFICATION_SOUNDS
        ]

        self._attention_sound_row = create_mapped_combo_row(
            _("Tab Notification Sound"),
            sound_values,
            displays,
            self.settings_manager.get("tab_attention_sound", SOUND_NONE),
            _weak_handler(self._on_setting_changed, "tab_attention_sound"),
            subtitle=_("Plays when a background tab finishes a task"),
        )
        preview_button = Gtk.Button(
            icon_name="media-playback-start-symbolic", valign=Gtk.Align.CENTER
        )
        preview_button.add_css_class("flat")
        a11y_label(preview_button, _("Test sound"))
        preview_button.connect("clicked", _weak_handler(self._on_test_attention_sound))
        self._attention_sound_row.add_suffix(preview_button)
        group.add(self._attention_sound_row)

        color_row = Adw.ActionRow(
            title=_("Tab Notification Color"),
            subtitle=_("Unset follows the theme's warning color"),
        )
        self._attention_color_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self._attention_color_button.add_css_class("flat")
        a11y_label(self._attention_color_button, _("Choose color"))
        self._attention_color_button.connect(
            "clicked", _weak_handler(self._on_pick_attention_color)
        )
        self._update_attention_color_button()
        color_row.add_suffix(self._attention_color_button)

        reset_button = Gtk.Button(
            icon_name="edit-clear-symbolic", valign=Gtk.Align.CENTER
        )
        reset_button.add_css_class("flat")
        a11y_label(reset_button, _("Use theme color"))
        reset_button.connect("clicked", _weak_handler(self._on_reset_attention_color))
        color_row.add_suffix(reset_button)
        group.add(color_row)

    def _update_attention_color_button(self) -> None:
        """Show the chosen color as a swatch, or a hint when following the theme."""
        color = self.settings_manager.get("tab_attention_color", "")
        if not color:
            self._attention_color_button.set_label(_("Theme"))
            return

        swatch = Gtk.Box()
        swatch.set_size_request(24, 24)
        swatch.add_css_class("circular")
        provider = Gtk.CssProvider()
        provider.load_from_string(
            f"box {{ background: {color}; border-radius: 12px; }}"
        )
        swatch.get_style_context().add_provider(
            provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )
        self._attention_color_button.set_child(swatch)

    def _on_test_attention_sound(self, _button) -> None:
        """Play whatever sound is currently selected in the row."""
        play_notification_sound(
            self.settings_manager.get("tab_attention_sound", SOUND_NONE)
        )

    def _on_pick_attention_color(self, _button) -> None:
        dialog = Gtk.ColorDialog(title=_("Tab Notification Color"))
        dialog.choose_rgba(self.get_root(), None, None, self._on_attention_color_chosen)

    def _on_attention_color_chosen(self, dialog, result) -> None:
        try:
            color = dialog.choose_rgba_finish(result)
        except GLib.Error:
            return
        color_str = (
            f"rgba({int(color.red * 255)},{int(color.green * 255)},"
            f"{int(color.blue * 255)},{color.alpha:.2f})"
        )
        self._on_setting_changed("tab_attention_color", color_str)
        self._update_attention_color_button()

    def _on_reset_attention_color(self, _button) -> None:
        self._on_setting_changed("tab_attention_color", "")
        self._update_attention_color_button()

    def _setup_shell_group(self, shell_group: Adw.PreferencesGroup) -> None:

        login_shell_row = self._create_switch_row(
            _("Run Command as a Login Shell"),
            "",
            "use_login_shell",
            default_value=False,
        )
        shell_group.add(login_shell_row)

        bell_row = self._create_switch_row(
            _("Audible Bell"),
            "",
            "bell_sound",
            default_value=False,
        )
        shell_group.add(bell_row)

    def _setup_profiles_page(self) -> None:
        page = Adw.PreferencesPage(
            name="profiles",
            title=_("Profiles & Data"),
            icon_name="folder-saved-search-symbolic",
        )
        self.add(page)

        startup_group = Adw.PreferencesGroup()
        page.add(startup_group)

        # Closing Behavior when multiple tabs are open
        close_policy_row = create_mapped_combo_row(
            title=_("Closing Behavior"),
            value_map=["ask", "save_and_close", "just_close"],
            display_strings=[
                _("Ask what to do"),
                _("Save tabs and close"),
                _("Just close without asking"),
            ],
            current_value=self.settings_manager.get(
                "close_multiple_tabs_policy", "ask"
            ),
            on_change=_weak_handler(
                self._on_setting_changed, "close_multiple_tabs_policy"
            ),
            subtitle=_("Behavior when closing with multiple tabs open"),
        )
        startup_group.add(close_policy_row)

        restore_tabs_row = self._create_switch_row(
            _("Restore Tabs After an Unexpected Shutdown"),
            _("Reopen tabs, splits and windows after a crash or power loss"),
            "restore_tabs_after_crash",
            default_value=True,
        )
        startup_group.add(restore_tabs_row)
        keep_screen_row = self._create_switch_row(
            _("Keep Screen Contents After a Restart"),
            _(
                "Restored tabs show what they displayed and coding agents reopen "
                "their conversation; the text is saved on disk, readable only by you"
            ),
            KEEP_SCREEN_SETTING,
            default_value=True,
        )
        restore_tabs_row.bind_property(
            "active", keep_screen_row, "sensitive", GObject.BindingFlags.SYNC_CREATE
        )
        startup_group.add(keep_screen_row)

        backup_group = Adw.PreferencesGroup()
        page.add(backup_group)

        backup_now_row = Adw.ActionRow(
            title=_("Create Backup"),
            subtitle=_("Encrypted backup of sessions and settings"),
        )
        backup_now_button = Gtk.Button(label=_("Create Backup..."))
        backup_now_button.set_valign(Gtk.Align.CENTER)
        backup_now_button.connect("clicked", _weak_handler(self._on_backup_now_clicked))
        backup_now_row.add_suffix(backup_now_button)
        backup_now_row.set_activatable_widget(backup_now_button)
        backup_group.add(backup_now_row)

        restore_row = Adw.ActionRow(
            title=_("Restore from Backup"),
        )
        restore_button = Gtk.Button(label=_("Restore..."))
        restore_button.set_valign(Gtk.Align.CENTER)
        restore_button.connect(
            "clicked", _weak_handler(self._on_restore_backup_clicked)
        )
        restore_row.add_suffix(restore_button)
        restore_row.set_activatable_widget(restore_button)
        backup_group.add(restore_row)

        remote_edit_group = Adw.PreferencesGroup()
        page.add(remote_edit_group)

        use_tmp_dir_row = self._create_switch_row(
            _("Use System Temporary Directory"),
            _("Use /tmp for remote editing files"),
            "use_system_tmp_for_edit",
            default_value=False,
        )
        remote_edit_group.add(use_tmp_dir_row)

        clear_on_exit_row = self._create_switch_row(
            _("Clear Remote Edit Files on Exit"),
            "",
            "clear_remote_edit_files_on_exit",
            default_value=False,
        )
        remote_edit_group.add(clear_on_exit_row)

        ssh_group = Adw.PreferencesGroup()
        page.add(ssh_group)

        persist_spin = Adw.SpinRow.new_with_range(0, 3600, 60)
        persist_spin.set_title(_("Keep Connection Active"))
        persist_spin.set_subtitle(_("Seconds to keep connections alive (0 to disable)"))
        persist_spin.set_value(
            self.settings_manager.get("ssh_control_persist_duration", 600)
        )
        persist_spin.connect(
            "notify::value", _weak_handler(self._on_ssh_persist_changed)
        )
        ssh_group.add(persist_spin)

        rsync_compression_row = create_mapped_combo_row(
            title=_("Rsync Compression"),
            value_map=["auto", "always", "never"],
            display_strings=[
                _("Auto (skip media/archive files)"),
                _("Always"),
                _("Never"),
            ],
            current_value=self.settings_manager.get(
                "file_transfer_rsync_compression", "auto"
            ),
            on_change=_weak_handler(
                self._on_setting_changed, "file_transfer_rsync_compression"
            ),
            subtitle=_("Disable compression for already-compressed downloads"),
        )
        ssh_group.add(rsync_compression_row)

        accelerated_downloads_row = self._create_switch_row(
            _("Accelerated SFTP Downloads"),
            _("Use parallel AsyncSSH reads for large single-file downloads"),
            "file_transfer_accelerated_downloads",
            default_value=True,
        )
        ssh_group.add(accelerated_downloads_row)

        parallel_requests_spin = Adw.SpinRow.new_with_range(2, 10, 1)
        parallel_requests_spin.set_title(_("Parallel Download Requests"))
        parallel_requests_spin.set_subtitle(_("Concurrent range reads per file"))
        parallel_requests_spin.set_value(
            self.settings_manager.get("file_transfer_parallel_requests", 6)
        )
        parallel_requests_spin.connect(
            "notify::value",
            _weak_handler(self._on_int_row_changed, "file_transfer_parallel_requests"),
        )
        ssh_group.add(parallel_requests_spin)

        acceleration_threshold_spin = Adw.SpinRow.new_with_range(0, 4096, 16)
        acceleration_threshold_spin.set_title(_("Acceleration Threshold"))
        acceleration_threshold_spin.set_subtitle(_("Minimum file size in MB"))
        acceleration_threshold_spin.set_value(
            self.settings_manager.get("file_transfer_accelerated_min_size_mb", 64)
        )
        acceleration_threshold_spin.connect(
            "notify::value",
            _weak_handler(
                self._on_int_row_changed, "file_transfer_accelerated_min_size_mb"
            ),
        )
        ssh_group.add(acceleration_threshold_spin)

    def _setup_advanced_page(self) -> None:
        advanced_page = Adw.PreferencesPage(
            name="advanced", title=_("Advanced"), icon_name="preferences-other-symbolic"
        )
        self.add(advanced_page)

        features_group = Adw.PreferencesGroup()
        advanced_page.add(features_group)

        bidi_row = self._create_switch_row(
            _("Bidirectional Text Support"),
            _("For Arabic and Hebrew (affects performance)"),
            "bidi_enabled",
            default_value=False,
        )
        features_group.add(bidi_row)

        shaping_row = self._create_switch_row(
            _("Enable Arabic Text Shaping"),
            _("Render ligatures for Arabic script"),
            "enable_shaping",
            default_value=False,
        )
        features_group.add(shaping_row)

        sixel_row = self._create_switch_row(
            _("SIXEL Graphics Support"),
            _("Display SIXEL images (experimental)"),
            "sixel_enabled",
            default_value=True,
        )
        features_group.add(sixel_row)

        compatibility_group = Adw.PreferencesGroup()
        advanced_page.add(compatibility_group)

        backspace_row = Adw.ComboRow(
            title=_("Backspace Key"),
        )
        backspace_row.set_model(
            Gtk.StringList.new(
                [
                    _("Automatic"),
                    _("ASCII BACKSPACE (^H)"),
                    _("ASCII DELETE"),
                    _("Escape Sequence"),
                ]
            )
        )
        backspace_row.set_selected(self.settings_manager.get("backspace_binding", 0))
        backspace_row.connect(
            "notify::selected", _weak_handler(self._on_backspace_binding_changed)
        )
        compatibility_group.add(backspace_row)

        delete_row = Adw.ComboRow(
            title=_("Delete Key"),
        )
        delete_row.set_model(
            Gtk.StringList.new(
                [
                    _("Automatic"),
                    _("ASCII DELETE"),
                    _("Escape Sequence"),
                ]
            )
        )
        delete_row.set_selected(self.settings_manager.get("delete_binding", 0))
        delete_row.connect(
            "notify::selected", _weak_handler(self._on_delete_binding_changed)
        )
        compatibility_group.add(delete_row)

        cjk_width_row = Adw.ComboRow(
            title=_("Ambiguous-width Characters"),
        )
        cjk_width_row.set_model(
            Gtk.StringList.new([_("Narrow (single-cell)"), _("Wide (double-cell)")])
        )
        cjk_width_row.set_selected(
            self.settings_manager.get("cjk_ambiguous_width", 1) - 1
        )
        cjk_width_row.connect(
            "notify::selected", _weak_handler(self._on_cjk_width_changed)
        )
        compatibility_group.add(cjk_width_row)

        selection_group = Adw.PreferencesGroup()
        advanced_page.add(selection_group)

        word_chars_row = Adw.EntryRow(
            title=_("Word Characters"),
        )
        word_chars_row.set_text(
            self.settings_manager.get("word_char_exceptions", "-_.:/~")
        )
        word_chars_row.connect("changed", _weak_handler(self._on_word_chars_changed))
        selection_group.add(word_chars_row)

        log_group = Adw.PreferencesGroup()
        advanced_page.add(log_group)

        log_to_file_row = self._create_switch_row(
            _("Save Logs to File"),
            "",
            "log_to_file",
            default_value=False,
        )
        log_group.add(log_to_file_row)

        log_level_row = Adw.ComboRow(
            title=_("Console Log Level"),
        )
        log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        log_level_row.set_model(Gtk.StringList.new(log_levels))
        current_level = self.settings_manager.get("console_log_level", "ERROR")
        try:
            selected_index = log_levels.index(current_level.upper())
        except ValueError:
            selected_index = 3
        log_level_row.set_selected(selected_index)
        log_level_row.connect(
            "notify::selected", _weak_handler(self._on_log_level_changed)
        )
        log_group.add(log_level_row)

        reset_group = Adw.PreferencesGroup()
        advanced_page.add(reset_group)
        reset_row = Adw.ActionRow(
            title=_("Reset All Settings"),
        )
        reset_button = Gtk.Button(label=_("Reset"), css_classes=["destructive-action"])
        reset_button.set_valign(Gtk.Align.CENTER)
        reset_button.connect("clicked", _weak_handler(self._on_reset_settings_clicked))
        reset_row.add_suffix(reset_button)
        reset_row.set_activatable_widget(reset_button)
        reset_group.add(reset_row)

    def _on_select_font_clicked(self, button: Gtk.Button) -> None:
        """Open a font chooser using the modern Async API (GTK 4.10+)."""
        current_font_desc = Pango.FontDescription.from_string(
            self.settings_manager.get("font", "Monospace 10")
        )

        font_dialog = Gtk.FontDialog(
            title=_("Select Font"),
            modal=True,
        )
        # Filter is not directly supported in the same way on FontDialog
        # but the native portal usually handles system fonts well.
        # We pass the current font description
        font_dialog.choose_font(
            self,
            current_font_desc,
            None,
            self._on_font_chosen,
        )

    def _on_font_chosen(self, source_object, result) -> None:
        """Handle async font selection result."""
        try:
            font_desc = source_object.choose_font_finish(result)
            if font_desc:
                font_string = font_desc.to_string()
                self.logger.info(f"Font selected: {font_string}")

                # Apply the setting
                self.settings_manager.set("font", font_string)

                # Update UI
                if hasattr(self, "font_button"):
                    self.font_button.set_label(font_string)

                self.emit("font-changed", font_string)

        except GLib.Error as e:
            # User likely cancelled the dialog
            self.logger.debug(f"Font selection cancelled or failed: {e}")
        except Exception as e:
            self.logger.error(f"Unexpected error in font selection: {e}")

    @staticmethod
    def _font_filter_func(family, _face):
        """Filter function to show only monospace fonts."""
        return family.is_monospace()

    def _on_line_spacing_changed(self, spin_row, _pspec) -> None:
        value = spin_row.get_value()
        self._on_setting_changed("line_spacing", value)

    def _on_transparency_changed(self, scale) -> None:
        value = scale.get_value()
        self.settings_manager.set("transparency", value)
        self.emit("transparency-changed", value)

    def _on_headerbar_transparency_changed(self, scale) -> None:
        value = scale.get_value()
        self.settings_manager.set("headerbar_transparency", value)
        self.emit("headerbar-transparency-changed", value)

    def _on_backup_now_clicked(self, button):
        app = self.get_transient_for().get_application()
        if app and hasattr(app, "backup_handler"):
            app.backup_handler.start_backup_flow(self)

    def _on_restore_backup_clicked(self, button):
        app = self.get_transient_for().get_application()
        if app and hasattr(app, "backup_handler"):
            app.backup_handler.start_restore_flow(self)

    def _on_log_level_changed(self, combo_row, _param):
        selected_item = combo_row.get_selected_item()
        if selected_item:
            level_str = selected_item.get_string()
            self._on_setting_changed("console_log_level", level_str)

    def _on_scrollback_changed(self, spin_row, _pspec) -> None:
        value = int(spin_row.get_value())
        self._on_setting_changed("scrollback_lines", value)

    def _on_terminal_scroll_mode_changed(self, combo_row, _param) -> None:
        selected = combo_row.get_selected()
        if 0 <= selected < len(SCROLL_MODES):
            self._on_setting_changed("terminal_scroll_mode", SCROLL_MODES[selected])

    def _on_mouse_scroll_sensitivity_changed(self, spin_row, _pspec) -> None:
        value = spin_row.get_value()
        self._on_setting_changed("mouse_scroll_sensitivity", value)

    def _on_touchpad_scroll_sensitivity_changed(self, spin_row, _pspec) -> None:
        value = spin_row.get_value()
        self._on_setting_changed("touchpad_scroll_sensitivity", value)

    def _on_kinetic_scrolling_changed(self, spin_row, _pspec) -> None:
        value = int(spin_row.get_value())
        self._on_setting_changed("kinetic_scrolling", value)

    def _on_long_cmd_threshold_changed(self, spin_row, _pspec) -> None:
        value = int(spin_row.get_value())
        self._on_setting_changed("long_command_threshold", value)

    def _on_cursor_shape_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        self._on_setting_changed("cursor_shape", index)

    def _on_cursor_blink_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        self._on_setting_changed("cursor_blink", index)

    def _on_text_blink_mode_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        self._on_setting_changed("text_blink_mode", index)

    def _on_tab_alignment_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        alignment = "left" if index == 0 else "center"
        self._on_setting_changed("tab_alignment", alignment)

    def _on_icon_theme_changed(self, combo_row, _param) -> None:
        """Handle icon theme strategy change.

        Note: This change requires application restart to take full effect
        since icon paths are configured at startup for performance.
        """
        index = combo_row.get_selected()
        strategy = "ashy" if index == 0 else "system"
        self._on_setting_changed("icon_theme_strategy", strategy)
        # Show restart notice
        self._show_restart_required_dialog(
            _("Icon Theme Changed"),
            _(
                "The icon theme change will take effect after restarting the application."
            ),
        )

    def _on_headerbar_buttons_mode_changed(self, combo_row, _param) -> None:
        """Handle window buttons visibility mode change for maximized windows."""
        index = combo_row.get_selected()
        mode_map = {0: "auto", 1: "always", 2: "never"}
        mode = mode_map.get(index, "auto")
        self._on_setting_changed("hide_headerbar_buttons_when_maximized", mode)

    def _show_restart_required_dialog(self, title: str, message: str) -> None:
        """Show a dialog informing the user that a restart is required."""
        dialog = Adw.AlertDialog(
            heading=title,
            body=message,
        )
        dialog.add_response("ok", _("OK"))
        dialog.set_default_response("ok")
        dialog.present(self)

    def _on_word_chars_changed(self, entry_row):
        text = entry_row.get_text()
        self._on_setting_changed("word_char_exceptions", text)

    def _on_cjk_width_changed(self, combo_row, _param) -> None:
        value = combo_row.get_selected() + 1  # 0 -> 1 (Narrow), 1 -> 2 (Wide)
        self._on_setting_changed("cjk_ambiguous_width", value)

    def _on_backspace_binding_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        self._on_setting_changed("backspace_binding", index)

    def _on_delete_binding_changed(self, combo_row, _param) -> None:
        index = combo_row.get_selected()
        self._on_setting_changed("delete_binding", index)

    def _on_ssh_persist_changed(self, spin_row, _pspec) -> None:
        value = int(spin_row.get_value())
        self._on_setting_changed("ssh_control_persist_duration", value)

    def _on_setting_changed(self, key: str, value) -> None:
        self.settings_manager.set(key, value)
        self.emit("setting-changed", key, value)

    def _on_switch_row_changed(self, key: str, row: Adw.SwitchRow, _pspec) -> None:
        self._on_setting_changed(key, row.get_active())

    def _on_int_row_changed(self, key: str, row: Adw.SpinRow, _pspec) -> None:
        self._on_setting_changed(key, int(row.get_value()))

    def _on_reset_settings_clicked(self, button) -> None:
        dialog = Adw.AlertDialog(
            heading=_("Reset All Settings"),
            body=_(
                "Are you sure you want to reset all settings to their default values? This action cannot be undone."
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("reset", _("Reset All Settings"))
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dlg, response_id):
            if response_id == "reset":
                try:
                    self.settings_manager.reset_to_defaults()
                    success_dialog = Adw.AlertDialog(
                        heading=_("Settings Reset"),
                        body=_(
                            "All settings have been reset to their default values. Please restart the application for all changes to take effect."
                        ),
                    )
                    success_dialog.add_response("ok", _("OK"))
                    success_dialog.present(self)
                    self.logger.info("All settings reset to defaults")
                except Exception as e:
                    self.logger.error(f"Failed to reset settings: {e}")
                    error_dialog = Adw.AlertDialog(
                        heading=_("Reset Failed"),
                        body=_("Failed to reset settings: {}").format(e),
                    )
                    error_dialog.add_response("ok", _("OK"))
                    error_dialog.present(self)

        dialog.connect("response", on_response)
        dialog.present(self)
