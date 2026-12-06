"""Bottles program discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .base import ImportedGame
from .common import load_yaml


@dataclass
class BottlesProvider:
    roots: tuple[Path, ...] | None = None
    key = "bottles"
    label = "Bottles"

    def _roots(self):
        if self.roots is not None:
            return tuple(Path(path).expanduser() for path in self.roots)
        home = Path.home()
        return (
            home / ".local/share/bottles",
            home / ".var/app/com.usebottles.bottles/data/bottles",
        )

    @staticmethod
    def _bottles_dir(root):
        return root / "bottles" if (root / "bottles").is_dir() else root

    def available(self):
        return any(self._bottles_dir(root).is_dir() for root in self._roots())

    def discover(self):
        games = []
        seen = set()
        for root in self._roots():
            for config_path in sorted(self._bottles_dir(root).glob("*/bottle.yml")):
                config = load_yaml(config_path)
                bottle_dir = config_path.parent
                bottle = str(config.get("Name") or config.get("Path") or bottle_dir.name)
                programs = {}
                for key in ("Programs", "External_Programs"):
                    value = config.get(key, {})
                    if isinstance(value, dict):
                        programs.update(value)
                for fallback_id, program in programs.items():
                    if not isinstance(program, dict):
                        continue
                    program_id = str(program.get("id") or fallback_id)
                    identity = f"{bottle_dir.name}:{program_id}"
                    if identity in seen:
                        continue
                    title = str(program.get("name") or Path(str(program.get("path", ""))).stem or program_id)
                    executable = str(program.get("path") or program.get("executable") or "")
                    folder = str(program.get("folder") or (Path(executable).parent if executable else ""))
                    seen.add(identity)
                    games.append(ImportedGame(
                        source=self.key,
                        source_id=identity,
                        title=title,
                        launch_uri=(
                            f"bottles://run/{quote(bottle, safe='')}/{quote(program_id, safe='')}"
                        ),
                        executable=executable,
                        working_directory=folder,
                        prefix=str(bottle_dir),
                        installed=bool(executable and Path(executable).exists()),
                        metadata={
                            "bottle": bottle,
                            "program_id": program_id,
                            "config": str(config_path),
                            "launch_mode": "external",
                            "external_command": "flatpak" if ".var/app" in str(root) else "bottles-cli",
                            "external_arguments": (
                                f"run --command=bottles-cli com.usebottles.bottles run -b {bottle!r} -p {program_id!r}"
                                if ".var/app" in str(root)
                                else f"run -b {bottle!r} -p {program_id!r}"
                            ),
                        },
                    ))
        return sorted(games, key=lambda game: game.title.casefold())
