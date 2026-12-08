"""Tests for tooltip_helper — CSS generation, color logic, singleton."""

import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class TestTooltipHelperSingleton:
    """Tests for TooltipHelper singleton pattern."""

    def test_get_tooltip_helper_returns_instance(self):
        from ashyterm.utils.tooltip_helper import TooltipHelper, get_tooltip_helper

        result = get_tooltip_helper()
        assert isinstance(result, TooltipHelper)

    def test_get_tooltip_helper_returns_same_instance(self):
        from ashyterm.utils.tooltip_helper import get_tooltip_helper

        t1 = get_tooltip_helper()
        t2 = get_tooltip_helper()
        assert t1 is t2
