"""Validation and resolution for alternate executables in one game install."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
import copy


def normalize_launch_targets(payload) -> list[dict[str, str]]:
    """Return safe ``name``/``path``/``arguments`` target records.

    The editor accepts one target per line as ``name|path|arguments`` while
    imported game data may provide a list of mappings.
    """

    if isinstance(payload, str):
        records = []
        for line in payload.splitlines():
            parts = [part.strip() for part in line.split("|", 2)]
            if len(parts) >= 2:
                records.append({
                    "name": parts[0],
                    "path": parts[1],
                    "arguments": parts[2] if len(parts) == 3 else "",
                })
    elif isinstance(payload, (list, tuple)):
        records = payload
    else:
        records = ()

    result = []
    seen = set()
    for raw in records:
        if not isinstance(raw, Mapping):
            continue
        name = str(raw.get("name") or raw.get("title") or "").strip()
        path = str(raw.get("path") or raw.get("executable") or "").strip()
        arguments = str(raw.get("arguments") or raw.get("game_arguments") or "").strip()
        key = name.casefold()
        if not name or not path or key in seen:
            continue
        seen.add(key)
        result.append({"name": name, "path": path, "arguments": arguments})
    return result


def format_launch_targets(targets) -> str:
    """Format targets for the metadata editor."""

    return "\n".join(
        "|".join((item["name"], item["path"], item.get("arguments", "")))
        for item in normalize_launch_targets(targets)
    )


def resolve_launch_target(game: Mapping, target_name: str | None) -> dict:
    """Return a copy of *game* with one alternate executable selected."""

    result = copy.deepcopy(dict(game))
    wanted = str(target_name or "").strip().casefold()
    if not wanted:
        return result
    for target in normalize_launch_targets(result.get("launch_targets", ())):
        if target["name"].casefold() != wanted:
            continue
        configured = Path(target["path"]).expanduser()
        if not configured.is_absolute():
            base = Path(str(result.get("path") or ".")).expanduser().parent
            configured = base / configured
        result["path"] = str(configured)
        extra = target.get("arguments", "").strip()
        existing = str(result.get("game_arguments") or "").strip()
        result["game_arguments"] = " ".join(value for value in (existing, extra) if value)
        result["active_launch_target"] = target["name"]
        break
    return result
