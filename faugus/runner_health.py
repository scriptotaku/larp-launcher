"""Read-only checks for named Proton/compatibility runners."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re


# These are deliberately conservative.  ``discover_runners`` is a read-only
# convenience for UI/status surfaces, so it should not mistake every folder in
# a Steam compatibility directory for a Proton runner.
DEFAULT_RUNNER_PREFIXES = (
    "GE-Proton",
    "Proton-GE",
    "Proton-CachyOS",
    "proton-cachyos",
    "DW-Proton",
    "dwproton",
    "Proton-Wineland",
    "UMU-Proton",
    "wine-ge",
    "wine-lutris",
)


def runner_sort_key(value):
    """Return a natural, case-insensitive sort key for runner names/paths."""

    name = getattr(value, "name", value)
    return [int(part) if part.isdigit() else part.casefold()
            for part in re.split(r"(\d+)", str(name))]


def _normalise_roots(roots):
    try:
        return tuple(Path(root).expanduser() for root in (roots or ()))
    except (TypeError, ValueError, OSError):
        return ()


@dataclass(frozen=True)
class RunnerHealth:
    runner: str
    available: bool
    path: str = ""
    detail: str = ""


@dataclass(frozen=True)
class RunnerInventory:
    """A serializable snapshot of locally discoverable compatibility runners.

    ``health`` is intentionally a small status vocabulary so callers can map it
    to a badge without duplicating filesystem logic.  No network or executable
    probing is performed by this module.
    """

    installed: tuple[str, ...] = ()
    default: str = ""
    latest: str = ""
    health: str = "unknown"
    recommendation: str = ""
    paths: tuple[str, ...] = ()
    checked_roots: tuple[str, ...] = ()
    detail: str = ""

    @property
    def ready(self):
        """Whether at least one usable local runner was found."""

        return self.health == "ready"

    def as_dict(self):
        """Return a JSON-friendly representation for settings/diagnostics UI."""

        return {
            "installed": list(self.installed),
            "default": self.default,
            "latest": self.latest,
            "health": self.health,
            "recommendation": self.recommendation,
            "paths": list(self.paths),
            "checked_roots": list(self.checked_roots),
            "detail": self.detail,
        }


def discover_runners(roots=(), prefixes=DEFAULT_RUNNER_PREFIXES):
    """Find installed runner directories without invoking them.

    Roots are checked in the supplied order (the same precedence used by the
    launcher).  Permission errors, broken symlinks, and disappearing folders
    are ignored so a status panel remains useful on partially mounted Steam
    libraries.  Results are de-duplicated by runner name and sorted newest
    first using :func:`runner_sort_key`.
    """

    root_paths = _normalise_roots(roots)

    prefix_values = tuple(str(prefix).casefold() for prefix in (prefixes or ()))
    found = {}
    for root in root_paths:
        try:
            entries = tuple(root.iterdir())
        except (OSError, ValueError):
            continue
        for entry in entries:
            try:
                if not entry.is_dir() or not entry.name.casefold().startswith(prefix_values):
                    continue
            except OSError:
                continue
            found.setdefault(entry.name.casefold(), entry)

    return tuple(sorted(found.values(), key=runner_sort_key, reverse=True))


def summarize_runners(roots=(), *, default_runner="", requested_runner="",
                      prefixes=DEFAULT_RUNNER_PREFIXES):
    """Build a safe runner inventory for a launcher status/settings surface.

    ``default_runner`` and ``requested_runner`` are optional because this helper
    is also useful before settings have been loaded.  A missing requested or
    default runner is reported as a warning recommendation, never as an
    exception.  ``Latest`` resolves to the newest matching installed directory.
    """

    runner_paths = discover_runners(roots, prefixes=prefixes)
    installed = tuple(path.name for path in runner_paths)
    root_values = tuple(str(root) for root in _normalise_roots(roots))

    requested = str(requested_runner or default_runner or "").strip()
    default = str(default_runner or "").strip()
    latest = installed[0] if installed else ""

    if installed:
        health = "ready"
        detail = f"Found {len(installed)} installed runner" + ("s" if len(installed) != 1 else "") + "."
        recommendation = latest
    elif root_values:
        health = "empty"
        detail = "No compatible runner directories were found in the configured locations."
        recommendation = "Install a Proton/Wine runner or choose Steam/Linux-Native."
    else:
        health = "unknown"
        detail = "Runner installation locations were not supplied."
        recommendation = "Configure a compatibility-tools location to inspect runners."

    if requested and requested not in {"Default", "Steam", "Linux-Native"}:
        requested_health = check_runner(requested, roots)
        if not requested_health.available:
            health = "missing" if root_values else "unknown"
            recommendation = latest or "Install the selected runner or choose another runner."
            detail = requested_health.detail
        elif requested_health.path:
            recommendation = requested_health.path

    return RunnerInventory(
        installed=installed,
        default=default,
        latest=latest,
        health=health,
        recommendation=recommendation,
        paths=tuple(str(path) for path in runner_paths),
        checked_roots=root_values,
        detail=detail,
    )


# Explicit alias for callers that prefer an action-oriented name.
scan_runner_inventory = summarize_runners


def check_runner(runner, roots=(), *, isdir=os.path.isdir):
    """Resolve an exact or ``Latest`` runner name under compatibility roots."""

    name = str(runner or "").strip()
    if not name or name in {"Default", "Steam", "Linux-Native"}:
        return RunnerHealth(name, True, detail="The runner is provided by the game source.")
    if os.path.isabs(name):
        try:
            available = bool(isdir(name))
        except OSError:
            available = False
        return RunnerHealth(name, available, name, "" if available else "Runner directory is missing.")
    roots = list(_normalise_roots(roots))
    if not roots:
        return RunnerHealth(name, True, detail="Runner installation locations were not supplied.")
    latest = name.casefold().endswith(" latest")
    base = name[:-7].strip() if latest else name
    base = {"Proton-GE": "GE-Proton"}.get(base, base)
    for root in roots:
        try:
            entries = sorted(root.iterdir(), key=runner_sort_key)
        except (OSError, ValueError):
            continue
        matches = []
        for entry in entries:
            try:
                if entry.is_dir() and (entry.name.casefold() == base.casefold() or
                                       (latest and entry.name.casefold().startswith(base.casefold()))):
                    matches.append(entry)
            except OSError:
                continue
        if matches:
            selected = max(matches, key=runner_sort_key)
            return RunnerHealth(name, True, str(selected))
    return RunnerHealth(name, False, detail=f"No installed runner matches {name}.")
