import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from faugus.prefix_tools import build_prefix_terminal_command, inspect_prefix, prefix_environment


class PrefixToolsTests(unittest.TestCase):
    def test_inspection_reports_missing_and_present_prefix_parts(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory)
            (prefix / "drive_c").mkdir()
            (prefix / "user.reg").write_text("", encoding="utf-8")
            report = inspect_prefix(prefix)
            self.assertTrue(report["exists"])
            self.assertIn("drive_c", report["present"])
            self.assertFalse(report["complete"])

    def test_environment_sets_wineprefix(self):
        env = prefix_environment("~/prefix", {"TEST": "1"})
        self.assertEqual(env["TEST"], "1")
        self.assertTrue(env["WINEPREFIX"].endswith("/prefix"))

    def test_terminal_command_is_explicit(self):
        self.assertEqual(build_prefix_terminal_command("~/prefix", terminal="xterm"), ["xterm"])


if __name__ == "__main__":
    unittest.main()
