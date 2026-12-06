from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.runner_health import (
    check_runner,
    discover_runners,
    summarize_runners,
)


class RunnerHealthTests(unittest.TestCase):
    def test_latest_runner_resolves_to_installed_version(self):
        with TemporaryDirectory() as root:
            Path(root, "GE-Proton9-1").mkdir()
            result = check_runner("Proton-GE Latest", [root])
            self.assertTrue(result.available)
            self.assertTrue(result.path.endswith("GE-Proton9-1"))

    def test_missing_runner_is_warning_data_only(self):
        with TemporaryDirectory() as root:
            result = check_runner("GE-Proton 99", [root])
            self.assertFalse(result.available)
            self.assertIn("No installed runner", result.detail)

    def test_unspecified_roots_do_not_claim_missing(self):
        self.assertTrue(check_runner("Custom runner").available)

    def test_latest_uses_natural_version_order(self):
        with TemporaryDirectory() as root:
            Path(root, "GE-Proton9-9").mkdir()
            Path(root, "GE-Proton9-10").mkdir()
            result = check_runner("Proton-GE Latest", [root])
            self.assertTrue(result.available)
            self.assertTrue(result.path.endswith("GE-Proton9-10"))

    def test_inventory_reports_installed_default_latest_and_recommendation(self):
        with TemporaryDirectory() as root:
            Path(root, "GE-Proton9-1").mkdir()
            Path(root, "GE-Proton9-10").mkdir()
            # Non-runner directories should not pollute the inventory.
            Path(root, "compatdata").mkdir()
            inventory = summarize_runners(
                [root], default_runner="Proton-GE Latest"
            )
            self.assertEqual(inventory.health, "ready")
            self.assertEqual(inventory.default, "Proton-GE Latest")
            self.assertEqual(inventory.latest, "GE-Proton9-10")
            self.assertEqual(inventory.recommendation, str(Path(root, "GE-Proton9-10")))
            self.assertEqual(inventory.installed, ("GE-Proton9-10", "GE-Proton9-1"))
            self.assertTrue(inventory.ready)

    def test_inventory_missing_requested_runner_is_actionable(self):
        with TemporaryDirectory() as root:
            inventory = summarize_runners([root], requested_runner="GE-Proton99")
            self.assertEqual(inventory.health, "missing")
            self.assertIn("No installed runner", inventory.detail)
            self.assertIn("Install the selected runner", inventory.recommendation)

    def test_inventory_without_roots_is_unknown_and_json_friendly(self):
        inventory = summarize_runners()
        self.assertEqual(inventory.health, "unknown")
        self.assertFalse(inventory.ready)
        payload = inventory.as_dict()
        self.assertEqual(payload["installed"], [])
        self.assertIsInstance(payload["checked_roots"], list)

    def test_discovery_ignores_unreadable_root(self):
        self.assertEqual(discover_runners(["/definitely/not/a/runner/root"]), ())


if __name__ == "__main__":
    unittest.main()
