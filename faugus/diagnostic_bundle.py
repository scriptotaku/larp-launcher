"""Safe, capped diagnostic bundle creation."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import zipfile


MAX_LOG_BYTES = 5 * 1024 * 1024
MAX_TOTAL_LOG_BYTES = 20 * 1024 * 1024


def create_diagnostic_bundle(destination, game, diagnostics, launch_command, logs_root=None):
    """Write a support bundle without including game files or prefixes."""

    destination = Path(destination).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    game_data = {key: value for key, value in (game or {}).items() if key not in {"notes"}}
    diagnostic_data = [
        {"severity": item.severity, "title": item.title, "detail": item.detail}
        for item in diagnostics
    ]
    manifest = {
        "format": "faugus-diagnostic-bundle",
        "version": 1,
        "created_at": datetime.now().astimezone().isoformat(),
        "game": game_data,
        "diagnostics": diagnostic_data,
    }

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        archive.writestr("launch-command.txt", str(launch_command or ""))
        total = 0
        gameid = str((game or {}).get("gameid", "")).strip()
        if logs_root and gameid:
            log_dir = Path(logs_root).expanduser() / gameid
            if log_dir.is_dir():
                for path in sorted(log_dir.rglob("*")):
                    if not path.is_file() or total >= MAX_TOTAL_LOG_BYTES:
                        continue
                    try:
                        size = min(path.stat().st_size, MAX_LOG_BYTES, MAX_TOTAL_LOG_BYTES - total)
                        with path.open("rb") as handle:
                            content = handle.read(size)
                        relative = path.relative_to(log_dir).as_posix()
                        archive.writestr(f"logs/{relative}", content)
                        total += len(content)
                    except OSError:
                        continue
    return str(destination)
