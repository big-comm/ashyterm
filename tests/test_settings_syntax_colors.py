"""Which colors the interface highlights commands with."""

from ashyterm.settings.manager import SettingsManager


def test_terminal_theme_uses_scheme_colors(tmp_path):
    settings = SettingsManager(settings_file=tmp_path / "settings.json")
    settings.set("gtk_theme", "terminal", save_immediately=False)
    scheme = settings.get_color_scheme_data()

    assert settings.syntax_colors() == (scheme["palette"], scheme["foreground"])


def test_other_themes_use_builtin_colors(tmp_path):
    settings = SettingsManager(settings_file=tmp_path / "settings.json")
    for theme in ("system", "dark", "light"):
        settings.set("gtk_theme", theme, save_immediately=False)
        assert settings.syntax_colors() == (None, "#ffffff")
