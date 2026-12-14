"""AshyTerm's PTY daemon: owns the shells, so a terminal session outlives the
window that started it and can be joined from elsewhere (another window, the
phone over SSH through ``ashyterm-attach``).

One per user, started on demand, listening on a socket only that user can
reach (the directory is 0700 and each peer's uid is checked). It exits when it
has had no session and no client for :data:`IDLE_EXIT` seconds.

After an update, AshyTerm finds the daemon's :data:`CODE` differs from its own
and asks it to ``upgrade``: the daemon writes its state (sessions, their
replay, attached clients) to a private file and execs the new code with the
same pid, PTYs and sockets, so no shell and no attached tab notices.
"""

from __future__ import annotations

import base64
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import selectors
import shlex
import signal
import socket
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import screens, wire

# Output kept per session, replayed to whoever attaches.
REPLAY_BYTES = 1024 * 1024
# A client that falls this far behind is dropped rather than slowing the shell.
MAX_CLIENT_BACKLOG = 8 * 1024 * 1024
IDLE_EXIT = 30.0
READ_CHUNK = 65536
# Undoes what a program left on when its screen comes back after a restart:
# keypad and mouse modes, bracketed paste, hidden cursor, colors; then clears
# below the cursor, where a full-screen program left its status lines.
SCREEN_RESET = b"\x1b[?1l\x1b>\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?2004l\x1b[?25h\x1b[0m\r\n\x1b[J"
ALTERNATE_SCREEN_ON = b"\x1b[?1049h"
ALTERNATE_SCREEN_OFF = b"\x1b[?1049l"
# How long a restored command waits for the shell's prompt before it is dropped.
TYPEAHEAD_WAIT = 10.0
# Bash loses a SIGHUP that arrives while it starts: a closed session whose
# shell still runs this long after gets another, then SIGKILL.
HANG_UP_RETRY = 0.5
# Sequences left out of a replay. Requests a program sends the terminal for a
# reply: the attaching terminal would answer them again, and the stale answers
# reach the shell as typed text. The directory a shell reported (OSC 7): the
# one an ssh left behind would be taken for the local shell's.
NOT_REPLAYED = re.compile(
    rb"\x1b\[[?>=]?[0-9;]*[cn]"  # device attributes, status and cursor position
    rb"|\x1b\[\??[0-9;]*\$p"  # mode state (DECRQM)
    rb"|\x1b\[>[0-9]*q"  # terminal version (XTVERSION)
    rb"|\x1b\[\?u"  # keyboard protocol flags
    rb"|\x1b\[(?:1[134689]|2[01])(?:;[0-9]*)?t"  # window size, position and title
    rb"|\x1b\][0-9]+(?:;[^;\x07\x1b]*)*;\?(?:\x07|\x1b\\)"  # colors and clipboard
    rb"|\x1bP[$+]q[^\x1b]*\x1b\\"  # settings and capabilities (DECRQSS, XTGETTCAP)
    rb"|\x1b\]7;[^\x07\x1b]*(?:\x07|\x1b\\)"  # current directory
)
# This code's identity: a daemon still running older code answers another one.
CODE = hashlib.sha256(Path(__file__).read_bytes() + Path(wire.__file__).read_bytes()).hexdigest()[:16]


class Client:
    """One attached connection: what's still to be sent, and its size.

    An owner is one of AshyTerm's own tabs. Anything else (``ashyterm-attach``
    from the phone) is a guest: while an owner is attached, a guest doesn't
    change the session's size; it's told the size and draws at it.
    """

    def __init__(self, sock: socket.socket, owner: bool) -> None:
        self.sock = sock
        self.owner = owner
        self.outgoing = bytearray()
        self.frames = wire.FrameBuffer()
        self.size: Optional[tuple] = None


