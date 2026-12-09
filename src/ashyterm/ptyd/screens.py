"""Each kept session's screen on disk, so its tab can come back after the
computer restarts: the output it showed, its directory, the program in the
foreground and, for a coding agent, the command that reopens its conversation.

Only this user's daemon writes these files and only it reads them back; the
session ids that name them come from AshyTerm's own state file.
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

# How long output may sit unsaved: what a power cut can lose.
SAVE_INTERVAL = 5.0
# The tail kept on disk: about the last few thousand lines. A program redrawing
# the screen nonstop (top, a progress bar) rewrites the whole file every interval.
SCREEN_BYTES = 256 * 1024

_SESSION_ID = re.compile(r"[0-9a-f]{8}")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_CODEX_LOG = re.compile(r"rollout-.*-(" + _UUID.pattern + r")\.jsonl")
# The commands that reopen a conversation, before its id.
_RESUME_PREFIXES = (["claude", "--resume"], ["codex", "resume"])


def screens_dir() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "ashyterm" / "screens"


def _path(session_id: str) -> Path:
    if not _SESSION_ID.fullmatch(session_id):
        raise ValueError(f"not a session id: {session_id!r}")
    return screens_dir() / f"{session_id}.json"


def save(session_id: str, screen: bytes, cwd: str, command: List[str], resume: List[str]) -> None:
    """Replace the session's file atomically; it is readable by this user only."""
    directory = screens_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {
        "cwd": cwd,
        "command": command,
        "resume": resume,
        "screen": base64.b64encode(screen[-SCREEN_BYTES:]).decode(),
    }
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".screen-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(record, out)
        os.replace(temporary, _path(session_id))
    except BaseException:
        os.unlink(temporary)
        raise


def load(session_id: str) -> Optional[Dict[str, Any]]:
    """The saved record, or None when there is none or it can't be read."""
    try:
        with open(_path(session_id), encoding="utf-8") as source:
            record = json.load(source)
        return {
            "cwd": str(record["cwd"]),
            "command": [str(arg) for arg in record["command"]],
            "resume": _resume_command([str(arg) for arg in record["resume"]]),
            "screen": base64.b64decode(record["screen"], validate=True),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _resume_command(resume: List[str]) -> List[str]:
    # The daemon runs this command unattended, so only the shapes foreground()
    # writes come back.
    if resume[:-1] in _RESUME_PREFIXES and _UUID.fullmatch(resume[-1]):
        return resume
    return []


def remove(session_id: str) -> None:
    _path(session_id).unlink(missing_ok=True)


def prune(keep: set) -> None:
    """Delete every saved screen but those of the sessions in `keep`."""
    for path in screens_dir().glob("*.json"):
        if path.stem not in keep:
            path.unlink(missing_ok=True)


def foreground(pid: int) -> tuple:
    """The command line of process `pid` and, when it is a coding agent whose
    conversation can be reopened, the command that reopens it."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return [], []
    command = [arg.decode(errors="replace") for arg in argv if arg]
    return command, _claude_resume(pid, command) or _codex_resume(pid)


def _claude_resume(pid: int, command: List[str]) -> List[str]:
    # Claude Code records each running instance in ~/.claude/sessions/<pid>.json.
    if not command or Path(command[0]).name != "claude":
        return []
    try:
        record = json.loads((Path.home() / ".claude" / "sessions" / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    session = record.get("sessionId") if isinstance(record, dict) else None
    if not (isinstance(session, str) and _UUID.fullmatch(session)):
        return []
    return [*_RESUME_PREFIXES[0], session]


def _codex_resume(pid: int) -> List[str]:
    # Codex keeps its conversation log open: .../sessions/.../rollout-<time>-<uuid>.jsonl
    try:
        descriptors = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return []
    for fd in descriptors:
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        log = _CODEX_LOG.fullmatch(Path(target).name)
        if log and "/.codex/sessions/" in target:
            return [*_RESUME_PREFIXES[1], log.group(1)]
    return []
