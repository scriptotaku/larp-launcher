"""Conservative scanner for user-selected standalone game folders."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import re

from .base import ImportedGame


_SKIP = re.compile(
    r"(?:unins|uninstall|setup|install|crash|report|redist|vc_redist|dxsetup)",
    re.IGNORECASE,
)


@dataclass
class FolderProvider:
    roots: tuple[Path, ...]
    max_depth: int = 4
    max_results: int = 1000
    key = "folder"
    label = "Selected folders"

    def available(self):
        return any(Path(root).expanduser().is_dir() for root in self.roots)

    def _candidate(self, path):
        if _SKIP.search(path.name):
            return False
        suffix = path.suffix.casefold()
        if suffix in (".exe", ".appimage", ".sh"):
            return True
        return not suffix and os.access(path, os.X_OK)

    def discover(self):
        games = []
        for root_value in self.roots:
            root = Path(root_value).expanduser().resolve(strict=False)
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*")):
                try:
                    depth = len(path.relative_to(root).parts)
                except ValueError:
                    continue
                if depth > self.max_depth or not path.is_file() or not self._candidate(path):
                    continue
                title = " ".join(filter(None, re.split(r"[-_]+", path.stem))).strip()
                games.append(ImportedGame(
                    source=self.key,
                    source_id=str(path.resolve(strict=False)),
                    title=title or path.stem,
                    executable=str(path),
                    working_directory=str(path.parent),
                    runner="" if path.suffix.casefold() == ".exe" else "Linux-Native",
                    installed=True,
                    metadata={"scan_root": str(root)},
                ))
                if len(games) >= self.max_results:
                    return games
        return games
