import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from faugus.launch_targets import normalize_launch_targets, resolve_launch_target


class LaunchTargetTests(unittest.TestCase):
    def test_normalize_accepts_mapping_records_and_deduplicates_names(self):
        self.assertEqual(
            normalize_launch_targets([
                {"name": "Editor", "path": "editor.exe", "arguments": "-safe"},
                {"name": "editor", "path": "other.exe"},
                {"name": "", "path": "ignored.exe"},
            ]),
            [{"name": "Editor", "path": "editor.exe", "arguments": "-safe"}],
        )

    def test_relative_target_resolves_next_to_main_executable(self):
        with TemporaryDirectory() as directory:
            game_path = Path(directory) / "Game" / "main.exe"
            result = resolve_launch_target(
                {
                    "path": str(game_path),
                    "game_arguments": "-fullscreen",
                    "launch_targets": [{"name": "Editor", "path": "tools/editor.exe", "arguments": "-safe"}],
                },
                "Editor",
            )
            self.assertEqual(result["path"], str(game_path.parent / "tools/editor.exe"))
            self.assertEqual(result["game_arguments"], "-fullscreen -safe")

    def test_unknown_target_keeps_game_unchanged(self):
        game = {"path": "/tmp/main.exe", "launch_targets": []}
        self.assertEqual(resolve_launch_target(game, "Missing"), game)


if __name__ == "__main__":
    unittest.main()
