"""Provider registry used by the import service and UI."""

from .bottles import BottlesProvider
from .desktop import DesktopEntryProvider
from .heroic import HeroicProvider
from .lutris import LutrisProvider
from .steam import SteamProvider


def default_providers():
    return (
        SteamProvider(),
        HeroicProvider(),
        BottlesProvider(),
        LutrisProvider(),
        DesktopEntryProvider(),
    )
