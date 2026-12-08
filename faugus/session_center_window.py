"""GTK window for the user's currently running games."""

from __future__ import annotations

import os
from datetime import datetime, timezone

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.session_center import ActiveSession, build_active_sessions, format_elapsed
from faugus.utils import load_json_file
from faugus.window_utils import utility_header
from faugus.game_catalog import format_game_title


class SessionCenterWindow(Gtk.Window):
    """A read-only, user-triggered view of active launcher sessions."""

    def __init__(self, parent, running_path, games, play_sessions, on_stop=None):
        super().__init__(title="Session Center", transient_for=parent)
        self.set_default_size(620, 460)
        self.running_path = os.fspath(running_path)
        self.games = [dict(game) for game in games if isinstance(game, dict)]
        self.play_sessions = play_sessions
        self.on_stop = on_stop
        self._refresh_source = None
        header = utility_header(self, "Session Center")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(18)
        root.set_margin_end(18)
        self.set_child(root)

        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text("Refresh active sessions")
        refresh.update_property([Gtk.AccessibleProperty.LABEL], ["Refresh active sessions"])
        refresh.connect("clicked", lambda *_: self.refresh())
        header.pack_start(refresh)

        self.summary = Gtk.Label(label="", xalign=0)
        self.summary.add_css_class("dim-label")
        root.append(self.summary)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll.set_child(self.rows)
        root.append(scroll)
        self.refresh()

        # Keep elapsed times fresh while this user-opened window is visible.
        self._refresh_source = GLib.timeout_add_seconds(5, self._on_timer)
        self.connect("close-request", self._on_close)

    def _on_timer(self):
        if not self.get_visible():
            return GLib.SOURCE_REMOVE
        self.refresh()
        return GLib.SOURCE_CONTINUE

    def _on_close(self, *_args):
        if self._refresh_source is not None:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = None
        return False

    def refresh(self):
        running = load_json_file(self.running_path, {})
        sessions = build_active_sessions(
            running,
            self.games,
            self.play_sessions,
            self._process_starts(running),
        )
        self._populate(sessions)

    @staticmethod
    def _process_starts(running):
        """Read process creation times as a restart-safe fallback."""
        try:
            import psutil
        except ImportError:
            return {}
        starts = {}
        if not isinstance(running, dict):
            return starts
        for game_id, raw_pid in running.items():
            pid = raw_pid.get("pid") if isinstance(raw_pid, dict) else raw_pid
            try:
                starts[str(game_id)] = datetime.fromtimestamp(
                    psutil.Process(int(pid)).create_time(), tz=timezone.utc
                )
            except (TypeError, ValueError, OverflowError, OSError, psutil.Error):
                continue
        return starts

    def _populate(self, sessions: list[ActiveSession]):
        child = self.rows.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.rows.remove(child)
            child = following
        count = len(sessions)
        self.summary.set_text(f"{count} active game" + ("" if count == 1 else "s"))
        if not sessions:
            empty = Gtk.Label(label="No games are currently running.", xalign=0)
            empty.add_css_class("dim-label")
            self.rows.append(empty)
            return
        for session in sessions:
            self.rows.append(self._row(session))

    def _row(self, session: ActiveSession):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        row.add_css_class("card")
        row.set_margin_top(3)
        row.set_margin_bottom(3)
        row.set_margin_start(3)
        row.set_margin_end(3)
        title = Gtk.Label(label=format_game_title(session.title), xalign=0)
        title.add_css_class("heading")
        title.set_margin_top(8)
        title.set_margin_start(10)
        title.set_margin_end(10)
        row.append(title)
        runner = f"Runner: {session.runner}"
        if session.pid:
            runner += f" · PID {session.pid}"
        details = Gtk.Label(
            label=f"{format_elapsed(session.elapsed_seconds)} elapsed · {runner}",
            xalign=0,
        )
        details.add_css_class("dim-label")
        details.set_margin_bottom(8)
        details.set_margin_start(10)
        details.set_margin_end(10)
        row.append(details)
        if self.on_stop is not None:
            stop = Gtk.Button(label="Stop")
            stop.add_css_class("destructive-action")
            stop.set_halign(Gtk.Align.END)
            stop.set_margin_bottom(8)
            stop.set_margin_end(10)
            stop.connect("clicked", lambda *_: self._stop(session.game_id))
            row.append(stop)
        return row

    def _stop(self, game_id):
        self.on_stop(game_id)
        self.refresh()
