import unittest
from types import SimpleNamespace

from faugus.library_filters import game_matches_query


class LibraryFilterTests(unittest.TestCase):
    def setUp(self):
        self.game = SimpleNamespace(
            title="Deep Rock Galactic",
            source="steam",
            runner="Steam",
            tags=["Co-op", "Dwarves"],
            category=["Multiplayer"],
            platform=["Windows", "Linux"],
            notes="Play with friends on Friday",
            rating=4,
            favorite=True,
            hidden=False,
            playtime=3600,
            last_played="2026-12-01T20:00:00",
        )

    def test_plain_search_covers_metadata(self):
        self.assertTrue(game_matches_query(self.game, "deep friends"))
        self.assertTrue(game_matches_query(self.game, '"rock galactic"'))
        self.assertFalse(game_matches_query(self.game, "singleplayer"))

    def test_structured_filters(self):
        self.assertTrue(game_matches_query(self.game, "source:steam tag:co-op is:favorite"))
        self.assertTrue(game_matches_query(self.game, "runner:steam category:multi"))
        self.assertTrue(game_matches_query(self.game, "platform:linux is:played"))
        self.assertTrue(game_matches_query(self.game, "rating:4"))
        self.assertFalse(game_matches_query(self.game, "rating:2"))
        self.assertFalse(game_matches_query(self.game, "source:heroic"))
        self.assertFalse(game_matches_query(self.game, "is:hidden"))

    def test_imported_and_never_played_filters(self):
        self.assertTrue(game_matches_query(self.game, "is:imported"))
        fresh = SimpleNamespace(title="New Game", source="", playtime=0, last_played=None)
        self.assertTrue(game_matches_query(fresh, "is:never-played"))
        self.assertFalse(game_matches_query(fresh, "is:played"))
        self.assertFalse(game_matches_query(fresh, "is:imported"))

    def test_missing_view_ignores_steam_app_ids(self):
        missing = SimpleNamespace(
            title="Moved", source="", runner="Linux-Native", path="/does/not/exist"
        )
        steam = SimpleNamespace(
            title="Steam game", source="steam", runner="Steam", path="12345"
        )
        self.assertTrue(game_matches_query(missing, "is:missing"))
        self.assertFalse(game_matches_query(steam, "is:missing"))

    def test_malformed_and_unknown_filters_fail_safely(self):
        self.assertFalse(game_matches_query(self.game, "tag:"))
        self.assertFalse(game_matches_query(self.game, "unknown:value"))
        self.assertFalse(game_matches_query(self.game, '"unterminated'))


if __name__ == "__main__":
    unittest.main()
