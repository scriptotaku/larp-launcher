"""Cheap, opt-in snapshots for detecting changes in watched game folders."""

from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class WatchChange:
    path: str
    kind: str
    before: tuple | None = None
    after: tuple | None = None


def snapshot_roots(roots, *, max_depth=4, walk=os.walk, isfile=os.path.isfile):
    """Return a stable ``path -> (size, mtime_ns)`` snapshot for selected roots."""

    result = {}
    seen_roots = set()
    for raw_root in roots or ():
        root = os.path.abspath(os.path.expanduser(str(raw_root or "")))
        if not root or root in seen_roots or not os.path.isdir(root):
            continue
        seen_roots.add(root)
        for current, dirs, files in walk(root):
            relative = os.path.relpath(current, root)
            depth = 0 if relative == "." else len(relative.split(os.sep))
            if depth >= max_depth:
                dirs[:] = []
            for filename in files:
                path = os.path.abspath(os.path.join(current, filename))
                if not isfile(path):
                    continue
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                result[path] = (int(stat.st_size), int(stat.st_mtime_ns))
    return result


def diff_snapshots(before, after):
    """Return added, removed, and changed files in deterministic order."""

    before = before or {}
    after = after or {}
    changes = []
    for path in sorted(set(before) | set(after), key=str.casefold):
        if path not in before:
            changes.append(WatchChange(path, "added", None, after[path]))
        elif path not in after:
            changes.append(WatchChange(path, "removed", before[path], None))
        elif before[path] != after[path]:
            changes.append(WatchChange(path, "changed", before[path], after[path]))
    return changes

