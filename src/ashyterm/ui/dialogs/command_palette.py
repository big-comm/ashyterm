# ashyterm/ui/dialogs/command_palette.py
"""Command palette dialog (GTK widget). Matching logic lives in ui/command_palette_entries.py."""

from __future__ import annotations

import re
from typing import Dict, List

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ...utils.translation_utils import _
from ..command_palette_entries import (
    PaletteEntry,
    build_entries,
    filter_entries,
    query_terms,
)

_KIND_TITLES = {
    "tab": lambda: _("Tabs"),
    "session": lambda: _("Sessions"),
    "layout": lambda: _("Layouts"),
    "command": lambda: _("Saved Commands"),
    "action": lambda: _("Actions"),
    "setting": lambda: _("Settings"),
}


_dot_providers: Dict[str, Gtk.CssProvider] = {}


def _dot_provider(color: str) -> Gtk.CssProvider:
    provider = _dot_providers.get(color)
    if provider is None:
        provider = Gtk.CssProvider()
        provider.load_from_string(f".palette-tab-dot {{ background-color: {color}; }}")
        _dot_providers[color] = provider
    return provider


def _highlight_markup(text: str, terms: List[str], color: str) -> str:
    """Pango markup of ``text`` with every occurrence of a term in bold ``color``."""
    if not terms:
        return GLib.markup_escape_text(text)
    longest_first = sorted(terms, key=len, reverse=True)
    pattern = re.compile("|".join(map(re.escape, longest_first)), re.IGNORECASE)
    parts = []
    end = 0
    for match in pattern.finditer(text):
        parts.append(GLib.markup_escape_text(text[end : match.start()]))
        found = GLib.markup_escape_text(match.group())
        parts.append(f'<span weight="bold" foreground="{color}">{found}</span>')
        end = match.end()
    parts.append(GLib.markup_escape_text(text[end:]))
    return "".join(parts)


def _accent_hex() -> str:
    rgba = Adw.StyleManager.get_default().get_accent_color_rgba()
    red, green, blue = (
        round(channel * 255) for channel in (rgba.red, rgba.green, rgba.blue)
    )
    return f"#{red:02x}{green:02x}{blue:02x}"


