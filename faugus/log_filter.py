"""Small helpers used by the launch-log viewer and tests."""

from __future__ import annotations


def filter_log_text(text, query="", *, case_sensitive=False, max_lines=None):
    """Filter log lines while retaining their original order and newlines."""
    text = text or ""
    query = str(query or "")
    if not query:
        result = text
    else:
        haystack_query = query if case_sensitive else query.casefold()
        lines = text.splitlines(keepends=True)
        result = "".join(line for line in lines
                          if haystack_query in (line if case_sensitive else line.casefold()))
    if max_lines is not None:
        result = "".join(result.splitlines(keepends=True)[:max(0, int(max_lines))])
    return result


def log_match_count(text, query=""):
    return len(filter_log_text(text, query).splitlines()) if query else len((text or "").splitlines())
