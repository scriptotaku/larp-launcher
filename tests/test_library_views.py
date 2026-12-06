import unittest

from faugus.library_views import library_counts, view_query


class LibraryViewTests(unittest.TestCase):
    def test_counts_cover_played_and_unplayed_games(self):
        counts = library_counts([
            {"title": "A", "favorite": True, "source": "steam", "playtime": 120},
            {"title": "B", "favorite": False, "source": "", "last_played": "2026-12-01"},
            {"title": "C", "favorite": True, "source": "heroic", "playtime": 0},
        ])
        self.assertEqual(counts, {
            "total": 3,
            "favorites": 2,
            "imported": 2,
            "played": 2,
            "never_played": 1,
            "missing": 2,
        })

    def test_named_view_queries(self):
        self.assertEqual(view_query("Favorites"), "is:favorite")
        self.assertEqual(view_query("Never played"), "is:never-played")
        self.assertEqual(view_query("All games"), "")
        with self.assertRaises(ValueError):
            view_query("Unknown")


if __name__ == "__main__":
    unittest.main()
