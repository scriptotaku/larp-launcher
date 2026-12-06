"""Safe, reusable bulk edits for library game records."""

from __future__ import annotations


UNSET = object()


def _tags(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    return [str(item).strip() for item in value if str(item).strip()]


def bulk_edit_games(games, game_ids, *, category=UNSET, tags=UNSET,
                    runner=UNSET, prefix=UNSET, performance_preset=UNSET,
                    favorite=UNSET, hidden=UNSET, replace_tags=False):
    """Apply the requested fields to matching mutable game mappings.

    ``UNSET`` means leave a field untouched; an empty string intentionally
    clears a field. The function returns the number of changed records.
    """
    wanted = {str(game_id) for game_id in (game_ids or ())}
    if not wanted:
        return 0
    changes = {"category": category, "runner": runner, "prefix": prefix,
               "favorite": favorite, "hidden": hidden}
    normalized_tags = _tags(tags) if tags is not UNSET else UNSET
    changed = 0
    for game in games or ():
        if not isinstance(game, dict) or str(game.get("gameid", "")) not in wanted:
            continue
        touched = False
        for field, value in changes.items():
            if value is not UNSET and game.get(field) != value:
                game[field] = value
                touched = True
        if performance_preset is not UNSET:
            if performance_preset:
                from faugus.performance_presets import apply_performance_preset
                before = dict(game)
                apply_performance_preset(game, performance_preset)
                touched = touched or before != game
            elif game.get("performance_preset"):
                game["performance_preset"] = ""
                touched = True
        if normalized_tags is not UNSET:
            old_tags = _tags(game.get("tags", []))
            next_tags = normalized_tags if replace_tags else list(dict.fromkeys(old_tags + normalized_tags))
            if old_tags != next_tags:
                game["tags"] = next_tags
                touched = True
        if touched:
            changed += 1
    return changed
