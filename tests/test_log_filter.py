import unittest

from faugus.log_filter import filter_log_text, log_match_count


class LogFilterTests(unittest.TestCase):
    def test_filter_is_case_insensitive_and_keeps_newlines(self):
        text = "INFO boot\nERR failed\ninfo ready\n"
        self.assertEqual(filter_log_text(text, "err"), "ERR failed\n")
        self.assertEqual(log_match_count(text, "info"), 2)

    def test_empty_query_returns_original_text(self):
        text = "a\nb\n"
        self.assertEqual(filter_log_text(text), text)
        self.assertEqual(filter_log_text(text, "", max_lines=1), "a\n")


if __name__ == "__main__":
    unittest.main()
