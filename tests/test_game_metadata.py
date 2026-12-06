import unittest

from faugus.game_metadata import normalize_save_paths, normalize_tags


class GameMetadataTests(unittest.TestCase):
    def test_normalize_tags_trims_deduplicates_and_preserves_order(self):
        self.assertEqual(
            normalize_tags(" co-op, Backlog,co-op,  couch   gaming, BACKLOG "),
            ["co-op", "Backlog", "couch gaming"],
        )

    def test_normalize_tags_accepts_empty_values(self):
        self.assertEqual(normalize_tags(None), [])
        self.assertEqual(normalize_tags(" , , "), [])

    def test_normalize_save_paths_deduplicates_case_insensitively(self):
        self.assertEqual(
            normalize_save_paths(" saves/one, saves/two, SAVES/ONE,  "),
            ["saves/one", "saves/two"],
        )


if __name__ == "__main__":
    unittest.main()
