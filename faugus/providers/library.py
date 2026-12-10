"""Conversion between provider discoveries and Faugus library entries."""

from __future__ import annotations

from datetime import datetime
import hashlib
from pathlib import Path
import re
import shutil

from .base import ImportedGame
from .preview import ImportCandidate


def _game_id(game):
    slug = re.sub(r"[^a-z0-9]+", "-", game.title.casefold()).strip("-") or "game"
    digest = hashlib.sha1(
        f"{game.source.casefold()}:{game.source_id}".encode()
    ).hexdigest()[:8]
    return f"{slug[:48]}-{digest}"


def _external_launch(game):
    command = game.metadata.get("external_command", "")
    arguments = game.metadata.get("external_arguments", "")
    if not command:
        command = "xdg-open"
        arguments = game.launch_uri
    return shutil.which(command) or command, arguments


def imported_game_to_entry(game: ImportedGame, prefix_root=None, game_id=None):
    game_id = game_id or _game_id(game)
    prefix_root = Path(prefix_root).expanduser() if prefix_root else None
    runner = game.runner
    path = game.executable
    game_arguments = str(game.metadata.get("arguments", ""))
    prefix = game.prefix

    if runner == "Steam":
        path = game.source_id
        prefix = ""
        game_arguments = ""
    elif game.metadata.get("launch_mode") == "external":
        path, game_arguments = _external_launch(game)
        runner = "Linux-Native"
        prefix = ""
    elif not runner:
        runner = "Default" if Path(path).suffix.casefold() == ".exe" else "Linux-Native"

    if runner not in ("Steam", "Linux-Native") and not prefix and prefix_root:
        prefix = str(prefix_root / game_id)

    return {
        "gameid": game_id,
        "title": game.title,
        "path": path,
        "prefix": prefix,
        "launch_arguments": "",
        "game_arguments": game_arguments,
        "mangohud": "",
        "gamemode": "",
        "sdl_enabled": "",
        "runner": runner,
        "addapp_enabled": "",
        "addapp": "",
        "addapp_bat": "",
        "addapp_delay": "",
        "addapp_first": "",
        "cover": game.cover,
        "lossless_enabled": "",
        "lossless_multiplier": "",
        "lossless_flow": "",
        "lossless_performance": "",
        "lossless_hdr": "",
        "lossless_present": "",
        "playtime": 0,
        "hidden": False,
        "no_sleep": False,
        "category": list(game.categories),
        "icon": game.icon,
        "steamgriddb_id": "",
        "pre_launch": "",
        "post_launch": "",
        "steam_user": "",
        "disable_umu": "",
        "runtime": "",
        "last_played": "",
        "discord_rpc": "",
        "wayland": "",
        "wow64": "",
        "gpu": "",
        "source": game.source,
        "source_id": game.source_id,
        "source_title": game.title,
        "source_fingerprint": game.fingerprint(),
        "launch_uri": game.launch_uri,
        "install_directory": game.working_directory if game.source in ("steam", "heroic") else "",
        "imported_at": datetime.now().astimezone().isoformat(),
        "favorite": False,
        "tags": [],
        "notes": "",
    }


def merge_selected_imports(existing_library, candidates, prefix_root=None):
    result = [dict(entry) for entry in existing_library]
    by_identity = {
        (str(entry.get("source", "")).casefold(), str(entry.get("source_id", ""))): index
        for index, entry in enumerate(result)
        if entry.get("source") and entry.get("source_id")
    }
    used_ids = {str(entry.get("gameid", "")) for entry in result}

    for candidate in candidates:
        if not isinstance(candidate, ImportCandidate) or not candidate.selected:
            continue
        identity = candidate.game.identity_key()
        current_index = by_identity.get(identity)
        if current_index is not None:
            current = result[current_index]
            refreshed = imported_game_to_entry(
                candidate.game,
                prefix_root=prefix_root,
                game_id=current.get("gameid") or _game_id(candidate.game),
            )
            # Launch configuration and artwork may have been customized after
            # import. Refresh source metadata without changing user choices.
            for field in ("source_title", "source_fingerprint", "launch_uri"):
                current[field] = refreshed[field]
            continue

        entry = imported_game_to_entry(candidate.game, prefix_root=prefix_root)
        base_id = entry["gameid"]
        suffix = 2
        while entry["gameid"] in used_ids:
            entry["gameid"] = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(entry["gameid"])
        by_identity[identity] = len(result)
        result.append(entry)
    return result
