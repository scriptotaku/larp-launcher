from datetime import datetime, timezone
import os
import time
import unittest

from faugus.session_center import build_active_sessions, format_elapsed


class SessionCenterTests(unittest.TestCase):
    def test_normalizes_running_entries_and_uses_play_session_start(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        sessions = build_active_sessions(
            {"alpha": 4242, "beta": {"pid": "3131"}},
            [
                {"gameid": "alpha", "title": "Alpha", "runner": "GE-Proton"},
                {"gameid": "beta", "title": "Beta", "runner": "Wine"},
            ],
            {"alpha": ("2026-12-07T11:30:00+00:00", 0)},
            now=now,
        )
        self.assertEqual([item.game_id for item in sessions], ["alpha", "beta"])
        self.assertEqual(sessions[0].elapsed_seconds, 1800)
        self.assertEqual(sessions[0].pid, 4242)
        self.assertEqual(sessions[1].pid, 3131)
        self.assertEqual(sessions[1].elapsed_seconds, 0)

    def test_unknown_game_and_malformed_start_remain_visible(self):
        sessions = build_active_sessions({"orphan": "not-a-pid"}, play_sessions={"orphan": "bad"})
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].title, "orphan")
        self.assertIsNone(sessions[0].pid)
        self.assertIsNone(sessions[0].started_at)

    def test_pid_start_is_used_after_a_launcher_restart(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        sessions = build_active_sessions(
            {"alpha": 4242},
            [{"gameid": "alpha", "title": "Alpha"}],
            pid_starts={"alpha": "2026-12-07T11:45:00+00:00"},
            now=now,
        )
        self.assertEqual(sessions[0].elapsed_seconds, 900)

    @unittest.skipUnless(hasattr(time, "tzset"), "requires local timezone support")
    def test_naive_launcher_start_uses_local_time(self):
        previous = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "Etc/GMT-5"
            time.tzset()
            sessions = build_active_sessions(
                {"alpha": 4242}, play_sessions={"alpha": ("2026-12-07T11:30:00", 0)},
                now=datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(sessions[0].elapsed_seconds, 1800)
        finally:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()

    def test_format_elapsed(self):
        self.assertEqual(format_elapsed(0), "0s")
        self.assertEqual(format_elapsed(65), "1m 05s")
        self.assertEqual(format_elapsed(3661), "1h 01m")


if __name__ == "__main__":
    unittest.main()
