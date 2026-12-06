import unittest

from faugus.performance_presets import PRESETS, apply_performance_preset, clear_performance_preset
from faugus.runner import build_launch_command


class PerformancePresetTests(unittest.TestCase):
    def test_all_named_presets_apply_without_dropping_other_fields(self):
        for name in PRESETS:
            with self.subTest(name=name):
                game = {"title": "Example", "notes": "keep"}
                result = apply_performance_preset(game, name)
                self.assertEqual(result["performance_preset"], name)
                self.assertEqual(result["notes"], "keep")

    def test_preset_replaces_previous_toggle_values(self):
        game = {"gamemode": True, "wayland": True, "wow64": True}
        apply_performance_preset(game, "Compatibility")
        self.assertEqual(game["gamemode"], "")
        self.assertEqual(game["wayland"], "")
        self.assertEqual(game["wow64"], "")
        self.assertIs(game["sdl_enabled"], True)

    def test_unknown_preset_is_rejected(self):
        with self.assertRaises(ValueError):
            apply_performance_preset({}, "Maximum FPS")

    def test_clear_only_removes_label(self):
        game = {"performance_preset": "Balanced", "gamemode": True}
        clear_performance_preset(game)
        self.assertEqual(game, {"performance_preset": "", "gamemode": True})

    def test_preset_values_reach_runner_command(self):
        game = {"gameid": "demo", "path": "/tmp/demo.exe", "prefix": "/tmp/prefix",
                "runner": "Proton-GE Latest"}
        apply_performance_preset(game, "Performance")
        command = build_launch_command(game)
        self.assertIn("NO_SLEEP=1", command)
        self.assertIn("PROTON_USE_WOW64=1", command)

    def test_named_launch_target_reaches_runner_command(self):
        game = {
            "gameid": "demo",
            "path": "/tmp/game/main.exe",
            "prefix": "/tmp/prefix",
            "runner": "Linux-Native",
            "launch_targets": [{"name": "Editor", "path": "tools/editor.exe", "arguments": "-safe"}],
        }
        command = build_launch_command(game, "Editor")
        self.assertIn("/tmp/game/tools/editor.exe", command)
        self.assertIn("-safe", command)


if __name__ == "__main__":
    unittest.main()
