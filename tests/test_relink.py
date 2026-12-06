import os
import tempfile
import unittest

from faugus.relink import apply_relink_candidate, find_relink_candidates


class RelinkTests(unittest.TestCase):
    def test_ranks_same_name_and_skips_installers(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "nested"))
            expected = os.path.join(root, "nested", "Space Quest.exe")
            with open(expected, "w", encoding="utf-8") as handle:
                handle.write("stub")
            with open(os.path.join(root, "nested", "setup.exe"), "w", encoding="utf-8") as handle:
                handle.write("stub")
            candidates = find_relink_candidates(
                {"title": "Space Quest", "path": "/old/Space Quest.exe"},
                [root],
            )
            self.assertEqual(candidates[0].path, expected)
            self.assertNotIn("setup.exe", [os.path.basename(item.path) for item in candidates])
            self.assertIn("same filename", candidates[0].reason)

    def test_requires_an_executable_like_name(self):
        with tempfile.TemporaryDirectory() as root:
            data = os.path.join(root, "Space Quest.txt")
            with open(data, "w", encoding="utf-8") as handle:
                handle.write("not executable")
            self.assertEqual(
                find_relink_candidates(
                    {"title": "Space Quest", "path": "/old/Space Quest.exe"}, [root]
                ),
                [],
            )

    def test_empty_roots_are_safe(self):
        self.assertEqual(find_relink_candidates({"path": "/old/a.exe"}, []), [])

    def test_apply_relink_requires_a_real_file(self):
        game = {"path": "/old/game.exe"}
        with tempfile.TemporaryDirectory() as root:
            candidate = os.path.join(root, "game.exe")
            with open(candidate, "w", encoding="utf-8") as handle:
                handle.write("stub")
            apply_relink_candidate(game, candidate)
            self.assertEqual(game["path"], os.path.abspath(candidate))
        with self.assertRaises(ValueError):
            apply_relink_candidate(game, "/does/not/exist")


if __name__ == "__main__":
    unittest.main()
