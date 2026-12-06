import unittest

from faugus.game_metadata import normalize_tags


class GameMetadataTests(unittest.TestCase):
    def test_normalize_tags_trims_deduplicates_and_preserves_order(self):
        self.assertEqual(
            normalize_tags(" co-op, Backlog,co-op,  couch   gaming, BACKLOG "),
            ["co-op", "Backlog", "couch gaming"],
        )

    def test_normalize_tags_accepts_empty_values(self):
        self.assertEqual(normalize_tags(None), [])
        self.assertEqual(normalize_tags(" , , "), [])


if __name__ == "__main__":
    unittest.main()
