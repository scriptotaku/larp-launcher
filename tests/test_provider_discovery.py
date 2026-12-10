import json
import struct
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.providers import (
    BottlesProvider,
    DesktopEntryProvider,
    FolderProvider,
    HeroicProvider,
    LutrisProvider,
    SteamProvider,
)


class ProviderDiscoveryTests(unittest.TestCase):
    def test_steam_classifies_valid_local_appinfo_and_ignores_corruption(self):
        from faugus.providers.steam_appinfo import shard_index
        from faugus.providers.classification import classify_import
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Steam"
            (root / "steamapps/common/Game").mkdir(parents=True)
            (root / "steamapps/appmanifest_42.acf").write_text('"appid" "42"\n"name" "Local game"\n"installdir" "Game"\n')
            shard = shard_index(42)
            path = root / "appcache/appinfo" / f"appinfo_{shard:02x}.vdf"
            path.parent.mkdir(parents=True)
            summary = struct.pack("<IIQB", 1, 1, 0, 0) + b"\0" * 20 + struct.pack("<I", 1)
            index = struct.pack("<4I", 42, 0, 20, len(summary)) + summary
            header = struct.pack("<10I", 0x0756442a, 1, shard, 256, 1, len(index), 0, 0, 20, zlib.crc32(index))
            path.write_bytes(header + struct.pack("<I", zlib.crc32(header)) + index + b"\0" * 20)
            game = SteamProvider((root,)).discover()[0]
            self.assertEqual(classify_import(game), ("game", True))
            damaged = bytearray(path.read_bytes())
            damaged[50] ^= 1
            path.write_bytes(damaged)
            game = SteamProvider((root,)).discover()[0]
            self.assertEqual(classify_import(game), ("unknown", False))

    def test_steam_discovers_secondary_library(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "Steam"
            secondary = Path(directory) / "Games"
            (root / "steamapps").mkdir(parents=True)
            (secondary / "steamapps/common/Example").mkdir(parents=True)
            (root / "steamapps/libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n "1" {{ "path" "{secondary}" }}\n}}\n',
                encoding="utf-8",
            )
            (secondary / "steamapps/appmanifest_42.acf").write_text(
                '"AppState"\n{\n"appid" "42"\n"name" "Example Game"\n'
                '"installdir" "Example"\n}\n',
                encoding="utf-8",
            )

            games = SteamProvider((root,)).discover()

            self.assertEqual(len(games), 1)
            self.assertEqual(games[0].source_id, "42")
            self.assertEqual(games[0].runner, "Steam")
            self.assertTrue(games[0].installed)

    def test_heroic_reads_legendary_metadata_and_prefix(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "heroic"
            manifest = root / "legendaryConfig/legendary/installed.json"
            manifest.parent.mkdir(parents=True)
            game_dir = Path(directory) / "Example"
            game_dir.mkdir()
            manifest.write_text(json.dumps({
                "ExampleId": {
                    "app_name": "ExampleId",
                    "title": "Example Game",
                    "install_path": str(game_dir),
                    "executable": "Game.exe",
                }
            }), encoding="utf-8")
            config = root / "GamesConfig/ExampleId.json"
            config.parent.mkdir()
            config.write_text(json.dumps({"winePrefix": "/prefix/example"}), encoding="utf-8")

            games = HeroicProvider((root,)).discover()

            self.assertEqual(games[0].source_id, "legendary:ExampleId")
            self.assertEqual(games[0].executable, str(game_dir / "Game.exe"))
            self.assertEqual(games[0].prefix, "/prefix/example")

    def test_bottles_reads_external_programs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "bottles"
            bottle = root / "bottles/example"
            bottle.mkdir(parents=True)
            executable = Path(directory) / "game.exe"
            executable.touch()
            (bottle / "bottle.yml").write_text(
                "Name: Example Bottle\n"
                "External_Programs:\n"
                "  program-id:\n"
                "    id: program-id\n"
                "    name: Example Game\n"
                f"    path: '{executable}'\n"
                f"    folder: '{executable.parent}'\n",
                encoding="utf-8",
            )

            games = BottlesProvider((root,)).discover()

            self.assertEqual(games[0].title, "Example Game")
            self.assertEqual(games[0].prefix, str(bottle))
            self.assertEqual(games[0].metadata["launch_mode"], "external")

    def test_lutris_reads_yaml_configuration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "lutris/games"
            root.mkdir(parents=True)
            game_dir = Path(directory) / "native-game"
            game_dir.mkdir()
            executable = game_dir / "game"
            executable.touch()
            (root / "example.yml").write_text(
                "game_slug: example-game\n"
                "name: Example Game\n"
                "runner: linux\n"
                "game:\n"
                "  exe: game\n"
                f"  working_dir: '{game_dir}'\n",
                encoding="utf-8",
            )

            games = LutrisProvider((root,)).discover()

            self.assertEqual(games[0].source_id, "example-game")
            self.assertEqual(games[0].runner, "Linux-Native")
            self.assertEqual(games[0].executable, str(executable))

    def test_desktop_provider_filters_non_games(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "game.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Example Game\n"
                "Exec=/usr/bin/example --fullscreen %U\nCategories=Game;ActionGame;\n",
                encoding="utf-8",
            )
            (root / "editor.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Editor\n"
                "Exec=/usr/bin/editor\nCategories=Utility;\n",
                encoding="utf-8",
            )

            games = DesktopEntryProvider((root,)).discover()

            self.assertEqual([game.title for game in games], ["Example Game"])
            self.assertEqual(games[0].metadata["arguments"], "--fullscreen")

    def test_folder_provider_is_conservative(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Example_Game.exe").touch()
            (root / "setup.exe").touch()
            (root / "notes.txt").touch()

            games = FolderProvider((root,)).discover()

            self.assertEqual([game.title for game in games], ["Example Game"])
            self.assertEqual(games[0].runner, "")


if __name__ == "__main__":
    unittest.main()
