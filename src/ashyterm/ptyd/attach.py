"""``ashyterm-attach``: join a terminal session AshyTerm keeps open, from any
terminal (the phone over SSH), or start one.

    ashyterm-attach --list [--json]   sessions open on this computer
    ashyterm-attach ID                 join session ID
    ashyterm-attach new                start a session and join it

Closing the connection leaves the session running. While one of AshyTerm's
own tabs shows the session, its size counts: this terminal is asked to
take it (ESC [ 8 ; rows ; cols t), so both show the same lines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Optional, Tuple

from . import wire

START_TIMEOUT = 5.0
# Joins in a row that may fail before the session counts as lost.
JOIN_ATTEMPTS = 3
# Cursor home, then clear the screen and the scrollback.
CLEAR_ALL = b"\x1b[H\x1b[2J\x1b[3J"

# A tab's client ends by this signal when the daemon went away while its
# session still ran, so the tab starts the session again from its saved screen
# instead of closing. Exit codes can't say it: they are the shell's.
DAEMON_LOST = signal.SIGUSR1


def ensure_daemon() -> None:
    """Start the daemon unless it already answers; one running older code
    swaps in this code, keeping its sessions."""
    try:
        wire.connect().close()
        refresh_daemon()
        return
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    path = wire.socket_path()
    pythonpath = os.pathsep.join(filter(None, [package_root(), os.environ.get("PYTHONPATH")]))
    daemon = [sys.executable, "-m", "ashyterm.ptyd.daemon", str(path)]
    # A user service, not a child: logind kills a login session's processes
    # when it ends (KillUserProcesses=yes on BigLinux), which would take every
    # shell with it when the SSH session that started the daemon closes.
    unit = "ashyterm-ptyd-" + hashlib.sha256(str(path).encode()).hexdigest()[:8]
    started = shutil.which("systemd-run") and subprocess.run(
        ["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}", f"--setenv=PYTHONPATH={pythonpath}", *daemon],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=10,
    ).returncode == 0
    if not started:
        subprocess.Popen(
            daemon,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, env={**os.environ, "PYTHONPATH": pythonpath},
        )
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        try:
            wire.connect().close()
            return
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.05)
    raise RuntimeError("the terminal daemon did not start")


def refresh_daemon() -> None:
    """Ask a daemon running other code to exec this code (see ``daemon``)."""
    from .daemon import CODE

    try:
        running = wire.ask({"op": "version"}).get("code")
    except (OSError, RuntimeError, ValueError):
        # A daemon older than upgrades: it keeps its code until it exits.
        return
    if running == CODE:
        return
    wire.ask({"op": "upgrade"})
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        try:
            if wire.ask({"op": "version"}).get("code") == CODE:
                return
        except (OSError, RuntimeError, ValueError):
            pass
        time.sleep(0.05)
    # Still the old code (it runs another copy of AshyTerm): keep using it as it is.
    print("ashyterm: the terminal daemon kept its older code", file=sys.stderr)


def package_root() -> str:
    """Directory holding the ``ashyterm`` package, so the daemon runs this copy."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def terminal_size() -> tuple:
    size = shutil.get_terminal_size((80, 24))
    return size.lines, size.columns


def print_sessions(as_json: bool) -> None:
    sessions = wire.list_sessions()
    if as_json:
        print(json.dumps(sessions))
        return
    for s in sessions:
        print(f"{s['id']}  {s['title'] or '-'}  {s['cwd']}")


def new_session() -> str:
    ensure_daemon()
    rows, cols = terminal_size()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SSH_")}
    env["TERM"] = "xterm-256color"
    # A command run over SSH carries no locale; take the system's.
    if "LANG" not in env and (lang := system_lang()):
        env["LANG"] = lang
    return wire.ask({"op": "new", "cwd": os.path.expanduser("~"), "env": env, "rows": rows, "cols": cols})["id"]


def system_lang() -> str:
    """LANG from /etc/locale.conf; empty when it sets none."""
    try:
        lines = Path("/etc/locale.conf").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip() == "LANG":
            return value.strip().strip('"')
    return ""


def attach(session_id: str, owner: bool = False) -> Optional[int]:
    """Bridge this terminal to the session until it ends or we're cut off;
    None when the daemon went away first. Dropped while the session still
    runs (the client fell behind, or the daemon was upgrading), it joins again."""
    stdin = sys.stdin.fileno()
    saved = termios.tcgetattr(stdin) if os.isatty(stdin) else None
    failures = 0
    rejoining = False
    try:
        while True:
            try:
                sock, rest = join(session_id, owner)
            except (OSError, wire.ProtocolError):
                failures += 1
                code = None
            except RuntimeError as error:
                print(error, file=sys.stderr)
                return 1
            else:
                failures = 0
                if saved:
                    tty.setraw(stdin)
                if rejoining:
                    # The replay that follows repeats what is on screen.
                    os.write(sys.stdout.fileno(), CLEAR_ALL)
                with sock:
                    code = pump(sock, stdin, rest)
            if code is not None:
                return code
            running = session_running(session_id)
            if running is False:
                # Ended while we were cut off, so its exit status never came.
                print("ashyterm-attach: the session ended", file=sys.stderr)
                return 1
            if failures >= JOIN_ATTEMPTS:
                if running is None:
                    return None
                print("ashyterm-attach: could not join the session", file=sys.stderr)
                return 1
            rejoining = True
    finally:
        if saved:
            termios.tcsetattr(stdin, termios.TCSADRAIN, saved)


