"""GTK statistics dashboard backed by local session history."""

from __future__ import annotations

from datetime import datetime

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

from faugus.statistics import SessionHistory, build_game_activity, build_statistics, export_statistics
from faugus.play_goals import goal_summary
from faugus.window_utils import add_close_button, utility_header


def format_duration(seconds):
    seconds = max(0, int(seconds or 0))
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    return f"{minutes}m"


class BarChart(Gtk.DrawingArea):
    def __init__(self, values, labels, height=180):
        super().__init__()
        self.values = list(values)
        self.labels = list(labels)
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)

    def _draw(self, _area, cr, width, height):
        if not self.values:
            return
        maximum = max(self.values) or 1
        baseline = height - 26
        chart_height = max(1, baseline - 10)
        slot = width / len(self.values)
        bar_width = max(2, slot * 0.64)

        found, color = self.get_style_context().lookup_color("accent_color")
        if found:
            cr.set_source_rgba(color.red, color.green, color.blue, 0.9)
        else:
            cr.set_source_rgba(0.2, 0.55, 0.95, 0.9)
        for index, value in enumerate(self.values):
            bar_height = chart_height * (value / maximum)
            x = index * slot + (slot - bar_width) / 2
            cr.rectangle(x, baseline - bar_height, bar_width, bar_height)
            cr.fill()

        cr.set_font_size(10)
        found, text_color = self.get_style_context().lookup_color("window_fg_color")
        if found:
            cr.set_source_rgba(
                text_color.red, text_color.green, text_color.blue, 0.7
            )
        else:
            cr.set_source_rgba(0.7, 0.7, 0.7, 1)
        for index, label in enumerate(self.labels):
            if not label:
                continue
            extents = cr.text_extents(label)
            x = index * slot + (slot - extents.width) / 2
            cr.move_to(x, height - 7)
            cr.show_text(label)


class GameActivityWindow(Gtk.Window):
    """On-demand detail view for one game's locally recorded sessions."""

    def __init__(self, parent, detail):
        title = detail.get("title") or detail.get("game_id") or "Game activity"
        super().__init__(title=f"{title} activity", transient_for=parent, modal=True)
        self.set_default_size(520, 520)
        utility_header(self, f"{title} activity")
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.add_css_class("statistics-dashboard")
        content.append(Gtk.Label(
            label=(
                f"{detail.get('session_count', 0)} sessions · "
                f"{format_duration(detail.get('total_seconds', 0))} total · "
                f"{format_duration(detail.get('longest_session_seconds', 0))} longest"
            ),
            xalign=0,
        ))
        first = detail.get("first_started_at")
        last = detail.get("last_ended_at")
        if first and last:
            content.append(Gtk.Label(
                label=(
                    f"First session: {datetime.fromisoformat(first).strftime('%Y-%m-%d %H:%M')}\n"
                    f"Last session: {datetime.fromisoformat(last).strftime('%Y-%m-%d %H:%M')}"
                ),
                xalign=0,
            ))
        sessions = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        sessions.add_css_class("boxed-list")
        for item in detail.get("sessions", []):
            started = datetime.fromisoformat(item["started_at"])
            row = Gtk.ListBoxRow()
            row.set_child(Gtk.Label(
                label=(
                    f"{started.strftime('%Y-%m-%d %H:%M')} · "
                    f"{format_duration(item.get('duration_seconds', 0))} · "
                    f"{item.get('runner') or 'Unknown'}"
                ),
                xalign=0,
                margin_top=8,
                margin_bottom=8,
                margin_start=10,
                margin_end=10,
            ))
            sessions.append(row)
        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_child(sessions)
        content.append(scrolled)
        self.set_child(content)


