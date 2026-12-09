# ashyterm/data/connection_history.py
"""Persistent history of recently opened sessions."""

import json
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, List, Optional

from ..utils.logger import get_logger
from ..utils.security import atomic_json_write

MAX_ENTRIES = 100


@dataclass
class HistoryEntry:
    session_name: str
    host: str
    kind: str
    last_used: float
    count: int = 1
    folder_path: str = ""

    @property
    def key(self) -> tuple:
        """What makes an entry unique: SSH and SFTP of one session, or
        same-named sessions in different folders, are separate entries."""
        return (self.session_name, self.folder_path, self.kind)


class ConnectionHistory:
    """Thread-safe, JSON-backed list of recently used sessions (newest first)."""

    def __init__(self, path: Optional[Path] = None):
        self.logger = get_logger("ashyterm.history")
        if path is None:
            from ..utils.platform import get_config_directory

            path = Path(get_config_directory()) / "connection_history.json"
        self._path = Path(path)
        self._lock = threading.RLock()
        self._listeners: List[Callable[[], None]] = []
        self._entries: List[HistoryEntry] = self._load()

    def add_listener(self, listener: Callable[[], None]) -> None:
        """Call ``listener`` after the history changed (for open panels)."""
        self._listeners.append(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _load(self) -> List[HistoryEntry]:
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            self.logger.warning(f"Could not read connection history: {e}")
            return []
        if not isinstance(data, list):
            return []
        entries: List[HistoryEntry] = []
        for item in data:
            try:
                entries.append(
                    HistoryEntry(
                        session_name=str(item["session_name"]),
                        host=str(item.get("host", "")),
                        kind=str(item.get("kind", "local")),
                        last_used=float(item.get("last_used", 0.0)),
                        count=max(1, int(item.get("count", 1))),
                        folder_path=str(item.get("folder_path", "")),
                    )
                )
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        entries.sort(key=lambda e: e.last_used, reverse=True)
        return entries[:MAX_ENTRIES]

    def _save(self) -> None:
        try:
            atomic_json_write(self._path, [asdict(e) for e in self._entries])
        except OSError as e:
            self.logger.error(f"Could not save connection history: {e}")

    def record(
        self, session_name: str, host: str, kind: str, folder_path: str = ""
    ) -> None:
        entry = HistoryEntry(session_name, host, kind, time.time(), 1, folder_path)
        with self._lock:
            for i, existing in enumerate(self._entries):
                if existing.key == entry.key:
                    entry.count = existing.count + 1
                    del self._entries[i]
                    break
            self._entries.insert(0, entry)
            del self._entries[MAX_ENTRIES:]
            self._save()
        self._notify()

    def recent(self, limit: int = 50) -> List[HistoryEntry]:
        with self._lock:
            return [HistoryEntry(**asdict(e)) for e in self._entries[:limit]]

    def remove(self, key: tuple) -> None:
        """Remove the entry whose :attr:`HistoryEntry.key` is ``key``."""
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.key != key]
            changed = len(self._entries) != before
            if changed:
                self._save()
        if changed:
            self._notify()

    def clear(self) -> None:
        with self._lock:
            self._entries = []
            self._save()
        self._notify()


_shared_history: Optional[ConnectionHistory] = None


def get_connection_history() -> ConnectionHistory:
    """The one history all windows record to, so none overwrites another."""
    global _shared_history
    if _shared_history is None:
        _shared_history = ConnectionHistory()
    return _shared_history
