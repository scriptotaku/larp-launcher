"""Validate and stage launcher backups without following archive symlinks."""

from pathlib import Path, PurePosixPath
import os
import stat
import tarfile
import zipfile


class BackupArchiveError(ValueError):
    """The archive is malformed or cannot be staged safely."""


class BackupExtractionCancelled(Exception):
    """The restore was cancelled while staging the archive."""


def _archive_path(name):
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise BackupArchiveError("Invalid archive path")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise BackupArchiveError("Archive path escapes its destination")
    return path


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise BackupExtractionCancelled()


def _link_allowed(path):
    # Prefix and runner trees are copied with symlinks preserved on restore.
    # In particular, Wine commonly stores an absolute dosdevices/z: link.
    return len(path.parts) >= 3 and path.parts[0] in ("prefixes", "protons")


def _extract_tar(filename, destination, cancelled):
    with tarfile.open(filename, "r:*") as archive:
        members = archive.getmembers()
        paths = {}
        links = []
        regular = []
        for member in members:
            _check_cancelled(cancelled)
            path = _archive_path(member.name)
            # A top-level '.' directory is emitted by standard tar writers.
            if path == PurePosixPath('.'):
                if not member.isdir():
                    raise BackupArchiveError("Invalid archive root")
                continue
            if path in paths:
                raise BackupArchiveError("Duplicate archive path")
            paths[path] = member
            if member.issym():
                if not _link_allowed(path) or not member.linkname or "\x00" in member.linkname:
                    raise BackupArchiveError("Unexpected symbolic link")
                links.append((path, member))
            elif member.isfile() or member.isdir() or member.islnk():
                regular.append(member)
            else:
                raise BackupArchiveError("Unsupported archive entry")

        # A symlink must never act as an extraction parent or hardlink target.
        link_paths = {path for path, _member in links}
        for path, member in paths.items():
            if any(parent in link_paths for parent in path.parents):
                raise BackupArchiveError("Archive entry is beneath a symbolic link")
            if member.islnk():
                target = _archive_path(member.linkname)
                target_member = paths.get(target)
                if target_member is None or not target_member.isfile():
                    raise BackupArchiveError("Invalid hard link target")

        # Extract files first with Python's data filter. Create symlinks only
        # afterwards, so no archive member can be written through one.
        for member in regular:
            _check_cancelled(cancelled)
            archive.extract(member, destination, filter=tarfile.data_filter)
        for path, member in links:
            _check_cancelled(cancelled)
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(member.linkname, target)


def _extract_zip(filename, destination, cancelled):
    with zipfile.ZipFile(filename) as archive:
        members = archive.infolist()
        seen = set()
        for member in members:
            _check_cancelled(cancelled)
            path = _archive_path(member.filename)
            if path == PurePosixPath('.') or path in seen:
                raise BackupArchiveError("Invalid or duplicate archive path")
            seen.add(path)
            kind = stat.S_IFMT(member.external_attr >> 16)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise BackupArchiveError("Unsupported zip entry")
        for member in members:
            _check_cancelled(cancelled)
            archive.extract(member, destination)


def extract_backup_archive(filename, destination, *, cancelled=None):
    """Extract into an empty staging directory; never overwrite external paths."""
    destination = Path(destination)
    if not destination.is_dir() or destination.is_symlink() or any(destination.iterdir()):
        raise BackupArchiveError("Backup staging directory must be empty")
    _check_cancelled(cancelled)
    if str(filename).lower().endswith(".zip"):
        _extract_zip(filename, destination, cancelled)
    else:
        _extract_tar(filename, destination, cancelled)
