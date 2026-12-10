from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.providers import (
    ImportCandidate,
    ImportStatus,
    ImportedGame,
    ProviderDiscovery,
    build_import_preview,
    imported_game_to_entry,
    merge_selected_imports,
)


class FakeProvider:
    def __init__(self, key, games=(), available=True, error=None):
        self.key = key
        self.label = key.title()
        self._games = games
        self._available = available
        self._error = error

    def available(self):
        return self._available

    def discover(self):
        if self._error:
            raise ValueError(self._error)
        return self._games


class ImportPreviewTests(unittest.TestCase):
    def test_discovery_isolates_provider_errors(self):
        game = ImportedGame("steam", "42", "Example")
        result = ProviderDiscovery((
            FakeProvider("steam", (game,)),
            FakeProvider("heroic", available=False),
            FakeProvider("broken", error="bad manifest"),
        )).discover()

        self.assertEqual(result.games, (game,))
        self.assertEqual(result.unavailable_providers, ("heroic",))
        self.assertEqual(result.errors, {"broken": "bad manifest"})

    def test_preview_classifies_new_duplicate_imported_and_update(self):
        current = ImportedGame("steam", "42", "Current", runner="Steam")
        old = ImportedGame("heroic", "a", "Old", executable="/games/old.exe")
        existing = [
            {
                "gameid": "current",
                "title": "Current",
                "runner": "Steam",
                "path": "42",
                "source": "steam",
                "source_id": "42",
                "source_fingerprint": current.fingerprint(),
            },
            {
                "gameid": "old",
                "title": "Old",
                "path": "/games/old.exe",
                "source": "heroic",
                "source_id": "a",
                "source_fingerprint": "outdated",
            },
        ]
        discovered = [
            current,
            old,
            ImportedGame("folder", "new", "New", executable="/games/new.exe"),
            ImportedGame("desktop", "duplicate", "Current", executable="/usr/bin/current"),
            ImportedGame("folder", "missing", "Missing", executable="/missing", installed=False),
        ]

        preview = build_import_preview(discovered, existing)

        self.assertEqual([item.status for item in preview], [
            ImportStatus.IMPORTED,
            ImportStatus.UPDATE_AVAILABLE,
            ImportStatus.NEW,
            ImportStatus.POSSIBLE_DUPLICATE,
            ImportStatus.UNAVAILABLE,
        ])
        self.assertEqual([item.selected for item in preview], [False, False, True, False, False])

    def test_converts_steam_and_windows_games(self):
        steam = imported_game_to_entry(ImportedGame(
            "steam", "42", "Steam Game", runner="Steam",
            launch_uri="steam://rungameid/42",
        ))
        windows = imported_game_to_entry(
            ImportedGame("folder", "/games/game.exe", "Windows Game", executable="/games/game.exe"),
            prefix_root="/prefixes",
        )

        self.assertEqual((steam["path"], steam["runner"]), ("42", "Steam"))
        self.assertEqual(windows["runner"], "Default")
        self.assertTrue(windows["prefix"].startswith("/prefixes/"))
        self.assertEqual(steam["source_id"], "42")

    def test_merge_refreshes_managed_fields_but_preserves_user_data(self):
        old_game = ImportedGame("heroic", "legendary:a", "Old", executable="/old.exe")
        existing = [imported_game_to_entry(old_game, game_id="stable-id")]
        existing[0].update({
            "playtime": 123,
            "favorite": True,
            "tags": ["RPG"],
            "notes": "Keep this",
            "runner": "Custom Proton", "prefix": "/custom/prefix",
            "path": "/custom/game.exe", "game_arguments": "--custom",
            "launch_arguments": "CUSTOM=1", "cover": "/custom/cover.png",
            "icon": "/custom/icon.png", "install_directory": "/custom/install",
        })
        refreshed = ImportedGame("heroic", "legendary:a", "New", executable="/new.exe")
        candidate = ImportCandidate(refreshed, ImportStatus.UPDATE_AVAILABLE, selected=True)

        merged = merge_selected_imports(existing, [candidate])

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["gameid"], "stable-id")
        self.assertEqual(merged[0]["title"], "Old")
        self.assertEqual(merged[0]["source_title"], "New")
        self.assertEqual(merged[0]["playtime"], 123)
        self.assertTrue(merged[0]["favorite"])
        self.assertEqual(merged[0]["notes"], "Keep this")
        for field in ("runner", "prefix", "path", "game_arguments", "launch_arguments", "cover", "icon", "install_directory"):
            self.assertEqual(merged[0][field], existing[0][field])

    def test_external_launcher_uses_safe_wrapper(self):
        with TemporaryDirectory() as directory:
            wrapper = Path(directory) / "launcher"
            wrapper.touch()
            game = ImportedGame(
                "lutris", "example", "Example", launch_uri="lutris:rungame/example",
                metadata={
                    "launch_mode": "external",
                    "external_command": str(wrapper),
                    "external_arguments": "lutris:rungame/example",
                },
            )

            entry = imported_game_to_entry(game)

            self.assertEqual(entry["path"], str(wrapper))
            self.assertEqual(entry["runner"], "Linux-Native")
            self.assertEqual(entry["game_arguments"], "lutris:rungame/example")



class ImportClassificationTests(unittest.TestCase):
    def test_verified_components_and_unknown_entries(self):
        from faugus.providers import ImportedGame
        from faugus.providers.classification import classify_import
        self.assertEqual(classify_import(ImportedGame("steam", "1493710", "Localized title")), ("runtime", True))
        self.assertEqual(classify_import(ImportedGame("steam", "2180100", "Localized title")), ("runtime", True))
        self.assertEqual(classify_import(ImportedGame("steam", "42", "Proton Test")), ("tool", False))
        self.assertEqual(classify_import(ImportedGame("steam", "43", "Unclassified")), ("unknown", False))
        self.assertEqual(classify_import(ImportedGame("heroic", "gog:1", "A game", metadata={"app_type": "game"})), ("game", True))

if __name__ == "__main__":
    unittest.main()
