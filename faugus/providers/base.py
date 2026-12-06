"""Shared, UI-independent contracts for discovering external games.

Providers only describe games. They do not write the Faugus library, launch a
process, download artwork, or change a prefix. Keeping discovery side-effect
free makes import previews and source refreshes safe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Iterable, Mapping, Protocol


def _normalized_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _normalized_path(value: str) -> str:
    if not value:
        return ""
    return str(Path(value).expanduser().resolve(strict=False))


@dataclass(frozen=True, slots=True)
class ImportedGame:
    """A game discovered by an external launcher or folder provider."""

    source: str
    source_id: str
    title: str
    launch_uri: str = ""
    executable: str = ""
    working_directory: str = ""
    prefix: str = ""
    runner: str = ""
    icon: str = ""
    cover: str = ""
    categories: tuple[str, ...] = ()
    installed: bool = True
    metadata: Mapping[str, str] = field(default_factory=dict)

    def identity_key(self) -> tuple[str, str]:
        """Return the stable provider identity used for source refreshes."""

        return (_normalized_text(self.source), self.source_id.strip())

    def content_keys(self) -> tuple[tuple[str, str], ...]:
        """Return conservative keys used to flag probable duplicates."""

        keys: list[tuple[str, str]] = []
        if self.launch_uri:
            keys.append(("uri", self.launch_uri.strip()))
        if self.executable:
            keys.append(("executable", _normalized_path(self.executable)))
        if self.title:
            keys.append(("title", _normalized_text(self.title)))
        return tuple(keys)

    def fingerprint(self) -> str:
        """Return a stable digest of provider-managed fields."""

        payload = {
            "source": self.source,
            "source_id": self.source_id,
            "title": self.title,
            "launch_uri": self.launch_uri,
            "executable": _normalized_path(self.executable),
            "working_directory": _normalized_path(self.working_directory),
            "prefix": _normalized_path(self.prefix),
            "runner": self.runner,
            "icon": self.icon,
            "cover": self.cover,
            "categories": self.categories,
            "installed": self.installed,
            "metadata": dict(sorted(self.metadata.items())),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()


class ImportProvider(Protocol):
    """Contract implemented by Steam, Heroic, Bottles, and other sources."""

    key: str
    label: str

    def available(self) -> bool:
        """Return whether this provider can be read on the current system."""

    def discover(self) -> Iterable[ImportedGame]:
        """Yield games without mutating any external or local library."""


def deduplicate_games(games: Iterable[ImportedGame]) -> list[ImportedGame]:
    """Remove exact provider duplicates while preserving discovery order.

    Cross-provider matches are intentionally retained for import preview. A
    Steam entry and a direct executable can point at the same game but have
    meaningfully different launch behavior, so the user must choose which one
    to import.
    """

    result: list[ImportedGame] = []
    seen: set[tuple[str, str]] = set()
    for game in games:
        identity = game.identity_key()
        if identity in seen:
            continue
        seen.add(identity)
        result.append(game)
    return result
