"""Import-provider contracts for external game libraries."""

from .base import ImportProvider, ImportedGame, deduplicate_games
from .bottles import BottlesProvider
from .desktop import DesktopEntryProvider
from .folder import FolderProvider
from .heroic import HeroicProvider
from .lutris import LutrisProvider
from .library import imported_game_to_entry, merge_selected_imports
from .preview import (
    DiscoveryResult,
    ImportCandidate,
    ImportStatus,
    ProviderDiscovery,
    build_import_preview,
)
from .registry import default_providers
from .steam import SteamProvider

__all__ = [
    "BottlesProvider",
    "DesktopEntryProvider",
    "FolderProvider",
    "HeroicProvider",
    "ImportProvider",
    "ImportedGame",
    "ImportCandidate",
    "ImportStatus",
    "LutrisProvider",
    "DiscoveryResult",
    "ProviderDiscovery",
    "SteamProvider",
    "deduplicate_games",
    "default_providers",
    "build_import_preview",
    "imported_game_to_entry",
    "merge_selected_imports",
]
