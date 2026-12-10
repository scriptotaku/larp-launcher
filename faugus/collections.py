"""Local, query-backed custom library collections."""

from __future__ import annotations

from dataclasses import dataclass, asdict
import json
from pathlib import Path

from faugus.library_filters import game_matches_query
from faugus.core import lock_data_files, save_json_file


@dataclass(frozen=True)
class Collection:
    name: str
    query: str


def load_collections(path):
    """Load valid collections, ignoring malformed entries safely."""

    path = Path(path)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(raw, dict):
        raw = raw.get("collections", [])
    if not isinstance(raw, list):
        return []
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        query = str(item.get("query", "")).strip()
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        result.append(Collection(name, query))
    return result


def save_collections(path, collections):
    """Atomically save normalized collections."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = []
    seen = set()
    for collection in collections or ():
        item = collection if isinstance(collection, Collection) else Collection(
            str(collection.get("name", "")).strip(), str(collection.get("query", "")).strip()
        )
        if not item.name or item.name.casefold() in seen:
            continue
        seen.add(item.name.casefold())
        normalized.append(asdict(item))
    save_json_file(normalized, path)
    return [Collection(item["name"], item["query"]) for item in normalized]


def update_collections(path, transform):
    """Read, validate and modify collections without overwriting another editor."""
    path = Path(path)
    with lock_data_files([path]):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = []
        if isinstance(raw, dict) and set(raw) == {"collections"}:
            raw = raw["collections"]
        if not isinstance(raw, list):
            raise ValueError("The saved collections file has an unexpected format.")
        existing = []
        names = set()
        for item in raw:
            if (not isinstance(item, dict) or set(item) - {"name", "query"}
                    or not isinstance(item.get("name"), str) or not isinstance(item.get("query", ""), str)):
                raise ValueError("A saved collection has an unsupported format.")
            key = item["name"].strip().casefold()
            if not key or key in names:
                raise ValueError("Saved collection names must be unique.")
            names.add(key)
            existing.append(Collection(item["name"].strip(), item.get("query", "").strip()))
        return save_collections(path, transform(existing))


def upsert_collection(collections, name, query):
    """Return a new list with a collection created or replaced by name."""

    item = Collection(str(name).strip(), str(query).strip())
    if not item.name:
        raise ValueError("Collection name must not be empty.")
    result = [collection for collection in collections or () if collection.name.casefold() != item.name.casefold()]
    result.append(item)
    return result


def collection_games(collection, games):
    return [game for game in games or () if game_matches_query(game, collection.query)]
