"""Read-only pre-launch checks for a game definition."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil

from faugus.relink import find_relink_candidates
from faugus.source_health import source_health_for_game
from faugus.runner_health import check_runner


@dataclass(frozen=True)
class Diagnostic:
    severity: str
    title: str
    detail: str = ""


def _get(game, key, default=""):
    if isinstance(game, dict):
        return game.get(key, default)
    return getattr(game, key, default)


def _command_available(command, which):
    if not command:
        return False
    return os.path.exists(os.path.expanduser(command)) or which(command) is not None


def inspect_game(game, *, exists=os.path.exists, isdir=os.path.isdir,
                 access=os.access, which=shutil.which, disk_usage=shutil.disk_usage,
                 search_roots=(), relink=find_relink_candidates, runner_roots=()):
    """Return diagnostics without modifying the game, prefix, or filesystem."""

    results = []
    runner = str(_get(game, "runner", "") or "")
    path = os.path.expanduser(str(_get(game, "path", "") or ""))
    prefix = os.path.expanduser(str(_get(game, "prefix", "") or ""))

    if runner == "Steam":
        if not (_command_available("steam", which) or _command_available("flatpak", which)):
            results.append(Diagnostic("error", "Steam is unavailable", "Install Steam or its Flatpak package."))
    elif not path:
        results.append(Diagnostic("error", "No executable configured"))
    elif not exists(path) and which(path) is None:
        detail = path
        candidates = relink(game, search_roots) if search_roots else []
        if candidates:
            paths = ", ".join(candidate.path for candidate in candidates[:3])
            detail = f"{path}\nPossible moved files: {paths}"
        results.append(Diagnostic("error", "Executable is missing", detail))
    elif runner == "Linux-Native" and exists(path) and not access(path, os.X_OK):
        results.append(Diagnostic("error", "Native executable is not runnable", path))

    if runner not in {"Steam", "Linux-Native"}:
        runner_status = check_runner(runner, runner_roots)
        if not runner_status.available:
            results.append(Diagnostic("warning", "Proton runner is unavailable", runner_status.detail))
        if which("umu-run") is None:
            results.append(Diagnostic(
                "error",
                "UMU/Proton handler is unavailable",
                "Install umu-run or choose a native/Steam runner.",
            ))
        if not prefix:
            results.append(Diagnostic("warning", "No prefix configured", "A prefix will be required for Proton/Wine."))
        elif not exists(prefix):
            results.append(Diagnostic("info", "Prefix has not been created yet", prefix))
        elif not isdir(prefix):
            results.append(Diagnostic("error", "Prefix path is not a directory", prefix))
        else:
            try:
                free = disk_usage(prefix).free
                if free < 2 * 1024 ** 3:
                    results.append(Diagnostic("warning", "Prefix drive is low on space", f"{free / 1024 ** 3:.1f} GiB free"))
            except OSError:
                results.append(Diagnostic("warning", "Could not read prefix drive space", prefix))

    if runner and os.path.isabs(runner) and not isdir(runner):
        results.append(Diagnostic("error", "Custom runner is missing", runner))
    if _get(game, "gamemode", False) and which("gamemoderun") is None:
        results.append(Diagnostic("warning", "GameMode requested but unavailable", "Install gamemode or disable it for this game."))
    if _get(game, "mangohud", False) and which("mangohud") is None:
        results.append(Diagnostic("warning", "MangoHud requested but unavailable", "Install MangoHud or disable it for this game."))

    source = str(_get(game, "source", "") or "").strip().lower()
    if source and not (source == "steam" and runner == "Steam"):
        source_status = source_health_for_game(game, which=which)
        if not source_status.available:
            results.append(Diagnostic(
                "warning",
                f"{source_status.title} source is unavailable",
                source_status.detail,
            ))

    if not results:
        results.append(Diagnostic("ok", "Pre-launch checks passed"))
    return results
