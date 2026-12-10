"""Non-destructive catalog enrichment and conservative display title formatting."""
from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path
import re
import threading
import time
import unicodedata
from faugus.core import update_json_file
from urllib.parse import urlparse

import requests
from PIL import Image


class CatalogError(Exception):
    pass


def format_game_title(value):
    """Clean common executable/import naming without rewriting saved titles."""
    text = re.sub(r"\.(exe|desktop|lnk)$", "", str(value or ""), flags=re.I)
    text = re.sub(r"[_]+", " ", text)
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z])([0-9])", r"\1 \2", text)
    text = re.sub(r"director[’']s cut", "Director’s Cut", text, flags=re.I)
    words = text.split()
    small = {"of", "the", "and", "a", "an", "in", "on", "for", "to", "at"}
    if words and all(word.islower() for word in words if any(c.isalpha() for c in word)):
        words = [word.capitalize() for word in words]
    return " ".join(word.lower() if i and word.lower() in small else word for i, word in enumerate(words))


def match_key(title):
    text = unicodedata.normalize("NFKD", str(title)).casefold()
    text = re.sub(r"director[’']?s\s+cut|game\s+of\s+the\s+year\s+edition", "", text)
    return "".join(c for c in text if c.isalnum())


def plain_text(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())


class GameCatalog:
    """A sidecar cache: game definitions and artwork chosen by users stay intact."""
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / "catalog.json"
        self.lock = threading.RLock()
        try:
            self.entries = json.loads(self.path.read_text())
            if not isinstance(self.entries, dict):
                self.entries = {}
        except (OSError, ValueError):
            self.entries = {}

    def get(self, game):
        key = str(getattr(game, "gameid", game))
        with self.lock:
            result = self.entries.get(key, {})
            return dict(result) if isinstance(result, dict) else {}

    def title(self, game):
        # A manual rename invalidates the old display title until rematched.
        entry = self.get(game)
        return entry.get("title") if entry.get("input_title") == game.title and entry.get("title") else format_game_title(game.title)

    def _request(self, url, **kwargs):
        try:
            response = requests.get(url, timeout=(5, 12), headers={"User-Agent": "LarpLauncher/2.6 (library metadata)"}, **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            raise CatalogError("The catalog could not be reached. Your local library is still available.") from error

    def resolve_app(self, game, app_id=None):
        if app_id is not None:
            if not re.fullmatch(r"[0-9]{1,10}", str(app_id)):
                raise CatalogError("Enter a valid numeric Steam app ID.")
            return str(app_id)
        cached = self.get(game)
        if cached.get("input_title") == game.title and cached.get("app_id"):
            return str(cached["app_id"])
        if getattr(game, "runner", "") == "Steam" and str(game.path).isdigit():
            return str(game.path)
        query = format_game_title(game.title)
        try:
            data = self._request("https://store.steampowered.com/api/storesearch/", params={"term": query, "l": "english", "cc": "us"}).json()
        except ValueError as error:
            raise CatalogError("The catalog returned an unreadable response. Try again later.") from error
        items = data.get("items", []) if isinstance(data, dict) else []
        exact = [item for item in items if isinstance(item, dict) and match_key(item.get("name", "")) == match_key(query) and str(item.get("id", "")).isdigit()]
        if len(exact) != 1:
            raise CatalogError("No unambiguous match found. Enter a Steam app ID to identify this game.")
        return str(exact[0]["id"])

    def fetch(self, game, app_id=None):
        app_id = self.resolve_app(game, app_id)
        try:
            payload = self._request("https://store.steampowered.com/api/appdetails", params={"appids": app_id, "l": "english", "cc": "us"}).json()
            result = payload.get(app_id, {})
            data = result.get("data", {}) if result.get("success") else {}
            if not data.get("name") or data.get("type") not in ("game", "dlc"):
                raise CatalogError("That app ID has no available game information.")
        except (ValueError, AttributeError) as error:
            raise CatalogError("The catalog returned an unreadable response. Try again later.") from error
        screenshots = [x.get("path_full") for x in data.get("screenshots", []) if isinstance(x, dict) and x.get("path_full")]
        artwork = ""
        artwork_error = ""
        if screenshots:
            try:
                artwork = self._download_art(screenshots[0], app_id)
            except (CatalogError, OSError, ValueError, requests.RequestException) as error:
                artwork_error = str(error)
                previous = self.get(game)
                if str(previous.get("app_id")) == app_id and Path(previous.get("artwork") or "").is_file():
                    artwork = previous["artwork"]
        entry = {
            "app_id": app_id, "input_title": game.title,
            "title": format_game_title(data["name"]),
            "description": plain_text(data.get("short_description")),
            "developers": list(data.get("developers", [])),
            "publishers": list(data.get("publishers", [])),
            "genres": [g.get("description", "") for g in data.get("genres", []) if isinstance(g, dict)],
            "release_date": data.get("release_date", {}).get("date", ""),
            "controller_support": data.get("controller_support", ""),
            "source_url": f"https://store.steampowered.com/app/{app_id}/",
            "artwork": artwork, "artwork_error": artwork_error, "fetched_at": time.time(),
        }
        with self.lock:
            def merge(entries):
                entries[str(game.gameid)] = entry
                return entries.copy()
            try:
                self.entries = update_json_file(self.path, dict, merge)
            except (OSError, ValueError) as error:
                raise CatalogError("The saved catalog could not be updated; the existing file was preserved.") from error
        return entry

    def _download_art(self, url, app_id):
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not (host.endswith(".steamstatic.com") or host.endswith(".steampowered.com")):
            raise CatalogError("Landscape artwork is unavailable from the catalog.")
        response = self._request(url, stream=True)
        self.root.joinpath("artwork").mkdir(parents=True, exist_ok=True)
        path = self.root / "artwork" / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".jpg")
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.part")
        try:
            size = 0
            with tmp.open("wb") as handle:
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > 12 * 1024 * 1024:
                        raise CatalogError("Landscape artwork exceeds the download limit.")
                    handle.write(chunk)
            with Image.open(tmp) as picture:
                if picture.width <= picture.height or picture.width > 8192 or picture.height > 8192:
                    raise CatalogError("The catalog did not return suitable landscape artwork.")
                picture.verify()
            os.replace(tmp, path)
        finally:
            response.close()
            tmp.unlink(missing_ok=True)
        return str(path)
