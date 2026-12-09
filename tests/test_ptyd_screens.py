"""Saved screens on disk and the coding agents whose conversation a restored
tab reopens."""

import json
import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from ashyterm.ptyd import screens
from ashyterm.ptyd.daemon import Daemon

CONVERSATION = "0f8e6c1a-3b2d-4c5e-9f70-1a2b3c4d5e6f"


def test_screen_round_trip_keeps_tail():
    screen = b"x" * screens.SCREEN_BYTES + b"\x1b[1mlast line\r\n"
    screens.save("0123abcd", screen, "/srv", ["top", "-d", "1"], [])

    path = screens.screens_dir() / "0123abcd.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert screens.load("0123abcd") == {
        "cwd": "/srv", "command": ["top", "-d", "1"], "resume": [],
        "screen": screen[-screens.SCREEN_BYTES:],
    }
    screens.remove("0123abcd")
    assert screens.load("0123abcd") is None


@pytest.mark.parametrize("content", ["", "{", "[]", '{"cwd": "/"}', '{"cwd": "/", "command": [], "resume": [], "screen": "%%"}'])
def test_damaged_screen_reads_as_none(content):
    screens.screens_dir().mkdir(parents=True, exist_ok=True)
    (screens.screens_dir() / "deadbeef.json").write_text(content, encoding="utf-8")
    assert screens.load("deadbeef") is None
    screens.remove("deadbeef")


@pytest.mark.parametrize("session_id", ["../../x", "0123ABCD", "0123abc", ""])
def test_foreign_session_id_refused(session_id):
    with pytest.raises(ValueError):
        screens.remove(session_id)


def test_prune_keeps_only_named():
    for session_id in ("aaaaaaaa", "bbbbbbbb", "cccccccc"):
        screens.save(session_id, b"", "/", [], [])
    screens.prune({"bbbbbbbb"})
    assert sorted(p.stem for p in screens.screens_dir().glob("*.json")) == ["bbbbbbbb"]
    screens.prune(set())


def _claude_record(pid: int, session: str) -> Path:
    record = Path.home() / ".claude" / "sessions" / f"{pid}.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"pid": pid, "sessionId": session}), encoding="utf-8")
    return record


@pytest.mark.parametrize(
    ("name", "session", "resume"),
    [
        ("claude", CONVERSATION, ["claude", "--resume", CONVERSATION]),
        ("claude", "../../etc", []),
        ("sleep", CONVERSATION, []),
    ],
)
def test_claude_conversation_found(name, session, resume):
    agent = subprocess.Popen(["bash", "-c", f"exec -a {name} sleep 30"])
    record = None
    try:
        deadline = time.monotonic() + 5
        while Path(f"/proc/{agent.pid}/cmdline").read_bytes().split(b"\0")[0] != name.encode():
            assert time.monotonic() < deadline
            time.sleep(0.01)
        record = _claude_record(agent.pid, session)
        assert screens.foreground(agent.pid) == ([name, "30"], resume)
    finally:
        agent.kill()
        agent.wait()
        if record:
            record.unlink()


def test_codex_conversation_found():
    log = Path.home() / ".codex" / "sessions" / "2026" / "12" / "08" / f"rollout-2026-12-08T10-00-00-{CONVERSATION}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8"):
        assert screens.foreground(os.getpid())[1] == ["codex", "resume", CONVERSATION]
    assert screens.foreground(os.getpid())[1] == []


@pytest.mark.parametrize(
    ("command", "resume", "typed"),
    [
        (["claude"], ["claude", "--resume", CONVERSATION], f"claude --resume {CONVERSATION}\r".encode()),
        (["top", "-d", "1"], [], b"top -d 1"),
        (["grep", "a b", "f"], [], b"grep 'a b' f"),
        (["python", "-c", "a()\nrm()"], [], b""),
        (["printf", "\x1b[2J"], [], b""),
    ],
)
def test_restored_command_runs_only_agents(command, resume, typed):
    assert Daemon._restored_command({"command": command, "resume": resume}) == typed


@pytest.mark.parametrize(
    ("resume", "kept"),
    [
        (["claude", "--resume", CONVERSATION], True),
        (["codex", "resume", CONVERSATION], True),
        (["sh", "-c", "rm -rf ~"], False),
        (["claude", "--resume", "x; rm -rf ~"], False),
        (["claude", "--resume", CONVERSATION, "--dangerously-skip-permissions"], False),
    ],
)
def test_only_agent_resume_loaded(resume, kept):
    screens.save("0123abcd", b"", "/", ["claude"], resume)
    assert screens.load("0123abcd")["resume"] == (resume if kept else [])
    screens.remove("0123abcd")