class Session:
    def __init__(
        self, argv: List[str], cwd: str, env: Dict[str, str], rows: int, cols: int, title: str,
        screen: bytes = b"",
    ) -> None:
        self.id = secrets.token_hex(4)
        self.title = title
        self.created = time.time()
        self.replay = bytearray(screen[-REPLAY_BYTES:])
        # Whether the screen is kept on disk, and whether it changed since.
        self.keep_screen = False
        self.screen_changed = False
        # Text for the shell to read once its prompt is up, and until when to wait.
        self.typeahead = b""
        self.typeahead_until = 0.0
        # The saved screen this session came back from: removed when the tab
        # closes, or by forget_screens once no saved tab names it.
        self.restored_from = ""
        # Signals sent since the session was closed, and when the next is due.
        self.hang_ups = 0
        self.next_hang_up: Optional[float] = None
        self.clients: List[Client] = []
        self.active: Optional[Client] = None
        self.size = (rows, cols)
        master, slave = os.openpty()
        set_size(master, rows, cols)

        def child_setup() -> None:
            # The daemon ignores SIGHUP; the shell must not inherit that.
            signal.signal(signal.SIGHUP, signal.SIG_DFL)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        self.proc: Optional[subprocess.Popen] = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=slave, stdout=slave, stderr=slave,
            preexec_fn=child_setup, close_fds=True,
        )
        self.pid = self.proc.pid
        os.close(slave)
        os.set_blocking(master, False)
        self.master = master

    @classmethod
    def restore(cls, state: Dict[str, Any]) -> "Session":
        """A session an older daemon handed over: its shell is our child already."""
        session = cls.__new__(cls)
        session.id = state["id"]
        session.title = state["title"]
        session.created = state["created"]
        session.replay = bytearray(base64.b64decode(state["replay"]))
        session.keep_screen = state.get("keep_screen", False)
        session.screen_changed = session.keep_screen
        session.typeahead = b""
        session.typeahead_until = 0.0
        session.restored_from = state.get("restored_from", "")
        session.hang_ups = state.get("hang_ups", 0)
        session.next_hang_up = state.get("next_hang_up")
        session.clients = []
        session.active = None
        session.size = tuple(state["size"])
        session.proc = None
        session.pid = state["pid"]
        session.master = state["master"]
        return session

    def handover(self) -> Dict[str, Any]:
        """What the next daemon needs to keep this session going."""
        return {
            "id": self.id, "title": self.title, "created": self.created, "size": list(self.size),
            "pid": self.pid, "master": self.master, "replay": base64.b64encode(bytes(self.replay)).decode(),
            "keep_screen": self.keep_screen, "restored_from": self.restored_from,
            # The upgrade execs this process, so the monotonic deadline still holds.
            "hang_ups": self.hang_ups, "next_hang_up": self.next_hang_up,
            "clients": [
                {
                    "fd": c.sock.fileno(), "owner": c.owner, "size": list(c.size) if c.size else None,
                    "outgoing": base64.b64encode(bytes(c.outgoing)).decode(),
                    "incoming": base64.b64encode(c.frames.pending()).decode(), "active": self.active is c,
                }
                for c in self.clients
            ],
        }

    def exit_code(self) -> int:
        if self.proc is not None:
            return self.proc.wait()
        _, status = os.waitpid(self.pid, 0)
        return os.waitstatus_to_exitcode(status)

    def remember(self, chunk: bytes) -> None:
        self.screen_changed = self.keep_screen
        self.replay += chunk
        if len(self.replay) > REPLAY_BYTES:
            del self.replay[: len(self.replay) - REPLAY_BYTES]

    def cwd(self) -> str:
        try:
            return os.readlink(f"/proc/{self.pid}/cwd")
        except OSError:
            return ""

    def running(self) -> str:
        """The program in the foreground (the shell itself when idle)."""
        try:
            return Path(f"/proc/{foreground_group(self.master)}/comm").read_text().strip()
        except OSError:
            return ""

    def save_screen(self) -> None:
        group = foreground_group(self.master)
        command, resume = screens.foreground(group) if group not in (0, self.pid) else ([], [])
        screens.save(self.id, bytes(self.replay), self.cwd(), command, resume)
        self.screen_changed = False

    def type_when_prompted(self) -> None:
        """Hand the typeahead to the shell once it waits at its prompt (line
        editing turns canonical mode off); text sent earlier would be echoed
        ahead of the prompt."""
        if time.monotonic() > self.typeahead_until:
            self.typeahead = b""
        elif not termios.tcgetattr(self.master)[3] & termios.ICANON:
            os.write(self.master, self.typeahead)
            self.typeahead = b""

    def describe(self) -> Dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "pid": self.pid, "cwd": self.cwd(),
            "running": self.running(), "created": self.created, "clients": len(self.clients),
            "owners": sum(1 for c in self.clients if c.owner),
        }

    def hang_up(self) -> None:
        """End the session as closing a terminal does: SIGHUP to the shell and to
        whatever runs in the foreground. Called again while it still runs."""
        sig = signal.SIGHUP if self.hang_ups < 2 else signal.SIGKILL
        self.hang_ups += 1
        self.next_hang_up = time.monotonic() + HANG_UP_RETRY if sig == signal.SIGHUP else None
        for group in {self.pid, foreground_group(self.master)} - {0}:
            try:
                os.killpg(group, sig)
            except (ProcessLookupError, PermissionError):
                pass

    def takes_size_of(self, client: Client) -> bool:
        """Whether `client` sets the size: any client while no owner is attached, else an owner."""
        return client.owner or not any(c.owner for c in self.clients)


