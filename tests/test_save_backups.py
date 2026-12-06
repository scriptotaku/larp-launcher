import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from faugus.save_backups import create_save_backup, plan_save_backup


class SaveBackupTests(unittest.TestCase):
    def test_plan_discovers_declared_saves_and_reports_size(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory) / "prefix"
            save_dir = prefix / "drive_c" / "saves"
            save_dir.mkdir(parents=True)
            (save_dir / "slot1.sav").write_bytes(b"save")
            plan = plan_save_backup({"gameid": "g", "title": "Game", "prefix": str(prefix), "save_paths": ["drive_c/saves"]})
            self.assertTrue(plan.has_saves)
            self.assertEqual(plan.files, 1)
            self.assertEqual(plan.bytes, 4)

    def test_archive_contains_manifest_and_save_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            save_dir = root / "saves"
            save_dir.mkdir()
            (save_dir / "slot.sav").write_text("ok", encoding="utf-8")
            plan = plan_save_backup({"gameid": "g", "title": "Game", "save_paths": [str(save_dir)]})
            archive_path = root / "backup.tar.gz"
            create_save_backup(plan, archive_path)
            with tarfile.open(archive_path, "r:gz") as archive:
                names = archive.getnames()
            self.assertIn("manifest.json", names)
            self.assertTrue(any(name.endswith("slot.sav") for name in names))

    def test_conventional_scan_only_selects_game_named_folders(self):
        with TemporaryDirectory() as directory:
            prefix = Path(directory) / "prefix"
            local = prefix / "drive_c" / "users" / "steamuser" / "AppData" / "Local"
            (local / "OtherApp").mkdir(parents=True)
            (local / "Example Game").mkdir()
            (local / "Example Game" / "slot.sav").write_text("ok", encoding="utf-8")
            plan = plan_save_backup({"gameid": "example", "title": "Example Game"}, prefix=prefix)
            self.assertEqual([path.name for path in plan.paths], ["Example Game"])

    def test_missing_prefix_does_not_scan_current_directory(self):
        plan = plan_save_backup({"gameid": "g", "title": "Game"})
        self.assertFalse(plan.has_saves)
        self.assertIn("configured prefix does not exist", " ".join(plan.warnings))

    def test_empty_plan_is_rejected(self):
        with self.assertRaises(ValueError):
            create_save_backup(plan_save_backup({"gameid": "g"}), "/tmp/no-saves.tar.gz")


if __name__ == "__main__":
    unittest.main()