def join(session_id: str, owner: bool) -> Tuple[socket.socket, bytes]:
    rows, cols = terminal_size()
    sock = wire.connect()
    try:
        sock.sendall(wire.encode_line({"op": "attach", "id": session_id, "rows": rows, "cols": cols, "owner": owner}))
        answer, rest = wire.read_line(sock)
    except (OSError, wire.ProtocolError):
        sock.close()
        raise
    if not answer.get("ok"):
        sock.close()
        raise RuntimeError(answer.get("error") or "could not join the session")
    return sock, rest


def session_running(session_id: str) -> Optional[bool]:
    """Whether the daemon still runs the session; None when it does not answer."""
    try:
        sessions = wire.ask({"op": "list"})["sessions"]
    except (OSError, RuntimeError, ValueError, wire.ProtocolError):
        return None
    return any(s["id"] == session_id for s in sessions)


def pump(sock: socket.socket, stdin: int, rest: bytes) -> Optional[int]:
    # Starts set: a resize before this handler existed was lost, so the size
    # goes out once now (the daemon ignores it when unchanged).
    resized = [True]
    previous_handler = signal.signal(signal.SIGWINCH, lambda *_: resized.append(True))
    # A signal does not interrupt select() (PEP 475): the byte Python writes
    # here for it wakes the loop, so a resize goes out while nothing is typed.
    wake_read, wake_write = socket.socketpair()
    wake_write.setblocking(False)
    signal.set_wakeup_fd(wake_write.fileno(), warn_on_full_buffer=False)
    frames = wire.FrameBuffer()
    selector = selectors.DefaultSelector()
    selector.register(stdin, selectors.EVENT_READ)
    selector.register(sock, selectors.EVENT_READ)
    selector.register(wake_read, selectors.EVENT_READ)
    exit_code: Optional[int] = None
    pending = rest
    try:
        while exit_code is None:
            if pending:
                exit_code = write_frames(frames, pending)
                pending = b""
                continue
            if resized:
                resized.clear()
                sock.sendall(wire.frame(wire.RESIZE, wire.resize_payload(*terminal_size())))
            for key, _ in selector.select():
                if key.fileobj == wake_read:
                    wake_read.recv(4096)
                elif key.fileobj == stdin:
                    data = os.read(stdin, 65536)
                    if not data:
                        return 0
                    sock.sendall(wire.frame(wire.INPUT, data))
                else:
                    pending = sock.recv(65536)
                    if not pending:
                        return None
        return exit_code
    except (BrokenPipeError, ConnectionResetError):
        # A write can fail after the daemon sent the session's exit and closed.
        return read_exit(sock, frames, pending)
    finally:
        signal.set_wakeup_fd(-1)
        signal.signal(signal.SIGWINCH, previous_handler)
        selector.close()
        wake_read.close()
        wake_write.close()


def read_exit(sock: socket.socket, frames: wire.FrameBuffer, chunk: bytes) -> Optional[int]:
    """The exit code among what the daemon still sent; None when it went
    away without one."""
    try:
        while True:
            exit_code = write_frames(frames, chunk)
            if exit_code is not None:
                return exit_code
            chunk = sock.recv(65536)
            if not chunk:
                return None
    except ConnectionResetError:
        return None


def write_frames(frames: wire.FrameBuffer, chunk: bytes) -> Optional[int]:
    for kind, payload in frames.feed(chunk):
        if kind == wire.OUTPUT:
            os.write(sys.stdout.fileno(), payload)
        elif kind == wire.SIZE:
            rows, cols = wire.parse_resize(payload)
            os.write(sys.stdout.fileno(), f"\x1b[8;{rows};{cols}t".encode())
        elif kind == wire.EXIT:
            return int(payload or b"0")
    return None


def main() -> None:
    parser = argparse.ArgumentParser(prog="ashyterm-attach", description=__doc__.splitlines()[0])
    parser.add_argument("session", nargs="?", help="session id, or 'new'")
    parser.add_argument("--list", action="store_true", help="list the open sessions")
    parser.add_argument("--json", action="store_true", help="with --list: print JSON")
    parser.add_argument("--owner", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.list or not args.session:
        print_sessions(args.json)
        return
    session_id = new_session() if args.session == "new" else args.session
    code = attach(session_id, args.owner)
    if code is None:
        if args.owner:
            signal.signal(DAEMON_LOST, signal.SIG_DFL)
            os.kill(os.getpid(), DAEMON_LOST)
        print("ashyterm-attach: the terminal daemon stopped", file=sys.stderr)
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
