import unittest

from faugus.setup_wizard import SETUP_COMPLETE, apply_setup, setup_needed


class SetupWizardTests(unittest.TestCase):
    def test_setup_is_needed_until_completed(self):
        self.assertTrue(setup_needed({}))
        config = apply_setup({}, import_folder="~/Games", prefix_root="~/Prefixes",
                             runner="Proton-GE Latest")
        self.assertFalse(setup_needed(config))
        self.assertEqual(config[SETUP_COMPLETE], "True")
        self.assertEqual(len(config["import-folders"]), 1)


if __name__ == "__main__":
    unittest.main()
