import unittest

from faugus.launch_queue import dequeue, enqueue, normalize_queue, queue_titles, remove


class LaunchQueueTests(unittest.TestCase):
    def test_normalize_deduplicates_and_drops_stale_ids(self):
        self.assertEqual(
            normalize_queue(["a", "a", "", None, "missing", 2], ["a", "2"]),
            ["a", "2"],
        )

    def test_enqueue_is_idempotent_and_validates_known_ids(self):
        self.assertEqual(enqueue(["a"], "a", ["a", "b"]), ["a"])
        self.assertEqual(enqueue(["a"], "b", ["a", "b"]), ["a", "b"])
        self.assertEqual(enqueue(["a"], "missing", ["a", "b"]), ["a"])

    def test_dequeue_does_not_mutate_input(self):
        source = ["a", "b"]
        self.assertEqual(dequeue(source), ("a", ["b"]))
        self.assertEqual(source, ["a", "b"])
        self.assertEqual(dequeue([]), (None, []))

    def test_remove_and_title_resolution(self):
        self.assertEqual(remove(["a", "b", "a"], "a"), ["b"])
        self.assertEqual(
            queue_titles(["b", "missing", "a"], [
                {"gameid": "a", "title": "Alpha"},
                {"gameid": "b", "title": "Beta"},
            ]),
            ["Beta", "Alpha"],
        )


if __name__ == "__main__":
    unittest.main()
