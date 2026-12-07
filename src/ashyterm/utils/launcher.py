# ashyterm/utils/launcher.py

from typing import Optional

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio


def launch_uri(uri: str, app_info: Optional[Gio.AppInfo] = None) -> bool:
    """Open ``uri`` with ``app_info``, or with the default handler for it.

    The launch carries the display's context, so the compositor gets an
    activation token and raises the opened window instead of leaving it behind
    the terminal. Raises ``GLib.Error`` when the launch fails.
    """
    display = Gdk.Display.get_default()
    context = display.get_app_launch_context() if display else None
    if app_info is not None:
        return bool(app_info.launch_uris([uri], context))
    return bool(Gio.AppInfo.launch_default_for_uri(uri, context))  # noqa: TID251 - the owner
