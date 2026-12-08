"""GTK statistics dashboard backed by local session history."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

from faugus.statistics import SessionHistory, build_game_activity, build_statistics, export_statistics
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


class StatisticsDashboard:
    """Shared dashboard behavior for the shell and legacy standalone view."""

    def _reload(self):
        sessions = self.history.load()
        snapshot = build_statistics(sessions, self.games)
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
        self.message = Gtk.Label(xalign=0, wrap=True)
        self.message.set_visible(False)
        content.append(self.message)

        cards = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                            min_children_per_line=1, max_children_per_line=3,
                            column_spacing=10, row_spacing=10)
        cards.set_valign(Gtk.Align.START)
        card_data = (
            ("Lifetime playtime", format_duration(snapshot.lifetime_total_seconds)),
            ("Last 30 days", format_duration(snapshot.last_30_days_seconds)),
            ("Recorded sessions", str(snapshot.session_count)),
            ("Average session", format_duration(snapshot.average_session_seconds)),
            ("Longest session", format_duration(snapshot.longest_session_seconds)),
            ("Active days", str(snapshot.active_days)),
        ) if snapshot.session_count else (
            ("Lifetime playtime", format_duration(snapshot.lifetime_total_seconds)),
            ("Never played", str(snapshot.never_played_count)),
        )
        self.clear_button.set_sensitive(snapshot.session_count > 0)
        for caption, value in card_data:
            card = self._card(caption, value)
            card.set_size_request(180, -1)
            cards.append(card)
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

        if snapshot.session_count:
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

        else:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty.add_css_class("utility-empty")
            empty.append(Gtk.Label(label="Your activity starts with your next session", xalign=0, css_classes=["title-3"]))
            empty.append(Gtk.Label(label="Play a game through Larp to build your local activity charts. Imported lifetime playtime stays available above.", xalign=0, wrap=True, css_classes=["preferences-description"]))
            if hasattr(self, "owner"):
                browse = Gtk.Button(label="Browse library", halign=Gtk.Align.START)
                browse.connect("clicked", lambda *_: self.owner.apply_quick_filter("all", ""))
                empty.append(browse)
            content.append(empty)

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
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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
                    self.message.set_visible(True)
                except OSError as error:
                    self.message.set_text(f"Export failed: {error}")
                    self.message.set_visible(True)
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
            self.message.set_visible(True)
            self.message.set_text(
                "Click Confirm clear again to remove recorded sessions. "
                "Lifetime playtime is preserved."
            )

            def reset_confirmation():
                if self.clear_pending:
                    self.clear_pending = False
                    self.clear_button.set_label("Clear history")
                    self.message.set_visible(False)
                return GLib.SOURCE_REMOVE

            GLib.timeout_add_seconds(5, reset_confirmation)
            return

        self.clear_pending = False
        try:
            self.history.clear()
        except OSError as error:
            self.message.set_text(f"Could not clear history: {error}")
            self.message.set_visible(True)
            self.clear_button.set_label("Clear history")
            return
        self.clear_button.set_label("Clear history")
        self._reload()


class StatisticsWindow(StatisticsDashboard, Gtk.Window):
    def __init__(self, parent, games, history_path):
        super().__init__(title="Statistics", transient_for=parent)
        self.set_default_size(900, 700)
        self.games = [dict(game, title=parent.catalog.title(SimpleNamespace(**game)) if hasattr(parent, "catalog") else game.get("title", "")) for game in games]
        self.history = SessionHistory(history_path)
        self.activity_window = None
        self.clear_pending = False

        header = utility_header(self, "Statistics")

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



class StatisticsPage(StatisticsDashboard, Gtk.Box):
    """Activity dashboard and game history inside the main application shell."""

    def __init__(self, parent, games, history_path):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner = parent
        self.games = [dict(game, title=parent.catalog.title(SimpleNamespace(**game)) if hasattr(parent, "catalog") else game.get("title", "")) for game in games]
        self.history = SessionHistory(history_path)
        self.clear_pending = False
        self.add_css_class("statistics-page")
        self.stack = Gtk.Stack(vexpand=True)
        self.append(self.stack)
        overview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        self.stack.add_named(overview, "overview")
        heading = Gtk.Box(spacing=12)
        heading.add_css_class("statistics-heading")
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        identity.append(Gtk.Label(label="Statistics", xalign=0, css_classes=["brand-title"]))
        identity.append(Gtk.Label(label="Your playtime and locally recorded activity.", xalign=0, wrap=True, css_classes=["brand-subtitle"]))
        heading.append(identity)
        export_button = Gtk.Button(label="Export")
        export_button.set_valign(Gtk.Align.START)
        export_button.set_tooltip_text("Export a JSON snapshot of your local session history")
        export_button.connect("clicked", self._export)
        heading.append(export_button)
        self.clear_button = Gtk.Button(label="Clear history")
        self.clear_button.set_valign(Gtk.Align.START)
        self.clear_button.set_tooltip_text("Remove recorded sessions; lifetime game playtime is preserved")
        self.clear_button.connect("clicked", self._confirm_clear)
        heading.append(self.clear_button)
        overview.append(heading)
        self.scrolled = Gtk.ScrolledWindow(vexpand=True)
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        overview.append(self.scrolled)
        self._reload()

    def _open_activity(self, _button, game_id):
        detail = build_game_activity(self.history.load(), game_id)
        previous = self.stack.get_child_by_name("activity")
        if previous:
            self.stack.remove(previous)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content.add_css_class("statistics-activity")
        scroll.set_child(content)
        back = Gtk.Button(label="Back to statistics", halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: self.stack.set_visible_child_name("overview"))
        content.append(back)
        title = next((game.get("title") for game in self.games if str(game.get("gameid", "")) == game_id), None) or detail.get("title") or game_id or "Game activity"
        content.append(Gtk.Label(label=f"{title} activity", xalign=0, wrap=True, css_classes=["brand-title"]))
        count = detail.get("session_count", 0)
        content.append(Gtk.Label(label=f"{count} {'session' if count == 1 else 'sessions'} · {format_duration(detail.get('total_seconds', 0))} total · {format_duration(detail.get('longest_session_seconds', 0))} longest", xalign=0, wrap=True, css_classes=["brand-subtitle"]))
        first, last = detail.get("first_started_at"), detail.get("last_ended_at")
        if first and last:
            content.append(Gtk.Label(label=f"First session {datetime.fromisoformat(first).strftime('%Y-%m-%d %H:%M')} · Last session {datetime.fromisoformat(last).strftime('%Y-%m-%d %H:%M')}", xalign=0, wrap=True, css_classes=["brand-subtitle"]))
        sessions = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        sessions.add_css_class("boxed-list")
        for item in detail.get("sessions", []):
            started = datetime.fromisoformat(item["started_at"])
            row = Gtk.Label(label=f"{started.strftime('%Y-%m-%d %H:%M')} · {format_duration(item.get('duration_seconds', 0))} · {item.get('runner') or 'Unknown'}", xalign=0, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
            sessions.append(row)
        content.append(sessions)
        self.stack.add_named(scroll, "activity")
        self.stack.set_visible_child_name("activity")
