import os
from tempfile import TemporaryDirectory
import unittest

from faugus.library_watch import diff_snapshots, snapshot_roots


class LibraryWatchTests(unittest.TestCase):
    def test_snapshot_and_diff_are_read_only_and_deterministic(self):
        with TemporaryDirectory() as root:
            first = os.path.join(root, "first.exe")
            with open(first, "wb") as handle:
                handle.write(b"one")
            before = snapshot_roots([root])
            second = os.path.join(root, "second.exe")
            with open(second, "wb") as handle:
                handle.write(b"two")
            with open(first, "wb") as handle:
                handle.write(b"changed")
            after = snapshot_roots([root])
            changes = diff_snapshots(before, after)
            self.assertEqual([item.kind for item in changes], ["changed", "added"])
            self.assertEqual(changes[0].path, first)

    def test_missing_roots_and_empty_snapshots_are_safe(self):
        self.assertEqual(snapshot_roots(["/does/not/exist"]), {})
        self.assertEqual(diff_snapshots({}, {}), [])


if __name__ == "__main__":
    unittest.main()

