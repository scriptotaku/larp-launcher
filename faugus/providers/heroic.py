"""Heroic/Legendary installed-game discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .base import ImportedGame
from .common import first_nested_value, load_json


@dataclass
class HeroicProvider:
    roots: tuple[Path, ...] | None = None
    key = "heroic"
    label = "Heroic"

    def _roots(self):
        if self.roots is not None:
            return tuple(Path(path).expanduser() for path in self.roots)
        home = Path.home()
        return (
            home / ".config/heroic",
            home / ".var/app/com.heroicgameslauncher.hgl/config/heroic",
        )

    def _installed_files(self):
        files = []
        for root in self._roots():
            files.extend((
                root / "legendaryConfig/legendary/installed.json",
                root / "gog_store/installed.json",
                root / "nile_config/installed.json",
                root / "sideload_apps/sideloaded.json",
            ))
        return files

    def available(self):
        return any(path.is_file() for path in self._installed_files())

    @staticmethod
    def _records(data):
        if isinstance(data, list):
            return [(str(index), value) for index, value in enumerate(data) if isinstance(value, dict)]
        if isinstance(data, dict):
            return [(str(key), value) for key, value in data.items() if isinstance(value, dict)]
        return []

    def discover(self):
        games = []
        seen = set()
        for path in self._installed_files():
            root = next((root for root in self._roots() if root in path.parents), path.parent)
            store = (
                "gog" if "gog_store" in path.parts else
                "nile" if "nile_config" in path.parts else
                "sideload" if "sideload_apps" in path.parts else
                "legendary"
            )
            for fallback_id, entry in self._records(load_json(path, {})):
                app_id = str(first_nested_value(entry, (
                    "app_name", "appName", "app_id", "appId", "id", "gameId"
                )) or fallback_id)
                identity = f"{store}:{app_id}"
                if identity in seen:
                    continue
                title = str(first_nested_value(entry, ("title", "name", "app_title")) or app_id)
                install_path = str(first_nested_value(entry, (
                    "install_path", "installPath", "install_pathname", "path"
                )) or "")
                executable = str(first_nested_value(entry, (
                    "executable", "exe", "startExecutable"
                )) or "")
                if executable and install_path and not Path(executable).is_absolute():
                    executable = str(Path(install_path) / executable)

                config_path = root / "GamesConfig" / f"{app_id}.json"
                config = load_json(config_path, {})
                prefix = str(first_nested_value(config, (
                    "winePrefix", "wine_prefix", "prefix"
                )) or "")
                seen.add(identity)
                games.append(ImportedGame(
                    source=self.key,
                    source_id=identity,
                    title=title,
                    launch_uri=f"heroic://launch/{store}/{app_id}",
                    executable=executable,
                    working_directory=install_path,
                    prefix=prefix,
                    installed=bool(install_path and Path(install_path).exists()),
                    metadata={
                        "store": store,
                        "app_id": app_id,
                        "manifest": str(path),
                        "launch_mode": "external",
                    },
                ))
        return sorted(games, key=lambda game: game.title.casefold())
