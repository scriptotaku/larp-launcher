"""Freedesktop desktop-entry game discovery."""

from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path
import shlex

from .base import ImportedGame


def _exec_tokens(command):
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    tokens = [token for token in tokens if not token.startswith("%")]
    if tokens and tokens[0] == "env":
        tokens = tokens[1:]
        while tokens and "=" in tokens[0] and not tokens[0].startswith("/"):
            tokens.pop(0)
    return tokens


@dataclass
class DesktopEntryProvider:
    roots: tuple[Path, ...] | None = None
    games_only: bool = True
    key = "desktop"
    label = "Desktop entries"

    def _roots(self):
        if self.roots is not None:
            return tuple(Path(path).expanduser() for path in self.roots)
        home = Path.home()
        return (
            home / ".local/share/applications",
            home / ".var/app",
        )

    def available(self):
        return any(root.is_dir() for root in self._roots())

    def _files(self, root):
        if root.name == ".var" or root.name == "app":
            return root.glob("*/data/applications/*.desktop")
        return root.glob("*.desktop")

    def discover(self):
        games = []
        seen = set()
        for root in self._roots():
            for path in sorted(self._files(root)):
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    parser.read(path, encoding="utf-8")
                    entry = parser["Desktop Entry"]
                except (OSError, UnicodeDecodeError, KeyError, configparser.Error):
                    continue
                categories = tuple(filter(None, entry.get("Categories", "").split(";")))
                if entry.get("Type", "Application") != "Application":
                    continue
                if entry.getboolean("NoDisplay", fallback=False):
                    continue
                if self.games_only and "Game" not in categories:
                    continue
                tokens = _exec_tokens(entry.get("Exec", ""))
                if not tokens:
                    continue
                source_id = path.name
                if source_id in seen:
                    continue
                seen.add(source_id)
                executable = tokens[0]
                games.append(ImportedGame(
                    source=self.key,
                    source_id=source_id,
                    title=entry.get("Name", path.stem),
                    launch_uri=f"desktop://{source_id}",
                    executable=executable,
                    working_directory=entry.get("Path", ""),
                    runner="Linux-Native",
                    icon=entry.get("Icon", ""),
                    categories=categories,
                    installed=True,
                    metadata={
                        "desktop_file": str(path),
                        "exec": entry.get("Exec", ""),
                        "arguments": shlex.join(tokens[1:]),
                    },
                ))
        return sorted(games, key=lambda game: game.title.casefold())
