"""Integrated session overview backed by the launcher's existing session data."""
from datetime import datetime
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.game_catalog import format_game_title
from faugus.session_center import build_active_sessions, format_elapsed
from faugus.session_center_window import SessionCenterWindow
from faugus.statistics import SessionHistory


def _label(text, style=None):
    result = Gtk.Label(label=text, xalign=0, wrap=True)
    if style:
        result.add_css_class(style)
    return result


def _clear(box):
    while box.get_first_child():
        box.remove(box.get_first_child())


class SessionsPage(Gtk.Box):
    def __init__(self, owner):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.owner = owner
        self.add_css_class("sessions-page")
        self.set_hexpand(True)
        self.set_vexpand(True)
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        body.add_css_class("sessions-body")
        scroll.set_child(body)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        heading.append(_label("Sessions", "brand-title"))
        heading.append(_label("Monitor active games and recent activity.", "brand-subtitle"))
        body.append(heading)
        section = Gtk.Box(spacing=12)
        title = _label("Active sessions", "detail-section-title")
        title.set_hexpand(True)
        section.append(title)
        self.active_count = _label("", "brand-subtitle")
        section.append(self.active_count)
        body.append(section)
        self.active = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.append(self.active)
        body.append(_label("Recent history", "detail-section-title"))
        self.history = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.append(self.history)
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self.timer = None
        self._active_signature = None
        self._duration_labels = {}

    def _on_map(self, *_):
        self.refresh()
        if self.timer is None:
            self.timer = GLib.timeout_add_seconds(5, self._tick)

    def _on_unmap(self, *_):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def _tick(self):
        self.refresh_active()
        return GLib.SOURCE_CONTINUE

    def refresh(self):
        self.refresh_active()
        self.refresh_history()

    def refresh_active(self):
        owner = self.owner
        games = [vars(game) for game in owner.games]
        sessions = build_active_sessions(owner.running, games, owner.play_sessions,
                                          SessionCenterWindow._process_starts(owner.running))
        signature = tuple((session.game_id, session.title, session.runner, session.pid) for session in sessions)
        if signature == self._active_signature:
            for session in sessions:
                self._duration_labels[session.game_id].set_text(self._session_detail(session))
            return
        self._active_signature = signature
        self._duration_labels = {}
        _clear(self.active)
        self.active_count.set_text(f"{len(sessions)} running")
        self.active_count.set_visible(bool(sessions))
        if not sessions:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            empty.add_css_class("session-empty")
            title = Gtk.Label(label="No active games", xalign=0)
            title.add_css_class("detail-section-title")
            empty.append(title)
            empty.append(Gtk.Label(label="Running games will appear here.", xalign=0, css_classes=["brand-subtitle"]))
            browse = Gtk.Button(label="Browse library", halign=Gtk.Align.START)
            browse.connect("clicked", lambda *_: owner.apply_quick_filter("all", ""))
            empty.append(browse)
            self.active.append(empty)
            return
        for session in sessions:
            row = Gtk.Box(spacing=18)
            row.add_css_class("session-row")
            copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
            game = next((g for g in owner.games if str(g.gameid) == session.game_id), None)
            copy.append(_label(owner.catalog.title(game) if game else format_game_title(session.title), "session-title"))
            duration = _label(self._session_detail(session), "brand-subtitle")
            self._duration_labels[session.game_id] = duration
            copy.append(duration)
            row.append(copy)
            stop = Gtk.Button(label="Stop", valign=Gtk.Align.CENTER)
            stop.set_tooltip_text("Stop this game")
            stop.connect("clicked", lambda _, game_id=session.game_id: self._stop(game_id))
            row.append(stop)
            self.active.append(row)

    @staticmethod
    def _session_detail(session):
        detail = f"{format_elapsed(session.elapsed_seconds)} elapsed · {session.runner}"
        return detail + (f" · PID {session.pid}" if session.pid else "")

    def _stop(self, game_id):
        self.owner.stop_session_from_center(game_id)
        self.refresh()

    def refresh_history(self):
        _clear(self.history)
        try:
            records = SessionHistory(Path(self.owner.session_history_path)).load()
        except OSError:
            self.history.append(_label("Session history could not be read. Try opening this page again.", "brand-subtitle"))
            return
        if not records:
            self.history.append(_label("No recorded sessions yet. Completed sessions will appear here.", "brand-subtitle"))
            return
        for record in sorted(records, key=lambda item: item.ended_at, reverse=True)[:20]:
            row = Gtk.Box(spacing=12)
            row.add_css_class("session-history-row")
            title = _label(format_game_title(record.title), "session-title")
            title.set_hexpand(True)
            row.append(title)
            try:
                date = datetime.fromisoformat(record.ended_at).strftime("%d %b %Y · %H:%M")
            except ValueError:
                date = record.ended_at
            row.append(_label(f"{date}  ·  {format_elapsed(record.duration_seconds)}", "brand-subtitle"))
            self.history.append(row)
