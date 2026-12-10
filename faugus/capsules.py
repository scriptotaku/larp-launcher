"""Portable game-profile capsules.

Capsules contain launcher metadata and optional artwork, never game binaries,
prefixes, caches, or session history.  Every included file is checksummed so a
profile can be inspected before it is imported on another machine.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import zipfile

from faugus.library_exchange import dumps_game_definition, parse_game_definition


FORMAT = "faugus-game-capsule"
VERSION = 1
_MAX_ARTWORK_BYTES = 8 * 1024 * 1024
_ARTWORK_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".svg"}


def _digest(payload):
    return sha256(payload).hexdigest()


def _safe_name(path):
    name = Path(path).name
    return name if name else "artwork"


def create_capsule(destination, game, *, artwork_paths=()):
    """Write a profile capsule and return its destination path."""

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    entries = {}
    definition = dumps_game_definition(game).encode("utf-8")
    entries["game-definition.json"] = definition
    used_names = set(entries)
    for raw_path in artwork_paths or ():
        source = Path(raw_path).expanduser()
        if not source.is_file() or source.suffix.casefold() not in _ARTWORK_SUFFIXES:
            continue
        if source.stat().st_size > _MAX_ARTWORK_BYTES:
            continue
        name = _safe_name(source)
        stem, suffix = Path(name).stem, Path(name).suffix
        index = 2
        while f"artwork/{name}" in used_names:
            name = f"{stem}-{index}{suffix}"
            index += 1
        archive_name = f"artwork/{name}"
        entries[archive_name] = source.read_bytes()
        used_names.add(archive_name)
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "files": [
            {"path": name, "size": len(payload), "sha256": _digest(payload)}
            for name, payload in entries.items()
        ],
    }
    fd, temporary = tempfile.mkstemp(prefix=".larp-capsule-", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, payload in entries.items():
                    archive.writestr(name, payload)
                archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return destination


def read_capsule(path):
    """Validate a capsule and return its manifest plus parsed game definition."""

    with zipfile.ZipFile(path) as archive:
        try:
            members = archive.infolist()
            if len(members) > 130 or len({item.filename for item in members}) != len(members):
                raise ValueError("The capsule contains too many or duplicate files.")
            if archive.getinfo("manifest.json").file_size > 1024 * 1024:
                raise ValueError("The capsule manifest is too large.")
            manifest = json.loads(archive.read("manifest.json"))
        except (KeyError, json.JSONDecodeError) as error:
            raise ValueError("The capsule manifest is missing or invalid.") from error
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
            raise ValueError("This game capsule version is not supported.")
        files = manifest.get("files")
        if not isinstance(files, list) or len(files) > 128:
            raise ValueError("The capsule manifest has no file list.")
        seen = set()
        total_size = 0
        for item in files:
            if not isinstance(item, dict):
                raise ValueError("The capsule contains an invalid file entry.")
            name = str(item.get("path", ""))
            if not name or name.startswith("/") or ".." in Path(name).parts or "\\" in name or name in seen:
                raise ValueError("The capsule contains an unsafe path.")
            seen.add(name)
            try:
                size = archive.getinfo(name).file_size
                total_size += size
                if size > _MAX_ARTWORK_BYTES or total_size > 64 * 1024 * 1024:
                    raise ValueError(f"Capsule file is too large: {name}")
                payload = archive.read(name)
            except KeyError as error:
                raise ValueError(f"Capsule file is missing: {name}") from error
            if not isinstance(item.get("size"), int) or len(payload) != item["size"] or _digest(payload) != item.get("sha256"):
                raise ValueError(f"Capsule checksum failed: {name}")
        if "game-definition.json" not in seen:
            raise ValueError("The game definition is not covered by the capsule manifest.")
        try:
            definition = parse_game_definition(archive.read("game-definition.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, ValueError) as error:
            raise ValueError("The capsule game definition is invalid.") from error
    return {"manifest": manifest, "game": definition}
