"""Safe, explicit prefix snapshot archives.

This backend never replaces an existing prefix.  Callers can extract a
snapshot into a new location and choose how to switch a game over afterward.
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile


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
    fd, temporary_name = tempfile.mkstemp(prefix=".larp-snapshot-", suffix=".tmp", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as output:
            with tarfile.open(fileobj=output, mode="w:gz") as archive:
                archive.add(prefix, arcname="prefix", recursive=True)
                payload = json.dumps(manifest, indent=2).encode("utf-8")
                info = tarfile.TarInfo("snapshot.json")
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(destination)
    except BaseException:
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
    if destination.is_symlink() or (destination.exists() and (not destination.is_dir() or any(destination.iterdir()))):
        raise ValueError("Snapshot destination must be empty.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".larp-snapshot-restore-", dir=destination.parent))
    try:
        with tarfile.open(path, "r:gz") as archive:
            members = archive.getmembers()
            total = 0
            paths = {}
            links = []
            regular = []
            for member in members:
                total += member.size
                name = PurePosixPath(member.name)
                if (len(members) > 500000 or total > 40 * 1024**3 or not _safe_member(member.name)
                        or "\\" in member.name or name in paths
                        or (member.name != "snapshot.json" and name.parts[:1] != ("prefix",))):
                    raise ValueError("Snapshot contains an unsafe or unsupported member.")
                paths[name] = member
                if member.name == "snapshot.json":
                    if not member.isfile():
                        raise ValueError("Snapshot metadata must be a regular file.")
                elif member.issym():
                    if not member.linkname or "\x00" in member.linkname:
                        raise ValueError("Snapshot contains an invalid link.")
                    links.append((name, member))
                elif member.isfile() or member.isdir() or member.islnk():
                    regular.append(member)
                else:
                    raise ValueError("Snapshot contains an unsafe or unsupported member.")
            link_paths = {name for name, _ in links}
            for name, member in paths.items():
                if any(parent in link_paths for parent in name.parents):
                    raise ValueError("Snapshot contains a file beneath a symbolic link.")
                if member.islnk():
                    target = PurePosixPath(member.linkname)
                    if not _safe_member(member.linkname) or target not in paths or not paths[target].isfile():
                        raise ValueError("Snapshot contains an invalid hard link.")
            for member in regular:
                archive.extract(member, stage, filter="data")
            for name, member in links:
                target = stage.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(member.linkname, target)
        if destination.is_symlink():
            raise ValueError("Snapshot destination must be empty.")
        if destination.exists():
            destination.rmdir()  # Fails safely if another process populated it.
        os.replace(stage, destination)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return metadata
