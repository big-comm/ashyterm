"""The Groq default model must live in one place (issue #71)."""

from ashyterm.settings.config import DefaultSettings
from ashyterm.terminal.ai_assistant import TerminalAiAssistant
from ashyterm.terminal.ai_providers import get_provider
from ashyterm.ui.dialogs.ai_config_dialog import AIConfigDialog


def test_assistant_and_dialog_use_the_provider_default():
    groq_default = get_provider("groq").default_model
    assert TerminalAiAssistant.DEFAULT_GROQ_MODEL == groq_default
    assert AIConfigDialog.DEFAULT_MODELS["groq"] == groq_default


def test_settings_do_not_hardcode_a_model():
    # An empty value makes each provider fall back to its own default.
    assert DefaultSettings.get_defaults()["ai_assistant_model"] == ""
