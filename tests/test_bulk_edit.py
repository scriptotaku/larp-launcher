import unittest

from faugus.bulk_edit import bulk_edit_games


class BulkEditTests(unittest.TestCase):
    def test_only_matching_games_change_and_tags_merge(self):
        games = [{"gameid": "a", "tags": ["rpg"], "title": "A"},
                 {"gameid": "b", "tags": [], "title": "B"}]
        self.assertEqual(bulk_edit_games(games, ["a"], category="RPG",
                                         tags="story, rpg"), 1)
        self.assertEqual(games[0]["category"], "RPG")
        self.assertEqual(games[0]["tags"], ["rpg", "story"])
        self.assertNotIn("category", games[1])

    def test_replace_and_clear_fields(self):
        games = [{"gameid": "a", "tags": ["old"], "favorite": True}]
        self.assertEqual(bulk_edit_games(games, ["a"], tags=[],
                                         replace_tags=True, favorite=False), 1)
        self.assertEqual(games[0]["tags"], [])
        self.assertFalse(games[0]["favorite"])

    def test_performance_preset_updates_launch_toggles(self):
        games = [{"gameid": "a", "gamemode": "", "no_sleep": ""}]
        self.assertEqual(bulk_edit_games(games, ["a"],
                                         performance_preset="Performance"), 1)
        self.assertTrue(games[0]["gamemode"])
        self.assertTrue(games[0]["no_sleep"])


if __name__ == "__main__":
    unittest.main()
