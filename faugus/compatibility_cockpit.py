"""Structured, read-only summary of a game's complete launch stack."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CockpitSection:
    title: str
    values: tuple


def _get(game, key, default=""):
    if isinstance(game, dict):
        return game.get(key, default)
    return getattr(game, key, default)


def _display(value, fallback="Not configured"):
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(item) for item in value if item)
    text = str(value or "").strip()
    return text or fallback


def build_cockpit(game, diagnostics=(), launch_command=""):
    """Build UI-neutral sections for the Compatibility Cockpit panel."""

    errors = sum(item.severity == "error" for item in diagnostics)
    warnings = sum(item.severity == "warning" for item in diagnostics)
    health = "Ready" if not errors else f"{errors} error(s)"
    if warnings:
        health += f", {warnings} warning(s)"
    return (
        CockpitSection("Identity", (
            ("Title", _display(_get(game, "title"), "Untitled")),
            ("Source", _display(_get(game, "source"), "Direct")),
            ("Source ID", _display(_get(game, "source_id"))),
        )),
        CockpitSection("Launch stack", (
            ("Runner", _display(_get(game, "runner"))),
            ("Executable", _display(_get(game, "path"))),
            ("Prefix", _display(_get(game, "prefix"))),
            ("Launch URI", _display(_get(game, "launch_uri"))),
        )),
        CockpitSection("Performance", (
            ("Preset", _display(_get(game, "performance_preset"), "Custom")),
            ("GameMode", "Enabled" if _get(game, "gamemode", False) else "Disabled"),
            ("MangoHud", "Enabled" if _get(game, "mangohud", False) else "Disabled"),
            ("Wayland", "Enabled" if _get(game, "wayland", False) else "Disabled"),
            ("WOW64", "Enabled" if _get(game, "wow64", False) else "Disabled"),
        )),
        CockpitSection("Health", (
            ("Pre-launch status", health),
            ("Resolved command", _display(launch_command)),
        )),
    )

