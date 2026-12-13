"""Desktop side of tab attention: a notification and a count on the dock icon.

The count goes out as the Unity LauncherEntry signal, which Dash to Dock,
Plasma's task manager and most docks read. Docks drop the count when the
sender leaves the bus, so quitting needs no cleanup.
"""

from typing import TYPE_CHECKING, Iterator, Optional, Set

from gi.repository import Gio, GLib, Gtk

from ..settings.config import APP_ID
from ..utils.translation_utils import _
from .tab_attention import ATTENTION_CSS_CLASS

if TYPE_CHECKING:
    from .tabs import TabManager

SHOW_TAB_ACTION = "show-tab"

_LAUNCHER_ENTRY_PATH = "/org/communitybig/ashyterm/LauncherEntry"
_APP_URI = f"application://{APP_ID}.desktop"

_sent_notifications: Set[str] = set()
_published_count = 0


def tab_managers(app: Gtk.Application) -> Iterator["TabManager"]:
    """The tab managers of the app's terminal windows, skipping other windows."""
    for window in app.get_windows():
        tab_manager = getattr(window, "tab_manager", None)
        if tab_manager is not None:
            yield tab_manager


def _notification_id(tab_id: str) -> str:
    return f"ashy-task-done-{tab_id}"


def send_task_notification(tab_id: str, tab_title: str, body: Optional[str]) -> None:
    """Show a notification that opens the tab when clicked."""
    app = Gio.Application.get_default()
    if app is None:
        return
    notification = Gio.Notification.new(_("Command Finished"))
    notification.set_body(body or tab_title)
    notification.set_icon(Gio.ThemedIcon.new("utilities-terminal-symbolic"))
    notification.set_default_action_and_target(
        f"app.{SHOW_TAB_ACTION}", GLib.Variant("s", tab_id)
    )
    notification_id = _notification_id(tab_id)
    app.send_notification(notification_id, notification)
    _sent_notifications.add(notification_id)


def withdraw_task_notification(tab_id: str) -> None:
    """Remove the tab's notification once the person has seen the tab."""
    notification_id = _notification_id(tab_id)
    if notification_id not in _sent_notifications:
        return
    _sent_notifications.discard(notification_id)
    app = Gio.Application.get_default()
    if app is not None:
        app.withdraw_notification(notification_id)


def publish_attention_count() -> None:
    """Show on the dock icon how many tabs, in every window, wait to be seen."""
    global _published_count
    app = Gio.Application.get_default()
    if app is None:
        return
    count = 0
    for tab_manager in tab_managers(app):
        count += sum(tab.has_css_class(ATTENTION_CSS_CLASS) for tab in tab_manager.tabs)
    connection = app.get_dbus_connection()
    if count == _published_count or connection is None or connection.is_closed():
        return
    connection.emit_signal(
        None,
        _LAUNCHER_ENTRY_PATH,
        "com.canonical.Unity.LauncherEntry",
        "Update",
        GLib.Variant(
            "(sa{sv})",
            (
                _APP_URI,
                {
                    "count": GLib.Variant("x", count),
                    "count-visible": GLib.Variant("b", count > 0),
                },
            ),
        ),
    )
    _published_count = count