class StatisticsWindow(Gtk.Window):
    def __init__(self, parent, games, history_path):
        super().__init__(title="Statistics", transient_for=parent)
        self.set_default_size(900, 700)
        self.games = [dict(game) for game in games]
        self.history = SessionHistory(history_path)
        self.activity_window = None
        self.clear_pending = False

        header = Gtk.HeaderBar()
        title = Gtk.Label(label="Statistics")
        title.add_css_class("title")
        header.set_title_widget(title)
        add_close_button(self, header)

        export_button = Gtk.Button(label="Export")
        export_button.set_tooltip_text("Export a JSON snapshot of your local session history")
        export_button.connect("clicked", self._export)
        header.pack_start(export_button)
        self.clear_button = Gtk.Button(label="Clear history")
        self.clear_button.add_css_class("destructive-action")
        self.clear_button.set_tooltip_text(
            "Remove recorded sessions; lifetime game playtime is preserved"
        )
        self.clear_button.connect("clicked", self._confirm_clear)
        header.pack_end(self.clear_button)
        self.set_titlebar(header)

        self.scrolled = Gtk.ScrolledWindow()
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.set_child(self.scrolled)
        self._reload()

    def _reload(self):
        sessions = self.history.load()
        snapshot = build_statistics(sessions, self.games)
        weekly_goal = goal_summary(snapshot.last_7_days_seconds)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content.set_margin_top(18)
        content.set_margin_bottom(24)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.add_css_class("statistics-dashboard")

        notice = Gtk.Label(
            label=(
                "Lifetime totals can include imported launcher data. Activity charts "
                "only use sessions recorded locally by this launcher."
            ),
            xalign=0,
            wrap=True,
        )
        notice.add_css_class("dim-label")
        content.append(notice)

        cards = Gtk.Grid(column_spacing=10, row_spacing=10)
        card_data = (
            ("Lifetime playtime", format_duration(snapshot.lifetime_total_seconds)),
            ("Last 30 days", format_duration(snapshot.last_30_days_seconds)),
            (
                "Weekly goal",
                f"{format_duration(weekly_goal['seconds'])} / "
                f"{format_duration(weekly_goal['goal_seconds'])}"
                if not weekly_goal["completed"]
                else "Complete",
            ),
            ("Recorded sessions", str(snapshot.session_count)),
            ("Current streak", f"{snapshot.current_streak_days} days"),
            ("Average session", format_duration(snapshot.average_session_seconds)),
            ("Longest session", format_duration(snapshot.longest_session_seconds)),
            ("Active days", str(snapshot.active_days)),
            ("Never played", str(snapshot.never_played_count)),
        )
        if snapshot.most_played_weekday:
            card_data += (("Most active day", snapshot.most_played_weekday["label"]),)
        if snapshot.most_played_hour:
            card_data += (("Peak start hour", snapshot.most_played_hour["label"]),)
        if snapshot.recent_trend:
            direction = snapshot.recent_trend.get("direction", "steady")
            change = snapshot.recent_trend.get("change_seconds", 0)
            card_data += (("30-day trend", f"{direction.title()} · {format_duration(abs(change))}"),)
        for index, (label, value) in enumerate(card_data):
            cards.attach(self._card(label, value), index % 4, index // 4, 1, 1)
        content.append(cards)

        leader = snapshot.most_played_lifetime_game
        if leader:
            content.append(self._section_title("Most played"))
            content.append(Gtk.Label(
                label=f"{leader['title']} · {format_duration(leader['seconds'])}",
                xalign=0,
            ))

        for heading, breakdown in (("Playtime by runner", snapshot.by_runner), ("Playtime by source", snapshot.by_source)):
            if not breakdown:
                continue
            content.append(self._section_title(heading))
            breakdown_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            breakdown_list.add_css_class("boxed-list")
            for name, seconds in sorted(breakdown.items(), key=lambda item: item[1], reverse=True):
                row = Gtk.ListBoxRow()
                box = Gtk.Box(spacing=12)
                box.set_margin_top(7)
                box.set_margin_bottom(7)
                box.set_margin_start(10)
                box.set_margin_end(10)
                label = Gtk.Label(label=str(name or "Unknown"), xalign=0)
                label.set_hexpand(True)
                box.append(label)
                box.append(Gtk.Label(label=format_duration(seconds), xalign=1))
                row.set_child(box)
                breakdown_list.append(row)
            content.append(breakdown_list)

        content.append(self._section_title("Last 30 days"))
        daily_items = list(snapshot.daily_seconds.items())
        daily_labels = [
            datetime.fromisoformat(day).strftime("%d") if index % 5 == 0 else ""
            for index, (day, _value) in enumerate(daily_items)
        ]
        content.append(BarChart([value for _day, value in daily_items], daily_labels))

        content.append(self._section_title("Playtime by weekday"))
        content.append(BarChart(
            snapshot.weekday_seconds,
            ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
            height=160,
        ))

        content.append(self._section_title("Playtime by start hour"))
        hour_labels = [f"{hour:02d}" if hour % 3 == 0 else "" for hour in range(24)]
        content.append(BarChart(snapshot.hourly_seconds, hour_labels, height=160))

        content.append(self._section_title("Games"))
        game_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        game_list.add_css_class("boxed-list")
        for game in sorted(self.games, key=lambda item: int(item.get("playtime", 0) or 0), reverse=True):
            game_id = str(game.get("gameid", ""))
            recorded = snapshot.by_game.get(game_id, {})
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=12)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(10)
            box.set_margin_end(10)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            title = Gtk.Label(label=str(game.get("title") or game_id), xalign=0)
            title.add_css_class("heading")
            labels.append(title)
            source = str(game.get("source") or "direct").title()
            labels.append(Gtk.Label(label=source, xalign=0, css_classes=["dim-label"]))
            if recorded:
                first = datetime.fromisoformat(recorded["first_started_at"]).strftime("%Y-%m-%d")
                last = datetime.fromisoformat(recorded["last_ended_at"]).strftime("%Y-%m-%d")
                labels.append(Gtk.Label(
                    label=f"First session {first} · Last session {last}",
                    xalign=0,
                    css_classes=["dim-label"],
                ))
            box.append(labels)
            lifetime = format_duration(game.get("playtime", 0))
            sessions_text = f" · {recorded.get('sessions', 0)} sessions" if recorded else ""
            box.append(Gtk.Label(label=f"{lifetime}{sessions_text}", xalign=1))
            if recorded:
                details = Gtk.Button(label="Details")
                details.connect("clicked", self._open_activity, game_id)
                box.append(details)
            row.set_child(box)
            game_list.append(row)
        content.append(game_list)

        self.message = Gtk.Label(xalign=0)
        content.append(self.message)
        self.scrolled.set_child(content)

    def _open_activity(self, _button, game_id):
        existing = self.activity_window
        if existing is not None and existing.get_visible():
            existing.present()
            return
        detail = build_game_activity(self.history.load(), game_id)
        self.activity_window = GameActivityWindow(self, detail)
        self.activity_window.connect(
            "close-request", lambda *_: setattr(self, "activity_window", None)
        )
        self.activity_window.present()

    @staticmethod
    def _section_title(text):
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("title-3")
        return label

    @staticmethod
    def _card(label, value):
        frame = Gtk.Frame(hexpand=True)
        frame.add_css_class("dashboard-card")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        value_label = Gtk.Label(label=value, xalign=0)
        value_label.add_css_class("title-2")
        box.append(value_label)
        caption = Gtk.Label(label=label, xalign=0)
        caption.add_css_class("dim-label")
        box.append(caption)
        frame.set_child(box)
        return frame

    def _export(self, _button):
        chooser = Gtk.FileChooserNative(
            title="Export statistics snapshot",
            transient_for=self,
            action=Gtk.FileChooserAction.SAVE,
            accept_label="Export",
            cancel_label="Cancel",
        )
        chooser.set_current_name("larp-launcher-statistics.json")

        def response(dialog, response_id):
            if response_id == Gtk.ResponseType.ACCEPT:
                try:
                    export_statistics(
                        self.history.load(),
                        dialog.get_file().get_path(),
                        games=self.games,
                    )
                    self.message.set_text("Statistics snapshot exported.")
                except OSError as error:
                    self.message.set_text(f"Export failed: {error}")
            dialog.destroy()

        chooser.connect("response", response)
        chooser.show()

    def _confirm_clear(self, _button):
        # Keep this destructive action in the existing statistics window.  A
        # modal MessageDialog is especially disruptive on tiling compositors,
        # so use a deliberate two-click confirmation in the header instead.
        if not self.clear_pending:
            self.clear_pending = True
            self.clear_button.set_label("Confirm clear")
            self.message.set_text(
                "Click Confirm clear again to remove recorded sessions. "
                "Lifetime playtime is preserved."
            )

            def reset_confirmation():
                if self.clear_pending:
                    self.clear_pending = False
                    self.clear_button.set_label("Clear history")
                return GLib.SOURCE_REMOVE

            GLib.timeout_add_seconds(5, reset_confirmation)
            return

        self.clear_pending = False
        self.history.clear()
        self.clear_button.set_label("Clear history")
        self._reload()
