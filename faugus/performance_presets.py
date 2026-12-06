"""Named, reversible launch-setting presets."""

from __future__ import annotations

PRESETS = {
    "Compatibility": {
        "gamemode": "",
        "mangohud": "",
        "sdl_enabled": True,
        "no_sleep": "",
        "wayland": "",
        "wow64": "",
    },
    "Balanced": {
        "gamemode": True,
        "mangohud": "",
        "sdl_enabled": "",
        "no_sleep": "",
        "wayland": "",
        "wow64": "",
    },
    "Performance": {
        "gamemode": True,
        "mangohud": "",
        "sdl_enabled": "",
        "no_sleep": True,
        "wayland": "",
        "wow64": True,
    },
    "Low-Latency": {
        "gamemode": True,
        "mangohud": "",
        "sdl_enabled": True,
        "no_sleep": True,
        "wayland": True,
        "wow64": "",
    },
}


def apply_performance_preset(game, preset_name):
    """Apply a named preset to a mutable game mapping and return it."""

    if preset_name not in PRESETS:
        raise ValueError(f"Unknown performance preset: {preset_name}")
    game.update(PRESETS[preset_name])
    game["performance_preset"] = preset_name
    return game


def clear_performance_preset(game):
    """Remove the label without changing explicit per-game toggle values."""

    game["performance_preset"] = ""
    return game
