"""Read-only checks for named Proton/compatibility runners."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class RunnerHealth:
    runner: str
    available: bool
    path: str = ""
    detail: str = ""


def check_runner(runner, roots=(), *, isdir=os.path.isdir):
    """Resolve an exact or ``Latest`` runner name under compatibility roots."""

    name = str(runner or "").strip()
    if not name or name in {"Default", "Steam", "Linux-Native"}:
        return RunnerHealth(name, True, detail="The runner is provided by the game source.")
    if os.path.isabs(name):
        return RunnerHealth(name, isdir(name), name, "" if isdir(name) else "Runner directory is missing.")
    roots = [Path(root).expanduser() for root in roots or ()]
    if not roots:
        return RunnerHealth(name, True, detail="Runner installation locations were not supplied.")
    latest = name.casefold().endswith(" latest")
    base = name[:-7].strip() if latest else name
    base = {"Proton-GE": "GE-Proton"}.get(base, base)
    for root in roots:
        try:
            entries = sorted(root.iterdir(), key=lambda path: path.name.casefold())
        except OSError:
            continue
        matches = [entry for entry in entries if entry.is_dir() and (
            entry.name.casefold() == base.casefold() or
            (latest and entry.name.casefold().startswith(base.casefold()))
        )]
        if matches:
            selected = matches[-1]
            return RunnerHealth(name, True, str(selected))
    return RunnerHealth(name, False, detail=f"No installed runner matches {name}.")
