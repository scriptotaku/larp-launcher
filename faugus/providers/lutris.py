"""Lutris YAML game discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .base import ImportedGame
from .common import load_yaml


@dataclass
class LutrisProvider:
    roots: tuple[Path, ...] | None = None
    key = "lutris"
    label = "Lutris"

    def _roots(self):
        if self.roots is not None:
            return tuple(Path(path).expanduser() for path in self.roots)
        home = Path.home()
        return (
            home / ".config/lutris/games",
            home / ".var/app/net.lutris.Lutris/config/lutris/games",
        )

    def available(self):
        return any(root.is_dir() for root in self._roots())

    def discover(self):
        games = []
        seen = set()
        for root in self._roots():
            for config_path in sorted(root.glob("*.yml")) + sorted(root.glob("*.yaml")):
                config = load_yaml(config_path)
                game = config.get("game", {}) if isinstance(config.get("game"), dict) else {}
                wine = config.get("wine", {}) if isinstance(config.get("wine"), dict) else {}
                system = config.get("system", {}) if isinstance(config.get("system"), dict) else {}
                source_id = str(config.get("game_slug") or config.get("slug") or config_path.stem)
                if source_id in seen:
                    continue
                title = str(game.get("name") or config.get("name") or source_id.replace("-", " ").title())
                working_directory = str(
                    game.get("working_dir") or system.get("game_path") or ""
                )
                executable = str(game.get("exe") or "")
                if executable and working_directory and not Path(executable).is_absolute():
                    executable = str(Path(working_directory) / executable)
                runner_name = str(config.get("runner") or "")
                seen.add(source_id)
                games.append(ImportedGame(
                    source=self.key,
                    source_id=source_id,
                    title=title,
                    launch_uri=f"lutris:rungame/{source_id}",
                    executable=executable,
                    working_directory=working_directory,
                    prefix=str(wine.get("prefix") or game.get("prefix") or ""),
                    runner="Linux-Native" if runner_name == "linux" else "",
                    installed=bool(not executable or Path(executable).exists()),
                    metadata={
                        "runner": runner_name,
                        "config": str(config_path),
                        "launch_mode": "external",
                        "external_command": "lutris",
                        "external_arguments": f"lutris:rungame/{source_id}",
                    },
                ))
        return sorted(games, key=lambda game: game.title.casefold())
