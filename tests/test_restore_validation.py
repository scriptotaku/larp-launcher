import unittest
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from faugus.backup_daemon import validate_restore_manifest


class RestoreManifestTests(unittest.TestCase):
    def test_malformed_auxiliary_store_blocks_restore_before_promotion(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings = root / "staging" / "settings"
            (settings / "config").mkdir(parents=True)
            (settings / "config" / "config.json").write_text('{"new": true}')
            (settings / "config" / "envar.json").write_text('["valid", 42]')
            live = root / "live"
            live.mkdir()
            (live / "config.json").write_text('{"old": true}')
            (live / "envar.json").write_text('["KEEP=1"]')
            with patch.object(backup, "faugus_roots", return_value={"config": str(live)}), \
                 patch.object(backup, "FAUGUS_TEMP", str(root / "staging")):
                with self.assertRaises(ValueError):
                    backup.restore_settings(str(settings))
            self.assertEqual((live / "config.json").read_text(), '{"old": true}')
            self.assertEqual((live / "envar.json").read_text(), '["KEEP=1"]')

    def test_partial_backup_preserves_missing_files_and_live_catalog(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings = root / "staging" / "settings"
            (settings / "data" / "catalog").mkdir(parents=True)
            (settings / "data" / "catalog" / "catalog.json").write_text('{"old": true}')
            (settings / "data" / "games.json").write_text('[{"gameid":"restored"}]')
            data = root / "live-data"
            (data / "catalog").mkdir(parents=True)
            (data / "catalog" / "catalog.json").write_text('{"live": true}')
            (data / "catalog" / "catalog.json.lock").touch()
            (data / "presets.json").write_text('["valuable"]')
            (data / "games.json").write_text('[{"gameid":"old"}]')
            with patch.object(backup, "faugus_roots", return_value={"data": str(data)}), \
                 patch.object(backup, "FAUGUS_TEMP", str(root / "staging")):
                backup.restore_settings(str(settings))
            self.assertEqual((data / "presets.json").read_text(), '["valuable"]')
            self.assertEqual((data / "catalog" / "catalog.json").read_text(), '{"live": true}')
            self.assertTrue((data / "catalog" / "catalog.json.lock").exists())
            self.assertEqual((data / "games.json").read_text(), '[{"gameid":"restored"}]')

    def test_flat_settings_restore_is_staged_and_preserves_lock_files(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings = root / "staging" / "settings"
            settings.mkdir(parents=True)
            (settings / "config.json").write_text('{"new": true}')
            (settings / "games.json").write_text('[{"gameid":"game"}]')
            config, data = root / "live-config", root / "live-data"
            config.mkdir()
            data.mkdir()
            (config / "config.json").write_text('{"old": true}')
            (config / "config.json.lock").touch()
            (data / "games.json").write_text('[{"gameid":"old"}]')
            roots = {"config": str(config), "data": str(data)}
            items = {"config.json": str(config / "config.json"), "games.json": str(data / "games.json")}
            with patch.object(backup, "faugus_roots", return_value=roots), \
                 patch.object(backup, "BACKUP_ITEMS", items), \
                 patch.object(backup, "FAUGUS_TEMP", str(root / "staging")):
                backup.restore_settings(str(settings))
            self.assertEqual((config / "config.json").read_text(), '{"new": true}')
            self.assertEqual((data / "games.json").read_text(), '[{"gameid":"game"}]')
            self.assertTrue((config / "config.json.lock").exists())

    def test_nested_settings_restore_rolls_back_when_replacement_fails(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings = root / "staging" / "settings"
            (settings / "config").mkdir(parents=True)
            (settings / "config" / "config.json").write_text('{"new": true}')
            live = root / "live"
            live.mkdir()
            (live / "config.json").write_text('{"old": true}')
            (live / "extra.json").write_text("preserve")
            original = os.replace
            def fail_promotion(source, target):
                if Path(source).parent.name == "new" and Path(source).name == "config.json":
                    raise OSError("injected promotion failure")
                return original(source, target)
            with patch.object(backup, "faugus_roots", return_value={"config": str(live)}), \
                 patch.object(backup, "FAUGUS_TEMP", str(root / "staging")), \
                 patch.object(backup.os, "replace", side_effect=fail_promotion):
                with self.assertRaises(OSError):
                    backup.restore_settings(str(settings))
            self.assertEqual((live / "config.json").read_text(), '{"old": true}')
            self.assertEqual((live / "extra.json").read_text(), "preserve")

    def test_failed_directory_promotion_restores_previous_contents(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source, target = root / "source", root / "target"
            source.mkdir()
            target.mkdir()
            (source / "new").write_text("new")
            (target / "old").write_text("keep")
            original = os.replace
            def fail_replacement(source_path, target_path):
                if Path(source_path).name == "replacement":
                    raise OSError("injected failure")
                return original(source_path, target_path)
            with patch.object(backup.os, "replace", side_effect=fail_replacement):
                with self.assertRaises(OSError):
                    backup._replace_restored_directory(source, target)
            self.assertEqual((target / "old").read_text(), "keep")

    def test_backup_setting_save_preserves_unrelated_updates(self):
        from faugus import backup_daemon
        import json
        with TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text(json.dumps({"playtime": "42", "backup-last-date": "old"}))
            stale = {"playtime": "1", "backup-last-date": "new"}
            with patch.object(backup_daemon, "CONFIG_FILE_DIR", str(path)):
                backup_daemon.save_config(stale, keys=("backup-last-date",))
            self.assertEqual(json.loads(path.read_text()), {"playtime": "42", "backup-last-date": "new"})

    def test_damaged_settings_are_rejected_before_live_files_are_touched(self):
        from faugus import backup
        with TemporaryDirectory() as temp:
            root = Path(temp)
            settings = root / "staging" / "settings"
            (settings / "config").mkdir(parents=True)
            (settings / "config" / "config.json").write_text("{broken")
            live = root / "live"
            live.mkdir()
            (live / "config.json").write_text('{"valuable": true}')
            (live / "config.json.lock").touch()
            with patch.object(backup, "faugus_roots", return_value={"config": str(live)}), \
                 patch.object(backup, "FAUGUS_TEMP", str(root / "staging")):
                with self.assertRaises(ValueError):
                    backup.restore_settings(str(settings))
            self.assertEqual((live / "config.json").read_text(), '{"valuable": true}')
            self.assertTrue((live / "config.json.lock").exists())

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
                backup.restore_backup_item(str(staging), "prefixes", "game", str(target_prefix),
                                           prefix_root=str(root), live_games=[{"gameid": "game", "prefix": str(target_prefix)}])
            self.assertEqual((target_config / "config.json").read_text(), '{"restored": true}')
            self.assertEqual((target_config / "old.json").read_text(), "old")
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
