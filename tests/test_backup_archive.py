import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile

from faugus.backup_archive import BackupArchiveError, BackupExtractionCancelled, extract_backup_archive


class BackupArchiveTests(unittest.TestCase):
    def test_restores_prefix_symlinks_and_hardlinks_without_following_them(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            prefix = source / "prefixes" / "game"
            (prefix / "drive_c").mkdir(parents=True)
            (prefix / "dosdevices").mkdir()
            (prefix / "drive_c" / "game.exe").write_bytes(b"game")
            os.link(prefix / "drive_c" / "game.exe", prefix / "drive_c" / "copy.exe")
            os.symlink("/", prefix / "dosdevices" / "z:")
            os.symlink("../drive_c", prefix / "dosdevices" / "c:")
            (source / ".faugus_marker").write_text("backup")
            archive = root / "backup.tar"
            with tarfile.open(archive, "w") as writer:
                writer.add(source, arcname=".")
            dest = root / "staging"
            dest.mkdir()
            extract_backup_archive(archive, dest)
            restored = dest / "prefixes" / "game"
            self.assertEqual(os.readlink(restored / "dosdevices" / "z:"), "/")
            self.assertEqual(os.readlink(restored / "dosdevices" / "c:"), "../drive_c")
            self.assertEqual((restored / "drive_c" / "game.exe").read_bytes(), b"game")
            self.assertEqual(os.stat(restored / "drive_c" / "game.exe").st_ino,
                             os.stat(restored / "drive_c" / "copy.exe").st_ino)

    def test_rejects_path_traversal_and_symlink_parent_before_extracting(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for entries in (
                [("../outside", "file", "")],
                [("/outside", "file", "")],
                [("settings/link", "link", "/")],
                [("prefixes/game/link", "link", str(root)),
                 ("prefixes/game/link/outside", "file", "")],
            ):
                archive = root / "bad.tar"
                with tarfile.open(archive, "w") as writer:
                    for name, kind, target in entries:
                        info = tarfile.TarInfo(name)
                        if kind == "link":
                            info.type = tarfile.SYMTYPE
                            info.linkname = target
                            writer.addfile(info)
                        else:
                            info.size = 1
                            writer.addfile(info, io.BytesIO(b"x"))
                dest = root / "staging"
                dest.mkdir()
                with self.assertRaises(BackupArchiveError):
                    extract_backup_archive(archive, dest)
                self.assertEqual(list(dest.iterdir()), [])
                self.assertFalse((root / "outside").exists())
                dest.rmdir()

    def test_rejects_unsafe_hardlinks_and_special_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for kind, target in ((tarfile.LNKTYPE, "../outside"), (tarfile.FIFOTYPE, "")):
                archive = root / "bad.tar"
                with tarfile.open(archive, "w") as writer:
                    info = tarfile.TarInfo("prefixes/game/item")
                    info.type, info.linkname = kind, target
                    writer.addfile(info)
                dest = root / "staging"
                dest.mkdir()
                with self.assertRaises(BackupArchiveError):
                    extract_backup_archive(archive, dest)
                self.assertEqual(list(dest.iterdir()), [])
                dest.rmdir()

    def test_zip_validation_and_cancellation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dest = root / "staging"
            dest.mkdir()
            archive = root / "backup.zip"
            with zipfile.ZipFile(archive, "w") as writer:
                writer.writestr("../outside", "bad")
            with self.assertRaises(BackupArchiveError):
                extract_backup_archive(archive, dest)
            self.assertFalse((root / "outside").exists())
            with zipfile.ZipFile(archive, "w") as writer:
                writer.writestr(".faugus_marker", "backup")
                writer.writestr("settings/data/games.json", "[]")
            with self.assertRaises(BackupExtractionCancelled):
                extract_backup_archive(archive, dest, cancelled=lambda: True)
            extract_backup_archive(archive, dest)
            self.assertEqual((dest / "settings/data/games.json").read_text(), "[]")
            with self.assertRaises(BackupArchiveError):
                extract_backup_archive(archive, dest)


if __name__ == "__main__":
    unittest.main()
