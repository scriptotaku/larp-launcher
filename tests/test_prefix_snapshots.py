from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.prefix_snapshots import create_snapshot, extract_snapshot, inspect_snapshot


class PrefixSnapshotTests(unittest.TestCase):
    def test_snapshot_round_trip_to_new_destination(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "prefix"
            prefix.mkdir()
            (prefix / "drive_c").mkdir()
            (prefix / "drive_c" / "config.txt").write_text("settings", encoding="utf-8")
            archive = create_snapshot(prefix, root / "snapshots", label="before-mods")
            metadata = inspect_snapshot(archive)
            self.assertEqual(metadata["label"], "before-mods")
            restored = root / "restored"
            extract_snapshot(archive, restored)
            self.assertEqual(
                (restored / "prefix" / "drive_c" / "config.txt").read_text(encoding="utf-8"),
                "settings",
            )

    def test_extract_refuses_nonempty_destination(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "prefix"
            prefix.mkdir()
            archive = create_snapshot(prefix, root / "snap.tar.gz")
            destination = root / "restored"
            destination.mkdir()
            (destination / "existing").write_text("keep", encoding="utf-8")
            with self.assertRaises(ValueError):
                extract_snapshot(archive, destination)


if __name__ == "__main__":
    unittest.main()

