from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.statistics import (
    SessionHistory,
    SessionRecord,
    build_game_activity,
    build_statistics,
    export_statistics,
    statistics_summary,
)
from faugus.statistics_window import format_duration


def session(game_id, title, started_at, duration, runner="GE-Proton", source="direct"):
    start = datetime.fromisoformat(started_at)
    end = start.timestamp() + duration
    return SessionRecord(
        game_id=game_id,
        title=title,
        started_at=start.isoformat(),
        ended_at=datetime.fromtimestamp(end, tz=start.tzinfo).isoformat(),
        duration_seconds=duration,
        runner=runner,
        source=source,
    )


class SessionHistoryTests(unittest.TestCase):
    def test_round_trip_skips_a_partial_line(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sessions.jsonl"
            history = SessionHistory(path)
            expected = session("a", "Alpha", "2026-12-04T10:00:00+00:00", 3600)
            history.append(expected)
            with path.open("a", encoding="utf-8") as handle:
                handle.write('{"unfinished":')

            self.assertEqual(history.load(), [expected])
            next_session = session("b", "Beta", "2026-12-04T12:00:00+00:00", 60)
            history.append(next_session)
            self.assertEqual(history.load(), [expected, next_session])
            self.assertIn('{"unfinished":\n', path.read_text())

    def test_export_is_readable_json(self):
        with TemporaryDirectory() as directory:
            history = SessionHistory(Path(directory) / "sessions.jsonl")
            history.append(session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60))
            export_path = Path(directory) / "export.json"
            history.export(export_path)

            exported = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(exported["schema_version"], 1)
            self.assertEqual(exported["sessions"][0]["title"], "Alpha")

    def test_invalid_utf8_history_does_not_hide_later_sessions(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "history.jsonl"
            path.write_bytes(b"\xff broken\n")
            history = SessionHistory(path)
            record = session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60)
            history.append(record)
            self.assertEqual(history.load(), [record])
            self.assertTrue(path.read_bytes().startswith(b"\xff broken\n"))


class StatisticsTests(unittest.TestCase):
    def test_formats_durations_for_the_dashboard(self):
        self.assertEqual(format_duration(0), "0m")
        self.assertEqual(format_duration(3599), "59m")
        self.assertEqual(format_duration(3660), "1h 1m")

    def test_builds_activity_and_lifetime_statistics_separately(self):
        sessions = [
            session("a", "Alpha", "2026-12-04T10:00:00+00:00", 3600),
            session("a", "Alpha", "2026-12-03T20:00:00+00:00", 1800),
            session("a", "Alpha", "2026-12-01T08:00:00+00:00", 7200),
            session("b", "Beta", "2026-11-20T11:00:00+00:00", 900,
                    runner="Proton-CachyOS", source="steam"),
        ]
        games = [
            {"gameid": "a", "title": "Alpha", "playtime": 10000},
            {"gameid": "b", "title": "Beta", "playtime": 0},
            {"gameid": "c", "title": "Gamma", "playtime": 30000},
        ]

        result = build_statistics(
            sessions,
            games,
            now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc),
        )

        self.assertEqual(result.recorded_total_seconds, 13500)
        self.assertEqual(result.last_7_days_seconds, 12600)
        self.assertEqual(result.last_30_days_seconds, 13500)
        self.assertEqual(result.session_count, 4)
        self.assertEqual(result.average_session_seconds, 3375)
        self.assertEqual(result.longest_session_seconds, 7200)
        self.assertEqual(result.current_streak_days, 2)
        self.assertEqual(result.longest_streak_days, 2)
        self.assertEqual(result.lifetime_total_seconds, 40000)
        self.assertEqual(result.played_game_count, 2)
        self.assertEqual(result.never_played_count, 1)
        self.assertEqual(result.most_played_recorded_game["game_id"], "a")
        self.assertEqual(result.most_played_lifetime_game["game_id"], "c")
        self.assertEqual(result.daily_seconds["2026-12-04"], 3600)
        self.assertEqual(result.hourly_seconds[10], 3600)
        self.assertEqual(result.by_source["steam"], 900)
        self.assertEqual(result.most_played_date, {"date": "2026-12-01", "seconds": 7200})
        self.assertEqual(result.most_played_weekday["name"], "Tuesday")
        self.assertEqual(result.most_played_hour["label"], "8 AM")
        self.assertEqual(result.recent_trend["direction"], "up")
        self.assertEqual(result.first_played_at, "2026-11-20T11:00:00+00:00")
        self.assertEqual(result.last_played_at, "2026-12-04T11:00:00+00:00")

    def test_snapshot_payloads_are_json_safe_and_summary_is_compact(self):
        result = build_statistics(
            [session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60)],
            now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc),
        )
        encoded = json.dumps(result.to_dict())
        summary = result.summary()
        json.dumps(summary)
        self.assertIn("highlights", summary)
        self.assertNotIn("by_game", summary)
        self.assertIn('"hourly_seconds": [', encoded)

    def test_statistics_export_contains_snapshot_and_summary(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "statistics.json"
            export_statistics(
                [session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60)],
                destination,
                now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc),
            )
            exported = json.loads(destination.read_text(encoding="utf-8"))
            self.assertEqual(exported["schema_version"], 1)
            self.assertEqual(exported["snapshot"]["session_count"], 1)
            self.assertEqual(exported["summary"]["activity"]["sessions"], 1)

    def test_statistics_summary_helper_accepts_generators(self):
        payload = statistics_summary(
            (item for item in [session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60)]),
            now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(payload["totals"]["recorded_seconds"], 60)

    def test_empty_history_is_valid(self):
        result = build_statistics(
            [],
            [],
            now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(result.session_count, 0)
        self.assertEqual(result.current_streak_days, 0)
        self.assertIsNone(result.most_played_recorded_game)

    def test_game_activity_detail_is_bounded_and_chronological(self):
        sessions = [
            session("a", "Alpha", "2026-12-04T10:00:00+00:00", 60),
            session("a", "Alpha", "2026-12-01T10:00:00+00:00", 120),
        ]
        detail = build_game_activity(sessions, "a", limit=1)
        self.assertEqual(detail["session_count"], 2)
        self.assertEqual(detail["total_seconds"], 180)
        self.assertEqual(detail["first_started_at"], "2026-12-01T10:00:00+00:00")
        self.assertEqual(len(detail["sessions"]), 1)
        self.assertEqual(detail["sessions"][0]["started_at"], "2026-12-04T10:00:00+00:00")

    def test_game_activity_for_unknown_game_is_empty(self):
        self.assertEqual(build_game_activity([], "unknown")["session_count"], 0)

    def test_rejects_zero_length_sessions(self):
        with self.assertRaises(ValueError):
            session("a", "Alpha", "2026-12-04T10:00:00+00:00", 0)


if __name__ == "__main__":
    unittest.main()
