import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import vdf

from faugus import core, ea_fix


class EAFixSafetyTests(unittest.TestCase):
    def test_steam_repair_only_updates_owned_shortcut(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "shortcuts.vdf"
            original = {"shortcuts": {
                "0": {"AppName": "EA App", "Exe": '"/usr/bin/larp"', "LaunchOptions": "--game ea-app", "StartDir": "/old"},
                "1": {"AppName": "EA App", "Exe": '"/usr/bin/other"', "LaunchOptions": "--game ea-app", "StartDir": "/other"},
            }}
            with path.open("wb") as output:
                vdf.binary_dump(original, output)
            with patch.object(ea_fix, "LAUNCHER_PATH", "/usr/bin/larp"), \
                 patch.object(ea_fix, "LAUNCHER_MODULE_ARGS", ""), \
                 patch.object(ea_fix, "get_all_shortcut_paths", return_value=[str(path)]):
                ea_fix.update_steam_shortcut("ea-app", "/new")
            with path.open("rb") as source:
                shortcuts = ea_fix.normalize_shortcuts(vdf.binary_load(source))["shortcuts"]
            self.assertEqual(shortcuts["0"]["StartDir"], "/new")
            self.assertEqual(shortcuts["1"]["StartDir"], "/other")

    def test_desktop_update_preserves_unrelated_and_failed_writes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "ea-app.desktop"
            original = "[Desktop Entry]\nExec=/usr/bin/other --game ea-app\nPath=/original\n"
            path.write_text(original)
            with patch.object(ea_fix, "LAUNCHER_PATH", "/usr/bin/larp"), patch.object(ea_fix, "LAUNCHER_MODULE_ARGS", ""):
                ea_fix.update_desktop_path(str(path), "/new", "ea-app")
                self.assertEqual(path.read_text(), original)
                original = original.replace("/usr/bin/other", "/usr/bin/larp")
                path.write_text(original)
                with patch.object(ea_fix.os, "replace", side_effect=OSError("disk full")):
                    ea_fix.update_desktop_path(str(path), "/new", "ea-app")
                self.assertEqual(path.read_text(), original)
                self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_repair_preserves_versions_and_other_prefixes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "first"
            version = prefix / "drive_c/Program Files/Electronic Arts/EA Desktop/2.0/EA Desktop"
            version.mkdir(parents=True)
            (version / "EALauncher.exe").write_bytes(b"game")
            other = root / "other"
            games = root / "games.json"
            games.write_text(json.dumps([
                {"gameid": "ea-app", "prefix": str(prefix), "path": str(version / "EALauncher.exe")},
                {"gameid": "other", "prefix": str(other), "path": str(other / "EALauncher.exe")},
            ]))
            with patch.object(ea_fix, "GAMES_JSON", str(games)), patch.object(core, "GAMES_JSON", str(games)), \
                 patch.object(ea_fix, "DESKTOP_DIR", str(root / "desktop")), \
                 patch.object(ea_fix, "appmenu_shortcut_path", return_value=str(root / "absent.desktop")), \
                 patch.object(ea_fix, "get_all_shortcut_paths", return_value=[]):
                result = ea_fix.update_ea_path(str(prefix))
            updated = json.loads(games.read_text())
            self.assertEqual(updated[0]["path"], result)
            self.assertEqual(updated[1]["path"], str(other / "EALauncher.exe"))
            self.assertEqual((version / "EALauncher.exe").read_bytes(), b"game")

    def test_missing_executable_does_not_rewrite_library(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            games = root / "games.json"
            original = '[{"gameid":"ea-app", "prefix":"%s", "path":"old/EALauncher.exe"}]' % root
            games.write_text(original)
            with patch.object(ea_fix, "GAMES_JSON", str(games)), patch.object(core, "GAMES_JSON", str(games)):
                ea_fix.update_ea_path(str(root))
            self.assertEqual(games.read_text(), original)
