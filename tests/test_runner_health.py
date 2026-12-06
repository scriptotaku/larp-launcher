from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.runner_health import check_runner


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


if __name__ == "__main__":
    unittest.main()
