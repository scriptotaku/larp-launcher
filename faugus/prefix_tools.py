"""Safe, testable helpers for common prefix actions."""

from __future__ import annotations

import os
from pathlib import Path
import shutil


TERMINAL_CANDIDATES = ("kgx", "konsole", "xfce4-terminal", "xterm")


def inspect_prefix(prefix) -> dict:
    """Return health information without changing the prefix."""

    path = Path(prefix).expanduser() if prefix else Path()
    exists = path.is_dir()
    common = {
        "drive_c": path / "drive_c",
        "user_reg": path / "user.reg",
        "system_reg": path / "system.reg",
        "dosdevices": path / "dosdevices",
    }
    present = [name for name, candidate in common.items() if candidate.exists()]
    try:
        writable = exists and os.access(path, os.W_OK)
    except OSError:
        writable = False
    return {
        "path": str(path),
        "exists": exists,
        "writable": writable,
        "complete": exists and len(present) >= 3,
        "present": present,
        "missing": [name for name in common if name not in present],
    }


def build_prefix_terminal_command(prefix, terminal=None) -> list[str] | None:
    """Build a terminal command with ``WINEPREFIX`` set, or return ``None``."""

    prefix = str(Path(prefix).expanduser())
    terminal = terminal or next((name for name in TERMINAL_CANDIDATES if shutil.which(name)), None)
    if not terminal:
        return None
    if terminal in {"kgx", "xterm"}:
        command = [terminal]
    elif terminal == "konsole":
        command = [terminal, "--workdir", prefix]
    else:
        command = [terminal, "--working-directory", prefix]
    return command


def prefix_environment(prefix, base=None) -> dict[str, str]:
    """Return an environment suitable for tools launched in this prefix."""

    environment = dict(base or {})
    environment["WINEPREFIX"] = str(Path(prefix).expanduser())
    return environment
