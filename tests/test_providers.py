from pathlib import Path
import unittest

from faugus.providers import ImportedGame, deduplicate_games


class ImportedGameTests(unittest.TestCase):
    def test_identity_normalizes_source_but_not_source_id(self):
        game = ImportedGame(source=" Steam ", source_id="42", title="Example")
        self.assertEqual(game.identity_key(), ("steam", "42"))

    def test_content_keys_normalize_title_and_path(self):
        executable = str(Path("~/Games/Example/game.exe"))
        game = ImportedGame(
            source="folder",
            source_id="example",
            title="  Example   Game ",
            executable=executable,
        )

        keys = dict(game.content_keys())
        self.assertEqual(keys["title"], "example game")
        self.assertEqual(
            keys["executable"],
            str(Path(executable).expanduser().resolve(strict=False)),
        )

    def test_deduplication_only_removes_same_provider_identity(self):
        games = [
            ImportedGame(source="steam", source_id="42", title="Example"),
            ImportedGame(source="steam", source_id="42", title="Example Duplicate"),
            ImportedGame(source="heroic", source_id="42", title="Example"),
        ]

        result = deduplicate_games(games)
        self.assertEqual([game.source for game in result], ["steam", "heroic"])


if __name__ == "__main__":
    unittest.main()

