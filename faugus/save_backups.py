"""Save-game discovery, preview, and archive helpers.

The planner never scans an entire home directory. It only checks paths declared
by a game and the conventional folders inside its Wine prefix, then archives
the paths the user can review from the returned plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile


COMMON_PREFIX_SAVE_DIRS = (
    "drive_c/users/steamuser/Documents/My Games",
    "drive_c/users/steamuser/Saved Games",
    "drive_c/users/steamuser/AppData/Local",
    "drive_c/users/steamuser/AppData/LocalLow",
    "drive_c/users/steamuser/AppData/Roaming",
)


@dataclass(frozen=True)
class SaveBackupPlan:
    game_id: str
    title: str
    paths: tuple[Path, ...]
    files: int
    bytes: int
    warnings: tuple[str, ...] = ()

    @property
    def has_saves(self) -> bool:
        return bool(self.paths)


def _path_size(path: Path) -> tuple[int, int]:
    if path.is_file():
        try:
            return 1, path.stat().st_size
        except OSError:
            return 0, 0
    files = total = 0
    try:
        for child in path.rglob("*"):
            if child.is_file() and not child.is_symlink():
                try:
                    files += 1
                    total += child.stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return files, total


def _declared_paths(game: dict, prefix: Path | None) -> list[Path]:
    raw = game.get("save_paths", ())
    if isinstance(raw, str):
        raw = [raw]
    paths = []
    for value in raw if isinstance(raw, (list, tuple, set)) else ():
        candidate = Path(str(value)).expanduser()
        if candidate.is_absolute():
            paths.append(candidate)
        elif prefix is not None:
            paths.append(prefix / candidate)
    return paths


def plan_save_backup(game: dict, *, prefix=None) -> SaveBackupPlan:
    """Find declared and conventional existing save directories."""

    raw_prefix = str(prefix or game.get("prefix") or "").strip()
    prefix_path = Path(raw_prefix).expanduser() if raw_prefix else None
    title = str(game.get("title") or game.get("gameid") or "Game")
    game_id = str(game.get("gameid") or "unknown")
    paths = []
    warnings = []
    for candidate in _declared_paths(game, prefix_path):
        if candidate.exists() and candidate.is_dir() and candidate not in paths:
            paths.append(candidate)
        elif not candidate.exists():
            warnings.append(f"Declared save path is missing: {candidate}")
    if prefix_path is not None and prefix_path.is_dir():
        hints = {
            value.casefold()
            for value in (title, game_id, title.replace(" ", ""), game_id.replace(" ", ""))
            if len(value.strip()) >= 3
        }
        for relative in COMMON_PREFIX_SAVE_DIRS:
            candidate = prefix_path / relative
            if not candidate.is_dir():
                continue
            try:
                children = tuple(candidate.iterdir())
            except OSError:
                continue
            for child in children:
                name = child.name.casefold()
                if child.is_dir() and any(hint in name or name in hint for hint in hints):
                    if any(child.iterdir()) and child not in paths:
                        paths.append(child)
    files = total = 0
    for path in paths:
        count, size = _path_size(path)
        files += count
        total += size
    if prefix_path is None or not prefix_path.is_dir():
        warnings.append("The configured prefix does not exist.")
    if not paths:
        warnings.append("No save files were found in declared or conventional locations.")
    return SaveBackupPlan(
        game_id=str(game.get("gameid") or "unknown"),
        title=title,
        paths=tuple(paths),
        files=files,
        bytes=total,
        warnings=tuple(warnings),
    )


def _safe_archive_name(path: Path, index: int) -> str:
    return f"save-{index}-{path.name or 'root'}"


def create_save_backup(plan: SaveBackupPlan, destination) -> Path:
    """Create a compressed, symlink-free save archive from a plan."""

    if not plan.paths:
        raise ValueError("No save files are available to back up.")
    destination = Path(destination).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "format": "larp-save-backup",
        "version": 1,
        "game_id": plan.game_id,
        "title": plan.title,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": plan.files,
        "bytes": plan.bytes,
        "paths": [str(path) for path in plan.paths],
    }
    fd, temporary_name = tempfile.mkstemp(prefix=".larp-save-", suffix=".tmp", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as output:
            with tarfile.open(fileobj=output, mode="w:gz") as archive:
                for index, path in enumerate(plan.paths, 1):
                    if path.is_symlink():
                        continue
                    archive.add(path, arcname=_safe_archive_name(path, index), recursive=True, filter=lambda info: None if info.issym() or info.islnk() else info)
                payload = json.dumps(manifest, indent=2).encode("utf-8")
                info = tarfile.TarInfo("manifest.json")
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return destination
