import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from faugus.storage import (StorageScanCancelled, collect_storage_report, directory_size,
                            format_bytes, measure_directory)


class StorageTests(unittest.TestCase):
    def test_cancelled_scan_does_not_return_a_partial_report(self):
        with tempfile.TemporaryDirectory() as root:
            nested = os.path.join(root, "nested")
            os.mkdir(nested)
            with open(os.path.join(nested, "data"), "wb") as handle:
                handle.write(b"data")
            cancelled = threading.Event()
            visited = []
            def stop_after_first_directory(path):
                visited.append(path)
                cancelled.set()
            with self.assertRaises(StorageScanCancelled):
                collect_storage_report([{"title": "Game", "install_directory": root}], "", "",
                                       cancel_event=cancelled, on_progress=stop_after_first_directory)
            self.assertEqual(visited, [root])

    def test_scan_can_be_cancelled_before_it_starts(self):
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(StorageScanCancelled):
            collect_storage_report([], "", "", cancel_event=cancelled)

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

    def test_inaccessible_walk_is_reported_as_incomplete(self):
        with tempfile.TemporaryDirectory() as root:
            def inaccessible(_path, **kwargs):
                kwargs["onerror"](PermissionError("unavailable"))
                return iter(())
            with patch("faugus.storage.os.walk", side_effect=inaccessible):
                self.assertEqual(measure_directory(root), (0, False))

    def test_measure_directory_skips_special_files(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkfifo(os.path.join(root, "pipe"))
            with open(os.path.join(root, "data"), "wb") as handle:
                handle.write(b"1234")
            self.assertEqual(measure_directory(root), (4, True))

    def test_unknown_executable_is_not_assumed_to_be_installation(self):
        with tempfile.TemporaryDirectory() as root:
            binary = os.path.join(root, "game.exe")
            with open(binary, "wb") as handle:
                handle.write(b"x" * 25)
            report = collect_storage_report([{"gameid": "g", "title": "Game", "path": binary}], "", "")
            self.assertEqual(report.items, ())
            self.assertEqual(report.unknown_games[0].gameid, "g")
            self.assertEqual(report.total_bytes, 0)

    def test_shared_nested_roots_and_symlink_files_are_not_double_counted(self):
        with tempfile.TemporaryDirectory() as root:
            game = os.path.join(root, "game")
            nested = os.path.join(game, "nested")
            os.makedirs(nested)
            with open(os.path.join(game, "asset"), "wb") as handle:
                handle.write(b"12345678")
            os.symlink(os.path.join(game, "asset"), os.path.join(nested, "link"))
            report = collect_storage_report([
                {"gameid": "a", "title": "A", "install_directory": game, "prefix": nested},
                {"gameid": "b", "title": "B", "install_directory": game},
            ], "", "")
            self.assertEqual(report.total_bytes, 8)
            self.assertEqual(len(report.items), 1)
            self.assertEqual(report.unknown_games, ())

    def test_source_root_is_used_and_broad_roots_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            game_dir = os.path.join(root, "installation")
            os.mkdir(game_dir)
            with open(os.path.join(game_dir, "asset"), "wb") as handle:
                handle.write(b"1234")
            games = [{"gameid": "g", "title": "Game", "source": "steam", "source_id": "42"}]
            with patch("faugus.storage._source_installations", return_value={("steam", "42"): game_dir}):
                report = collect_storage_report(games, "", "")
            self.assertEqual(report.total_bytes, 4)
            self.assertEqual(report.items[0].category, "Installation")
            from faugus.storage import _safe_directory
            self.assertFalse(_safe_directory(os.path.expanduser("~")))
            self.assertFalse(_safe_directory("/"))


if __name__ == "__main__":
    unittest.main()
