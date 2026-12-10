import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from faugus.library_exchange import (
    dumps_game_definition,
    merge_game_definition,
    parse_game_definition,
)
from faugus.capsules import create_capsule, read_capsule


class LibraryExchangeTests(unittest.TestCase):
    def setUp(self):
        self.game = {
            "gameid": "deep-rock",
            "title": "Deep Rock Galactic",
            "path": "/games/deep-rock.exe",
            "prefix": "/prefix/deep-rock",
            "runner": "GE-Proton",
            "source": "steam",
            "source_id": "548430",
            "source_fingerprint": "steam:548430",
            "favorite": True,
            "tags": ["co-op"],
            "notes": "Keep Vulkan enabled",
            "rating": 4,
            "playtime": 999,
            "last_played": "2026-12-01T20:00:00",
        }

    def test_round_trip_excludes_runtime_history(self):
        imported = parse_game_definition(dumps_game_definition(self.game))
        self.assertEqual(imported["title"], self.game["title"])
        self.assertEqual(imported["runner"], "GE-Proton")
        self.assertEqual(imported["rating"], 4)
        self.assertEqual(imported["playtime"], 0)
        self.assertEqual(imported["last_played"], "")

    def test_merge_refresh_preserves_user_metadata(self):
        imported = parse_game_definition(dumps_game_definition(self.game))
        imported["runner"] = "Proton-GE Latest"
        current = dict(self.game)
        current["notes"] = "My local note"
        current["playtime"] = 1200
        merged, added = merge_game_definition([current], imported)
        self.assertFalse(added)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["runner"], "GE-Proton")
        self.assertEqual(merged[0]["notes"], "My local note")
        self.assertEqual(merged[0]["playtime"], 1200)

    def test_conflicting_id_gets_a_stable_suffix(self):
        imported = parse_game_definition(dumps_game_definition(self.game))
        imported["source"] = ""
        imported["source_id"] = ""
        imported["source_fingerprint"] = ""
        imported["path"] = "/games/another-game.exe"
        merged, added = merge_game_definition([self.game], imported)
        self.assertTrue(added)
        self.assertEqual(merged[-1]["gameid"], "deep-rock-2")

    def test_malformed_definitions_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_game_definition("not json")
        with self.assertRaises(ValueError):
            parse_game_definition('{"format":"other","version":1,"game":{}}')
        with self.assertRaises(ValueError):
            parse_game_definition('{"format":"faugus-game-definition","version":1,"game":{}}')

    def test_capsule_contains_definition_artwork_and_checksums(self):
        with TemporaryDirectory() as directory:
            artwork = Path(directory) / "cover.png"
            artwork.write_bytes(b"fake-png")
            capsule = create_capsule(
                Path(directory) / "deep-rock.faugus-capsule.zip",
                self.game,
                artwork_paths=[artwork],
            )
            result = read_capsule(capsule)
            self.assertEqual(result["game"]["title"], "Deep Rock Galactic")
            self.assertEqual(len(result["manifest"]["files"]), 2)

    def test_capsule_tampering_is_rejected(self):
        with TemporaryDirectory() as directory:
            capsule = create_capsule(Path(directory) / "profile.zip", self.game)
            import zipfile
            tampered = Path(directory) / "tampered.zip"
            with zipfile.ZipFile(capsule) as source, zipfile.ZipFile(tampered, "w") as target:
                for item in source.infolist():
                    payload = b"tampered" if item.filename == "game-definition.json" else source.read(item.filename)
                    target.writestr(item, payload)
            with self.assertRaises(ValueError):
                read_capsule(tampered)

    def test_capsule_rejects_unlisted_definition_and_preserves_old_file_on_failure(self):
        import json
        import zipfile
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            path = Path(directory) / "profile.zip"
            path.write_bytes(b"existing")
            with patch("faugus.capsules.zipfile.ZipFile", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    create_capsule(path, self.game)
            self.assertEqual(path.read_bytes(), b"existing")
            self.assertFalse(list(Path(directory).glob(".larp-capsule-*")))
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", json.dumps({"format": "faugus-game-capsule", "version": 1, "files": []}))
                archive.writestr("game-definition.json", dumps_game_definition(self.game))
            with self.assertRaisesRegex(ValueError, "not covered"):
                read_capsule(path)


if __name__ == "__main__":
    unittest.main()
