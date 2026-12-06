"""Safe, explicit prefix snapshot archives.

This backend never replaces an existing prefix.  Callers can extract a
snapshot into a new location and choose how to switch a game over afterward.
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tarfile


FORMAT = "faugus-prefix-snapshot"
VERSION = 1


def _safe_member(name):
    path = Path(name)
    return not path.is_absolute() and ".." not in path.parts


def create_snapshot(prefix, destination, *, label=""):
    """Create a compressed prefix archive and return its path."""

    prefix = Path(prefix).expanduser()
    if not prefix.is_dir():
        raise ValueError("Prefix directory does not exist.")
    destination = Path(destination).expanduser()
    if destination.suffixes[-2:] != [".tar", ".gz"]:
        destination.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        safe_label = "".join(char if char.isalnum() or char in "-_" else "_" for char in label.strip())
        destination = destination / f"{safe_label or prefix.name}-{stamp}.tar.gz"
    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "label": label or prefix.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "prefix_name": prefix.name,
    }
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with tarfile.open(temporary, "w:gz") as archive:
            archive.add(prefix, arcname="prefix", recursive=True)
            payload = json.dumps(manifest, indent=2).encode("utf-8")
            info = tarfile.TarInfo("snapshot.json")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def inspect_snapshot(path):
    """Validate and return snapshot metadata without extracting files."""

    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        if any(not _safe_member(member.name) for member in members):
            raise ValueError("Snapshot contains an unsafe path.")
        try:
            manifest = json.load(archive.extractfile("snapshot.json"))
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("Snapshot metadata is missing or invalid.") from error
    if manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
        raise ValueError("This prefix snapshot version is not supported.")
    return manifest


def extract_snapshot(path, destination):
    """Extract a validated snapshot into a new destination directory."""

    metadata = inspect_snapshot(path)
    destination = Path(destination).expanduser()
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Snapshot destination must be empty.")
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            if member.name == "snapshot.json":
                continue
            if not _safe_member(member.name) or member.issym() or member.islnk():
                raise ValueError("Snapshot contains an unsafe link.")
            # Link members are rejected above; with normalized safe names this
            # remains compatible with Python versions before tarfile filters.
            archive.extract(member, destination)
    return metadata
