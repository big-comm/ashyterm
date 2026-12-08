"""Rail, docked sessions panel and status bar follow every color scheme."""

import re

import pytest

from ashyterm.settings.config import ColorSchemes
from ashyterm.utils.theme_engine import ThemeEngine

_CHROME = re.compile(
    r"\.ashy-rail,\s*\.ashy-statusbar,\s*\.ashy-tabstrip,\s*\.sidebar-container \{\s*"
    r"background-color: ([^;]+);.*?color: ([^;]+);",
    re.S,
)


@pytest.mark.parametrize("key", sorted(ColorSchemes.get_schemes()))
@pytest.mark.parametrize("transparency", [0, 30])
def test_chrome_uses_header_color_and_foreground(key, transparency):
    scheme = ColorSchemes.get_schemes()[key]
    params = ThemeEngine.get_theme_params(scheme, transparency)
    css = ThemeEngine.generate_app_css(params, "terminal")

    match = _CHROME.search(css)
    assert match, f"{key}: chrome rule missing"
    assert params["ui_header_color"] in match.group(1)
    assert match.group(2) == params["fg_color"]
    assert "@define-color ashy_accent" in css
    assert "--accent-bg-color" in css
    assert "window.ashyterm-dialog" in css
    assert f"--window-bg-color: {params['ui_bg_color']}" in css


def test_other_gtk_themes_leave_chrome_alone():
    params = ThemeEngine.get_theme_params({"background": "#101010"}, 0)
    assert ".ashy-rail" not in ThemeEngine.generate_app_css(params, "libadwaita")


def test_neutral_scheme_gets_the_same_accent_tint_as_colorful_ones():
    biglinux = ColorSchemes.get_schemes()["biglinux"]
    params = ThemeEngine.get_theme_params(biglinux, 0)
    # BigLinux's #1c1c1c header is grey; the tint must pull it toward the accent
    assert params["ui_header_color"] != biglinux["headerbar_background"]
    red, _green, blue = (
        int(params["ui_header_color"][i : i + 2], 16) for i in (1, 3, 5)
    )
    assert blue > red
