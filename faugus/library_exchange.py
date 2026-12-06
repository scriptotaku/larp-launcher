"""Portable, non-destructive exchange of Faugus game definitions.

Definitions contain launcher metadata and compatibility settings only. They do
not copy game binaries, prefixes, caches, or session history.
"""

from __future__ import annotations

from datetime import datetime
import json

from faugus.utils import GAME_FIELDS, prepare_game_kwargs


FORMAT = "faugus-game-definition"
VERSION = 1
_RUNTIME_FIELDS = {"playtime", "last_played"}
_USER_FIELDS = {"playtime", "last_played", "hidden", "favorite", "tags", "notes", "rating"}


def _mapping(game):
    if isinstance(game, dict):
        return game
    return {field: getattr(game, field, None) for field in GAME_FIELDS}


def export_game_definition(game):
    """Return a JSON-serializable portable definition envelope."""

    source = _mapping(game)
    exported = {field: source.get(field) for field in GAME_FIELDS if field in source}
    for field in _RUNTIME_FIELDS:
        exported[field] = 0 if field == "playtime" else ""
    return {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": datetime.now().astimezone().isoformat(),
        "game": exported,
    }


def dumps_game_definition(game):
    return json.dumps(export_game_definition(game), indent=2, ensure_ascii=False) + "\n"


def parse_game_definition(text):
    """Validate and normalize a definition loaded from disk."""

    try:
        envelope = json.loads(text)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("The definition is not valid JSON.") from error
    if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
        raise ValueError("This file is not a Faugus game definition.")
    if envelope.get("version") != VERSION:
        raise ValueError("This game definition version is not supported.")
    raw_game = envelope.get("game")
    if not isinstance(raw_game, dict) or not str(raw_game.get("title", "")).strip():
        raise ValueError("The definition is missing a game title.")
    game = prepare_game_kwargs(raw_game)
    game["playtime"] = 0
    game["last_played"] = ""
    return game


def merge_game_definition(existing_library, imported_game):
    """Merge a definition without replacing user-owned runtime metadata.

    Returns ``(library, added)``. Existing entries are matched by source
    identity/fingerprint first, then by game ID.
    """

    result = [dict(item) for item in existing_library if isinstance(item, dict)]
    match_index = None
    for index, current in enumerate(result):
        same_source = (
            imported_game.get("source")
            and imported_game.get("source_id")
            and current.get("source") == imported_game.get("source")
            and current.get("source_id") == imported_game.get("source_id")
        )
        same_fingerprint = (
            imported_game.get("source_fingerprint")
            and current.get("source_fingerprint") == imported_game.get("source_fingerprint")
        )
        same_id = (
            imported_game.get("gameid")
            and current.get("gameid") == imported_game.get("gameid")
            and not imported_game.get("source")
            and not current.get("source")
            and current.get("path") == imported_game.get("path")
        )
        if same_source or same_fingerprint or same_id:
            match_index = index
            break

    if match_index is not None:
        current = result[match_index]
        for field, value in imported_game.items():
            if field not in _USER_FIELDS:
                current[field] = value
        return result, False

    imported = dict(imported_game)
    used_ids = {str(item.get("gameid", "")) for item in result}
    base_id = str(imported.get("gameid") or "imported-game")
    candidate_id = base_id
    suffix = 2
    while candidate_id in used_ids:
        candidate_id = f"{base_id}-{suffix}"
        suffix += 1
    imported["gameid"] = candidate_id
    imported["playtime"] = 0
    imported["last_played"] = ""
    result.append(imported)
    return result, True
