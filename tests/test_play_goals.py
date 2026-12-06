import unittest

from faugus.play_goals import DEFAULT_WEEKLY_GOAL_SECONDS, goal_progress, goal_summary


class PlayGoalTests(unittest.TestCase):
    def test_progress_is_bounded(self):
        self.assertEqual(goal_progress(0), 0.0)
        self.assertEqual(goal_progress(DEFAULT_WEEKLY_GOAL_SECONDS // 2), 0.5)
        self.assertEqual(goal_progress(DEFAULT_WEEKLY_GOAL_SECONDS * 2), 1.0)

    def test_summary_reports_remaining_and_completion(self):
        summary = goal_summary(3600, 7200)
        self.assertEqual(summary["remaining_seconds"], 3600)
        self.assertFalse(summary["completed"])
        self.assertTrue(goal_summary(7200, 7200)["completed"])

    def test_invalid_values_are_safe(self):
        self.assertEqual(goal_summary("bad")["goal_seconds"], DEFAULT_WEEKLY_GOAL_SECONDS)
        self.assertEqual(goal_progress(100, 0), 1.0)


if __name__ == "__main__":
    unittest.main()
