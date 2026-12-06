"""Search helpers for the game library.

The parser intentionally stays small: normal words are matched across useful
game metadata, while ``field:value`` tokens provide predictable power filters.
"""

from __future__ import annotations

import shlex

from faugus.source_health import is_missing_executable


def _values(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip().lower() for item in value if str(item).strip()]
    text = str(value).strip().lower()
    return [text] if text else []


def _truthy(value):
    return value is True or str(value).strip().lower() in {"1", "true", "yes", "on"}


def _field(game, key, default=None):
    if isinstance(game, dict):
        return game.get(key, default)
    return getattr(game, key, default)


def _tokens(query):
    try:
        return shlex.split(query or "")
    except ValueError:
        return (query or "").split()


def game_matches_query(game, query):
    """Return whether *game* matches a human-friendly library query.

    Supported filters are ``source:``, ``runner:``, ``tag:``, ``category:`` and
    ``is:favorite|imported|never-played|hidden|missing``. Plain words search the title,
    source, runner, tags, categories and notes. Multiple tokens are ANDed.
    """

    title = str(_field(game, "title", "") or "").lower()
    source = str(_field(game, "source", "") or "").lower()
    runner = str(_field(game, "runner", "") or "").lower()
    tags = _values(_field(game, "tags", []))
    categories = _values(_field(game, "category", []))
    notes = str(_field(game, "notes", "") or "").lower()
    haystack = " ".join([title, source, runner, notes, *tags, *categories])

    for raw_token in _tokens(query):
        token = raw_token.strip().lower()
        if not token:
            continue
        if ":" not in token:
            if token not in haystack:
                return False
            continue

        field, value = token.split(":", 1)
        if not value:
            return False
        if field == "source" and value not in source:
            return False
        if field == "runner" and value not in runner:
            return False
        if field == "tag" and not any(value in item for item in tags):
            return False
        if field in {"category", "cat"} and not any(value in item for item in categories):
            return False
        if field == "is":
            if value == "favorite" and not _truthy(_field(game, "favorite", False)):
                return False
            if value == "imported" and not source:
                return False
            if value == "hidden" and not _truthy(_field(game, "hidden", False)):
                return False
            if value == "missing" and not is_missing_executable(game):
                return False
            if value == "never-played":
                playtime = _field(game, "playtime", 0) or 0
                last_played = _field(game, "last_played", None)
                if playtime or last_played:
                    return False
            if value not in {"favorite", "imported", "hidden", "never-played", "missing"}:
                return False
        elif field == "rating":
            try:
                if int(_field(game, "rating", 0) or 0) != int(value):
                    return False
            except ValueError:
                return False
        elif field not in {"source", "runner", "tag", "category", "cat"}:
            # Treat unknown prefixes as literal text so game titles containing
            # a colon remain searchable instead of silently matching all games.
            if token not in haystack:
                return False

    return True
