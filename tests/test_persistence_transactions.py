import json
import multiprocessing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from faugus.core import update_json_file
from faugus import config_manager
from faugus.library_persistence import change_categories, merge_game_edits, replace_custom_order, replace_list_if_unchanged
from faugus import core
from faugus import migration
from faugus import path_manager


def increment_many(path, count):
    for _ in range(count):
        def increment(data):
            data["count"] = data.get("count", 0) + 1
        update_json_file(path, dict, increment)


class PersistenceTests(unittest.TestCase):
    def test_environment_migration_preserves_existing_values_and_bad_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.json"
            envars = root / "envar.json"
            config.write_text('{"wayland-driver":"True"}')
            envars.write_text('["MY_OPTION=1"]')
            with patch.object(migration, "CONFIG_FILE_DIR", str(config)), patch.object(migration, "ENVAR_DIR", str(envars)):
                migration._migrate_config_json_values()
                self.assertEqual(json.loads(envars.read_text()), ["MY_OPTION=1", "PROTON_ENABLE_WAYLAND=1"])
                config.write_text('{"wow64-enabled":"True"}')
                envars.write_text("{damaged")
                with self.assertRaises(ValueError):
                    migration._migrate_config_json_values()
            self.assertEqual(envars.read_text(), "{damaged")
            self.assertEqual(json.loads(config.read_text()), {"wow64-enabled": "True"})

    def test_preset_conflict_and_damaged_data_preserve_original(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "presets.json"
            path.write_text('["other edit"]')
            with self.assertRaises(core.ConcurrentUpdateError):
                update_json_file(path, list, lambda current: replace_list_if_unchanged(current, ["old"], ["my edit"]))
            self.assertEqual(json.loads(path.read_text()), ["other edit"])
            update_json_file(path, list, lambda current: replace_list_if_unchanged(current, ["old"], ["old"]))
            self.assertEqual(json.loads(path.read_text()), ["other edit"])
            path.write_text('["good", 42]')
            with self.assertRaises(ValueError):
                update_json_file(path, list, lambda current: replace_list_if_unchanged(current, [], ["new"]))
            self.assertEqual(path.read_text(), '["good", 42]')

    def test_filechooser_migration_preserves_new_keys_and_refuses_bad_json(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "folders.json"
            path.write_text('{"pre_launch_command":"/old", "pre_launch":"/new", "other":"/kept"}')
            with patch.object(migration, "FILECHOOSER_FOLDERS_FILE", str(path)):
                migration._migrate_filechooser_folder_keys()
                self.assertEqual(json.loads(path.read_text()), {"pre_launch": "/new", "other": "/kept"})
                path.write_text("{damaged")
                with self.assertRaises(ValueError):
                    migration._migrate_filechooser_folder_keys()
            self.assertEqual(path.read_text(), "{damaged")

    def test_category_edits_merge_and_custom_order_conflicts_are_rejected(self):
        with TemporaryDirectory() as directory:
            categories = Path(directory) / "categories.json"
            update_json_file(categories, list, lambda data: change_categories(data, None, "First"))
            update_json_file(categories, list, lambda data: change_categories(data, None, "Second"))
            update_json_file(categories, list, lambda data: change_categories(data, "First", "Renamed"))
            self.assertEqual(json.loads(categories.read_text()), ["Renamed", "Second"])
            with self.assertRaises(ValueError):
                update_json_file(categories, list, lambda data: change_categories(data, "First", None))
            self.assertEqual(json.loads(categories.read_text()), ["Renamed", "Second"])
            order = Path(directory) / "order.json"
            update_json_file(order, dict, lambda data: replace_custom_order(data, {}, {"a": 1}))
            with self.assertRaises(core.ConcurrentUpdateError):
                update_json_file(order, dict, lambda data: replace_custom_order(data, {}, {"b": 1}))
            self.assertEqual(json.loads(order.read_text()), {"a": 1})

    def test_legacy_conversion_failure_keeps_original(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "config.ini"
            new = root / "config.json"
            old.write_text("language=en")
            with patch.object(path_manager, "LEGACY_FORMAT_ITEMS", {"config.ini": (str(new), "kv")}), \
                 patch.object(path_manager, "convert_legacy_format_file", side_effect=OSError("cannot read")):
                path_manager._migrate_legacy_formats()
            self.assertEqual(old.read_text(), "language=en")
            self.assertFalse(new.exists())
            old.write_text("not a valid setting")
            with patch.object(path_manager, "LEGACY_FORMAT_ITEMS", {"config.ini": (str(new), "kv")}):
                path_manager._migrate_legacy_formats()
            self.assertEqual(old.read_text(), "not a valid setting")
            self.assertFalse(new.exists())

    def test_conflicting_library_edit_is_rejected_without_replacing_latest_value(self):
        baseline = {"a": {"gameid": "a", "title": "Original"}}
        latest = [{"gameid": "a", "title": "Other editor"}]
        with self.assertRaises(core.ConcurrentUpdateError):
            merge_game_edits(latest, [{"gameid": "a", "title": "My edit"}], baseline)
        self.assertEqual(latest[0]["title"], "Other editor")

    def test_conflicting_configuration_edits_do_not_overwrite(self):
        with TemporaryDirectory() as directory, patch.object(config_manager, "CONFIG_FILE_DIR", str(Path(directory) / "config.json")):
            first = config_manager.ConfigManager()
            second = config_manager.ConfigManager()
            first.set_value("default-runner", "Runner A")
            second.set_value("default-runner", "Runner B")
            first.save_config()
            with self.assertRaises(core.ConcurrentUpdateError):
                second.save_config()
            self.assertEqual(json.loads(Path(config_manager.CONFIG_FILE_DIR).read_text())["default-runner"], "Runner A")

    def test_legacy_field_migration_preserves_existing_new_values(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            games = root / "games.json"
            config = root / "config.json"
            games.write_text(json.dumps([{"gameid": "g", "banner": "old", "cover": "custom"}]))
            config.write_text(json.dumps({"show-labels": "False", "labels-enabled": "True"}))
            with patch.object(migration, "GAMES_JSON", str(games)), patch.object(migration, "CONFIG_FILE_DIR", str(config)):
                migration._migrate_games_json_fields()
                migration._migrate_config_json_values()
            self.assertEqual(json.loads(games.read_text())[0]["cover"], "custom")
            self.assertEqual(json.loads(config.read_text())["labels-enabled"], "True")

    def test_legacy_migration_preserves_favorites_and_custom_artwork(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "games.json"
            game = {"gameid": "g", "runner": "Default", "favorite": True,
                    "category": ["RPG"], "icon": "/custom/icon", "cover": "/custom/cover"}
            path.write_text(json.dumps([game]))
            with patch.object(core, "GAMES_JSON", str(path)), patch.object(core, "ICONS_DIR", directory):
                core.update_games_json()
            self.assertEqual(json.loads(path.read_text()), [game])

    def test_library_merge_preserves_concurrent_updates_and_new_records(self):
        baseline = {"a": {"gameid": "a", "title": "Before", "playtime": 3}}
        latest = [{"gameid": "a", "title": "Before", "playtime": 50, "unknown": "keep"},
                  {"gameid": "new", "title": "Added elsewhere"}]
        edited = [{"gameid": "a", "title": "After", "playtime": 3}]
        merge_game_edits(latest, edited, baseline)
        self.assertEqual(latest[0], {"gameid": "a", "title": "After", "playtime": 50, "unknown": "keep"})
        self.assertEqual(latest[1]["gameid"], "new")
        merge_game_edits(latest, edited, baseline, deleted_id="a")
        self.assertEqual([game["gameid"] for game in latest], ["new"])
        merge_game_edits(latest, edited, baseline)
        self.assertEqual([game["gameid"] for game in latest], ["new"])

    def test_concurrent_process_updates_are_not_lost(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "state.json")
            processes = [multiprocessing.get_context("fork").Process(target=increment_many, args=(path, 40)) for _ in range(4)]
            for process in processes:
                process.start()
            for process in processes:
                process.join(15)
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(json.loads(Path(path).read_text())["count"], 160)

    def test_bad_json_and_wrong_shape_are_not_overwritten(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            for contents in ("{broken", "[]"):
                path.write_text(contents)
                with self.assertRaises((ValueError, json.JSONDecodeError)):
                    update_json_file(path, dict, lambda data: data.update(x=1))
                self.assertEqual(path.read_text(), contents)

    def test_invalid_or_duplicate_library_records_are_not_overwritten(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "games.json"
            for data in ([{"gameid": "same"}, {"gameid": "same"}], [{"title": "missing id"}], ["bad"]):
                contents = json.dumps(data)
                path.write_text(contents)
                with patch.object(core, "GAMES_JSON", str(path)), self.assertRaises(ValueError):
                    update_json_file(path, list, lambda current: current.append({"gameid": "new"}))
                self.assertEqual(path.read_text(), contents)

    def test_stale_config_instances_merge_changes_and_reject_damage(self):
        with TemporaryDirectory() as directory, patch.object(config_manager, "CONFIG_FILE_DIR", str(Path(directory) / "config.json")):
            one = config_manager.ConfigManager()
            two = config_manager.ConfigManager()
            one.set_value("mangohud", True)
            two.set_value("gamemode", True)
            one.save_config()
            two.save_config()
            path = Path(config_manager.CONFIG_FILE_DIR)
            data = json.loads(path.read_text())
            self.assertEqual((data["mangohud"], data["gamemode"]), ("True", "True"))
            two.config["import-folders"].append("/games")
            two.save_config()
            self.assertEqual(json.loads(path.read_text())["import-folders"], ["/games"])
            path.write_text("{broken")
            with self.assertRaises(json.JSONDecodeError):
                config_manager.ConfigManager()
            self.assertEqual(path.read_text(), "{broken")


if __name__ == "__main__":
    unittest.main()