class CommandPalette(Adw.Dialog):
    """Searchable launcher (Ctrl+Shift+P); Enter runs the selected entry, Esc closes."""

    def __init__(self, window):
        super().__init__(title="", content_width=700, content_height=530)
        self.window = window
        self._entries = build_entries(window)
        self._visible: List[PaletteEntry] = []
        self.add_css_class("command-palette")

        self.search_entry = Gtk.SearchEntry(
            placeholder_text=_("Search tabs, sessions, commands and actions"),
            hexpand=True,
        )
        # Handlers reach the palette through a GObject weak reference: a strong
        # capture forms a cycle through the signal that Python never collects.
        palette = self.weak_ref()
        self.search_entry.connect("search-changed", lambda *_a: palette()._refresh())
        self.search_entry.connect(
            "activate", lambda *_a: palette()._activate_selected()
        )

        self.list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.list_box.add_css_class("navigation-sidebar")
        self.list_box.set_header_func(self._header_func)
        self.list_box.connect("row-activated", lambda _l, row: palette()._run(row))

        empty = Adw.StatusPage(
            icon_name="edit-find-symbolic", title=_("No Results"), vexpand=True
        )
        empty.add_css_class("compact")
        scrolled = Gtk.ScrolledWindow(child=self.list_box, vexpand=True)
        self._stack = Gtk.Stack()
        self._stack.add_named(scrolled, "list")
        self._stack.add_named(empty, "empty")

        hint = Gtk.Label(
            label=_(
                "@ tabs and sessions only · > actions only · Enter to run · Esc to close"
            ),
            css_classes=["dim-label", "caption"],
            margin_top=6,
            margin_bottom=8,
        )

        header = Adw.HeaderBar()
        header.set_show_start_title_buttons(False)
        header.set_show_end_title_buttons(False)
        header.set_title_widget(self.search_entry)
        self._toolbar_view = Adw.ToolbarView(content=self._stack)
        self._toolbar_view.add_top_bar(header)
        self._toolbar_view.add_bottom_bar(hint)
        self.set_child(self._toolbar_view)

        # Close on click outside the content area.
        click = Gtk.GestureClick.new()
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *args: palette()._on_overlay_pressed(*args))
        self.add_controller(click)

        # CAPTURE phase so Esc is handled before the SearchEntry absorbs it.
        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", lambda *args: palette()._on_key_pressed(*args))
        self.add_controller(key_ctrl)

        self.set_focus(self.search_entry)
        self._refresh()

    def _refresh(self) -> None:
        query = self.search_entry.get_text()
        self._visible = filter_entries(self._entries, query)
        _kinds, terms = query_terms(query)
        accent = _accent_hex()
        self.list_box.remove_all()
        for entry in self._visible:
            self.list_box.append(self._make_row(entry, terms, accent))
        self._stack.set_visible_child_name("list" if self._visible else "empty")
        first = self.list_box.get_row_at_index(0)
        if first is not None:
            self.list_box.select_row(first)

    def _make_row(
        self, entry: PaletteEntry, terms: List[str], accent: str
    ) -> Gtk.ListBoxRow:
        box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6)
        icon = Gtk.Overlay(child=Gtk.Image(icon_name=entry.icon_name))
        if entry.color:
            # The tab's own color, as a dot on the icon's corner.
            dot = Gtk.Box(
                css_classes=["palette-tab-dot"],
                halign=Gtk.Align.END,
                valign=Gtk.Align.END,
            )
            dot.get_style_context().add_provider(
                _dot_provider(entry.color), Gtk.STYLE_PROVIDER_PRIORITY_USER
            )
            icon.add_overlay(dot)
        box.append(icon)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        texts.append(
            Gtk.Label(
                label=_highlight_markup(entry.title, terms, accent),
                use_markup=True,
                xalign=0.0,
                ellipsize=Pango.EllipsizeMode.END,
            )
        )
        if entry.subtitle:
            texts.append(
                Gtk.Label(
                    label=_highlight_markup(entry.subtitle, terms, accent),
                    use_markup=True,
                    xalign=0.0,
                    ellipsize=Pango.EllipsizeMode.MIDDLE,
                    css_classes=["dim-label", "caption"],
                )
            )
        box.append(texts)
        if entry.tag_color:
            box.append(self._make_group_chip(entry))
        if entry.accel or entry.note:
            box.append(
                Gtk.Label(label=entry.accel or entry.note, css_classes=["dim-label"])
            )
        row = Gtk.ListBoxRow(child=box)
        row.entry = entry
        return row

    def _make_group_chip(self, entry: PaletteEntry) -> Gtk.Label:
        """The tab group's chip, styled like the one in the tab bar."""
        chip = Gtk.Label(
            label=entry.tag,
            valign=Gtk.Align.CENTER,
            css_classes=["tab-group-chip", "palette-chip"],
        )
        if not entry.tag:
            chip.add_css_class("unnamed")
        controller = self.window.tab_manager.group_controller
        chip.get_style_context().add_provider(
            controller.get_chip_provider(entry.tag_color),
            Gtk.STYLE_PROVIDER_PRIORITY_USER,
        )
        return chip

    @staticmethod
    def _header_func(row: Gtk.ListBoxRow, before) -> None:
        if before is not None and before.entry.kind == row.entry.kind:
            row.set_header(None)
            return
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if before is not None:
            header.append(Gtk.Separator(margin_top=6, margin_bottom=4))
        header.append(
            Gtk.Label(
                label=_KIND_TITLES[row.entry.kind](),
                xalign=0.0,
                css_classes=["heading", "dim-label"],
                margin_start=6,
                margin_top=2,
                margin_bottom=2,
            )
        )
        row.set_header(header)

    def _activate_selected(self) -> None:
        row = self.list_box.get_selected_row()
        if row is not None:
            self._run(row)

    def _run(self, row: Gtk.ListBoxRow) -> None:
        entry = row.entry
        self.close()
        # Run after the dialog is gone so focus returns to the terminal first.
        GLib.idle_add(lambda: (entry.activate(), GLib.SOURCE_REMOVE)[1])

    def _on_key_pressed(self, _controller, keyval, _keycode, state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return Gdk.EVENT_STOP

        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            selected = self.list_box.get_selected_row()
            if not selected:
                return Gdk.EVENT_PROPAGATE
            step = 1 if keyval == Gdk.KEY_Down else -1
            target = self.list_box.get_row_at_index(max(0, selected.get_index() + step))
            if target is not None:
                self.list_box.select_row(target)
                target.grab_focus()
                self.search_entry.grab_focus()
            return Gdk.EVENT_STOP

        # Redirect typing to the search entry.
        if not self.search_entry.has_focus():
            mods = state & Gtk.accelerator_get_default_mod_mask()
            if not mods and keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self.search_entry.grab_focus()
        return Gdk.EVENT_PROPAGATE

    def _on_overlay_pressed(self, gesture, _n_press, x, y):
        """Close palette when clicking outside the content area."""
        picked = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if (
            picked is None
            or picked is self
            or not picked.is_ancestor(self._toolbar_view)
        ):
            self.close()
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
