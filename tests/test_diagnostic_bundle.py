import json
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

from faugus.diagnostic_bundle import create_diagnostic_bundle, create_diagnostic_report
from faugus.diagnostics import Diagnostic


class DiagnosticBundleTests(unittest.TestCase):
    def test_bundle_contains_metadata_and_logs_but_not_notes_or_game_files(self):
        with tempfile.TemporaryDirectory() as root:
            logs = os.path.join(root, "logs", "game-1")
            os.makedirs(logs)
            with open(os.path.join(logs, "umu.log"), "w", encoding="utf-8") as handle:
                handle.write("runner output")
            destination = os.path.join(root, "bundle.zip")
            create_diagnostic_bundle(
                destination,
                {"gameid": "game-1", "title": "Example", "path": "/games/example.exe", "notes": "private"},
                [Diagnostic("warning", "Prefix missing", "/prefix/example")],
                "WINEPREFIX=/prefix/example umu-run /games/example.exe",
                os.path.dirname(logs),
            )
            with zipfile.ZipFile(destination) as archive:
                names = set(archive.namelist())
                manifest = json.loads(archive.read("manifest.json"))
                self.assertIn("manifest.json", names)
                self.assertIn("logs/umu.log", names)
                self.assertNotIn("notes", manifest["game"])
                self.assertEqual(archive.read("logs/umu.log"), b"runner output")

    def test_missing_logs_are_fine(self):
        with tempfile.TemporaryDirectory() as root:
            destination = os.path.join(root, "bundle.zip")
            create_diagnostic_bundle(destination, {}, [], "", os.path.join(root, "missing"))
            self.assertTrue(zipfile.is_zipfile(destination))

    def test_markdown_report_excludes_notes_and_contains_diagnostics(self):
        with tempfile.TemporaryDirectory() as root:
            destination = os.path.join(root, "report.md")
            create_diagnostic_report(
                destination,
                {"title": "Example", "runner": "Proton", "notes": "private"},
                [Diagnostic("warning", "Prefix missing", "/prefix/example")],
                "umu-run /games/example.exe",
            )
            with open(destination, encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn("# Larp Launcher compatibility report", report)
            self.assertIn("Prefix missing", report)
            self.assertNotIn("private", report)


if __name__ == "__main__":
    unittest.main()
