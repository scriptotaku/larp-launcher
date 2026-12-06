"""Named library views and cheap count summaries."""

from __future__ import annotations

from faugus.source_health import is_missing_executable


VIEW_QUERIES = {
    "All games": "",
    "Favorites": "is:favorite",
    "Never played": "is:never-played",
    "Imported games": "is:imported",
    "Missing files": "is:missing",
    "Recently played": "",
}


def _played(game):
    return bool(game.get("playtime", 0) or game.get("last_played"))


def library_counts(games):
    games = [game for game in games or [] if isinstance(game, dict)]
    return {
        "total": len(games),
        "favorites": sum(bool(game.get("favorite")) for game in games),
        "imported": sum(bool(game.get("source")) for game in games),
        "played": sum(_played(game) for game in games),
        "never_played": sum(not _played(game) for game in games),
        "missing": sum(is_missing_executable(game) for game in games),
    }


def view_query(view_name):
    """Return the search query for a named view."""

    if view_name not in VIEW_QUERIES:
        raise ValueError(f"Unknown library view: {view_name}")
    return VIEW_QUERIES[view_name]
