import unittest

from faugus.launch_profiles import normalize_profiles, profile_names, resolve_profile


class LaunchProfileTests(unittest.TestCase):
    def test_named_profile_overrides_selected_fields(self):
        game = {"runner": "old", "launch_profile": "portable", "environment": {"BASE": "1"}}
        profiles = {"portable": {"runner": "Proton-GE", "gamemode": True, "environment": {"BASE": "2", "NEW": "yes"}}}
        resolved = resolve_profile(game, profiles)
        self.assertEqual(resolved["runner"], "Proton-GE")
        self.assertTrue(resolved["gamemode"])
        self.assertEqual(resolved["environment"], {"BASE": "2", "NEW": "yes"})
        self.assertEqual(game["runner"], "old")

    def test_invalid_environment_names_are_dropped(self):
        profiles = normalize_profiles({"profiles": {"p": {"environment": {"GOOD_KEY": 1, "BAD-KEY": 2}}}})
        self.assertEqual(profiles["p"]["environment"], {"GOOD_KEY": "1"})

    def test_profile_names_are_sorted(self):
        self.assertEqual(profile_names({"z": {}, "A": {}}), ["A", "z"])


if __name__ == "__main__":
    unittest.main()
