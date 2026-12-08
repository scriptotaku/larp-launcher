"""Read-only storage accounting for launcher-managed paths."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import stat


class StorageScanCancelled(Exception):
    """Raised when the user stops a storage scan."""


@dataclass(frozen=True)
class StorageItem:
    category: str
    name: str
    path: str
    bytes: int
    complete: bool = True
    gameid: str = ""


@dataclass(frozen=True)
class UnknownInstallation:
    gameid: str
    title: str


@dataclass(frozen=True)
class StorageReport:
    items: tuple[StorageItem, ...]
    total_bytes: int
    free_bytes: int | None
    unknown_games: tuple[UnknownInstallation, ...] = ()
    drives: tuple = ()

    @property
    def low_space(self):
        return self.free_bytes is not None and self.free_bytes < 2 * 1024 ** 3


def directory_size(path, *, walk=os.walk, getsize=os.path.getsize, isfile=os.path.isfile):
    """Calculate a path size without following directory symlinks."""

    path = os.path.expanduser(str(path or ""))
    if not path:
        return 0
    try:
        if isfile(path):
            return getsize(path)
    except OSError:
        return 0
    total = 0
    try:
        for root, _dirs, files in walk(path, followlinks=False):
            for filename in files:
                try:
                    filename_path = os.path.join(root, filename)
                    if os.path.islink(filename_path):
                        continue
                    total += getsize(filename_path)
                except OSError:
                    continue
    except OSError:
        return total
    return total


def measure_directory(path, seen_files=None, *, cancel_event=None, on_progress=None):
    """Count accessible regular files without following links or other mounts."""
    seen_files = seen_files if seen_files is not None else set()
    total = 0
    complete = True
    try:
        device = os.stat(path, follow_symlinks=False).st_dev
    except OSError:
        return 0, False

    def on_error(_error):
        nonlocal complete
        complete = False

    for root, directories, files in os.walk(path, followlinks=False, onerror=on_error):
        if cancel_event is not None and cancel_event.is_set():
            raise StorageScanCancelled()
        if on_progress is not None:
            on_progress(root)
        for name in directories[:]:
            child = os.path.join(root, name)
            try:
                if os.path.islink(child):
                    directories.remove(name)
                elif os.stat(child, follow_symlinks=False).st_dev != device or os.path.ismount(child):
                    directories.remove(name)
                    complete = False
            except OSError:
                directories.remove(name)
                complete = False
        for name in files:
            if cancel_event is not None and cancel_event.is_set():
                raise StorageScanCancelled()
            child = os.path.join(root, name)
            try:
                info = os.stat(child, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    continue
                identity = (info.st_dev, info.st_ino)
                if identity not in seen_files:
                    seen_files.add(identity)
                    total += info.st_size
            except OSError:
                complete = False
    return total, complete


def _safe_directory(path):
    """Reject broad roots before recursively examining user data."""
    if not path or not os.path.isabs(path):
        return False
    resolved = os.path.realpath(os.path.expanduser(path))
    if resolved in ("/", os.path.realpath(os.path.expanduser("~")), "/home", "/usr", "/opt", "/var", "/mnt", "/media"):
        return False
    return os.path.isdir(resolved) and not os.path.ismount(resolved)


def _source_installations(games):
    """Read local provider manifests only for source types already in the library."""
    sources = {str(game.get("source", "")).casefold() for game in games if isinstance(game, dict)}
    if any(game.get("runner") == "Steam" for game in games if isinstance(game, dict)):
        sources.add("steam")
    if not sources.intersection({"steam", "heroic"}):
        return {}
    from faugus.providers import SteamProvider, HeroicProvider
    result = {}
    for name, provider in (("steam", SteamProvider()), ("heroic", HeroicProvider())):
        if name not in sources:
            continue
        try:
            for game in provider.discover():
                if not game.installed or not _safe_directory(game.working_directory):
                    continue
                if name == "steam":
                    common = os.path.realpath(os.path.join(str(game.metadata.get("library", "")), "steamapps", "common"))
                    root = os.path.realpath(game.working_directory)
                    if not game.metadata.get("library") or not root.startswith(common + os.sep):
                        continue
                result[(name, str(game.source_id))] = game.working_directory
        except (OSError, ValueError, TypeError):
            continue
    return result


def collect_storage_report(games, backup_root, logs_root, *, disk_usage=shutil.disk_usage,
                           cancel_event=None, on_progress=None):
    """Measure known roots only, avoiding symlinks and overlapping totals.

    Provider manifests are read locally. Unknown game installations remain
    unknown; an executable's parent is never assumed to be its game root.
    """
    games = [game for game in (games or []) if isinstance(game, dict)]
    if cancel_event is not None and cancel_event.is_set():
        raise StorageScanCancelled()
    installations = _source_installations(games)
    candidates = []
    unknown = []

    def add(category, name, path, gameid=""):
        path = os.path.expanduser(str(path or ""))
        if not path or not os.path.exists(path) or os.path.islink(path):
            return False
        if os.path.isdir(path) and not _safe_directory(path):
            return False
        candidates.append((category, name, path, os.path.realpath(path), gameid))
        return True

    for game in games:
        title = str(game.get("title") or game.get("gameid") or "Game")
        source = str(game.get("source", "")).casefold()
        identity = str(game.get("source_id", ""))
        if not source and game.get("runner") == "Steam":
            source, identity = "steam", str(game.get("path", ""))
        root = game.get("install_directory") or installations.get((source, identity), "")
        path = str(game.get("path") or "")
        if not root and os.path.isdir(path):
            root = path
        if not _safe_directory(os.path.expanduser(str(root or ""))) or not add("Installation", title, root, str(game.get("gameid") or "")):
            unknown.append(UnknownInstallation(str(game.get("gameid") or ""), title))
        add("Prefix", title, game.get("prefix", ""))

    add("Backups", "Game backups", backup_root)
    add("Logs", "Launcher logs", logs_root)
    # Parent roots are counted once, including nested roots and identical paths.
    entries = []
    included = []
    seen_files = set()
    for category, name, path, normalized, gameid in sorted(candidates, key=lambda item: (len(item[3]), item[3])):
        if cancel_event is not None and cancel_event.is_set():
            raise StorageScanCancelled()
        if any(normalized == parent or normalized.startswith(parent + os.sep) for parent in included):
            continue
        included.append(normalized)
        size, complete = measure_directory(path, seen_files, cancel_event=cancel_event,
                                           on_progress=on_progress)
        entries.append(StorageItem(category, name, path, size, complete, gameid))

    drives_by_device = {}
    for item in entries:
        try:
            mount = os.path.realpath(item.path)
            while not os.path.ismount(mount):
                parent = os.path.dirname(mount)
                if parent == mount:
                    break
                mount = parent
            device = os.stat(mount).st_dev
            if device not in drives_by_device:
                usage = disk_usage(mount)
                drives_by_device[device] = [mount, usage.total, usage.used, usage.free, 0]
            drives_by_device[device][4] += item.bytes
        except OSError:
            continue
    drives = list(drives_by_device.values())
    free_bytes = drives[0][3] if drives else None
    ordered = tuple(sorted(entries, key=lambda item: (-item.bytes, item.category.casefold(), item.name.casefold())))
    return StorageReport(ordered, sum(item.bytes for item in ordered), free_bytes, tuple(unknown), tuple(drives))


def format_bytes(value):
    value = max(0, int(value or 0))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"
        amount /= 1024
