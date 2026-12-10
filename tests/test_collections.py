from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.collections import Collection, collection_games, load_collections, save_collections, update_collections, upsert_collection


class CollectionTests(unittest.TestCase):
    def test_updates_preserve_existing_and_reject_damage(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "collections.json"
            update_collections(path, lambda current: upsert_collection(current, "One", "tag:one"))
            update_collections(path, lambda current: upsert_collection(current, "Two", "tag:two"))
            self.assertEqual({item.name for item in load_collections(path)}, {"One", "Two"})
            path.write_text("{broken")
            with self.assertRaises(ValueError):
                update_collections(path, lambda current: upsert_collection(current, "Three", ""))
            self.assertEqual(path.read_text(), "{broken")

    def test_collections_round_trip_and_query_games(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "collections.json"
            collections = save_collections(path, [Collection("Co-op", "tag:coop")])
            loaded = load_collections(path)
            self.assertEqual(loaded, collections)
            games = [{"title": "A", "tags": ["coop"]}, {"title": "B", "tags": []}]
            self.assertEqual([game["title"] for game in collection_games(loaded[0], games)], ["A"])

    def test_upsert_replaces_case_insensitively_and_rejects_empty(self):
        result = upsert_collection([Collection("Favorites", "is:favorite")], "favorites", "rating:5")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].query, "rating:5")
        with self.assertRaises(ValueError):
            upsert_collection([], "", "")


if __name__ == "__main__":
    unittest.main()
