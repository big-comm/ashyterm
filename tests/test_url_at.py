"""The link a click or a context menu acts on."""

from unittest.mock import MagicMock

from ashyterm.terminal.url_handler import url_at


def _terminal(osc8=None, hover=None, match=None):
    terminal = MagicMock()
    terminal._osc8_hovered_uri = osc8
    terminal.get_hyperlink_hover_uri.return_value = hover
    terminal.get_char_width.return_value = 10
    terminal.get_char_height.return_value = 20
    terminal.match_check.return_value = (match, 0) if match else None
    return terminal


def test_osc8_link_wins_over_text():
    terminal = _terminal(osc8="file:///tmp/a", match="https://example.org")
    assert url_at(terminal, 15, 25) == "file:///tmp/a"


def test_text_url_found_by_cell():
    terminal = _terminal(match="https://example.org")
    assert url_at(terminal, 15, 25) == "https://example.org"
    terminal.match_check.assert_called_once_with(1, 1)


def test_plain_text_is_no_link():
    assert url_at(_terminal(match="not a url"), 15, 25) is None
