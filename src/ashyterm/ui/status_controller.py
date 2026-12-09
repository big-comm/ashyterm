# ashyterm/ui/status_controller.py
"""Keeps the status bar and monitor panel in sync with the active terminal.

The terminal state is re-read when something changes (tab/focus changes,
registry updates, working directory or font changes), never on a timer. Host
metrics are polled in the background: local ones while the status bar or the
Monitor panel is shown, remote ones only while the Monitor panel is open, so
an SSH session is never probed unless the user asked to see its metrics.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, Dict, Optional, Tuple

import gi

gi.require_version("Vte", "3.91")
from gi.repository import GLib, GObject, Pango, Vte

from ..sessions.models import SessionItem
from ..terminal.registry import LIVE_TERMINAL_STATUSES
from ..utils.logger import get_logger
from ..utils.osc7 import parse_directory_uri
from ..utils.translation_utils import _

if TYPE_CHECKING:
    from ..utils.system_metrics import SystemMetrics
    from ..window import CommTerminalWindow
    from .widgets.monitor_panel import MonitorPanel
    from .widgets.status_bar import StatusBar

POLL_INTERVAL_SECONDS = 3.0

# VTE >= 0.78 reports the working directory as a termprop; older stacks only
# have the deprecated getter and signal.
HAS_TERMPROPS = hasattr(Vte, "TERMPROP_CURRENT_DIRECTORY_URI")


def _directory_uri(terminal) -> str:
    if HAS_TERMPROPS:
        uri = terminal.ref_termprop_uri(Vte.TERMPROP_CURRENT_DIRECTORY_URI)
        return uri.to_string() if uri is not None else ""
    return terminal.get_current_directory_uri() or ""


# (terminal id, terminal type, live)
_Signature = Tuple[Optional[int], str, bool]


class StatusController:
    def __init__(
        self,
        window: "CommTerminalWindow",
        status_bar: "StatusBar",
        monitor_panel: "MonitorPanel",
    ) -> None:
        self.window = window
        self.status_bar = status_bar
        self.monitor_panel = monitor_panel
        monitor_panel.on_detail_changed = self._on_detail_changed
        self.logger = get_logger("ashyterm.ui.status")

        self._poller: Any = None
        self._collector: Any = None
        self._session: Optional[SessionItem] = None
        self._disk_path = "/"
        self._signature: Optional[_Signature] = None
        self._monitor_active = False
        # Last sample per terminal: shown instantly when switching back to a tab
        # while the fresh sample is still being collected.
        self._metrics_cache: Dict[int, "SystemMetrics"] = {}
        self._shut_down = False
        self._refresh_pending = False
        # Terminal whose cwd/font signals we follow, and their handler ids
        self._watched_terminal = None
        self._watch_handlers: Tuple[int, ...] = ()
        # Terminals turn "live" asynchronously (process spawn, SSH login):
        # the registry tells us when that happens.
        window.terminal_manager.registry.add_change_listener(self._on_registry_changed)

    # -- public API -------------------------------------------------------

    def refresh(self) -> None:
        """Re-evaluate the active terminal (tab switch, focus, zoom, connect)."""
        self._evaluate()

    def set_monitor_active(self, active: bool) -> None:
        """The monitor panel needs data even when the status bar is hidden."""
        if self._monitor_active != active:
            self._monitor_active = active
            self._sync_poller()

    def set_status_bar_visible(self, visible: bool) -> None:
        self.status_bar.set_visible(visible)
        self._sync_poller()

    def shutdown(self) -> None:
        self._shut_down = True
        self._unwatch_terminal()
        self._stop_poller()

    # -- internals --------------------------------------------------------

    def _active_terminal(self):
        """Terminal of the visible tab."""
        return self.window.tab_manager.get_selected_terminal()

    def _on_registry_changed(self) -> None:
        """Registry callbacks may come from any thread: re-evaluate on idle."""
        if self._refresh_pending or self._shut_down:
            return
        self._refresh_pending = True
        GLib.idle_add(self._refresh_idle)

    def _refresh_idle(self) -> bool:
        self._refresh_pending = False
        self._evaluate()
        return GLib.SOURCE_REMOVE

    def _watch_terminal(self, terminal) -> None:
        """Follow the active terminal's working directory and font scale."""
        if terminal is self._watched_terminal:
            return
        self._unwatch_terminal()
        if terminal is None:
            return
        self._watched_terminal = terminal
        if HAS_TERMPROPS:
            cwd_handler = terminal.connect(
                "termprop-changed", self._on_termprop_changed
            )
        else:
            cwd_handler = terminal.connect(
                "current-directory-uri-changed", self._on_terminal_changed
            )
        self._watch_handlers = (
            cwd_handler,
            terminal.connect("notify::font-scale", self._on_terminal_changed),
        )

    def _unwatch_terminal(self) -> None:
        terminal, handlers = self._watched_terminal, self._watch_handlers
        self._watched_terminal, self._watch_handlers = None, ()
        for handler in handlers:
            if GObject.signal_handler_is_connected(terminal, handler):
                terminal.disconnect(handler)

    def _on_termprop_changed(self, terminal, prop: str) -> None:
        if prop == Vte.TERMPROP_CURRENT_DIRECTORY_URI:
            self._on_terminal_changed(terminal)

    def _on_terminal_changed(self, terminal, *_args) -> None:
        if terminal is self._watched_terminal:
            self._update_terminal_info(terminal, self._signature_kind())
            self._sync_disk_path(terminal)

    def _signature_kind(self) -> str:
        return self._signature[1] if self._signature else "none"

    def _describe(
        self, terminal
    ) -> Tuple[Optional[int], str, bool, Optional[SessionItem]]:
        if terminal is None:
            return None, "none", False, None
        terminal_id = getattr(terminal, "terminal_id", None)
        info = (
            self.window.terminal_manager.registry.get_terminal_info(terminal_id)
            if terminal_id is not None
            else None
        )
        if not info:
            return terminal_id, "none", False, None
        identifier = info.get("identifier")
        session = identifier if isinstance(identifier, SessionItem) else None
        live = info.get("status") in LIVE_TERMINAL_STATUSES
        return terminal_id, info.get("type", "none"), live, session

    def _evaluate(self) -> None:
        if self._shut_down:
            return
        terminal = self._active_terminal()
        self._watch_terminal(terminal)
        terminal_id, kind, live, session = self._describe(terminal)
        self._update_terminal_info(terminal, kind)
        self._sync_disk_path(terminal)

        signature: _Signature = (terminal_id, kind, live)
        if signature == self._signature:
            return
        self._signature = signature
        self._session = session

        self._stop_poller()
        self.status_bar.set_metrics(None)
        # Charts are kept per terminal: only terminals that are gone are dropped.
        self.monitor_panel.set_terminal(terminal_id)
        self._forget_dead_terminals()

        cached = self._metrics_cache.get(terminal_id) if live else None
        if cached is not None:
            # The bar only shows numbers that are still being refreshed
            if self._metrics_wanted(kind):
                self.status_bar.set_metrics(cached)
            self.monitor_panel.set_metrics(cached)
        elif terminal_id is not None:
            self._metrics_cache.pop(terminal_id, None)

        name = session.name if session else ""
        self.monitor_panel.set_title(name)

        self._show_connection_state(kind, live)

        self._start_poller(signature, session)

    def _show_connection_state(self, kind: str, live: bool) -> None:
        bar = self.status_bar
        connected = bar.CONNECTED if live else bar.DISCONNECTED
        if kind == "ssh":
            bar.set_connection(connected)
        elif kind == "sftp":
            bar.set_connection(
                connected, _("SFTP connected") if live else _("Disconnected")
            )
        elif kind == "local":
            bar.set_connection(bar.LOCAL)
        else:
            bar.set_connection(bar.NONE)

    def _update_terminal_info(self, terminal, kind: str) -> None:
        if terminal is None:
            self.status_bar.set_terminal_info(None, None, None)
            return
        font_size = None
        font = terminal.get_font()
        if font is not None and font.get_size() > 0:
            font_size = round(
                font.get_size() / Pango.SCALE * terminal.get_font_scale(), 1
            )
        shell = None
        if kind == "local":
            shell = os.path.basename(os.environ.get("SHELL", "")) or None
            if shell:
                shell = shell.capitalize()
        # VTE is UTF-8 only; the encoding is fixed
        self.status_bar.set_terminal_info("UTF-8", shell, font_size)

    @staticmethod
    def _terminal_cwd(terminal) -> str:
        if terminal is None:
            return "/"
        info = parse_directory_uri(_directory_uri(terminal))
        return info.path if info and info.path else "/"

    def _sync_disk_path(self, terminal) -> None:
        """Report the filesystem of the shell's current directory."""
        path = self._terminal_cwd(terminal)
        if path == self._disk_path:
            return
        self._disk_path = path
        if self._collector is not None:
            self._collector.disk_path = path
        if self._poller is not None:
            self._poller.poke()

    def _detail_wanted(self) -> bool:
        """Processes, per-core CPU and GPU are only collected when shown."""
        return self._monitor_active or self.monitor_panel.is_expanded()

    def _on_detail_changed(self) -> None:
        self._sync_poller()

    def _sync_poller(self) -> None:
        """Start/stop collection as visibility changes, without touching data.

        Closing the panel only stops sampling (when nothing else needs it);
        everything already collected stays until its terminal is closed.
        """
        if self._collector is not None:
            detail = self._detail_wanted()
            turned_on = detail and not self._collector.detail
            self._collector.detail = detail
            if turned_on and self._poller is not None:
                # Processes/GPU/cores were not being sampled: fetch them now
                # instead of waiting for the next 3 s tick.
                self._poller.poke()
        wanted = self._metrics_wanted(self._signature_kind())
        if wanted and self._poller is None and self._signature is not None:
            self._start_poller(self._signature, self._session)
        elif not wanted and self._poller is not None:
            self._stop_poller()
            # Nothing refreshes the bar any more: do not leave old numbers on it
            self.status_bar.set_metrics(None)

    def _terminal_alive(self, terminal_id: int) -> bool:
        info = self.window.terminal_manager.registry.get_terminal_info(terminal_id)
        return bool(info)

    def _forget_dead_terminals(self) -> None:
        self.monitor_panel.forget_terminals(self._terminal_alive)
        dead = [tid for tid in self._metrics_cache if not self._terminal_alive(tid)]
        for terminal_id in dead:
            del self._metrics_cache[terminal_id]

    def _metrics_wanted(self, kind: str) -> bool:
        """Remote hosts are only probed while the Monitor panel is open."""
        if kind == "ssh":
            return self._detail_wanted()
        return self.status_bar.get_visible() or self._detail_wanted()

    def _start_poller(
        self, signature: _Signature, session: Optional[SessionItem]
    ) -> None:
        if self._shut_down:
            # Panel toggles after shutdown (window closing) must not restart it.
            return
        _terminal_id, kind, live = signature
        if not live or not self._metrics_wanted(kind):
            if kind in ("ssh", "local") and not live:
                self.monitor_panel.set_unavailable(_("Not connected"))
            return

        from ..utils.system_metrics import (
            LocalMetricsCollector,
            MetricsPoller,
            RemoteMetricsCollector,
        )

        if kind == "local":
            collector = LocalMetricsCollector()
        elif kind == "ssh" and session is not None:
            spawner = self.window.terminal_manager.spawner
            collector = RemoteMetricsCollector(
                session, spawner._get_ssh_control_path(session)
            )
        else:
            self.monitor_panel.set_unavailable(
                _("Metrics are not available for this tab")
            )
            return

        collector.disk_path = self._disk_path
        collector.detail = self._detail_wanted()
        self._collector = collector
        self._poller = MetricsPoller(collector, interval=POLL_INTERVAL_SECONDS)
        self._poller.start(
            lambda metrics, sig=signature: GLib.idle_add(
                self._apply_sample, sig, metrics
            ),
            lambda message, sig=signature: GLib.idle_add(
                self._apply_error, sig, message
            ),
        )

    def _stop_poller(self) -> None:
        self._collector = None
        if self._poller is not None:
            try:
                self._poller.stop()
            finally:
                self._poller = None

    def _apply_sample(self, signature: _Signature, metrics: "SystemMetrics") -> bool:
        if signature != self._signature:
            return GLib.SOURCE_REMOVE
        terminal_id = signature[0]
        if terminal_id is not None:
            previous = self._metrics_cache.get(terminal_id)
            if previous is not None and not self._detail_wanted():
                # Detail (processes, cores, GPU) is only sampled while shown:
                # keep the last values instead of blanking them.
                from dataclasses import replace

                metrics = replace(
                    metrics,
                    core_percents=previous.core_percents,
                    procs_total=previous.procs_total,
                    top_cpu=previous.top_cpu,
                    top_mem=previous.top_mem,
                    gpu=previous.gpu,
                )
            if len(self._metrics_cache) > 64:
                self._metrics_cache.pop(next(iter(self._metrics_cache)))
            self._metrics_cache[terminal_id] = metrics
        if self._metrics_wanted(signature[1]):
            self.status_bar.set_metrics(metrics)
        self.monitor_panel.set_metrics(metrics)
        return GLib.SOURCE_REMOVE

    def _apply_error(self, signature: _Signature, message: str) -> bool:
        if signature != self._signature:
            return GLib.SOURCE_REMOVE
        self.status_bar.set_metrics(None)
        self.monitor_panel.set_unavailable(message)
        return GLib.SOURCE_REMOVE
