"""Manual/CI display smoke test for the statistics dashboard."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.statistics import SessionHistory, SessionRecord
from faugus.statistics_window import StatisticsWindow


def main():
    temporary = TemporaryDirectory()
    history_path = Path(temporary.name) / "sessions.jsonl"
    now = datetime.now().astimezone()
    SessionHistory(history_path).append(SessionRecord(
        game_id="example",
        title="Example Game",
        started_at=(now - timedelta(hours=2)).isoformat(),
        ended_at=now.isoformat(),
        duration_seconds=7200,
        runner="GE-Proton",
        source="direct",
    ))
    games = [{
        "gameid": "example",
        "title": "Example Game",
        "playtime": 14400,
        "source": "direct",
    }]
    app = Gtk.Application(application_id="io.github.Faugus.StatisticsSmokeTest")

    def activate(application):
        parent = Gtk.ApplicationWindow(application=application)
        parent.set_default_size(320, 200)
        parent.present()
        window = StatisticsWindow(parent, games, history_path)
        window.present()
        GLib.timeout_add(3000, application.quit)

    app.connect("activate", activate)
    result = app.run([])
    temporary.cleanup()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
