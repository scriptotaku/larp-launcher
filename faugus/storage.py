"""Read-only storage accounting for launcher-managed paths."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil


@dataclass(frozen=True)
class StorageItem:
    category: str
    name: str
    path: str
    bytes: int


@dataclass(frozen=True)
class StorageReport:
    items: tuple[StorageItem, ...]
    total_bytes: int
    free_bytes: int | None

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
                    total += getsize(os.path.join(root, filename))
                except OSError:
                    continue
    except OSError:
        return total
    return total


def collect_storage_report(games, backup_root, logs_root, *, disk_usage=shutil.disk_usage):
    """Collect game, prefix, backup, and log sizes with duplicate paths removed."""

    entries = []
    seen = set()

    def add(category, name, path):
        path = os.path.expanduser(str(path or ""))
        if not path:
            return
        normalized = os.path.realpath(path)
        if normalized in seen or not os.path.exists(path):
            return
        seen.add(normalized)
        entries.append(StorageItem(category, name, path, directory_size(path)))

    for game in games or []:
        if not isinstance(game, dict):
            continue
        title = str(game.get("title") or game.get("gameid") or "Game")
        path = game.get("path", "")
        if path and not str(path).startswith(("steam://", "heroic://")):
            add("Game files", title, path)
        add("Prefix", title, game.get("prefix", ""))

    add("Backups", "Game backups", backup_root)
    add("Logs", "Launcher logs", logs_root)

    free_bytes = None
    for candidate in (backup_root, logs_root, *(item.path for item in entries)):
        if not candidate:
            continue
        try:
            free_bytes = disk_usage(os.path.expanduser(str(candidate))).free
            break
        except OSError:
            continue

    ordered = tuple(sorted(entries, key=lambda item: (-item.bytes, item.category.casefold(), item.name.casefold())))
    return StorageReport(ordered, sum(item.bytes for item in ordered), free_bytes)


def format_bytes(value):
    value = max(0, int(value or 0))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"
        amount /= 1024
