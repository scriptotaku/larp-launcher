from pathlib import Path
import io
import json
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from faugus.prefix_snapshots import create_snapshot, extract_snapshot, inspect_snapshot


class PrefixSnapshotTests(unittest.TestCase):
    def test_invalid_member_does_not_leave_partial_restore(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = root / "snapshot.tar.gz"
            metadata = json.dumps({"format": "faugus-prefix-snapshot", "version": 1}).encode()
            with tarfile.open(snapshot, "w:gz") as archive:
                for name, data in (("prefix/good", b"good"), ("snapshot.json", metadata)):
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    archive.addfile(item, io.BytesIO(data))
                bad = tarfile.TarInfo("prefix/link")
                bad.type = tarfile.SYMTYPE
                bad.linkname = "../../victim"
                archive.addfile(bad)
                child = tarfile.TarInfo("prefix/link/file")
                child.size = 1
                archive.addfile(child, io.BytesIO(b"x"))
            destination = root / "restore"
            with self.assertRaises(ValueError):
                extract_snapshot(snapshot, destination)
            self.assertFalse(destination.exists())
            self.assertFalse(list(root.glob(".larp-snapshot-restore-*")))

    def test_wine_symbolic_links_restore_without_following_them(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "prefix"
            (prefix / "dosdevices").mkdir(parents=True)
            (prefix / "dosdevices" / "z:").symlink_to("/")
            snapshot = create_snapshot(prefix, root / "snapshot.tar.gz")
            destination = root / "restored"
            extract_snapshot(snapshot, destination)
            self.assertEqual((destination / "prefix" / "dosdevices" / "z:").readlink(), Path("/"))

    def test_failed_snapshot_creation_preserves_existing_archive(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "prefix"
            prefix.mkdir()
            destination = root / "snapshot.tar.gz"
            destination.write_bytes(b"existing")
            old_temp = root / "snapshot.tar.gz.tmp"
            old_temp.write_text("unrelated")
            with patch("faugus.prefix_snapshots.tarfile.open", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    create_snapshot(prefix, destination)
            self.assertEqual(destination.read_bytes(), b"existing")
            self.assertEqual(old_temp.read_text(), "unrelated")
            self.assertFalse(list(root.glob(".larp-snapshot-*.tmp")))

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
