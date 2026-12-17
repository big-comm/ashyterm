"""AshyTerm's PTY daemon on a real PTY: a session outlives its client, a new
client gets the replay, and input and close reach the shell."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from ashyterm.ptyd import attach as attach_client, screens, wire

SRC = str(Path(__file__).resolve().parent.parent / "src")


@pytest.fixture
def daemon(daemon_process):
    return daemon_process[0]


@pytest.fixture
def daemon_process():
    # A Unix socket path holds ~108 bytes; pytest's tmp_path can be longer.
    short = Path(tempfile.mkdtemp(prefix="ptyd-", dir="/tmp"))
    # Where wire.socket_path() looks with XDG_RUNTIME_DIR=short.
    path = short / "ashyterm" / "ptyd.sock"
    proc = subprocess.Popen(
        [sys.executable, "-m", "ashyterm.ptyd.daemon", str(path)],
        env={**os.environ, "PYTHONPATH": SRC},
    )
    for _ in range(100):
        if path.exists():
            break
        time.sleep(0.05)
    yield path, proc
    proc.terminate()
    proc.wait(timeout=5)
    shutil.rmtree(short, ignore_errors=True)


def attach(path, session_id):
    sock = wire.connect(path)
    sock.sendall(wire.encode_line({"op": "attach", "id": session_id, "rows": 24, "cols": 80}))
    answer, rest = wire.read_line(sock)
    assert answer["ok"]
    return sock, rest


def read_until(sock, rest, needle, timeout=5.0):
    """Output frames until `needle` shows up; returns (output, exit code or None)."""
    frames = wire.FrameBuffer()
    output, code = bytearray(), None
    sock.settimeout(timeout)
    chunk = rest
    deadline = time.monotonic() + timeout
    while needle not in output and code is None and time.monotonic() < deadline:
        for kind, payload in frames.feed(chunk):
            if kind == wire.OUTPUT:
                output += payload
            elif kind == wire.EXIT:
                code = int(payload)
        if needle in output or code is not None:
            break
        chunk = sock.recv(65536)
    return bytes(output), code


SHELL_ENV = {"PATH": os.environ["PATH"], "PS1": "$ ", "TERM": "dumb", "HOME": os.environ["HOME"]}


def new_shell(path):
    return wire.ask({"op": "new", "argv": ["/bin/sh"], "env": SHELL_ENV, "cwd": "/"}, path)["id"]


def test_session_outlives_client_and_replays(daemon):
    session = new_shell(daemon)
    sock, rest = attach(daemon, session)
    sock.sendall(wire.frame(wire.INPUT, b"echo first-$((1+1))\n"))
    output, _ = read_until(sock, rest, b"first-2")
    assert b"first-2" in output
    sock.close()

    listed = wire.list_sessions(daemon)
    assert [s["id"] for s in listed] == [session]
    assert listed[0]["cwd"] == "/"

    again, rest = attach(daemon, session)
    replay, _ = read_until(again, rest, b"first-2")
    assert b"first-2" in replay, "a new client sees what was on screen"
    again.close()


def join(path, session_id, rows, cols, owner):
    sock = wire.connect(path)
    sock.sendall(wire.encode_line({"op": "attach", "id": session_id, "rows": rows, "cols": cols, "owner": owner}))
    answer, rest = wire.read_line(sock)
    assert answer["ok"]
    return sock, rest


def frames_until(sock, rest, needle, frames, timeout=5.0):
    """Frames (kind, payload) until output holds `needle`."""
    seen, output = [], bytearray()
    sock.settimeout(timeout)
    chunk, deadline = rest, time.monotonic() + timeout
    while time.monotonic() < deadline:
        for kind, payload in frames.feed(chunk):
            seen.append((kind, payload))
            if kind == wire.OUTPUT:
                output += payload
        if needle in output:
            break
        chunk = sock.recv(65536)
    return seen, bytes(output)


def test_tab_keeps_its_size_while_a_phone_looks(daemon):
    session = new_shell(daemon)
    tab, _ = join(daemon, session, 40, 160, owner=True)
    phone, rest = join(daemon, session, 20, 45, owner=False)
    frames = wire.FrameBuffer()
    # The phone is told the tab's size before the replay, and its typing and
    # resizing leave the size alone.
    phone.sendall(wire.frame(wire.RESIZE, wire.resize_payload(20, 45)))
    phone.sendall(wire.frame(wire.INPUT, b"echo size-$(stty size | tr ' ' x)\n"))
    seen, output = frames_until(phone, rest, b"size-40x160", frames)
    assert b"size-40x160" in output
    kinds = [k for k, _ in seen]
    assert kinds.index(wire.SIZE) < kinds.index(wire.OUTPUT)
    assert wire.parse_resize(seen[kinds.index(wire.SIZE)][1]) == (40, 160)

    listed = wire.list_sessions(daemon)
    assert (listed[0]["clients"], listed[0]["owners"]) == (2, 1)

    # The tab leaves: the phone's size counts, and it is told so.
    tab.close()
    phone.sendall(wire.frame(wire.INPUT, b"echo now-$(stty size | tr ' ' x)\n"))
    seen, output = frames_until(phone, b"", b"now-20x45", frames)
    assert b"now-20x45" in output
    assert (wire.SIZE, wire.resize_payload(20, 45)) in seen
    phone.close()


def test_exit_watched_by_phone_spares_other_sessions(daemon):
    """Guards: regression: a session ending with a second client attached
    resized its closed PTY, and the daemon died with every shell."""
    other = new_shell(daemon)
    session = new_shell(daemon)
    tab, rest = join(daemon, session, 40, 160, owner=True)
    phone, phone_rest = join(daemon, session, 20, 45, owner=False)
    tab.sendall(wire.frame(wire.INPUT, b"exit 3\n"))
    assert read_until(tab, rest, b"\0never\0")[1] == 3
    assert read_until(phone, phone_rest, b"\0never\0")[1] == 3
    tab.close()
    phone.close()

    assert [s["id"] for s in wire.list_sessions(daemon)] == [other]
    sock, rest = attach(daemon, other)
    sock.sendall(wire.frame(wire.INPUT, b"echo alive-$((2+2))\n"))
    output, _ = read_until(sock, rest, b"alive-4")
    assert b"alive-4" in output
    sock.close()


def test_upgrade_keeps_sessions_and_clients(daemon):
    from ashyterm.ptyd.daemon import CODE

    session = new_shell(daemon)
    tab, rest = join(daemon, session, 30, 100, owner=True)
    frames = wire.FrameBuffer()
    tab.sendall(wire.frame(wire.INPUT, b"echo before-$((1+1))\n"))
    _, output = frames_until(tab, rest, b"before-2", frames)
    assert b"before-2" in output
    pid = wire.ask({"op": "version"}, daemon)
    assert pid["code"] == CODE

    # The daemon execs itself: same session, and the attached tab keeps working.
    wire.ask({"op": "upgrade"}, daemon)
    for _ in range(100):
        try:
            if wire.ask({"op": "version"}, daemon)["code"] == CODE:
                break
        except (OSError, RuntimeError):
            pass
        time.sleep(0.05)
    tab.sendall(wire.frame(wire.INPUT, b"echo after-$((2+3)) $(stty size | tr ' ' x)\n"))
    _, output = frames_until(tab, b"", b"after-5 30x100", frames)
    assert b"after-5 30x100" in output
    listed = wire.list_sessions(daemon)
    assert [(s["id"], s["owners"]) for s in listed] == [(session, 1)]
    assert not list(daemon.parent.glob("ptyd-handover-*")), "the handover file is removed"
    # A session the new code took over still ends properly, with the shell's exit code.
    tab.sendall(wire.frame(wire.INPUT, b"exit 7\n"))
    tab.settimeout(5)
    seen, chunk = [], b""
    while wire.EXIT not in [k for k, _ in seen]:
        chunk = tab.recv(65536)
        assert chunk, "connection closed before the exit code"
        seen += list(frames.feed(chunk))
    assert dict(seen)[wire.EXIT] == b"7"
    tab.close()


@pytest.mark.parametrize(("owner", "returncode"), [(True, -attach_client.DAEMON_LOST), (False, 1)])
def test_lost_daemon_ends_client(daemon_process, owner, returncode):
    """Guards: recovery: a tab's client tells the app its daemon is gone (the
    tab then starts the session again), unlike a shell that exited."""
    path, server = daemon_process
    session = new_shell(path)
    client = subprocess.Popen(
        [sys.executable, "-m", "ashyterm.ptyd.attach", *(["--owner"] if owner else []), session],
        env={**os.environ, "PYTHONPATH": SRC, "XDG_RUNTIME_DIR": str(path.parent.parent)},
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5
        while not wire.list_sessions(path)[0]["clients"] and time.monotonic() < deadline:
            time.sleep(0.05)
        server.kill()
        server.wait(timeout=5)
        assert client.wait(timeout=5) == returncode
    finally:
        client.kill()
        client.wait()
        client.stdin.close()


def test_close_ends_session_and_tells_clients(daemon):
    session = new_shell(daemon)
    sock, rest = attach(daemon, session)
    wire.ask({"op": "close", "id": session}, daemon)
    _, code = read_until(sock, rest, b"\0never\0")
    sock.close()
    assert code is not None
    assert wire.list_sessions(daemon) == []


@pytest.mark.parametrize("upgraded", [False, True])
def test_close_ends_shell_ignoring_hangup(daemon, upgraded):
    """Guards: regression: bash loses a SIGHUP that arrives while it starts,
    so a closed session is hung up again until its shell is gone, also by
    the daemon that took over from an upgrade."""
    argv = ["/bin/sh", "-c", "trap '' HUP; echo ready; while :; do sleep 1; done"]
    session = wire.ask({"op": "new", "argv": argv, "env": SHELL_ENV, "cwd": "/"}, daemon)["id"]
    sock, rest = attach(daemon, session)
    read_until(sock, rest, b"ready")
    wire.ask({"op": "close", "id": session}, daemon)
    if upgraded:
        wire.ask({"op": "upgrade"}, daemon)
    _, code = read_until(sock, b"", b"\0never\0")
    sock.close()
    assert code == -signal.SIGKILL
    assert wire.list_sessions(daemon) == []


def test_unknown_session_and_bad_requests_refused(daemon):
    with pytest.raises(RuntimeError, match="no such session"):
        wire.ask({"op": "close", "id": "nope"}, daemon)
    with pytest.raises(RuntimeError, match="argv"):
        wire.ask({"op": "new", "argv": "rm -rf"}, daemon)
    with socket.socket(socket.AF_UNIX) as raw:
        raw.connect(str(daemon))
        raw.sendall(b"not json\n")
        answer, _ = wire.read_line(raw)
    assert not answer["ok"]
    assert wire.list_sessions(daemon) == []


def test_idle_client_sends_resizes_at_once(monkeypatch):
    """Guards: regression: the client sent a new size only on its next input or
    output, so an idle program (an agent waiting for a prompt) kept drawing at
    the width the tab had when it joined, as did a resize from before the
    SIGWINCH handler existed."""
    import threading

    size = [(40, 120)]
    monkeypatch.setattr(attach_client, "terminal_size", lambda: size[0])
    client_side, daemon_side = socket.socketpair()
    read_end, write_end = os.pipe()
    frames = []

    def daemon():
        buffer = wire.FrameBuffer()
        daemon_side.settimeout(5)
        try:
            while len(frames) < 2:
                chunk = daemon_side.recv(65536)
                frames.extend(buffer.feed(chunk))
                if len(frames) == 1:
                    size[0] = (50, 150)
                    os.kill(os.getpid(), signal.SIGWINCH)
        except TimeoutError:
            pass
        finally:
            os.close(write_end)

    watcher = threading.Thread(target=daemon)
    watcher.start()
    try:
        assert attach_client.pump(client_side, read_end, b"") == 0
    finally:
        watcher.join()
        os.close(read_end)
        client_side.close()
        daemon_side.close()
    assert frames == [
        (wire.RESIZE, wire.resize_payload(40, 120)),
        (wire.RESIZE, wire.resize_payload(50, 150)),
    ]


def test_exit_read_after_write_fails(monkeypatch):
    """Guards: regression: a resize written after the daemon sent the exit and
    closed failed, and the client took the exit for a lost daemon."""
    monkeypatch.setattr(attach_client, "terminal_size", lambda: (24, 80))
    client_side, daemon_side = socket.socketpair()
    read_end, write_end = os.pipe()
    daemon_side.sendall(wire.frame(wire.EXIT, b"3"))
    daemon_side.close()
    try:
        assert attach_client.pump(client_side, read_end, b"") == 3
    finally:
        os.close(read_end)
        os.close(write_end)
        client_side.close()


@pytest.mark.parametrize(
    ("pumps", "running", "result", "joins", "clears"),
    [
        ([None, 5], True, 5, 2, 1),
        ([None], False, 1, 1, 0),
        ([None, OSError(), OSError(), OSError()], None, None, 4, 0),
        ([OSError(), OSError(), OSError()], True, 1, 3, 0),
    ],
)
def test_dropped_client_joins_again(monkeypatch, capfdbinary, pumps, running, result, joins, clears):
    """Guards: regression: a client the daemon dropped took it for a lost
    daemon, and the tab started a second copy of a live session or reopened
    one that had ended."""
    joined = []

    def join(session_id, owner):
        joined.append(session_id)
        outcome = pumps.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        sock, other = socket.socketpair()
        other.close()
        return sock, outcome

    monkeypatch.setattr(attach_client, "join", join)
    monkeypatch.setattr(attach_client, "pump", lambda sock, stdin, rest: rest)
    monkeypatch.setattr(attach_client, "session_running", lambda session_id: running)
    with open(os.devnull, encoding="utf-8") as null:
        monkeypatch.setattr(attach_client.sys, "stdin", null)
        assert attach_client.attach("ab12cd34", owner=True) == result
    assert len(joined) == joins
    assert capfdbinary.readouterr().out.count(attach_client.CLEAR_ALL) == clears


def test_attach_without_daemon_is_lost(monkeypatch):
    def refuse(*_):
        raise ConnectionRefusedError

    monkeypatch.setattr(attach_client.wire, "connect", refuse)
    with open(os.devnull, encoding="utf-8") as null:
        monkeypatch.setattr(attach_client.sys, "stdin", null)
        assert attach_client.attach("ab12cd34", owner=True) is None


def test_frames_reject_oversized_length():
    buffer = wire.FrameBuffer()
    with pytest.raises(wire.ProtocolError):
        list(buffer.feed(wire.HEADER.pack(wire.OUTPUT, wire.MAX_FRAME + 1)))


def test_idle_timer_starts_when_the_last_session_ends(monkeypatch):
    """Blocked on events while busy, the daemon must count the idle time from
    when it became idle, not from its last wakeup before blocking."""
    from ashyterm.ptyd import daemon as ptyd

    clock = [1000.0]
    monkeypatch.setattr(ptyd.time, "monotonic", lambda: clock[0])
    short = Path(tempfile.mkdtemp(prefix="ptyd-", dir="/tmp"))
    server = ptyd.Daemon(short / "s")
    try:
        server.sessions["busy"] = SimpleNamespace(typeahead=b"", screen_changed=False, next_hang_up=None)
        assert server._should_exit() is False
        assert server._timeout() is None
        clock[0] += 3600.0  # an hour on an open terminal, with no wakeup
        del server.sessions["busy"]
        assert server._should_exit() is False
        assert server._timeout() == ptyd.IDLE_EXIT
        clock[0] += ptyd.IDLE_EXIT
        assert server._should_exit() is True
    finally:
        server.selector.close()
        server.listener.close()
        shutil.rmtree(short, ignore_errors=True)


def test_shutdown_saves_open_screens(daemon_process):
    path, proc = daemon_process
    kept = wire.ask({"op": "new", "argv": ["/bin/sh"], "env": SHELL_ENV, "cwd": "/", "keep_screen": True}, path)["id"]
    closed = wire.ask({"op": "new", "argv": ["/bin/sh"], "env": SHELL_ENV, "cwd": "/", "keep_screen": True}, path)["id"]
    sock, rest = attach(path, kept)
    sock.sendall(wire.frame(wire.INPUT, b"echo kept-$((1+1))\n"))
    read_until(sock, rest, b"kept-2")
    sock.close()
    wire.ask({"op": "close", "id": closed}, path)

    proc.terminate()
    proc.wait(timeout=5)

    saved = screens.load(kept)
    assert saved is not None
    assert b"kept-2" in saved["screen"]
    assert saved["cwd"] == "/"
    assert screens.load(closed) is None, "a closed tab is not to come back"
    screens.remove(kept)


def restore(path, screen, command, marker=b"$ ", resume=()):
    """A tab coming back after a restart, on bash so the command waits at its prompt."""
    screens.save("0123abcd", screen, "/", command, list(resume))
    session = wire.ask({
        "op": "new", "argv": ["bash", "--norc", "--noprofile", "-i"], "env": SHELL_ENV, "cwd": "/",
        "restore": "0123abcd", "restore_note": "restored-note",
    }, path)["id"]
    sock, rest = attach(path, session)
    output, _ = read_until(sock, rest, marker)
    return sock, output


def test_restored_command_waits_for_enter(daemon):
    marker = daemon.parent / "ran"  # short: a wrapped command line would split the echo
    sock, output = restore(daemon, b"old-output\r\n", ["touch", str(marker)], f"touch {marker}".encode())
    assert b"old-output" in output
    assert b"restored-note" in output
    assert screens.load("0123abcd"), "kept until the app's saved tabs name the new session"
    time.sleep(0.3)
    assert not marker.exists()

    sock.sendall(wire.frame(wire.INPUT, b"\r"))
    deadline = time.monotonic() + 5
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.exists()
    sock.close()


def test_closed_tab_drops_screen_it_came_from(daemon):
    sock, _ = restore(daemon, b"old", [], b"restored-note")
    sock.close()
    (running,) = [s["id"] for s in wire.list_sessions(daemon)]

    wire.ask({"op": "close", "id": running}, daemon)

    assert screens.load("0123abcd") is None, "a closed tab is not to come back"


def test_forget_keeps_named_and_running_screens(daemon, monkeypatch):
    """Guards: persisted data: a restored screen stays until the saved tabs
    stop naming it, so an app that died before saving still finds it."""
    from ashyterm.ptyd import shell

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(daemon.parent.parent))
    monkeypatch.setattr(shell, "is_flatpak", lambda: False)
    screens.save("4567cdef", b"named", "/", [], [])
    sock, _ = restore(daemon, b"old", [], b"restored-note")
    sock.close()
    (running,) = [s["id"] for s in wire.list_sessions(daemon)]
    screens.save(running, b"new", "/", [], [])

    shell.forget_screens({"4567cdef"})

    assert screens.load("0123abcd") is None
    assert screens.load("4567cdef") and screens.load(running)


@pytest.mark.parametrize(
    ("screen", "leaves_alternate"),
    [
        (b"$ top\r\n\x1b[?1049hTOP FRAME", True),
        (b"$ less f\r\n\x1b[?1049hpage\x1b[?1049l$ ", False),
        (b"$ ls\r\nfile\r\n", False),
    ],
)
def test_restored_screen_leaves_full_screen_program(daemon, screen, leaves_alternate):
    sock, output = restore(daemon, screen, [], b"restored-note")
    sock.close()
    restored = output[: output.index(b"restored-note")]
    assert restored.count(b"\x1b[?1049l") == screen.count(b"\x1b[?1049l") + leaves_alternate


def test_resumed_agent_drops_old_frames(daemon):
    sock, output = restore(daemon, b"old-agent-frame", ["agent"], b"restored-note", resume=["claude", "--resume", "0f8e6c1a-3b2d-4c5e-9f70-1a2b3c4d5e6f"])
    sock.close()
    assert b"old-agent-frame" not in output


QUERIES = [
    b"\x1b[6n", b"\x1b[c", b"\x1b[>c", b"\x1b[?2026$p", b"\x1b[>q", b"\x1b[?u", b"\x1b[14t",
    b"\x1b]11;?\x07", b"\x1b]52;c;?\x1b\\", b"\x1bP$qm\x1b\\",
    b"\x1b]7;file://h/tmp\x1b\\",
]
ORDINARY = [
    b"\x1b[31m", b"\x1b[2J", b"\x1b[3A", b"\x1b[K", b"\x1b[1;2r", b"\x1b[?25l", b"\x1b[?1049h",
    b"\x1b[22;0t", b"\x1b]0;title\x07", b"\x1b]8;;https://x\x07",
]


@pytest.mark.parametrize(("sequence", "kept"), [(q, False) for q in QUERIES] + [(o, True) for o in ORDINARY])
def test_replay_drops_terminal_queries(sequence, kept):
    from ashyterm.ptyd.daemon import NOT_REPLAYED

    assert NOT_REPLAYED.sub(b"", b"a" + sequence + b"b") == (b"a" + sequence + b"b" if kept else b"ab")


def test_attach_replays_without_queries(daemon):
    session = new_shell(daemon)
    sock, rest = attach(daemon, session)
    sock.sendall(wire.frame(wire.INPUT, b"printf 'q\\033[6nq-%s\\n' done\n"))
    live, _ = read_until(sock, rest, b"q-done")
    assert b"q\x1b[6nq-done" in live
    sock.close()

    again, rest = attach(daemon, session)
    replay, _ = read_until(again, rest, b"qq-done")
    again.close()
    assert b"qq-done" in replay
