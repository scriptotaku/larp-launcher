"""Reusable launch-profile resolution for game definitions.

Profiles are intentionally data-only. A profile can override runner, prefix,
arguments, performance toggles, or environment variables without changing the
game's saved defaults. The runner resolves the profile at launch time, so old
game files continue to work unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
import copy
import re


PROFILE_FIELDS = {
    "runner",
    "prefix",
    "launch_arguments",
    "game_arguments",
    "mangohud",
    "gamemode",
    "sdl_enabled",
    "wayland",
    "wow64",
    "gpu",
    "no_sleep",
    "disable_umu",
    "runtime",
    "environment",
}
_ENVIRONMENT_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def normalize_profiles(payload) -> dict[str, dict]:
    """Normalize either ``{name: profile}`` or ``{"profiles": {...}}``."""

    if not isinstance(payload, Mapping):
        return {}
    source = payload.get("profiles", payload)
    if not isinstance(source, Mapping):
        return {}
    normalized = {}
    for name, profile in source.items():
        name = str(name).strip()
        if not name or not isinstance(profile, Mapping):
            continue
        data = {key: copy.deepcopy(value) for key, value in profile.items() if key in PROFILE_FIELDS}
        if isinstance(data.get("environment"), Mapping):
            data["environment"] = {
                str(key): str(value)
                for key, value in data["environment"].items()
                if _ENVIRONMENT_KEY.fullmatch(str(key))
            }
        else:
            data.pop("environment", None)
        normalized[name] = data
    return normalized


def resolve_profile(game: Mapping, profiles=None) -> dict:
    """Return a launch-ready copy of *game* with its named profile applied."""

    result = dict(game)
    profile_name = str(result.get("launch_profile") or "").strip()
    if not profile_name:
        return result
    catalog = normalize_profiles(profiles if profiles is not None else result.get("launch_profiles", {}))
    profile = catalog.get(profile_name)
    if not profile:
        return result
    for key, value in profile.items():
        if key == "environment":
            current = result.get("environment")
            merged = dict(current) if isinstance(current, Mapping) else {}
            merged.update(value)
            result["environment"] = merged
        else:
            result[key] = copy.deepcopy(value)
    return result


def profile_names(payload) -> list[str]:
    """Return sorted profile names for a settings dropdown."""

    return sorted(normalize_profiles(payload), key=str.casefold)
