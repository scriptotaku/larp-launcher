"""Conservative, local classification for import previews."""

# Steam app IDs identify Valve-distributed components independent of localized names.
_STEAM_COMPONENT_IDS = {
    "228980": "dependency",  # Steamworks Common Redistributables
    "1070560": "runtime",  # Steam Linux Runtime
    "1391110": "runtime",  # Steam Linux Runtime - Soldier
    "1628350": "runtime",  # Steam Linux Runtime - Sniper
    "1493710": "runtime",  # Proton Experimental
    "1580130": "runtime",  # Proton 6.3
    "2180100": "runtime",  # Proton Hotfix
}


def classify_import(game):
    """Return a kind and whether the evidence is authoritative.

    Unrecognized entries remain reviewable; names are only used to flag likely
    Steam components, and never promote an uncertain entry to a game.
    """
    app_type = str(game.metadata.get("app_type", "")).strip().casefold()
    kinds = {"game": "game", "tool": "tool", "runtime": "runtime",
             "dependency": "dependency", "application": "application"}
    if app_type in kinds:
        return kinds[app_type], True
    if (game.source.casefold() == "heroic" and
            str(game.metadata.get("store", "")).casefold() in ("gog", "legendary", "nile")):
        return "game", True
    if game.source.casefold() == "steam":
        if str(game.source_id) in _STEAM_COMPONENT_IDS:
            return _STEAM_COMPONENT_IDS[str(game.source_id)], True
        title = " ".join(game.title.casefold().split())
        if title.startswith(("proton ", "steam linux runtime")):
            return "tool", False
    return "unknown", False
