"""Steam installed-library discovery without using the Steam client API."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re

from .base import ImportedGame
from .steam_appinfo import read_local_app_types


_PAIR = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"')
_LIBRARY_PATH = re.compile(r'"path"\s+"([^"]+)"')


def _manifest_values(path: Path):
    values = {}
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                match = _PAIR.match(line)
                if match:
                    values[match.group(1).casefold()] = match.group(2)
    except OSError:
        return {}
    return values


@dataclass
class SteamProvider:
    roots: tuple[Path, ...] | None = None
    key = "steam"
    label = "Steam"

    def _roots(self):
        if self.roots is not None:
            return tuple(Path(path).expanduser() for path in self.roots)
        home = Path.home()
        return (
            home / ".local/share/Steam",
            home / ".steam/steam",
            home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        )

    def _libraries(self):
        libraries = []
        seen = set()
        for root in self._roots():
            candidates = [root]
            library_file = root / "steamapps/libraryfolders.vdf"
            try:
                text = library_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            candidates.extend(
                Path(value.replace("\\\\", "\\"))
                for value in _LIBRARY_PATH.findall(text)
            )
            for candidate in candidates:
                normalized = str(candidate.expanduser().resolve(strict=False))
                if normalized not in seen:
                    seen.add(normalized)
                    libraries.append(Path(normalized))
        return libraries

    def available(self):
        return any((root / "steamapps").is_dir() for root in self._libraries())

    def discover(self):
        games = []
        seen = set()
        for library in self._libraries():
            steamapps = library / "steamapps"
            for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
                values = _manifest_values(manifest)
                app_id = values.get("appid") or manifest.stem.rsplit("_", 1)[-1]
                title = values.get("name", "").strip()
                if not app_id or not title or app_id in seen:
                    continue
                seen.add(app_id)
                install_dir = steamapps / "common" / values.get("installdir", title)
                games.append(ImportedGame(
                    source=self.key,
                    source_id=app_id,
                    title=title,
                    launch_uri=f"steam://rungameid/{app_id}",
                    working_directory=str(install_dir),
                    runner="Steam",
                    installed=install_dir.exists(),
                    metadata={
                        "manifest": str(manifest),
                        "library": str(library),
                        "install_directory": str(install_dir),
                    },
                ))
        types = read_local_app_types(self._roots(), (game.source_id for game in games))
        games = [replace(game, metadata={**game.metadata, "app_type": types[game.source_id]})
                 if game.source_id in types else game for game in games]
        return sorted(games, key=lambda game: game.title.casefold())
