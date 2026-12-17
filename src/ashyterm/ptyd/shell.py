"""Local tabs whose shell lives in AshyTerm's PTY daemon, so it outlives the
window and can be joined from the phone. The tab itself runs a client of
that session; the shell's own pid is kept on the terminal for the cwd and
"is something running" checks."""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Set

from ..utils.flatpak_host import is_flatpak
from ..utils.logger import get_logger
from ..utils.translation_utils import _
from . import screens, wire
from .attach import DAEMON_LOST, ensure_daemon, package_root

logger = get_logger("ashyterm.ptyd")

# Runs the attach client from this copy of the package (installed or source).
_ATTACH = "import sys; sys.path.insert(0, sys.argv.pop(1)); from ashyterm.ptyd.attach import main; main()"


def persistent_shell_command(
    command: List[str], env: Dict[str, str], working_dir: str, terminal: Any, keep_screen: bool
) -> List[str]:
    """Start `command` in the daemon and return the argv that joins it.

    `keep_screen` saves the session's screen so it comes back after a restart.
    A tab restored after one (``_ptyd_restore`` names the session it had)
    starts with that session's screen and program.

    Under Flatpak the shell runs on the host through flatpak-spawn, which the
    daemon can't own: the command is returned as is. When the daemon can't
    start, the tab gets a plain shell and the failure is logged.
    """
    # Set again on joining a session; a tab that gets none keeps no stale one.
    terminal._ptyd_session = terminal._ptyd_shell_pid = None
    if is_flatpak():
        return command
    kept = getattr(terminal, "_ptyd_reattach", None)
    if kept:
        return _join(terminal, kept["id"], kept["pid"])
    try:
        ensure_daemon()
        request = {
            "op": "new", "argv": command, "env": env, "cwd": working_dir,
            "rows": terminal.get_row_count(), "cols": terminal.get_column_count(),
            "keep_screen": keep_screen,
        }
        restore = getattr(terminal, "_ptyd_restore", None)
        if restore:
            request.update(restore=restore, restore_note=_("── Restored after a restart ──"))
        answer = wire.ask(request)
    except (OSError, RuntimeError, ValueError) as error:
        logger.warning(f"Terminal daemon unavailable, this tab won't be kept open: {error}")
        return command
    return _join(terminal, answer["id"], answer["pid"])


def _join(terminal: Any, session: str, pid: int) -> List[str]:
    terminal._ptyd_session = session
    terminal._ptyd_shell_pid = pid
    # --owner: an AshyTerm tab, whose size the session keeps while a phone also looks.
    return [sys.executable, "-c", _ATTACH, package_root(), "--owner", session]


def kept_sessions() -> List[Dict[str, Any]]:
    """Sessions no AshyTerm tab shows: what a window closed earlier left running
    (a phone may be looking at one; it's still this computer's)."""
    if is_flatpak():
        return []
    try:
        return [s for s in wire.list_sessions() if not s.get("owners", s["clients"])]
    except (OSError, RuntimeError) as error:
        logger.warning(f"Could not list kept terminal sessions: {error}")
        return []


KEEP_SCREEN_SETTING = "keep_screen_after_restart"


def screens_kept(settings_manager: Any) -> bool:
    """Whether tabs keep their screen for a restart: only while tabs are restored."""
    return bool(
        settings_manager.get("restore_tabs_after_crash", True)
        and settings_manager.get(KEEP_SCREEN_SETTING, True)
    )


def keep_screens(enabled: bool) -> None:
    """Start or stop saving every open tab's screen; stopping deletes the saved ones."""
    if is_flatpak():
        return
    try:
        wire.ask({"op": "keep_screens", "enabled": enabled})
    except (FileNotFoundError, ConnectionRefusedError):
        if not enabled:
            screens.prune(set())
    except (OSError, RuntimeError) as error:
        logger.warning(f"Could not change whether screens are kept: {error}")


def forget_screens(keep: Set[str]) -> None:
    """Delete saved screens no tab will restore: those of `keep` and of the
    daemon's running sessions stay."""
    if is_flatpak():
        return
    try:
        running = {s["id"] for s in wire.list_sessions()}
        screens.prune(keep | running)
    except (OSError, RuntimeError) as error:
        logger.warning(f"Could not delete old saved screens: {error}")


def shell_pid(terminal: Any, fallback: int) -> int:
    """The shell's pid: the daemon's, for a kept-open tab."""
    return getattr(terminal, "_ptyd_shell_pid", None) or fallback


def daemon_lost(terminal: Any, wait_status: int) -> bool:
    """Whether a kept-open tab's client ended because the daemon went away
    while the session still ran."""
    return bool(
        getattr(terminal, "_ptyd_session", None)
        and os.WIFSIGNALED(wait_status)
        and os.WTERMSIG(wait_status) == DAEMON_LOST
    )


def end_session(terminal: Any) -> None:
    """The person closed this tab: end its shell, not just the client."""
    session = getattr(terminal, "_ptyd_session", None)
    if not session:
        return
    try:
        wire.ask({"op": "close", "id": session})
    except (OSError, RuntimeError) as error:
        logger.warning(f"Could not end terminal session {session}: {error}")
