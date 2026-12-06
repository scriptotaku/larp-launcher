import os
import unittest
from collections import namedtuple

from faugus.diagnostics import inspect_game


Usage = namedtuple("Usage", "total used free")


class DiagnosticTests(unittest.TestCase):
    def check(self, game, *, existing=(), dirs=(), executable=(), commands=(), free=10 * 1024 ** 3):
        existing = set(existing)
        dirs = set(dirs)
        executable = set(executable)
        commands = set(commands)
        return inspect_game(
            game,
            exists=lambda path: path in existing,
            isdir=lambda path: path in dirs,
            access=lambda path, mode: path in executable and mode == os.X_OK,
            which=lambda command: f"/usr/bin/{command}" if command in commands else None,
            disk_usage=lambda _path: Usage(20 * 1024 ** 3, 10 * 1024 ** 3, free),
        )

    def test_healthy_native_game_passes(self):
        result = self.check(
            {"runner": "Linux-Native", "path": "/games/example"},
            existing={"/games/example"}, executable={"/games/example"},
        )
        self.assertEqual([(item.severity, item.title) for item in result], [("ok", "Pre-launch checks passed")])

    def test_missing_executable_and_tools_are_reported(self):
        result = self.check({"runner": "GE-Proton", "path": "/missing.exe", "prefix": "", "gamemode": True})
        titles = {item.title for item in result}
        self.assertIn("Executable is missing", titles)
        self.assertIn("No prefix configured", titles)
        self.assertIn("GameMode requested but unavailable", titles)
        self.assertIn("UMU/Proton handler is unavailable", titles)

    def test_new_prefix_is_information_not_failure(self):
        result = self.check(
            {"runner": "GE-Proton", "path": "/games/a.exe", "prefix": "/prefix/a"},
            existing={"/games/a.exe"},
        )
        self.assertIn("Prefix has not been created yet", {item.title for item in result})

    def test_low_disk_space_is_reported(self):
        result = self.check(
            {"runner": "GE-Proton", "path": "/games/a.exe", "prefix": "/prefix/a"},
            existing={"/games/a.exe", "/prefix/a"}, dirs={"/prefix/a"}, free=1024 ** 3,
        )
        self.assertIn("Prefix drive is low on space", {item.title for item in result})

    def test_steam_requires_a_launcher(self):
        self.assertIn("Steam is unavailable", {x.title for x in self.check({"runner": "Steam", "path": "123"})})
        self.assertEqual(self.check({"runner": "Steam", "path": "123"}, commands={"steam"})[0].severity, "ok")

    def test_missing_executable_includes_relink_suggestion(self):
        result = inspect_game(
            {"runner": "Linux-Native", "title": "Example Game", "path": "/old/Example Game.exe"},
            exists=lambda path: False,
            which=lambda command: None,
            search_roots=["/games"],
            relink=lambda game, roots: [type("Candidate", (), {"path": "/games/Example Game.exe"})()],
        )
        missing = next(item for item in result if item.title == "Executable is missing")
        self.assertIn("Possible moved files: /games/Example Game.exe", missing.detail)

    def test_unavailable_import_source_is_a_warning(self):
        result = self.check(
            {"runner": "Linux-Native", "source": "Heroic", "path": "/games/a"},
            existing={"/games/a"}, executable={"/games/a"},
        )
        self.assertIn("Heroic source is unavailable", {item.title for item in result})


if __name__ == "__main__":
    unittest.main()
