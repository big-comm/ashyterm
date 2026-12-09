# ashyterm/utils/theme_engine.py
"""Generate dynamic Adwaita CSS from a color scheme."""

from typing import Dict, Any
import gi

gi.require_version("Adw", "1")


class ThemeEngine:
    """Generates CSS for the application based on color scheme parameters."""

    @staticmethod
    def _luminance(color: str) -> float:
        """Perceptual luminance (YIQ) of ``#rrggbb``, 0.0 (black) to 1.0 (white)."""
        r, g, b = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
        return 0.299 * r + 0.587 * g + 0.114 * b

    @staticmethod
    def _mix_hex(base: str, tint: str, amount: float) -> str:
        """``base`` with ``amount`` (0-1) of ``tint`` mixed in, as ``#rrggbb``."""
        channels = (
            round(
                int(base[i : i + 2], 16) * (1 - amount)
                + int(tint[i : i + 2], 16) * amount
            )
            for i in (1, 3, 5)
        )
        return "#" + "".join(f"{c:02x}" for c in channels)

    @staticmethod
    def get_theme_params(
        scheme: Dict[str, Any], transparency: int = 0
    ) -> Dict[str, Any]:
        """Extract and compute theme parameters from color scheme."""
        bg_color = scheme.get("background", "#000000")
        fg_color = scheme.get("foreground", "#ffffff")
        header_bg_color = scheme.get("headerbar_background", bg_color)

        # Calculate luminance for theme detection
        luminance = ThemeEngine._luminance(bg_color)
        is_dark_theme = luminance < 0.5

        # Interface surfaces take a hint of the scheme's accent, so neutral
        # schemes (BigLinux) get the same tinted look as colorful ones.
        palette = scheme.get("palette", [])
        accent = palette[4] if len(palette) > 4 else None
        ui_header_color = (
            ThemeEngine._mix_hex(header_bg_color, accent, 0.10)
            if accent
            else header_bg_color
        )
        ui_bg_color = (
            ThemeEngine._mix_hex(bg_color, accent, 0.06) if accent else bg_color
        )

        return {
            "ui_header_color": ui_header_color,
            "ui_bg_color": ui_bg_color,
            "bg_color": bg_color,
            "fg_color": fg_color,
            "header_bg_color": header_bg_color,
            "palette": scheme.get("palette", []),
            "user_transparency": transparency,
            "luminance": luminance,
            "is_dark_theme": is_dark_theme,
        }

    @classmethod
    def generate_app_css(cls, params: Dict[str, Any], gtk_theme_name: str) -> str:
        """Generates the full application CSS string."""
        css_parts = [
            cls._get_root_vars_css(params, gtk_theme_name),
            cls._get_headerbar_css(params, gtk_theme_name),
            cls._get_tabs_css(params, gtk_theme_name),
            cls._get_chrome_css(params, gtk_theme_name),
        ]
        return "".join(css_parts)

    @staticmethod
    def _get_root_vars_css(params: Dict[str, Any], gtk_theme_name: str) -> str:
        """Emit ``:root`` vars for the ``terminal`` GTK theme.

        Applied to every scheme, near-black ones included: otherwise the
        window, file manager and popovers keep the system color while the
        terminal and side panels follow the scheme.
        """
        if gtk_theme_name != "terminal":
            return ""

        fg = params["fg_color"]
        bg = params.get("ui_bg_color", params["bg_color"])
        header_bg = params.get("ui_header_color", params["header_bg_color"])
        opacity = 100 - params.get("user_transparency", 0)
        # Same color as the rail, tab strip, status bar and menus
        chrome_bg = (
            header_bg
            if opacity >= 100
            else f"color-mix(in srgb, {header_bg} {opacity}%, {bg})"
        )

        return f"""
        :root {{
            /* Window and View Colors */
            --window-bg-color: {bg};
            --window-fg-color: {fg};
            --view-bg-color: {bg};
            --view-fg-color: {fg};
            
            /* Headerbar Colors */
            --headerbar-bg-color: {header_bg};
            --headerbar-fg-color: {fg};
            --headerbar-backdrop-color: {header_bg};
            --headerbar-shade-color: color-mix(in srgb, {header_bg}, black 7%);
            
            /* Popover and Dialog Colors */
            --popover-bg-color: {chrome_bg};
            --popover-fg-color: {fg};
            --dialog-bg-color: {bg};
            --dialog-fg-color: {fg};
            
            /* Card and Thumbnail Colors (Common in lists) */
            --card-bg-color: color-mix(in srgb, {bg}, white 5%);
            --card-fg-color: {fg};
            
            /* Sidebar (if using split view naming) */
            --sidebar-bg-color: {chrome_bg};
            --sidebar-fg-color: {fg};
        }}

        popover.ashyterm-popover {{
            background-color: transparent; 
            color: var(--popover-fg-color);
        }}

        popover.ashyterm-popover > contents,
        popover.ashyterm-popover > arrow {{
            background-color: var(--popover-bg-color);
            color: inherit;
        }}
        
        popover.ashyterm-popover listview,
        popover.ashyterm-popover scrolledwindow {{
            background-color: transparent;
        }}

        /* Sidebar popover: inherit colors from contents */
        popover.sidebar-popover .sidebar-container {{
            background-color: transparent;
            color: inherit;
        }}
        popover.sidebar-popover .sidebar-toolbar {{
            background-color: transparent;
            color: inherit;
        }}
        popover.sidebar-popover .inline-context-menu {{
            color: inherit;
        }}
        """

    @staticmethod
    def _get_headerbar_css(params: Dict[str, Any], gtk_theme_name: str) -> str:
        """Generate CSS purely for headerbar transparency, if enabled."""
        user_transparency = params["user_transparency"]
        if user_transparency == 0:
            return ""

        if gtk_theme_name == "terminal":
            base_bg = params.get("ui_header_color", params["header_bg_color"])
        else:
            base_bg = "@headerbar_bg_color"

        opacity_percent = 100 - user_transparency
        # Blend over the scheme background (not the desktop) so the header,
        # side panels, tab strip and menus all show one and the same color.
        behind = (
            params.get("ui_bg_color", params["bg_color"])
            if gtk_theme_name == "terminal"
            else "transparent"
        )
        bg_css_value = f"color-mix(in srgb, {base_bg} {opacity_percent}%, {behind})"

        selectors = """
        window headerbar.main-header-bar,
        headerbar.main-header-bar,
        .main-header-bar,
        .terminal-pane .header-bar,
        .top-bar,
        searchbar,
        searchbar > box,
        searchbar > revealer > box,
        .command-toolbar
        """

        return f"""
        {selectors} {{
            background-color: {bg_css_value};
            background-image: none;
        }}
        {selectors.replace(",", ":backdrop,")}:backdrop {{
            background-color: {bg_css_value};
            background-image: none;
        }}
        """

    @staticmethod
    def _is_light(color: str) -> bool:
        """True when black text reads better than white on ``color``."""
        return ThemeEngine._luminance(color) > 0.55

    @staticmethod
    def _get_chrome_css(params: Dict[str, Any], gtk_theme_name: str) -> str:
        """Paint the sessions panel, menus and dialogs like the header bar.

        They share its color (and transparency) so the window reads as one
        surface instead of accent-tinted side panels.
        """
        if gtk_theme_name != "terminal":
            return ""
        base = params.get("ui_header_color", params["header_bg_color"])
        ui_bg = params.get("ui_bg_color", params["bg_color"])
        opacity = 100 - params["user_transparency"]
        bg = (
            base
            if opacity >= 100
            else f"color-mix(in srgb, {base} {opacity}%, {ui_bg})"
        )
        fg = params["fg_color"]
        palette = params["palette"]
        accent = palette[4] if len(palette) > 4 else None
        accent_css = ""
        if accent:
            on_accent = "#000000" if ThemeEngine._is_light(accent) else "#ffffff"
            accent_css = f"""
        @define-color ashy_accent {accent};
        :root {{
            --accent-bg-color: {accent};
            --accent-color: {accent};
            --accent-fg-color: {on_accent};
        }}"""
        dialog_css = f"""
        /* Dialogs (Command Manager, Preferences, Colors...): body, header
           and list cards follow the scheme */
        window.ashyterm-dialog {{
            background-color: {ui_bg};
            color: {fg};
        }}
        window.ashyterm-dialog headerbar {{
            background-color: {base};
            background-image: none;
            color: {fg};
        }}
        window.ashyterm-dialog .boxed-list,
        window.ashyterm-dialog preferencesgroup > box > box > list {{
            background-color: color-mix(in srgb, {fg} 6%, {ui_bg});
            color: {fg};
        }}"""
        return f"""
        {accent_css}
        .sidebar-container {{
            background-color: {bg};
            background-image: none;
            color: {fg};
        }}

        /* Menus share the header bar's color (and transparency) */
        popover.menu > contents,
        popover.ashyterm-popover > contents,
        popover.ashyterm-popover > arrow {{
            background-color: {bg};
            background-image: none;
            color: {fg};
        }}

        {dialog_css}
        .command-manager-dialog .command-input-frame,
        .command-manager-dialog .command-button {{
            background-color: color-mix(in srgb, {fg} 6%, transparent);
            color: {fg};
        }}
        """

    @staticmethod
    def _get_tabs_css(params: Dict[str, Any], gtk_theme_name: str) -> str:
        """Generate CSS for tab bar internal structure."""
        if gtk_theme_name == "terminal":
            fg = params["fg_color"]
            return f"""
            .scrolled-tab-bar viewport box .horizontal.active {{ 
                background-color: color-mix(in srgb, {fg}, transparent 78%); 
            }}
            """
        return ""
