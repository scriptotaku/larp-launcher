"""Small, persistence-friendly helpers for the launch queue.

The launcher stores game IDs rather than whole game objects. That keeps the
queue stable when library metadata changes and makes it safe to recover from a
partial config write.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence


def normalize_queue(queue: Iterable, known_ids: Iterable | None = None) -> list[str]:
    """Return unique, non-empty string IDs in their original order.

    When *known_ids* is supplied, stale entries are removed. Invalid persisted
    values are ignored instead of making the launcher fail during startup.
    """

    known = {str(value) for value in known_ids} if known_ids is not None else None
    result: list[str] = []
    seen: set[str] = set()
    if isinstance(queue, (str, bytes)):
        return result
    try:
        values = iter(queue)
    except TypeError:
        return result
    for value in values:
        if value is None:
            continue
        game_id = str(value).strip()
        if not game_id or game_id in seen or (known is not None and game_id not in known):
            continue
        seen.add(game_id)
        result.append(game_id)
    return result


def enqueue(queue: Sequence, game_id, known_ids: Iterable | None = None) -> list[str]:
    """Add *game_id* to the end unless it is already queued or unknown."""

    game_id = str(game_id).strip() if game_id is not None else ""
    result = normalize_queue(queue, known_ids)
    if game_id and game_id not in result:
        if known_ids is None or game_id in {str(value) for value in known_ids}:
            result.append(game_id)
    return result


def remove(queue: Sequence, game_id) -> list[str]:
    """Remove every occurrence of *game_id* and preserve the remaining order."""

    target = str(game_id).strip() if game_id is not None else ""
    return [item for item in normalize_queue(queue) if item != target]


def dequeue(queue: Sequence) -> tuple[str | None, list[str]]:
    """Pop the next valid game ID without mutating the input sequence."""

    result = normalize_queue(queue)
    if not result:
        return None, []
    return result[0], result[1:]


def queue_titles(queue: Sequence, games: Iterable[Mapping]) -> list[str]:
    """Resolve queued IDs to display titles, skipping removed games."""

    titles = {
        str(game.get("gameid")): str(game.get("title") or game.get("gameid"))
        for game in games
        if isinstance(game, Mapping) and game.get("gameid") is not None
    }
    return [titles[game_id] for game_id in normalize_queue(queue) if game_id in titles]
