import unittest

from faugus.source_health import check_source, normalize_source, source_health_for_game


class SourceHealthTests(unittest.TestCase):
    def test_local_sources_do_not_require_a_store(self):
        result = check_source("Linux-Native", which=lambda _command: None)
        self.assertTrue(result.available)
        self.assertEqual(normalize_source("desktop-entry"), "native")

    def test_missing_store_is_reported_without_mutation(self):
        result = source_health_for_game(
            {"source": "Heroic"}, which=lambda _command: None
        )
        self.assertFalse(result.available)
        self.assertIn("Heroic", result.detail)

    def test_unknown_source_is_informational(self):
        result = check_source("custom-store", which=lambda _command: None)
        self.assertTrue(result.available)
        self.assertIn("No integration", result.detail)


if __name__ == "__main__":
    unittest.main()

