"""The link a click or a context menu acts on."""

from unittest.mock import MagicMock

import gi

gi.require_version("Vte", "3.91")
from gi.repository import Vte

from ashyterm.terminal.url_handler import url_at


def _terminal(osc8=None, hyperlink=None, match=None):
    terminal = MagicMock(spec=Vte.Terminal)
    terminal._osc8_hovered_uri = osc8
    terminal.check_hyperlink_at.return_value = hyperlink
    terminal.check_match_at.return_value = (match, 0)
    return terminal


def test_osc8_link_wins_over_text():
    terminal = _terminal(osc8="file:///tmp/a", match="https://example.org")
    assert url_at(terminal, 15, 25) == "file:///tmp/a"


def test_hyperlink_under_pointer():
    terminal = _terminal(hyperlink="https://kde.org", match="https://example.org")
    assert url_at(terminal, 15, 25) == "https://kde.org"


def test_text_url_found_at_position():
    terminal = _terminal(match="https://example.org")
    assert url_at(terminal, 15, 25) == "https://example.org"
    terminal.check_match_at.assert_called_once_with(15, 25)


def test_plain_text_is_no_link():
    assert url_at(_terminal(match="not a url"), 15, 25) is None
