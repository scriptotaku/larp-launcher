import os
import tempfile
import unittest

from faugus.storage import collect_storage_report, directory_size, format_bytes


class StorageTests(unittest.TestCase):
    def test_directory_size_and_format(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "one.bin"), "wb") as handle:
                handle.write(b"x" * 2048)
            nested = os.path.join(root, "nested")
            os.mkdir(nested)
            with open(os.path.join(nested, "two.bin"), "wb") as handle:
                handle.write(b"y" * 1024)
            self.assertEqual(directory_size(root), 3072)
        self.assertEqual(format_bytes(1024), "1.0 KiB")
        self.assertEqual(format_bytes(0), "0 B")

    def test_report_deduplicates_paths_and_sorts_largest_first(self):
        with tempfile.TemporaryDirectory() as root:
            game = os.path.join(root, "game")
            prefix = os.path.join(root, "prefix")
            backup = os.path.join(root, "backup")
            logs = os.path.join(root, "logs")
            for path in (game, prefix, backup, logs):
                os.mkdir(path)
            with open(os.path.join(game, "large"), "wb") as handle:
                handle.write(b"x" * 8)
            with open(os.path.join(prefix, "small"), "wb") as handle:
                handle.write(b"x" * 2)
            report = collect_storage_report(
                [
                    {"title": "One", "path": game, "prefix": prefix},
                    {"title": "Two", "path": game, "prefix": prefix},
                ],
                backup,
                logs,
            )
            self.assertEqual(len(report.items), 4)
            self.assertEqual(report.items[0].bytes, 8)
            self.assertEqual(report.total_bytes, 10)

    def test_steam_uri_is_not_counted_as_a_file(self):
        report = collect_storage_report(
            [{"title": "Steam game", "path": "steam://rungameid/123", "prefix": ""}],
            "/missing-backup",
            "/missing-logs",
        )
        self.assertEqual(report.items, ())


if __name__ == "__main__":
    unittest.main()
