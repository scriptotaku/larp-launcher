import unittest
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from faugus.backup_daemon import validate_restore_manifest


class RestoreManifestTests(unittest.TestCase):
    def test_restore_to_disposable_roots_preserves_prefix_links(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            staging = root / "staging"
            settings = staging / "settings"
            (settings / "config").mkdir(parents=True)
            (settings / "config" / "config.json").write_text('{"restored": true}')
            prefix = staging / "prefixes" / "game"
            (prefix / "dosdevices").mkdir(parents=True)
            (prefix / "drive_c").mkdir()
            (prefix / "drive_c" / "game.exe").write_bytes(b"game")
            os.symlink("/", prefix / "dosdevices" / "z:")
            os.symlink("../drive_c", prefix / "dosdevices" / "c:")
            target_config = root / "target-config"
            target_config.mkdir()
            (target_config / "old.json").write_text("old")
            target_prefix = root / "target-prefix"
            target_prefix.mkdir()
            (target_prefix / "old").write_text("old")
            sentinel = root / "unrelated"
            sentinel.write_text("preserve")
            with patch.object(backup, "faugus_roots", return_value={"config": str(target_config)}), \
                 patch.object(backup, "FAUGUS_TEMP", str(staging)):
                backup.restore_settings(str(settings))
                backup.restore_backup_item(str(staging), "prefixes", "game", str(target_prefix))
            self.assertEqual((target_config / "config.json").read_text(), '{"restored": true}')
            self.assertFalse((target_config / "old.json").exists())
            self.assertEqual((target_prefix / "drive_c" / "game.exe").read_bytes(), b"game")
            self.assertEqual(os.readlink(target_prefix / "dosdevices" / "z:"), "/")
            self.assertEqual(os.readlink(target_prefix / "dosdevices" / "c:"), "../drive_c")
            self.assertEqual(sentinel.read_text(), "preserve")

    def test_accepts_regular_backup_entries(self):
        self.assertTrue(validate_restore_manifest({
            "version": 2,
            "games": [{"gameid": "sample-game", "title": "Sample"}],
            "prefixes": [{"gameid": "sample-game", "original_path": "/games/prefix"}],
            "shortcuts": [{"gameid": "sample-game", "original_paths": ["/tmp/example.desktop"]}],
            "protons": [],
        }))

    def test_rejects_malformed_and_path_escaping_records(self):
        for value in ({}, [], {"games": {}}, {"games": [{}]},
                      {"games": [{"gameid": "../outside"}]},
                      {"games": [{"gameid": "..\\\\outside"}]},
                      {"shortcuts": [{"gameid": "x", "original_paths": "not a list"}]}):
            with self.subTest(value=value):
                self.assertFalse(validate_restore_manifest(value))
