"""Catalog matching must stay conservative and leave game definitions intact."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests

from faugus.game_catalog import CatalogError, GameCatalog, format_game_title


class GameCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.catalog = GameCatalog(self.temp.name)
        self.game = SimpleNamespace(gameid='cyberpunk', title='Cyberpunk2077', runner='Default', path='/games/Game.exe')

    def test_import_title_formatting(self):
        for raw, expected in [('Cyberpunk2077', 'Cyberpunk 2077'), ('Ghost  Of Tsushima', 'Ghost of Tsushima'),
                              ('ghost_of_tsushima.exe', 'Ghost of Tsushima'), ('DOOM Eternal', 'DOOM Eternal'),
                              ("Ghost of Tsushima DIRECTOR’S CUT", 'Ghost of Tsushima Director’s Cut')]:
            self.assertEqual(format_game_title(raw), expected)

    def test_ambiguous_search_requires_manual_match(self):
        response = Mock()
        response.json.return_value = {'items': [{'id': 1, 'name': 'Cyberpunk 2077'}, {'id': 2, 'name': 'Cyberpunk 2077'}]}
        with patch.object(self.catalog, '_request', return_value=response):
            with self.assertRaisesRegex(CatalogError, 'unambiguous'):
                self.catalog.resolve_app(self.game)
        self.assertFalse(self.catalog.path.exists())

    def test_exact_match_ignores_different_games(self):
        response = Mock()
        response.json.return_value = {'items': [{'id': 1091500, 'name': 'Cyberpunk 2077'}, {'id': 3, 'name': 'Cyberpunk 2077 soundtrack'}]}
        with patch.object(self.catalog, '_request', return_value=response):
            self.assertEqual(self.catalog.resolve_app(self.game), '1091500')

    def test_fetch_is_non_destructive_and_rename_invalidates_display_title(self):
        before = vars(self.game).copy()
        response = Mock()
        response.json.return_value = {'1091500': {'success': True, 'data': {'name': 'Cyberpunk 2077', 'type': 'game', 'short_description': '<b>Night City</b> &amp; beyond', 'screenshots': []}}}
        with patch.object(self.catalog, '_request', return_value=response):
            self.catalog.fetch(self.game, '1091500')
        self.assertEqual(vars(self.game), before)
        self.assertEqual(self.catalog.title(self.game), 'Cyberpunk 2077')
        self.assertEqual(self.catalog.get(self.game)['description'], 'Night City & beyond')
        reloaded = GameCatalog(self.temp.name)
        self.assertEqual(reloaded.title(self.game), 'Cyberpunk 2077')
        self.game.title = 'My custom title'
        self.assertEqual(reloaded.title(self.game), 'My custom title')

    def test_invalid_app_id_and_offline_are_actionable(self):
        with self.assertRaisesRegex(CatalogError, 'numeric'):
            self.catalog.resolve_app(self.game, '../invalid')
        with patch('faugus.game_catalog.requests.get', side_effect=requests.Timeout):
            with self.assertRaisesRegex(CatalogError, 'local library'):
                self.catalog.fetch(self.game, '1091500')

    def test_failed_fetch_preserves_cached_record(self):
        self.catalog.entries[self.game.gameid] = {'title': 'Previous match', 'input_title': self.game.title}
        with patch.object(self.catalog, '_request', side_effect=CatalogError('Offline')):
            with self.assertRaises(CatalogError):
                self.catalog.fetch(self.game, '1091500')
        self.assertEqual(self.catalog.title(self.game), 'Previous match')

    def test_refresh_preserves_damaged_catalog_and_other_instance_entries(self):
        other = GameCatalog(self.temp.name)
        other_game = SimpleNamespace(gameid="other", title="Other", runner="Linux-Native", path="")
        def response(app_id, name):
            result = Mock()
            result.json.return_value = {app_id: {"success": True, "data": {"name": name, "type": "game", "screenshots": []}}}
            return result
        with patch.object(self.catalog, "_request", return_value=response("1", "First")):
            self.catalog.fetch(self.game, "1")
        with patch.object(other, "_request", return_value=response("2", "Other")):
            other.fetch(other_game, "2")
        self.assertEqual(set(GameCatalog(self.temp.name).entries), {self.game.gameid, "other"})
        self.catalog.path.write_text("{damaged")
        with patch.object(self.catalog, "_request", return_value=response("1", "First")):
            with self.assertRaisesRegex(CatalogError, "preserved"):
                self.catalog.fetch(self.game, "1")
        self.assertEqual(self.catalog.path.read_text(), "{damaged")

    def test_untrusted_artwork_source_is_rejected(self):
        with self.assertRaises(CatalogError):
            self.catalog._download_art('https://example.com/game.jpg', '1091500')
        self.assertFalse((Path(self.temp.name) / 'artwork').exists())

    def test_artwork_refresh_failure_keeps_previous_image(self):
        artwork = Path(self.temp.name) / 'previous.jpg'
        artwork.write_bytes(b'cached image')
        self.catalog.entries[self.game.gameid] = {'app_id': '1091500', 'artwork': str(artwork)}
        response = Mock()
        response.json.return_value = {'1091500': {'success': True, 'data': {'name': 'Cyberpunk 2077', 'type': 'game', 'screenshots': [{'path_full': 'https://cdn.steamstatic.com/example.jpg'}]}}}
        with patch.object(self.catalog, '_request', return_value=response), patch.object(self.catalog, '_download_art', side_effect=CatalogError('Offline')):
            data = self.catalog.fetch(self.game, '1091500')
        self.assertEqual(data['artwork'], str(artwork))
        self.assertEqual(data['artwork_error'], 'Offline')
