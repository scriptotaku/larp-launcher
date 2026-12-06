"""Read-only health checks for imported game sources."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil


@dataclass(frozen=True)
class SourceHealth:
    source: str
    available: bool
    title: str
    detail: str = ""


_SOURCE_COMMANDS = {
    "steam": ("steam", "flatpak"),
    "heroic": ("heroic", "heroicgameslauncher", "flatpak"),
    "bottles": ("bottles", "flatpak"),
    "lutris": ("lutris", "flatpak"),
}


def normalize_source(source):
    value = str(source or "").strip().lower()
    aliases = {"linux-native": "native", "desktop-entry": "native", "direct-umu": "direct"}
    return aliases.get(value, value)


def check_source(source, *, which=shutil.which):
    """Report whether the local integration for an imported source is present."""

    normalized = normalize_source(source)
    if normalized in {"", "direct", "native", "folder"}:
        return SourceHealth(normalized, True, "Local game", "")
    commands = _SOURCE_COMMANDS.get(normalized)
    if commands is None:
        return SourceHealth(normalized, True, str(source or "Unknown"), "No integration check is available.")
    available = any(which(command) is not None for command in commands)
    title = normalized.title()
    detail = "" if available else f"Install {title} or its Flatpak package, or keep launching from the saved path."
    return SourceHealth(normalized, available, title, detail)


def source_health_for_game(game, *, which=shutil.which):
    """Return source status for a dict-like or object-like game definition."""

    source = game.get("source", "") if isinstance(game, dict) else getattr(game, "source", "")
    return check_source(source, which=which)


def is_missing_executable(game, *, exists=os.path.exists, which=shutil.which):
    """Return whether a saved non-Steam executable can no longer be resolved."""

    if isinstance(game, dict):
        path = game.get("path", "")
        runner = game.get("runner", "")
        source = game.get("source", "")
    else:
        path = getattr(game, "path", "")
        runner = getattr(game, "runner", "")
        source = getattr(game, "source", "")
    if str(runner or "").strip().casefold() == "steam" or normalize_source(source) == "steam":
        return False
    path = os.path.expanduser(str(path or ""))
    return not path or (not exists(path) and which(path) is None)
