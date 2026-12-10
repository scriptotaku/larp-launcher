import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from faugus.steam_setup import is_launcher_shortcut, save_steam_shortcuts


class SteamShortcutSafetyTests(unittest.TestCase):
    def test_failed_serialization_preserves_existing_shortcuts(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "shortcuts.vdf"
            path.write_bytes(b"original")
            with patch("faugus.steam_setup.vdf.binary_dump", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    save_steam_shortcuts({"shortcuts": {}}, str(path))
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_only_exact_launcher_and_game_are_owned(self):
        native = {"AppName": "Shared title", "Exe": '"/usr/bin/faugus-launcher"',
                  "LaunchOptions": "--game abc"}
        self.assertTrue(is_launcher_shortcut(native, "abc", "/usr/bin/faugus-launcher", ""))
        self.assertFalse(is_launcher_shortcut(native, "ab", "/usr/bin/faugus-launcher", ""))
        unrelated = dict(native, Exe='"/usr/bin/other"')
        self.assertFalse(is_launcher_shortcut(unrelated, "abc", "/usr/bin/faugus-launcher", ""))
        python = dict(native, Exe='"/usr/bin/python"', LaunchOptions="--game abc")
        self.assertFalse(is_launcher_shortcut(python, "abc", "/usr/bin/python", "-m faugus.launcher"))
        python["LaunchOptions"] = "-m faugus.launcher --game abc"
        self.assertTrue(is_launcher_shortcut(python, "abc", "/usr/bin/python", "-m faugus.launcher"))
        flatpak = dict(native, Exe='"flatpak"', LaunchOptions="run --command=/app/bin/faugus-launcher io.github.faugus.faugus-launcher --game abc")
        self.assertTrue(is_launcher_shortcut(flatpak, "abc", "/usr/bin/faugus-launcher", ""))
        self.assertFalse(is_launcher_shortcut(dict(native, LaunchOptions='"broken'), "abc", "/usr/bin/faugus-launcher", ""))
