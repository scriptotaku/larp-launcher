"""Merge launcher edits into the latest library without reverting other writers."""
from faugus.core import ConcurrentUpdateError

_BOOL_FIELDS = {"mangohud", "gamemode", "sdl_enabled", "discord_rpc", "wayland", "wow64", "disable_umu"}


def change_categories(categories, old, new):
    if not all(isinstance(category, str) for category in categories):
        raise ValueError("The categories file contains an invalid entry")
    if old is not None and old not in categories:
        raise ValueError("The category changed elsewhere; reload and try again")
    if new is not None and new in categories:
        raise ValueError("A category with this name already exists")
    if old is not None:
        categories.remove(old)
    if new is not None:
        categories.append(new)
    categories.sort(key=str.lower)


def replace_custom_order(current, baseline, desired):
    if current != baseline and current != desired:
        raise ConcurrentUpdateError("The custom order changed elsewhere; reload before reordering")
    current.clear()
    current.update(desired)


def replace_list_if_unchanged(current, baseline, desired, label="Presets"):
    """Reject stale list edits; a list has no stable per-item identity."""
    if not all(isinstance(item, str) for item in current):
        raise ValueError(f"{label} contains an invalid entry")
    if desired == baseline:
        return False
    if current != baseline and current != desired:
        raise ConcurrentUpdateError(f"{label} changed elsewhere; reopen the editor before saving")
    current[:] = desired


def _equivalent(field, first, second):
    if field in _BOOL_FIELDS:
        return bool(first) == bool(second)
    return first == second


def merge_game_edits(current, edited, baseline, deleted_id=None):
    by_id = {item.get("gameid"): item for item in current if isinstance(item, dict)}
    if deleted_id is not None:
        current[:] = [item for item in current
                      if not isinstance(item, dict) or item.get("gameid") != deleted_id]
    for game in edited:
        gameid = game.get("gameid")
        if not gameid or gameid == deleted_id:
            continue
        old = baseline.get(gameid)
        existing = by_id.get(gameid)
        if existing is None:
            # Do not resurrect a record another process removed.
            if old is None:
                current.append(game.copy())
            continue
        if old is None:
            # A concurrent writer already created this ID. Do not report the
            # new game as saved or silently replace the other writer's entry.
            raise ValueError(f"A game with ID {gameid!r} was added by another process")
        for field, value in game.items():
            if field not in old or old[field] != value:
                latest = existing.get(field, old.get(field))
                if (not _equivalent(field, latest, old.get(field))
                        and not _equivalent(field, latest, value)):
                    raise ConcurrentUpdateError(f"Game {gameid!r} field {field!r} changed elsewhere; reload before saving")
                existing[field] = value
