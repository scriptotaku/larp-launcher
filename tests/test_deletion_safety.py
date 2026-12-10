from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from faugus.deletion_safety import StagedPrefixRemoval, open_game_log, owned_desktop_shortcut, safe_log_directory, validate_game_file_id, validate_prefix_removal, validate_restore_target, validate_shortcut_restore


class PrefixDeletionTests(unittest.TestCase):
    def test_log_directories_reject_traversal_and_symlinks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            logs = root / "logs"
            logs.mkdir()
            victim = root / "victim"
            victim.mkdir()
            (logs / "link").symlink_to(victim, target_is_directory=True)
            for name in ("../victim", str(victim), "link"):
                with self.assertRaises(ValueError):
                    safe_log_directory(logs, name)
            self.assertEqual(safe_log_directory(logs, "game"), logs / "game")
            (logs / "game").mkdir()
            protected = victim / "keep"
            protected.write_text("safe")
            (logs / "game" / "umu.log").symlink_to(protected)
            with self.assertRaises(OSError):
                open_game_log(logs, "game")
            self.assertEqual(protected.read_text(), "safe")

    def test_shortcuts_require_owned_executable_and_exact_game_id(self):
        with TemporaryDirectory() as directory:
            shortcut = Path(directory) / "game.desktop"
            shortcut.write_text("[Desktop Entry]\nExec=/usr/bin/other --game game\n")
            self.assertFalse(owned_desktop_shortcut(shortcut, "game", "/usr/bin/larp", ""))
            shortcut.write_text("[Desktop Entry]\nExec=/usr/bin/larp --game game\n")
            self.assertTrue(owned_desktop_shortcut(shortcut, "game", "/usr/bin/larp", ""))
            self.assertFalse(owned_desktop_shortcut(shortcut, "game2", "/usr/bin/larp", ""))
            link = Path(directory) / "link.desktop"
            link.symlink_to(shortcut)
            self.assertFalse(owned_desktop_shortcut(link, "game", "/usr/bin/larp", ""))
        for gameid in ("", ".", "..", "../victim", "a/b", "a\\b", "a\x00b"):
            with self.assertRaises(ValueError):
                validate_game_file_id(gameid)

    def test_prefix_is_recoverable_until_library_save_succeeds(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "game"
            target.mkdir()
            (target / "save.dat").write_text("valuable data")
            staged = StagedPrefixRemoval()
            staged.stage(target)
            self.assertFalse(target.exists())
            staged.rollback()  # A failed library write must restore the prefix.
            self.assertEqual((target / "save.dat").read_text(), "valuable data")
            staged.stage(target)
            staged.commit()
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_restore_targets_must_be_owned_and_unshared(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prefixes = root / "prefixes"
            target = prefixes / "game"
            target.mkdir(parents=True)
            runners = root / "runners"
            runners.mkdir()
            games = [{"gameid": "game", "prefix": str(target)}]
            self.assertEqual(validate_restore_target("prefixes", str(target), "game", str(prefixes), games, [runners]), target)
            for path, gameid, records in ((root, "game", games), (target, "other", games),
                                          (target, "game", games + [{"gameid": "other", "prefix": str(target)}])):
                with self.assertRaises(ValueError):
                    validate_restore_target("prefixes", str(path), gameid, str(prefixes), records, [runners])
            self.assertEqual(validate_restore_target("protons", str(runners / "GE"), "GE", str(prefixes), games, [runners]), runners / "GE")
            with self.assertRaises(ValueError):
                validate_restore_target("protons", str(root / "victim"), "victim", str(prefixes), games, [runners])

    def test_shortcut_restore_rejects_unrelated_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            launcher_path = "/usr/bin/larp"
            shortcut = root / "game.desktop"
            shortcut.write_text("Exec=/usr/bin/unrelated")
            with self.assertRaises(ValueError):
                validate_shortcut_restore(str(shortcut), "game", [root], launcher_path)
            shortcut.write_text("Exec=/usr/bin/larp --game game")
            self.assertEqual(validate_shortcut_restore(str(shortcut), "game", [root], launcher_path), shortcut)
            with self.assertRaises(ValueError):
                validate_shortcut_restore(str(shortcut), "other", [root], launcher_path)

    def test_only_unshared_managed_children_can_be_removed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "prefixes"
            target = root / "game"
            child = target / "nested"
            child.mkdir(parents=True)
            elsewhere = Path(directory) / "elsewhere"
            elsewhere.mkdir()
            link = root / "link"
            link.symlink_to(elsewhere, target_is_directory=True)
            self.assertEqual(validate_prefix_removal(str(target), str(root), []), target)
            for path, others in ((root, []), (elsewhere, []), (link, []),
                                 (target, [str(target)]), (target, [str(child)]),
                                 (target, [str(root)])):
                with self.subTest(path=path, others=others):
                    with self.assertRaises(ValueError):
                        validate_prefix_removal(str(path), str(root), others)


if __name__ == "__main__":
    unittest.main()
