import unittest

from faugus.compatibility_cockpit import build_cockpit
from faugus.diagnostics import Diagnostic


class CompatibilityCockpitTests(unittest.TestCase):
    def test_summary_contains_launch_stack_and_health(self):
        sections = build_cockpit(
            {
                "title": "Example",
                "runner": "Proton-GE Latest",
                "path": "/games/example.exe",
                "prefix": "/prefix/example",
                "gamemode": True,
            },
            [Diagnostic("warning", "MangoHud unavailable")],
            "umu-run /games/example.exe",
        )
        values = {key: value for section in sections for key, value in section.values}
        self.assertEqual(values["Runner"], "Proton-GE Latest")
        self.assertEqual(values["GameMode"], "Enabled")
        self.assertIn("1 warning", values["Pre-launch status"])

    def test_empty_fields_are_human_readable(self):
        values = {
            key: value
            for section in build_cockpit({})
            for key, value in section.values
        }
        self.assertEqual(values["Executable"], "Not configured")
        self.assertEqual(values["Source"], "Direct")


if __name__ == "__main__":
    unittest.main()