def foreground_group(master: int) -> int:
    try:
        return os.tcgetpgrp(master)
    except OSError:
        return 0


def set_size(fd: int, rows: int, cols: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def peer_uid(sock: socket.socket) -> int:
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", creds)[1]


class Daemon:
    def __init__(self, path: Path, resume: Optional[Dict[str, Any]] = None) -> None:
        self.path = path
        self.selector = selectors.DefaultSelector()
        self.sessions: Dict[str, Session] = {}
        self.pending: Dict[socket.socket, bytearray] = {}
        # When the daemon last ran out of sessions and requests; None while busy.
        self.idle_since: Optional[float] = time.monotonic()
        self.upgrading = False
        self.next_screen_save = 0.0
        if resume is None:
            self.listener = self._bind()
        else:
            self.listener = socket.socket(fileno=resume["listener"])
            self.listener.setblocking(False)
        self.selector.register(self.listener, selectors.EVENT_READ, ("listen", None))
        for state in (resume or {}).get("sessions", []):
            self._take_over(state)

    def _take_over(self, state: Dict[str, Any]) -> None:
        """Keep running a session (and its clients) an older daemon handed over."""
        session = Session.restore(state)
        self.sessions[session.id] = session
        self.selector.register(session.master, selectors.EVENT_READ, ("pty", session))
        for c in state["clients"]:
            sock = socket.socket(fileno=c["fd"])
            sock.setblocking(False)
            client = Client(sock, owner=c["owner"])
            client.size = tuple(c["size"]) if c["size"] else None
            client.outgoing += base64.b64decode(c["outgoing"])
            client.frames.restore(base64.b64decode(c["incoming"]))
            session.clients.append(client)
            if c["active"]:
                session.active = client
            events = selectors.EVENT_READ | (selectors.EVENT_WRITE if client.outgoing else 0)
            self.selector.register(sock, events, ("client", (session, client)))

    def _upgrade(self) -> None:
        """Exec this program's current code with everything open handed over."""
        for sock in list(self.pending):
            self._drop_pending(sock)
        state = {"listener": self.listener.fileno(), "sessions": [s.handover() for s in self.sessions.values()]}
        fds = [state["listener"]] + [s["master"] for s in state["sessions"]]
        fds += [c["fd"] for s in state["sessions"] for c in s["clients"]]
        for fd in fds:
            os.set_inheritable(fd, True)
        path = self.path.parent / f"ptyd-handover-{os.getpid()}.json"
        path.unlink(missing_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(state, out)
        os.execv(sys.executable, [sys.executable, "-m", "ashyterm.ptyd.daemon", str(self.path), "--resume", str(path)])

    def _bind(self) -> socket.socket:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        if self.path.exists():
            try:
                wire.connect(self.path).close()
                raise SystemExit("ashyterm-ptyd is already running")
            except (ConnectionRefusedError, FileNotFoundError):
                self.path.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.path))
        os.chmod(self.path, 0o600)
        listener.listen(16)
        listener.setblocking(False)
        return listener

    # The loop

    def run(self) -> None:
        try:
            self._loop()
        finally:
            # Quit, logout and shutdown (SIGTERM) keep the newest screens.
            if not self.upgrading:
                self._save_screens(force=True)
        self.listener.close()
        self.path.unlink(missing_ok=True)

    def _loop(self) -> None:
        while not self._should_exit():
            for key, mask in self.selector.select(timeout=self._timeout()):
                self._dispatch(key, mask)
            now = time.monotonic()
            for session in self.sessions.values():
                if session.typeahead:
                    session.type_when_prompted()
                if session.next_hang_up is not None and now >= session.next_hang_up:
                    session.hang_up()
            self._save_screens()
            if self.upgrading:
                self._upgrade()

    def _dispatch(self, key: selectors.SelectorKey, mask: int) -> None:
        role, item = key.data
        if role == "listen":
            self._accept()
        elif role == "request":
            self._read_request(key.fileobj)
        elif role == "pty":
            self._read_pty(item)
        elif mask & selectors.EVENT_READ:
            self._read_client(*item)
        if role == "client" and mask & selectors.EVENT_WRITE:
            self._flush(*item)

    def _should_exit(self) -> bool:
        if self.sessions or self.pending:
            self.idle_since = None
            return False
        now = time.monotonic()
        if self.idle_since is None:
            self.idle_since = now
        return now - self.idle_since >= IDLE_EXIT

    def _timeout(self) -> Optional[float]:
        """Wait for events alone while nothing is due, so an open terminal at
        rest costs no periodic wakeup. Wake for the idle exit, for a changed
        screen's save, for a closed session's next hang-up, and often while a
        restored command waits for a prompt."""
        now = time.monotonic()
        waits = []
        if self.idle_since is not None:
            waits.append(IDLE_EXIT - (now - self.idle_since))
        if any(s.typeahead for s in self.sessions.values()):
            waits.append(0.05)
        waits += [s.next_hang_up - now for s in self.sessions.values() if s.next_hang_up is not None]
        if any(s.screen_changed for s in self.sessions.values()):
            waits.append(self.next_screen_save - now)
        return max(0.0, min(waits)) if waits else None

    def _save_screens(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now < self.next_screen_save:
            return
        changed = [s for s in self.sessions.values() if s.screen_changed]
        if not changed:
            return
        self.next_screen_save = now + screens.SAVE_INTERVAL
        for session in changed:
            try:
                session.save_screen()
            except OSError as error:
                print(f"ashyterm-ptyd: could not save the screen of {session.id}: {error}", file=sys.stderr)

    def _accept(self) -> None:
        sock, _ = self.listener.accept()
        if peer_uid(sock) != os.getuid():
            sock.close()
            return
        sock.setblocking(False)
        self.pending[sock] = bytearray()
        self.selector.register(sock, selectors.EVENT_READ, ("request", None))

    # Requests

    def _read_request(self, sock: socket.socket) -> None:
        received = self.pending[sock]
        try:
            chunk = sock.recv(65536)
        except BlockingIOError:
            return
        if not chunk or len(received) + len(chunk) > wire.MAX_REQUEST_LINE:
            self._drop_pending(sock)
            return
        received += chunk
        if b"\n" not in received:
            return
        line, _, rest = bytes(received).partition(b"\n")
        del self.pending[sock]
        self.selector.unregister(sock)
        try:
            request = json.loads(line)
            self._handle(sock, request, rest)
        # A bad request (bad JSON, fields, cwd or program) must not stop the daemon.
        except (OSError, ValueError, LookupError, TypeError) as error:
            self._answer(sock, {"ok": False, "error": str(error)})

    def _drop_pending(self, sock: socket.socket) -> None:
        self.selector.unregister(sock)
        del self.pending[sock]
        sock.close()

    def _answer(self, sock: socket.socket, message: Dict[str, Any]) -> None:
        sock.setblocking(True)
        try:
            sock.sendall(wire.encode_line(message))
        finally:
            sock.close()

    def _handle(self, sock: socket.socket, request: Dict[str, Any], rest: bytes) -> None:
        op = request.get("op")
        if op == "list":
            sessions = sorted(self.sessions.values(), key=lambda s: s.created)
            self._answer(sock, {"ok": True, "sessions": [s.describe() for s in sessions]})
        elif op == "new":
            session = self._spawn(request)
            self._answer(sock, {"ok": True, "id": session.id, "pid": session.pid})
        elif op == "close":
            session = self._session(request)
            session.hang_up()
            # The person closed the tab: nothing of it is to come back.
            session.keep_screen = session.screen_changed = False
            screens.remove(session.id)
            if session.restored_from:
                screens.remove(session.restored_from)
            self._answer(sock, {"ok": True})
        elif op == "keep_screens":
            self._keep_screens(bool(request.get("enabled")))
            self._answer(sock, {"ok": True})
        elif op == "attach":
            self._attach(sock, self._session(request), request, rest)
        elif op == "version":
            self._answer(sock, {"ok": True, "code": CODE})
        elif op == "upgrade":
            self._answer(sock, {"ok": True})
            self.upgrading = True
        else:
            raise ValueError(f"unknown request {op!r}")

    def _session(self, request: Dict[str, Any]) -> Session:
        session = self.sessions.get(str(request.get("id")))
        if session is None:
            raise LookupError("no such session")
        return session

    def _spawn(self, request: Dict[str, Any]) -> Session:
        argv = request.get("argv") or [os.environ.get("SHELL") or "/bin/bash", "-l"]
        if not (isinstance(argv, list) and all(isinstance(a, str) for a in argv)):
            raise ValueError("argv must be a list of strings")
        env = request.get("env") or dict(os.environ)
        if not (isinstance(env, dict) and all(isinstance(v, str) for v in env.values())):
            raise ValueError("env must map names to strings")
        rows, cols = int(request.get("rows") or 24), int(request.get("cols") or 80)
        restored = screens.load(str(request["restore"])) if request.get("restore") else None
        # A restored shell goes back where it was (the daemon read that from
        # /proc), over the directory the tab last reported.
        kept_cwd = (restored or {}).get("cwd")
        cwd = kept_cwd if kept_cwd and os.path.isdir(kept_cwd) else request.get("cwd") or str(Path.home())
        screen = self._restored_screen(restored, str(request.get("restore_note") or "")) if restored else b""
        session = Session(argv, cwd, env, rows, cols, str(request.get("title") or ""), screen)
        session.keep_screen = session.screen_changed = bool(request.get("keep_screen"))
        if restored:
            # The old screen stays until the app's saved tabs name the new
            # session (forget_screens): the app may die before it saves them.
            session.restored_from = str(request["restore"])
            session.typeahead = self._restored_command(restored)
            session.typeahead_until = time.monotonic() + TYPEAHEAD_WAIT
        self.sessions[session.id] = session
        self.selector.register(session.master, selectors.EVENT_READ, ("pty", session))
        return session

    @staticmethod
    def _restored_screen(restored: Dict[str, Any], note: str) -> bytes:
        # A resumed agent redraws its conversation itself; its old frames,
        # drawn by relative cursor moves, would come back scrambled.
        screen = b"" if restored["resume"] else restored["screen"]
        # Leaving the alternate screen also moves the cursor back, so only
        # a program that was still on it (an editor, a pager) gets it.
        if screen.rfind(ALTERNATE_SCREEN_ON) > screen.rfind(ALTERNATE_SCREEN_OFF):
            screen += ALTERNATE_SCREEN_OFF
        note = "".join(ch for ch in note if ch.isprintable())
        return screen + SCREEN_RESET + f"\x1b[2m{note}\x1b[0m\r\n".encode()

    @staticmethod
    def _restored_command(restored: Dict[str, Any]) -> bytes:
        """An agent's conversation reopens by itself; any other program is typed
        at the prompt for the person to run with Enter or drop, since running
        it again unseen could repeat what it was doing (an update, a deploy).
        A command with a control character is dropped: a newline in it would
        run it."""
        if restored["resume"]:
            return shlex.join(restored["resume"]).encode() + b"\r"
        line = shlex.join(restored["command"])
        return line.encode() if line.isprintable() else b""

    def _keep_screens(self, enabled: bool) -> None:
        for session in self.sessions.values():
            session.keep_screen = session.screen_changed = enabled
        if not enabled:
            screens.prune(set())

    def _attach(self, sock: socket.socket, session: Session, request: Dict[str, Any], rest: bytes) -> None:
        client = Client(sock, owner=bool(request.get("owner")))
        session.clients.append(client)
        client.outgoing += wire.encode_line({"ok": True, "id": session.id})
        self.selector.register(sock, selectors.EVENT_READ | selectors.EVENT_WRITE, ("client", (session, client)))
        if request.get("rows") and request.get("cols"):
            client.size = (int(request["rows"]), int(request["cols"]))
        # The size before the replay: a guest redraws the replay at the session's size.
        if session.takes_size_of(client):
            self._resize(session, client)
        else:
            client.outgoing += wire.frame(wire.SIZE, wire.resize_payload(*session.size))
        client.outgoing += wire.frame(wire.OUTPUT, NOT_REPLAYED.sub(b"", session.replay))
        if rest:
            self._take_frames(session, client, rest)

    # Sessions and clients

    def _read_pty(self, session: Session) -> None:
        try:
            chunk = os.read(session.master, READ_CHUNK)
        except BlockingIOError:
            return
        except OSError as error:
            if error.errno != errno.EIO:
                raise
            chunk = b""
        if not chunk:
            self._end(session)
            return
        session.remember(chunk)
        for client in list(session.clients):
            self._send(session, client, wire.frame(wire.OUTPUT, chunk))

    def _resize(self, session: Session, client: Client) -> None:
        """The session takes `client`'s size, and its guests are told."""
        session.active = client
        if client.size and client.size != session.size:
            session.size = client.size
            set_size(session.master, *client.size)
        for c in session.clients:
            if not c.owner:
                self._send(session, c, wire.frame(wire.SIZE, wire.resize_payload(*session.size)))

    def _end(self, session: Session) -> None:
        self.selector.unregister(session.master)
        os.close(session.master)
        # No client is active, so detaching one never resizes the closed PTY.
        session.active = None
        code = session.exit_code()
        for client in list(session.clients):
            self._send(session, client, wire.frame(wire.EXIT, str(code).encode()))
            self._flush_blocking(client)
            self._detach(session, client)
        del self.sessions[session.id]

    def _send(self, session: Session, client: Client, data: bytes) -> None:
        client.outgoing += data
        if len(client.outgoing) > MAX_CLIENT_BACKLOG:
            self._detach(session, client)
            return
        self.selector.modify(client.sock, selectors.EVENT_READ | selectors.EVENT_WRITE, ("client", (session, client)))

    def _flush(self, session: Session, client: Client) -> None:
        try:
            sent = client.sock.send(client.outgoing)
        except BlockingIOError:
            return
        except OSError:
            self._detach(session, client)
            return
        del client.outgoing[:sent]
        if not client.outgoing:
            self.selector.modify(client.sock, selectors.EVENT_READ, ("client", (session, client)))

    def _flush_blocking(self, client: Client) -> None:
        try:
            client.sock.setblocking(True)
            client.sock.settimeout(2)
            client.sock.sendall(client.outgoing)
        except OSError:
            pass  # The client is going anyway.

    def _read_client(self, session: Session, client: Client) -> None:
        try:
            chunk = client.sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            self._detach(session, client)
            return
        try:
            self._take_frames(session, client, chunk)
        except wire.ProtocolError:
            self._detach(session, client)

    def _take_frames(self, session: Session, client: Client, chunk: bytes) -> None:
        for kind, payload in client.frames.feed(chunk):
            if kind == wire.INPUT:
                # Typing makes a client the one whose size counts (owners first).
                if session.active is not client and session.takes_size_of(client):
                    self._resize(session, client)
                os.write(session.master, payload)
            elif kind == wire.RESIZE:
                client.size = wire.parse_resize(payload)
                if session.takes_size_of(client):
                    self._resize(session, client)

    def _detach(self, session: Session, client: Client) -> None:
        if client not in session.clients:
            return
        session.clients.remove(client)
        try:
            self.selector.unregister(client.sock)
        except (KeyError, ValueError):
            pass
        client.sock.close()
        if session.active is client and session.clients:
            owners = [c for c in session.clients if c.owner]
            self._resize(session, (owners or session.clients)[-1])


def _exit_on_sigterm(_signum: int, _frame: Any) -> None:
    raise SystemExit(0)


def main() -> None:
    os.umask(0o077)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else wire.socket_path()
    resume = None
    if len(sys.argv) > 3 and sys.argv[2] == "--resume":
        # Written by this daemon's previous code just before it exec'd us.
        handover = Path(sys.argv[3])
        resume = json.loads(handover.read_text(encoding="utf-8"))
        handover.unlink()
    Daemon(path, resume).run()


if __name__ == "__main__":
    main()
