"""Non-destructive import preview and provider orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from .base import ImportProvider, ImportedGame, deduplicate_games


class ImportStatus(str, Enum):
    NEW = "new"
    IMPORTED = "imported"
    UPDATE_AVAILABLE = "update_available"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    UNAVAILABLE = "unavailable"


@dataclass
class ImportCandidate:
    game: ImportedGame
    status: ImportStatus
    selected: bool
    matching_game_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiscoveryResult:
    games: tuple[ImportedGame, ...]
    unavailable_providers: tuple[str, ...]
    errors: Mapping[str, str]


class ProviderDiscovery:
    def __init__(self, providers: Iterable[ImportProvider]):
        self.providers = tuple(providers)

    def discover(self):
        games = []
        unavailable = []
        errors = {}
        for provider in self.providers:
            try:
                if not provider.available():
                    unavailable.append(provider.key)
                    continue
                games.extend(provider.discover())
            except (OSError, TypeError, ValueError) as error:
                errors[provider.key] = str(error)
        return DiscoveryResult(
            games=tuple(deduplicate_games(games)),
            unavailable_providers=tuple(unavailable),
            errors=errors,
        )


def _existing_content_keys(entry):
    keys = []
    launch_uri = str(entry.get("launch_uri", "")).strip()
    path = str(entry.get("path", "")).strip()
    title = " ".join(str(entry.get("title", "")).casefold().split())
    if launch_uri:
        keys.append(("uri", launch_uri))
    if path and entry.get("runner") != "Steam":
        from pathlib import Path
        keys.append(("executable", str(Path(path).expanduser().resolve(strict=False))))
    if title:
        keys.append(("title", title))
    return tuple(keys)


def build_import_preview(
    discovered: Iterable[ImportedGame],
    existing_library: Iterable[Mapping],
):
    existing = list(existing_library)
    identities = {
        (str(entry.get("source", "")).casefold(), str(entry.get("source_id", ""))): entry
        for entry in existing
        if entry.get("source") and entry.get("source_id")
    }
    content_index = {}
    for entry in existing:
        for key in _existing_content_keys(entry):
            content_index.setdefault(key, []).append(str(entry.get("gameid", "")))

    candidates = []
    for game in deduplicate_games(discovered):
        current = identities.get(game.identity_key())
        if current is not None:
            status = (
                ImportStatus.IMPORTED
                if current.get("source_fingerprint") == game.fingerprint()
                else ImportStatus.UPDATE_AVAILABLE
            )
            candidates.append(ImportCandidate(
                game=game,
                status=status,
                selected=False,
                matching_game_ids=(str(current.get("gameid", "")),),
            ))
            continue

        matches = []
        for key in game.content_keys():
            matches.extend(content_index.get(key, ()))
        matches = list(dict.fromkeys(filter(None, matches)))
        if not game.installed:
            status = ImportStatus.UNAVAILABLE
        elif matches:
            status = ImportStatus.POSSIBLE_DUPLICATE
        else:
            status = ImportStatus.NEW
        candidates.append(ImportCandidate(
            game=game,
            status=status,
            selected=status is ImportStatus.NEW,
            matching_game_ids=tuple(matches),
        ))
    return candidates
