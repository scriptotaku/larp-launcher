"""Real-display layout and interaction regression checks with disposable data.

Run from the checkout with PYTHONPATH=. python tests/smoke_library_layout.py.
No user library, configuration, runner, or game process is touched.
"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback


def main():
    temporary = TemporaryDirectory(prefix="larp-layout-")
    root = Path(temporary.name)
    for key, folder in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                        ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
        os.environ[key] = str(root / folder)
        (root / folder / "faugus-launcher").mkdir(parents=True)
    os.environ["HOST_XDG_DATA_HOME"] = str(root / "data")
    config = {
        "setup-complete": "True", "automatic-updates": "False",
        "backup-auto-enabled": "False", "gamepad-navigation": "False",
        "system-tray": "False", "interface-mode": "Covers",
        "background-mode": "default", "banner-enabled": "False",
        "startup-window-size": "None", "accent-mode": "launcher",
        "default-prefix": str(root / "prefixes"),
    }
    (root / "config/faugus-launcher/config.json").write_text(json.dumps(config))
    # Import-time migrations inspect desktop/Steam shortcuts. They are covered
    # separately with fixtures and must not inspect or change the real desktop.
    from faugus import path_manager, migration
    path_manager.PathManager.user_home = staticmethod(lambda *parts: str(root.joinpath(*parts)))
    path_manager.DESKTOP_DIR = str(root / "desktop")
    path_manager.PREFIXES_DIR = str(root / "prefixes")
    migration.fix_legacy_shortcut_icons = lambda: None
    from faugus import launcher as launcher
    from gi.repository import GLib, Gtk
    launcher.Main.maybe_show_setup_wizard = lambda self: False
    launcher.Main.ensure_tray_daemon = lambda self, *args: False
    app = launcher.FaugusApp()
    app.set_application_id("io.larp.LayoutSmoke")
    failure = []
    original_positions = []
    played = []

    def fixtures(count):
        games = [{"gameid": f"test-{i:03}", "title": f"Test {i:03}",
                  "path": "/usr/bin/true", "runner": "Linux-Native",
                  "favorite": i % 2 == 0, "playtime": 60 if i % 2 else 0}
                 for i in range(count)]
        Path(launcher.GAMES_JSON).write_text(json.dumps(games))
        app.window.load_games()

    def bounds(widget):
        ok, box = widget.compute_bounds(app.window)
        assert ok
        return (round(box.get_x()), round(box.get_y()),
                round(box.get_width()), round(box.get_height()))

    def layout(count):
        w = app.window
        children = list(w.flowbox)
        assert len(children) == count
        sidebar = bounds(w.sidebar)
        content = bounds(w._bg_content_widget)
        assert 190 <= sidebar[2] <= 240, sidebar
        assert content[0] == sidebar[2]
        assert content[2] == w.get_width() - sidebar[2]
        if count:
            # GTK may deliver the first frame after this timer on a busy compositor.
            import time
            deadline = time.monotonic() + 2
            first = bounds(children[0])
            while first[2] != w.cover_dimensions(w.cover_size)[0] and time.monotonic() < deadline:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
                first = bounds(children[0])
            assert first[0] == content[0] + 28, first
            assert first[1] == bounds(w.scroll_box)[1], first
            assert first[2] == w.cover_dimensions(w.cover_size)[0], (first, w.cover_dimensions(w.cover_size))
            if count == 2:
                original_positions[:] = [bounds(c)[:2] for c in children[:2]]
            elif count > 2:
                assert [bounds(c)[:2] for c in children[:2]] == original_positions
            for button in (children[0].play_button, children[0].overflow_button):
                x, y, width, height = bounds(button)
                target = w.pick(x + width / 2, y + height / 2, Gtk.PickFlags.DEFAULT)
                assert target is button or target.get_ancestor(Gtk.Button) is button
        print(f"PASS: {count} games; sidebar {sidebar[2]}px; viewport {w.get_width()}×{w.get_height()}", flush=True)

    def interactions():
        w = app.window
        children = list(w.flowbox)
        w.on_button_play_clicked = lambda *args, **kwargs: played.append(w.selected().gameid)
        children[1].play_button.emit("clicked")
        assert played == [children[1].game.gameid]
        children[0].overflow_button.emit("clicked")
        assert w.context_menu.get_parent() is children[0].overflow_button
        w.context_menu.popdown()
        w.apply_quick_filter("favorites", "is:favorite")
        w.entry_search.set_text("Test 000")
        assert w.navigation_query == "is:favorite"
        assert sum(c.get_child_visible() for c in w.flowbox) == 1
        w.filter_buttons["backlog"].set_active(True)
        assert w.entry_search.get_text() == "Test 000"
        assert sum(c.get_child_visible() for c in w.flowbox) == 1
        w.view_buttons["List"].emit("clicked")

    def after_switch():
        w = app.window
        assert w.interface_mode == "List"
        assert w.entry_search.get_text() == "Test 000"
        assert w.navigation_query == "is:favorite"
        assert "backlog" in w.context_filters
        assert w.sidebar_buttons["Favorites"].has_css_class("selected")
        assert sum(c.get_child_visible() for c in w.flowbox) == 1
        w.view_buttons["Covers"].emit("clicked")

    def running():
        w = app.window
        child = list(w.flowbox)[0]
        w.running[child.game.gameid] = os.getpid()
        w.update_icon()
        assert child.play_button.get_child().get_last_child().get_text() == "Stop"
        assert child.meta_label.get_text() == "Running"
        assert w.button_kill.get_visible()
        w.running.clear()
        w.update_icon()
        assert child.play_button.get_child().get_last_child().get_text() == "Play"
        assert not w.button_kill.get_visible()
        w.apply_quick_filter("all", "")
        w.entry_search.set_text("")
        w.filter_buttons["backlog"].set_active(False)
        fixtures(0)

    def empty():
        w = app.window
        assert w.empty_state_card.get_visible()
        assert not w.button_queue.get_visible()
        assert not w.button_play.get_mapped()
        assert not w.button_bulk_edit.get_visible()
        assert w.empty_primary.get_label() == "Add a game"
        w.apply_quick_filter("favorites", "is:favorite")
        w.update_empty_state()
        assert w.empty_primary.get_label() == "Browse library" and "favorites" in w.empty_state.get_text().lower()
        w.empty_primary.emit("clicked")
        assert w.navigation_id == "all"
        w.apply_quick_filter("recent", "is:played")
        w.update_empty_state()
        assert w.empty_primary.get_label() == "Browse library" and "recently" in w.empty_state.get_text().lower()
        w.empty_primary.emit("clicked")
        w.entry_search.set_text("no match")
        w.update_empty_state()
        assert w.empty_primary.get_label() == "Clear filters"
        w.empty_primary.emit("clicked")
        assert not w.entry_search.get_text()
        print("PASS: pointer targets, per-game actions, filters, view switching, running and empty states", flush=True)

    def premium_views():
        w = app.window
        game = w.games[0]
        original_title = game.title
        child = list(w.flowbox)[0]
        child.details_button.emit("clicked")
        assert w.workspace_stack.get_visible_child_name() == "details"
        assert w.selected() is game
        w.details_page.play.emit("clicked")
        assert played[-1] == game.gameid
        old_favorite = game.favorite
        w.details_page.favorite.emit("clicked")
        assert game.favorite != old_favorite
        assert child.favorite_button.get_active() == game.favorite
        assert game.title == original_title
        records = json.loads(Path(launcher.GAMES_JSON).read_text())
        assert next(x for x in records if x["gameid"] == game.gameid)["favorite"] == game.favorite
        w.launching_games.add(game.gameid)
        w.update_icon()
        assert not w.details_page.play.get_sensitive()
        assert child.play_button.get_child().get_last_child().get_text() == "Launching…"
        w.launching_games.clear()
        w.update_icon()
        assert w.details_page.play.get_sensitive()
        w.catalog.entries[game.gameid] = {"input_title": game.title, "title": "Canonical 2077"}
        w.refresh_catalog_titles()
        assert child.label.get_text() == "Canonical 2077"
        assert w.game_matches_filter(game, "Canonical 2077")
        w.catalog.entries.clear()
        w.refresh_catalog_titles()
        w.show_home()
        assert w.workspace_stack.get_visible_child_name() == "home"
        assert w.selected() is None
        w.show_game_details(game)
        w.return_from_details()
        assert w.workspace_stack.get_visible_child_name() == "home"
        assert w.home_button.has_css_class("selected")
        w.show_library()
        assert w.sidebar_buttons["All games"].has_css_class("selected")
        assert w.workspace_stack.get_visible_child_name() == "library"
        print("PASS: details navigation, per-game Play, persisted favorite, launch state, catalog search, Home and return navigation", flush=True)

    def sessions_navigation():
        w = app.window
        old_stop = w.stop_running_game
        stopped_ids = []
        try:
            w.running["owned-session"] = 12345
            w.stop_running_game = lambda gameid: stopped_ids.append(gameid)
            w.on_button_kill_clicked(None)
            assert stopped_ids == ["owned-session"]
            assert w.running["owned-session"] == 12345, "Keep tracking until the runner confirms exit"
        finally:
            w.stop_running_game = old_stop
            w.running.pop("owned-session", None)
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.entry_search.set_text("Test 000")
        w.sidebar_buttons["Sessions"].emit("clicked")
        assert w.workspace_stack.get_visible_child_name() == "sessions"
        assert w.sidebar_buttons["Sessions"].has_css_class("selected")
        assert not w.sidebar_buttons["All games"].has_css_class("selected")
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        page = w.sessions_page
        page.refresh()
        assert page.active_count.get_text() == "0 running"
        game = w.games[0]
        w.running[game.gameid] = os.getpid()
        page.refresh_active()
        assert page.active_count.get_text() == "1 running"
        row = page.active.get_first_child()
        page.refresh_active()
        assert page.active.get_first_child() is row, "refresh should preserve focused controls"
        stopped = []
        w.stop_session_from_center = lambda gameid: (stopped.append(gameid), w.running.pop(gameid, None))
        row.get_last_child().emit("clicked")
        assert stopped == [game.gameid] and page.active_count.get_text() == "0 running"
        w.on_button_session_center_clicked(None)
        assert w.sessions_page is page
        w.show_library()
        assert w.entry_search.get_text() == "Test 000"
        assert w.sidebar_buttons["All games"].has_css_class("selected")
        w.entry_search.set_text("")
        print("PASS: Sessions navigation, no new window, automatic refresh, stop action and preserved library search", flush=True)

    def collections_navigation():
        w = app.window
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.sidebar_buttons["Collections"].emit("clicked")
        page = w.collections_page
        assert w.workspace_stack.get_visible_child_name() == "collections"
        assert w.sidebar_buttons["Collections"].has_css_class("selected")
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        page.show_editor()
        page.name_entry.set_text("Favorites")
        page.filter_choice.set_selected(1)
        page.tag_entry.set_text("co-op play")
        page.save_button.emit("clicked")
        saved = json.loads(Path(launcher.COLLECTIONS_FILE).read_text())
        assert saved == [{"name": "Favorites", "query": "is:favorite tag:'co-op play'"}]
        page.show_editor()
        page.name_entry.set_text("favorites")
        page.save_button.emit("clicked")
        assert "already exists" in page.status.get_text()
        assert json.loads(Path(launcher.COLLECTIONS_FILE).read_text()) == saved
        from faugus.collections import Collection
        page.show_collection(Collection("All games", ""))
        game = w.games[0]
        page.game_art_buttons[game.gameid].emit("clicked")
        assert w.workspace_stack.get_visible_child_name() == "details"
        back = w.details_page.get_first_child().get_first_child()
        assert back.get_child().get_last_child().get_text() == "Back to collections"
        w.return_from_details()
        assert w.workspace_stack.get_visible_child_name() == "collections"
        assert page.current.name == "All games"
        path = Path(launcher.COLLECTIONS_FILE)
        path.write_text("{broken")
        page.show_editor()
        page.name_entry.set_text("New")
        page.save_button.emit("clicked")
        assert path.read_text() == "{broken"
        path.write_text(json.dumps(saved))
        w.show_library()
        print("PASS: Collections navigation, creation, duplicate protection, details return and damaged-file protection", flush=True)

    def storage_navigation():
        from faugus import storage_page
        from faugus.storage import StorageItem, StorageReport
        w = app.window
        game = w.games[0]
        selected_folder = root / "known-installation"
        selected_folder.mkdir(exist_ok=True)
        original_library = json.loads(Path(launcher.GAMES_JSON).read_text())
        assert w.set_game_install_directory(game.gameid, str(selected_folder))
        saved_library = json.loads(Path(launcher.GAMES_JSON).read_text())
        saved = next(item for item in saved_library if item["gameid"] == game.gameid)
        previous = next(item for item in original_library if item["gameid"] == game.gameid)
        assert saved["install_directory"] == str(selected_folder) == game.install_directory
        assert {k: v for k, v in saved.items() if k != "install_directory"} == {k: v for k, v in previous.items() if k != "install_directory"}
        calls = []
        storage_page.collect_storage_report = lambda *args, **kwargs: (calls.append(args), StorageReport((StorageItem("Game files", "Test", "/fixture/game", 4096),), 4096, 8192))[1]
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.sidebar_buttons["Storage"].emit("clicked")
        page = w.storage_page
        page.refresh()
        page.refresh()
        assert len(calls) == 1
        assert w.workspace_stack.get_visible_child_name() == "storage"
        assert w.sidebar_buttons["Storage"].has_css_class("selected")
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        w.show_library()
        w.sidebar_buttons["Storage"].emit("clicked")
        assert w.storage_page is page and len(calls) == 1
        w.show_library()
        print("PASS: Storage navigation, no new window, lazy page reuse and duplicate scan prevention", flush=True)

    def import_navigation():
        from faugus import import_dialog
        from faugus.providers import DiscoveryResult, ImportedGame, ImportCandidate, ImportStatus
        w = app.window
        import_dialog.default_providers = lambda: ()
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.sidebar_buttons["Import games"].emit("clicked")
        page = w.library_import_page
        assert w.workspace_stack.get_visible_child_name() == "import"
        assert w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        page._scan_generation += 1  # Ignore the asynchronous initial scan.
        candidate = ImportCandidate(ImportedGame("steam", "42", "Sample", metadata={"app_type": "game"}), ImportStatus.NEW, True)
        tool = ImportCandidate(ImportedGame("steam", "1493710", "Proton Experimental"), ImportStatus.NEW, True)
        unknown = ImportCandidate(ImportedGame("steam", "999999", "Uncertain"), ImportStatus.NEW, True)
        heroic = ImportCandidate(ImportedGame("heroic", "gog:5", "Other game", metadata={"store": "gog"}), ImportStatus.NEW, True)
        result = DiscoveryResult((), (), {})
        page._populate_if_current(page._scan_generation - 1, result, [candidate], {}, ())
        assert not page.candidates
        page._populate_if_current(page._scan_generation, result, [candidate, tool, unknown, heroic], {}, ())
        assert not candidate.selected and not page.import_button.get_sensitive()
        assert not page._filter_row(page._rows()[1]) and page._filter_row(page._rows()[2])
        page._select_status(ImportStatus.NEW)
        assert candidate.selected and heroic.selected and not tool.selected and not unknown.selected and page.import_button.get_sensitive()
        page._clear_selection()
        page.source_filter.set_selected(1)  # Heroic, alphabetically before Steam.
        page._select_status(ImportStatus.NEW)
        assert heroic.selected and not candidate.selected and not unknown.selected
        page.source_filter.set_selected(0)
        page.kind_filter.set_selected(3)
        assert page._filter_row(page._rows()[1]) and not page._filter_row(page._rows()[0])
        page._clear_selection()
        assert not candidate.selected and not page.import_button.get_sensitive()
        page.close()
        assert w.workspace_stack.get_visible_child_name() == "library"
        print("PASS: Import navigation, explicit selection and stale scan rejection", flush=True)

    def statistics_navigation():
        from datetime import datetime, timedelta
        from faugus.statistics import SessionRecord
        w = app.window
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.sidebar_buttons["Statistics"].emit("clicked")
        page = w.statistics_page
        assert w.workspace_stack.get_visible_child_name() == "statistics"
        assert w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        assert not page.clear_button.get_sensitive()
        game = w.games[0]
        now = datetime.now().astimezone()
        page.history.append(SessionRecord(game_id=game.gameid, title=game.title,
            started_at=(now - timedelta(hours=1)).isoformat(), ended_at=now.isoformat(),
            duration_seconds=3600, runner="Test"))
        w.show_library()
        w.sidebar_buttons["Statistics"].emit("clicked")
        assert w.statistics_page is page and page.clear_button.get_sensitive()
        page._reload()  # GTK signal exceptions can otherwise be logged without failing the test.
        page._open_activity(None, game.gameid)
        assert page.stack.get_visible_child_name() == "activity"
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        page.stack.set_visible_child_name("overview")
        page.clear_button.emit("clicked")
        assert len(page.history.load()) == 1 and page.clear_pending
        page.clear_button.emit("clicked")
        assert not page.history.load() and not page.clear_button.get_sensitive()
        w.show_library()
        print("PASS: Statistics navigation, refreshed history, integrated game activity and confirmed clear", flush=True)

    def settings_navigation():
        w = app.window
        w.manage_autostart_file = lambda *_: None
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        collections = w.collections_page
        sessions = w.sessions_page
        w.sidebar_buttons["Settings"].emit("clicked")
        page = w.settings_page
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.sidebar_buttons["Settings"].has_css_class("selected")
        assert not page.modified and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        initial = page.checkbox_splash_window.get_active()
        switch = page.preference_switches[page.checkbox_splash_window]
        assert not page.button_ok.get_sensitive() and not page.settings_footer.get_visible() and switch.get_active() == initial
        switch.set_active(not initial)
        assert page.checkbox_splash_window.get_active() != initial
        assert page.modified and page.button_ok.get_sensitive() and page.settings_footer.get_visible()
        w.sidebar_buttons["Sessions"].emit("clicked")
        prompt = w.settings_navigation_prompt
        assert prompt is not None and w.workspace_stack.get_visible_child_name() == "settings"
        prompt.response(Gtk.ResponseType.CANCEL)
        assert page.modified and w.workspace_stack.get_visible_child_name() == "settings"
        w.sidebar_buttons["Favorites"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        assert w.workspace_stack.get_visible_child_name() == "library"
        assert w.navigation_id == "favorites" and not page.modified
        assert page.checkbox_splash_window.get_active() == initial
        assert switch.get_active() == initial and not page.button_ok.get_sensitive() and not page.settings_footer.get_visible()
        w.sidebar_buttons["Settings"].emit("clicked")
        assert w.settings_page is page
        original_mode = w.interface_mode
        page.combobox_interface.set_active_id("Grid")
        assert w.interface_mode == "Grid"
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.workspace_stack.get_child_by_name("settings") is page
        assert w.workspace_stack.get_child_by_name("collections") is collections
        assert w.workspace_stack.get_child_by_name("sessions") is sessions
        assert w.sidebar_buttons["Settings"].has_css_class("selected") and page.modified
        page.response(Gtk.ResponseType.CANCEL)
        assert w.interface_mode == original_mode
        assert w.workspace_stack.get_visible_child_name() == "library"
        w.sidebar_buttons["Settings"].emit("clicked")
        page.entry_default_prefix.set_text("")
        w.sidebar_buttons["Storage"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.ACCEPT)
        assert w.workspace_stack.get_visible_child_name() == "settings" and page.modified
        assert page.entry_default_prefix.has_css_class("entry")
        page.entry_default_prefix.set_text(str(root / "prefix"))
        w.sidebar_buttons["Storage"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.ACCEPT)
        assert w.workspace_stack.get_visible_child_name() == "storage"
        assert not page.modified and page.get_sensitive()
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        w.apply_quick_filter("all", "")
        print("PASS: Settings navigation, unsaved changes, validation, live view preview and page retention", flush=True)

    def theme_preview_navigation():
        from faugus import utils
        w = app.window
        w.show_library()
        w.on_button_settings_clicked(None)
        page = w.settings_page
        before = utils._css_data["workspace"]
        page.combobox_theme.set_active_id("light")
        assert b"background: #f5f6f9" in utils._css_data["workspace"]
        page.combobox_theme.set_active_id("dark")
        assert b"background: #f5f6f9" not in utils._css_data["workspace"]
        page.combobox_theme.set_active_id("light")
        page.response(Gtk.ResponseType.CANCEL)
        assert utils._css_data["workspace"] == before
        print("PASS: Light and dark previews and discarded appearance changes", flush=True)

    def runner_navigation():
        from faugus import proton_manager as pm
        w = app.window
        directory = root / "runners"
        directory.mkdir(exist_ok=True)
        pm.COMPATIBILITY_DIR = directory
        pm.COMPATIBILITY_DIRS = [directory]
        pm.RunnerPage.ensure_releases_fetched = lambda *_: None
        w.sidebar_buttons["Settings"].emit("clicked")
        settings = w.settings_page
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        initial = settings.checkbox_splash_window.get_active()
        settings.checkbox_splash_window.set_active(not initial)
        settings.on_button_proton_manager_clicked(None)
        runner = w.runner_page
        assert w.workspace_stack.get_visible_child_name() == "runners"
        assert w.sidebar_buttons["Settings"].has_css_class("selected") and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        w.sidebar_buttons["Sessions"].emit("clicked")
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "runners"
        w.return_from_runners()
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert settings.modified and settings.checkbox_splash_window.get_active() != initial
        settings.on_button_proton_manager_clicked(None)
        assert w.runner_page is runner
        path = directory / "GE-Proton-fixture"
        path.mkdir()
        grid = runner.grids["ge"]
        runner.add_installed_row(grid, path)
        row = max(grid.query_child(child)[1] for child in list(grid))
        remove_button = grid.get_child_at(1, row)
        confirmations = []
        original = pm.show_message_dialog
        pm.show_message_dialog = lambda *args, **kwargs: confirmations.append(kwargs["callback"])
        try:
            runner.on_installed_remove_clicked(remove_button, grid, path)
            assert path.exists() and len(confirmations) == 1
            confirmations.pop()(False)
            assert path.exists()
            runner.on_installed_remove_clicked(remove_button, grid, path)
            confirmations.pop()(True)
            assert not path.exists()
        finally:
            pm.show_message_dialog = original
        w.return_from_runners()
        settings.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "library"
        print("PASS: Runner navigation, retained settings draft, page reuse and confirmed removal", flush=True)

    def backup_navigation():
        from faugus import backup as backup_module
        w = app.window
        backup_module.list_game_prefixes_with_shortcuts = lambda: [{"gameid": "example", "title": "Example Game", "path": str(root / "prefix"), "has_prefix": True, "shortcut_files": []}]
        backup_module.list_installed_protons = lambda: []
        backup_module.get_dir_inode_map = lambda *args: {}
        backup_module.get_settings_size_bytes = lambda: 0
        backup_module.is_backup_running = lambda: False
        backup_module.setup_autostart = lambda *_: None
        w.sidebar_buttons["Settings"].emit("clicked")
        settings = w.settings_page
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        settings.checkbox_splash_window.set_active(not settings.checkbox_splash_window.get_active())
        settings.on_button_backup_clicked(None)
        page = w.backup_page
        assert w.workspace_stack.get_visible_child_name() == "backups"
        assert w.sidebar_buttons["Settings"].has_css_class("selected") and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        page.entry_dest.set_text(str(root / "backup-destination"))
        assert page.has_unsaved_changes()
        w.sidebar_buttons["Sessions"].emit("clicked")
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "backups" and page.has_unsaved_changes()
        w.return_from_backup()
        assert w.workspace_stack.get_visible_child_name() == "settings" and settings.modified
        assert settings.response(Gtk.ResponseType.OK)
        assert not settings.modified
        latest = backup_module.load_config()
        latest["external-setting-fixture"] = "keep me"
        backup_module.save_config(latest)
        settings.on_button_backup_clicked(None)
        assert w.backup_page is page and page.entry_dest.get_text() == str(root / "backup-destination")
        page.on_ok_clicked(None)
        saved = backup_module.load_config()
        assert saved["external-setting-fixture"] == "keep me"
        assert saved["backup-dest-dir"] == str(root / "backup-destination")
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.workspace_stack.get_child_by_name("backups") is None
        w.show_library()
        print("PASS: Backup page navigation, retained drafts, cleanup and preservation of concurrent settings", flush=True)

    def restore_navigation():
        from faugus import backup as backup_module
        from gi.repository import GLib
        import threading
        import time
        w = app.window
        w.sidebar_buttons["Settings"].emit("clicked")
        parent = root / "restore-fixtures"
        unpacked = parent / "chosen-backup"
        (unpacked / "prefixes/example").mkdir(parents=True, exist_ok=True)
        (unpacked / "prefixes/example/data").write_text("sample")
        sentinel = parent / "unrelated-temp"
        sentinel.write_text("preserve")
        calls = []
        def fake_sizes(path, cancelled):
            calls.append((path, threading.current_thread() is threading.main_thread()))
            return {("fixture", str(path)): 6} if Path(path).is_dir() else {}
        backup_module.get_dir_inode_map = fake_sizes
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        page = w.show_restore_page(lambda *_: None)
        page.temp_dir = str(unpacked)
        page.load_content(str(unpacked), {"games": [{"gameid": "example", "title": "Example Game"}],
                          "prefixes": [{"gameid": "example", "title": "Example Game", "original_path": "/original/prefix"}],
                          "protons": [], "shortcuts": []})
        assert w.workspace_stack.get_visible_child_name() == "restore" and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        deadline = time.monotonic() + 3
        while not calls and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        assert calls and not calls[0][1] and calls[0][0] == str(unpacked / "prefixes/example")
        confirmations = []
        original_dialog = backup_module.show_message_dialog
        backup_module.show_message_dialog = lambda *args, **kwargs: confirmations.append(kwargs["callback"])
        try:
            page.on_ok_clicked(None)
            assert len(confirmations) == 1 and not page.restoring
            confirmations.pop()(False)
            assert unpacked.exists() and not page.restoring
        finally:
            backup_module.show_message_dialog = original_dialog
        page.restoring = True
        w.sidebar_buttons["Sessions"].emit("clicked")
        assert w.workspace_stack.get_visible_child_name() == "restore"
        page.restoring = False
        w.return_from_restore()
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.show_restore_page() is page
        page.on_cancel_clicked(None)
        assert not unpacked.exists() and sentinel.read_text() == "preserve"
        assert w.workspace_stack.get_child_by_name("restore") is None
        w.show_library()
        print("PASS: Restore navigation, background size scan, confirmation, progress guard and targeted cleanup", flush=True)

    def restore_file_journey():
        import time
        import zipfile
        from gi.repository import Gio, GLib
        w = app.window
        w.sidebar_buttons["Settings"].emit("clicked")
        settings = w.settings_page
        archive = root / "safe-fixture.zip"
        manifest = {"version": 2, "games": [{"gameid": "fixture", "title": "Sample Game"}],
                    "prefixes": [], "shortcuts": [], "protons": []}
        with zipfile.ZipFile(archive, "w") as writer:
            writer.writestr(".faugus_marker", "fixture")
            writer.writestr("manifest.json", json.dumps(manifest))
        temp_root = root / "restore-work"
        temp_root.mkdir(exist_ok=True)
        sentinel = temp_root / "unrelated"
        sentinel.write_text("preserve")
        class FakeChooser:
            def add_filter(self, *_): pass
            def set_filter(self, *_): pass
            def connect(self, _signal, callback): self.callback = callback
            def present(self): GLib.idle_add(lambda: (self.callback(self, Gtk.ResponseType.ACCEPT), False)[1])
            def get_file(self): return Gio.File.new_for_path(str(archive))
        old_chooser, old_start = launcher.new_file_chooser, launcher.set_file_chooser_start_folder
        old_destroy, old_temp = launcher.destroy_and_release, launcher.FAUGUS_TEMP
        launcher.new_file_chooser = lambda *_args, **_kwargs: FakeChooser()
        launcher.set_file_chooser_start_folder = lambda *_args: None
        launcher.destroy_and_release = lambda value: None if isinstance(value, FakeChooser) else old_destroy(value)
        launcher.FAUGUS_TEMP = str(temp_root)
        try:
            settings.on_button_restore_clicked(None)
            deadline = time.monotonic() + 4
            while (w.workspace_stack.get_child_by_name("restore") is None or
                   not hasattr(w.workspace_stack.get_child_by_name("restore"), "prefix_list")) and time.monotonic() < deadline:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
            page = w.workspace_stack.get_child_by_name("restore")
            assert page is not None and len(page.prefix_list.items) == 1
            assert page.prefix_list.items[0]["title"] == "Sample Game"
            assert page.button_ok.get_sensitive() and not page.restoring
            page.on_cancel_clicked(None)
            assert sentinel.read_text() == "preserve" and not list(temp_root.glob("temp-restore-*"))
            assert w.workspace_stack.get_visible_child_name() == "settings"
            archive = root / "invalid-fixture.zip"
            with zipfile.ZipFile(archive, "w") as writer:
                writer.writestr(".faugus_marker", "fixture")
                writer.writestr("manifest.json", "{}")
            warnings = []
            old_warning = settings.show_warning_dialog_settings
            settings.show_warning_dialog_settings = lambda _parent, message, _buttons, _callback: warnings.append(message)
            try:
                settings.on_button_restore_clicked(None)
                deadline = time.monotonic() + 4
                while not warnings and time.monotonic() < deadline:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
                assert warnings and "invalid manifest" in warnings[0]
                assert w.workspace_stack.get_child_by_name("restore") is None
                assert not list(temp_root.glob("temp-restore-*"))
                assert sentinel.read_text() == "preserve"
                archive = root / "unsafe-fixture.zip"
                with zipfile.ZipFile(archive, "w") as writer:
                    writer.writestr("../outside", "unsafe")
                    writer.writestr(".faugus_marker", "fixture")
                warnings.clear()
                settings.on_button_restore_clicked(None)
                deadline = time.monotonic() + 4
                while not warnings and time.monotonic() < deadline:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
                assert warnings and "opened safely" in warnings[0]
                assert not (temp_root / "outside").exists()
                assert not list(temp_root.glob("temp-restore-*"))
                assert sentinel.read_text() == "preserve"
            finally:
                settings.show_warning_dialog_settings = old_warning
            import threading
            from faugus import backup_archive
            started = threading.Event()
            original_extract = backup_archive.extract_backup_archive
            def slow_extract(_archive, destination, *, cancelled):
                (Path(destination) / "partial").write_text("fixture")
                started.set()
                while not cancelled():
                    time.sleep(0.01)
                raise backup_archive.BackupExtractionCancelled()
            backup_archive.extract_backup_archive = slow_extract
            try:
                settings.on_button_restore_clicked(None)
                deadline = time.monotonic() + 4
                while not started.is_set() and time.monotonic() < deadline:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
                assert started.is_set()
                w.workspace_stack.get_child_by_name("restore").on_cancel_clicked(None)
                deadline = time.monotonic() + 4
                while list(temp_root.glob("temp-restore-*")) and time.monotonic() < deadline:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
                assert not list(temp_root.glob("temp-restore-*"))
                assert sentinel.read_text() == "preserve"
            finally:
                backup_archive.extract_backup_archive = original_extract
        finally:
            launcher.new_file_chooser, launcher.set_file_chooser_start_folder = old_chooser, old_start
            launcher.destroy_and_release, launcher.FAUGUS_TEMP = old_destroy, old_temp
        w.show_library()
        print("PASS: Backup file selection, extraction, manifest review and targeted cancellation", flush=True)

    def edit_details_journey():
        w = app.window
        game = w.games[0]
        w.entry_search.set_text(game.title)
        w.show_game_details(game)
        page = w.details_page
        original_shortcuts = w.add_game_shortcuts
        original_banner = w.save_temp_banner
        original_select = w.select_game_by_title
        selections = []
        w.select_game_by_title = lambda title: selections.append(title)
        w.add_game_shortcuts = lambda *_args: None
        w.save_temp_banner = lambda *_args: None
        try:
            w.on_button_edit_clicked(None)
            editor = w.workspace_stack.get_child_by_name("game-editor")
            assert editor is not None
            editor.get_artwork = lambda: None
            editor.validate_fields = lambda **_kwargs: True
            editor.validate_lossless = lambda: True
            editor.lossless_panel.save_location = lambda: None
            editor.entry_title.set_text("renamed_fixture")
            editor.response(Gtk.ResponseType.OK)
            assert page.game.title == "renamed_fixture"
            assert page.trail.get_text() == "Renamed Fixture"
            card = w.find_flowbox_child_for_game(game)
            assert card.label.get_text() == "Renamed Fixture"
            assert card.get_tooltip_text() == "Renamed Fixture"
            assert not card.get_child_visible()
            assert not selections
            assert w.workspace_stack.get_visible_child_name() == "details"
            assert w.details_page is page
            w.return_from_details()
            assert w.workspace_stack.get_visible_child_name() == "library"
            w.entry_search.set_text("")
        finally:
            w.add_game_shortcuts = original_shortcuts
            w.save_temp_banner = original_banner
            w.select_game_by_title = original_select
        print("PASS: Edit game refreshes the details title and returns to the prior library", flush=True)

    def details_scroll_preservation():
        import time
        from gi.repository import GLib
        w = app.window
        game = w.games[0]
        old_notes = game.notes
        game.notes = ("A long fixture note for checking the details page. " * 250)
        try:
            w.show_game_details(game)
            page = w.details_page
            def pump(seconds):
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
            pump(0.4)
            adjustment = page.scroll.get_vadjustment()
            assert adjustment.get_upper() - adjustment.get_page_size() > 200
            adjustment.set_value(180)
            page.render()
            pump(0.4)
            assert abs(adjustment.get_value() - 180) < 2, adjustment.get_value()
            w.return_from_details()
        finally:
            game.notes = old_notes
        print("PASS: Details refresh preserves scroll position", flush=True)

    def metadata_navigation():
        w = app.window
        game = w.games[0]
        w.show_game_details(game)
        before = len([window for window in Gtk.Window.get_toplevels() if window.get_visible()])
        w.edit_library_metadata(game)
        page = w.metadata_page
        assert w.workspace_stack.get_visible_child_name() == "metadata"
        assert len([window for window in Gtk.Window.get_toplevels() if window.get_visible()]) == before
        page.tags_entry.set_text("temporary")
        assert page.has_unsaved_changes()
        w.on_button_add_clicked(None)
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "metadata"
        assert not any(isinstance(window, launcher.AddGame) and window.get_visible()
                       for window in Gtk.Window.get_toplevels())
        from gi.repository import Gio
        class DroppedFiles:
            def get_files(self):
                return [Gio.File.new_for_path("/usr/bin/true")]
        assert w.on_window_file_drop(None, DroppedFiles(), 0, 0)
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "metadata"
        for open_page in (w.open_game_diagnostics, w.show_game_logs):
            open_page(game)
            assert w.settings_navigation_prompt is not None
            w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
            assert w.workspace_stack.get_visible_child_name() == "metadata"
        w.sidebar_buttons["Sessions"].emit("clicked")
        prompt = w.settings_navigation_prompt
        assert prompt is not None
        prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "metadata"
        assert page.tags_entry.get_text() == "temporary"
        w.sidebar_buttons["Sessions"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        assert w.workspace_stack.get_visible_child_name() == "sessions"
        assert w.workspace_stack.get_child_by_name("metadata") is None
        assert "temporary" not in game.tags
        w.show_game_details(game)
        w.edit_library_metadata(game)
        page = w.metadata_page
        page.notes_view.get_buffer().set_text("Saved fixture note")
        w.return_from_metadata()
        w.settings_navigation_prompt.response(Gtk.ResponseType.ACCEPT)
        assert w.workspace_stack.get_visible_child_name() == "details"
        assert w.workspace_stack.get_child_by_name("metadata") is None
        assert game.notes == "Saved fixture note"
        w.edit_library_metadata(game)
        page = w.metadata_page
        page.tags_entry.set_text("unsaved")
        page.on_save = lambda *_args: False
        w.sidebar_buttons["Settings"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.ACCEPT)
        assert w.workspace_stack.get_visible_child_name() == "metadata"
        assert page.save_error.get_visible() and page.tags_entry.get_text() == "unsaved"
        page.close()
        w.edit_library_metadata(game)
        w.metadata_page.notes_view.get_buffer().set_text("Saved before drop")
        original_add_file = w.add_game_from_file
        dropped = []
        w.add_game_from_file = lambda path: dropped.append(path)
        try:
            assert w.on_window_file_drop(None, DroppedFiles(), 0, 0)
            w.settings_navigation_prompt.response(Gtk.ResponseType.ACCEPT)
            assert dropped == ["/usr/bin/true"]
            assert game.notes == "Saved before drop"
        finally:
            w.add_game_from_file = original_add_file
        w.edit_library_metadata(game)
        assert not w.metadata_page.has_unsaved_changes()
        w.sidebar_buttons["Settings"].emit("clicked")
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.workspace_stack.get_child_by_name("metadata") is None
        w.show_library()
        print("PASS: Integrated game metadata, unsaved navigation, discard, save and failure recovery", flush=True)

    def bulk_edit_navigation():
        w = app.window
        w.show_library()
        w.flowbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        w.flowbox.select_all()
        selected_ids = {game.gameid for game in w.selected_games()}
        selected_titles = [w.catalog.title(game).replace("\n", " ") for game in w.selected_games()]
        assert len(selected_ids) >= 2
        before = len([window for window in Gtk.Window.get_toplevels() if window.get_visible()])
        w.on_button_bulk_edit_clicked(None)
        page = w.bulk_edit_page
        assert w.workspace_stack.get_visible_child_name() == "bulk-edit"
        assert len([window for window in Gtk.Window.get_toplevels() if window.get_visible()]) == before
        assert not page.selected_games_expander.get_expanded()
        page.selected_games_expander.set_expanded(True)
        assert page.selected_games_label.get_text().splitlines() == selected_titles
        page.selected_games_expander.set_expanded(False)
        assert page._apply(None) is False
        assert page.error.get_visible() and "at least one change" in page.error.get_text()
        page.tags.set_text(" , , ")
        page.replace_tags.set_active(True)
        assert page._apply(None) is False
        assert "at least one tag" in page.error.get_text()
        page.replace_tags.set_active(False)
        page.tags.set_text("co-op")
        assert not page.error.get_visible()
        w.sidebar_buttons["Sessions"].emit("clicked")
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "bulk-edit"
        library = Path(launcher.GAMES_JSON)
        original = library.read_text()
        library.write_text("{broken")
        assert page._apply(None) is False
        assert page.error.get_visible() and page.tags.get_text() == "co-op"
        assert library.read_text() == "{broken"
        library.write_text(original)
        assert page._apply(None) is True
        assert w.workspace_stack.get_visible_child_name() == "library"
        assert w.workspace_stack.get_child_by_name("bulk-edit") is None
        data = json.loads(library.read_text())
        assert all("co-op" in item.get("tags", []) for item in data if item["gameid"] in selected_ids)
        print("PASS: Integrated bulk edit, unsaved protection and damaged-library recovery", flush=True)

    def bulk_edit_discard():
        w = app.window
        w.flowbox.select_all()
        assert w.selected_games()
        original = Path(launcher.GAMES_JSON).read_text()
        w.on_button_bulk_edit_clicked(None)
        w.bulk_edit_page.category.set_text("Do not save")
        w.sidebar_buttons["Settings"].emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        assert w.workspace_stack.get_visible_child_name() == "settings"
        assert w.workspace_stack.get_child_by_name("bulk-edit") is None
        assert Path(launcher.GAMES_JSON).read_text() == original
        w.show_library()
        print("PASS: Discarding bulk changes preserves the library", flush=True)

    def diagnostics_navigation():
        from gi.repository import GLib
        import time
        w = app.window
        game = w.games[0]
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.show_game_details(game)
        w.open_game_diagnostics(game)
        page = w.diagnostics_page
        assert w.workspace_stack.get_visible_child_name() == "diagnostics" and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        deadline = time.monotonic() + 3
        while not hasattr(page, "bundle_game") and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        assert page.bundle_game["gameid"] == game.gameid
        assert hasattr(page, "cockpit")
        w.return_from_diagnostics()
        assert w.workspace_stack.get_visible_child_name() == "details"
        assert w.details_page.game.gameid == game.gameid
        w.return_from_details()
        assert w.workspace_stack.get_visible_child_name() == "library"
        original_inspect = launcher.inspect_game
        launcher.inspect_game = lambda *a, **kw: (_ for _ in ()).throw(OSError("fixture failure"))
        try:
            w.open_game_diagnostics(game)
            error_page = w.diagnostics_page
            deadline = time.monotonic() + 3
            while error_page.content.get_first_child().get_first_child().__class__.__name__ == "Spinner" and time.monotonic() < deadline:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
            assert error_page.content.get_first_child().get_first_child().get_label() == "Diagnostics could not be completed."
            w.return_from_diagnostics()
        finally:
            launcher.inspect_game = original_inspect
        print("PASS: In-window diagnostics, background loading, game context, back navigation and error state", flush=True)

    def logs_navigation():
        from gi.repository import GLib
        import time
        w = app.window
        game = w.games[0]
        folder = Path(launcher.LOGS_DIR) / game.gameid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "proton.log").write_text("first line\nwarning: example\nthird line\n")
        (folder / "umu.log").write_text("umu start\n")
        before = len([x for x in Gtk.Window.get_toplevels() if x.get_visible()])
        w.show_game_details(game)
        w.show_game_logs(game)
        page = w.logs_page
        assert w.workspace_stack.get_visible_child_name() == "logs" and w.selected() is None
        assert len([x for x in Gtk.Window.get_toplevels() if x.get_visible()]) == before
        def wait_until(predicate):
            deadline = time.monotonic() + 12
            while not predicate() and time.monotonic() < deadline:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
            assert predicate(), (page.count.get_text(), page.stack.get_visible_child_name(), page.copy_button.get_sensitive(), page.search.get_text())
        wait_until(lambda: page.copy_button.get_sensitive())
        assert page.count.get_text() == "3 lines" and page.folder_button.get_sensitive()
        page.search.set_text("warning")
        page._render()
        wait_until(lambda: page.count.get_text() == "1 matching line" and page.copy_button.get_sensitive())
        buffer = page.text_view.get_buffer()
        assert buffer.get_text(*buffer.get_bounds(), False) == "warning: example\n"
        page.search.set_text("absent")
        page._render()
        wait_until(lambda: page.stack.get_visible_child_name() == "no-results")
        assert not page.copy_button.get_sensitive()
        page.search.set_text("")
        page.umu_button.set_active(True)
        wait_until(lambda: page.stack.get_visible_child_name() == "text" and page.count.get_text() == "1 line")
        w.return_from_logs()
        assert w.workspace_stack.get_visible_child_name() == "details"
        w.show_game_logs(game)
        assert w.logs_page is page and page.channel == "umu"
        wait_until(lambda: page.copy_button.get_sensitive())
        page._loaded(page.generation - 1, {"umu": "outdated"})
        assert page.texts["umu"] == "umu start\n"
        (folder / "umu.log").write_text(("ordinary log line\n" * 20000) + "needle line\n")
        page.refresh()
        wait_until(lambda: page.count.get_text() == "20001 lines" and page.copy_button.get_sensitive())
        page.search.set_text("needle")
        page._render()
        wait_until(lambda: page.count.get_text() == "1 matching line" and page.copy_button.get_sensitive())
        buffer = page.text_view.get_buffer()
        assert buffer.get_text(*buffer.get_bounds(), False) == "needle line\n"
        w.return_from_logs()
        w.return_from_details()
        print("PASS: In-window logs, filtering, channels, page reuse, stale-load protection and back navigation", flush=True)

    def launch_argument_actions():
        from faugus.utils import LaunchArgumentsEditor
        editor = LaunchArgumentsEditor("")
        argument_box = editor.widget.get_first_child().get_next_sibling()
        preset_box = argument_box.get_next_sibling()

        def actions_and_empty(box):
            heading = box.get_first_child()
            buttons = []
            child = heading.get_first_child()
            while child:
                if isinstance(child, Gtk.Button):
                    buttons.append(child)
                child = child.get_next_sibling()
            return buttons, heading.get_next_sibling().get_last_child()

        argument_actions, argument_empty = actions_and_empty(argument_box)
        preset_actions, preset_empty = actions_and_empty(preset_box)
        assert argument_empty.get_visible()
        editor.store_args[0][0] = "first"
        assert not argument_empty.get_visible()
        editor.tree_args.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
        argument_actions[1].emit("clicked")
        assert argument_empty.get_visible()
        editor.store_presets.insert(0, ["--fixture"])
        assert not preset_empty.get_visible()
        editor.tree_presets.get_selection().select_path(Gtk.TreePath.new_from_string("0"))
        assert preset_actions[0].get_sensitive()
        preset_actions[0].emit("clicked")
        assert editor.get_arguments() == "--fixture" and not argument_empty.get_visible()
        print("PASS: Launch argument actions, presets and empty states", flush=True)

    def game_editor_validation():
        w = app.window
        w.show_library()
        w.on_button_add_clicked(None)
        editor = w.workspace_stack.get_child_by_name("game-editor")
        assert editor is not None
        editor.entry_title.set_text("Private fixture title")
        editor.steamgriddb_enabled = False
        old_background = launcher.run_in_background
        scheduled = []
        try:
            launcher.run_in_background = lambda *args, **kwargs: scheduled.append(args)
            editor.get_artwork()
            assert not scheduled, "Artwork lookup must not send titles when the service is disabled"
        finally:
            launcher.run_in_background = old_background
        editor.get_artwork = lambda: None
        assert not editor.validate_fields("path+prefix")
        assert editor.validation_message.get_visible()
        editor.entry_title.set_text("Fixture")
        editor.entry_path.set_text("/usr/bin/true")
        editor.entry_prefix.set_text("/tmp/fixture-prefix")
        editor.grid_steam_title.set_visible(True)
        editor.combobox_steam_title.set_sensitive(True)
        editor.combobox_steam_title.set_active(-1)
        assert not editor.validate_fields("path+prefix"), "Steam games require a selected title"
        assert editor.validation_message.get_visible()
        editor.combobox_steam_title.set_sensitive(False)
        assert editor.validate_fields("path+prefix"), "Editing an existing unavailable Steam title must remain possible"
        editor.grid_steam_title.set_visible(False)
        assert editor.validate_fields("path+prefix")
        assert not editor.validation_message.get_visible()
        editor.response(Gtk.ResponseType.CANCEL)
        print("PASS: Game editor validation and missing Steam selection", flush=True)

    def game_editor_navigation():
        w = app.window
        w.show_library()
        w.on_button_add_clicked(None)
        editor = w.workspace_stack.get_child_by_name("game-editor")
        assert editor is not None and not editor.has_unsaved_changes()
        editor.tab_button_widgets[1].set_active(True)
        editor.combobox_settings.set_active_id("launch_arguments")
        assert not editor.has_unsaved_changes()
        editor.launch_arguments_editor.store_args[0][0] = "--fixture"
        assert editor.has_unsaved_changes()
        editor.button_cancel.emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.CANCEL)
        assert w.workspace_stack.get_visible_child_name() == "game-editor"
        editor.button_cancel.emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        assert w.workspace_stack.get_child_by_name("game-editor") is None
        assert w.workspace_stack.get_visible_child_name() == "library"
        w.on_button_add_clicked(None)
        editor = w.workspace_stack.get_child_by_name("game-editor")
        prefix = root / "created-prefix"
        prefix.mkdir(exist_ok=True)
        editor.created_prefixes.append(str(prefix))
        editor.button_cancel.emit("clicked")
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        prompts = [window for window in Gtk.Window.get_toplevels()
                   if window is not w and window.get_visible()]
        assert len(prompts) == 1 and prompts[0].get_transient_for() is w
        prompts[0].response(Gtk.ResponseType.CANCEL)
        assert prefix.is_dir()
        assert w.workspace_stack.get_child_by_name("game-editor") is None
        print("PASS: Integrated game editor and unsaved launch arguments", flush=True)

    def gamepad_editor_navigation():
        from faugus import gamepad
        from faugus.main_screen_nav import navigate_main_screen
        w = app.window
        w.show_library()
        w.on_button_add_clicked(None)
        editor = w.workspace_stack.get_child_by_name("game-editor")
        editor.get_artwork = lambda: None
        unrelated_flowbox = Gtk.FlowBox()
        unrelated_child = Gtk.FlowBoxChild()
        unrelated_flowbox.append(unrelated_child)
        assert not navigate_main_screen(w, unrelated_child, Gtk.DirectionType.DOWN)
        assert gamepad._find_any_scrolled_window(w.flowbox.get_parent()) is None
        w.gamepad_active_combo = None
        gamepad._handle_button_down(w, gamepad.MAPPED_BUTTONS["rb"], w)
        assert editor.view_stack.get_visible_child_name() == "page2"
        editor.combobox_settings.set_active_id("launch_arguments")
        tree = editor.launch_arguments_editor.tree_args
        editor.launch_arguments_editor.store_args[0][0] = "--fixture"
        tree.set_cursor(Gtk.TreePath.new_from_indices([0]), tree.get_column(0), False)
        tree.grab_focus()
        gamepad._handle_button_down(w, gamepad.MAPPED_BUTTONS["square"], w)
        assert not editor.launch_arguments_editor.get_arguments()
        gamepad._handle_button_down(w, gamepad.MAPPED_BUTTONS["lb"], w)
        assert editor.view_stack.get_visible_child_name() == "page1"
        editor.entry_title.set_text("Controller fixture")
        editor.entry_title.grab_focus()
        old_active, old_keyboard = gamepad.get_active_window, gamepad.VirtualKeyboard
        captured = {}
        class KeyboardStub:
            def __init__(self, parent, entry, **kwargs):
                captured.update(parent=parent, entry=entry, **kwargs)
            def present(self):
                pass
        try:
            editor.steamgriddb_enabled = True
            gamepad.get_active_window = lambda: w
            gamepad.VirtualKeyboard = KeyboardStub
            gamepad.activate_focused_widget(w)
            assert captured["parent"] is w
            assert captured["fetch_suggestions"].__self__ is editor
            assert editor._virtual_keyboard_active_for_title
            captured["on_close"]()
            assert not editor._virtual_keyboard_active_for_title
        finally:
            gamepad.get_active_window, gamepad.VirtualKeyboard = old_active, old_keyboard
        gamepad._handle_button_down(w, gamepad.MAPPED_BUTTONS["back"], w)
        assert w.settings_navigation_prompt is not None
        w.settings_navigation_prompt.response(Gtk.ResponseType.REJECT)
        assert w.workspace_stack.get_child_by_name("game-editor") is None
        assert w.workspace_stack.get_visible_child_name() == "library"
        w.on_button_settings_clicked(None)
        settings = w.settings_page
        switch = settings.preference_switches[settings.checkbox_splash_window]
        before = switch.get_active()
        old_active = gamepad.get_active_window
        try:
            gamepad.get_active_window = lambda: w
            switch.grab_focus()
            gamepad.activate_focused_widget(w)
            assert switch.get_active() != before
        finally:
            gamepad.get_active_window = old_active
        settings.response(Gtk.ResponseType.CANCEL)
        assert switch.get_active() == before
        print("PASS: Controller editor tabs, argument actions, title input and protected Back", flush=True)

    def carousel():
        app.window.switch_library_view("Carrousel")

    def carousel_and_preferences():
        w = app.window
        assert w.button_play.get_mapped()
        assert w.carousel_game_title.get_text() == w.catalog.title(w.selected())
        visible_slots = [slot for slot in w.carrousel_slots if slot["box"].get_visible() and slot["box"].get_opacity() > 0.5]
        assert len({bounds(slot["box"])[0] for slot in visible_slots}) >= 2
        assert len({slot["gameid"] for slot in visible_slots}) == len(visible_slots) == 2
        w.carrousel_move(1)
        visible_slots = [slot for slot in w.carrousel_slots if slot["box"].get_visible() and slot["box"].get_opacity() > 0.5]
        assert len({slot["gameid"] for slot in visible_slots}) == len(visible_slots) == 2
        settings = launcher.Settings(w)
        assert settings.combobox_grid_position.get_active_id() is not None
        assert settings.combobox_accent.get_active_id() == "launcher"
        assert not settings.color_button.get_visible()
        assert settings.get_interface_options()["grid_position"] is not None
        old_accent = w.accent_color
        preview = launcher.Gdk.RGBA()
        preview.parse("rgb(30,150,210)")
        settings.color_button.set_rgba(preview)
        settings.combobox_accent.set_active_id("custom")
        assert w.accent_color != old_accent
        w.on_settings_dialog_response(settings, Gtk.ResponseType.CANCEL, settings)
        assert w.accent_color == old_accent
        print("PASS: carousel allocations and default preference values", flush=True)

    def carousel_small_libraries():
        w = app.window
        for count in (1, 2, 5, 7, 8):
            fixtures(count)
            w.render_carrousel()
            for _ in range(2):
                visible = [slot for slot in w.carrousel_slots
                           if slot["box"].get_visible() and slot["box"].get_opacity() > 0]
                assert len({slot["gameid"] for slot in visible}) == len(visible)
                center = w.get_carrousel_center_slot()
                assert center["box"].get_visible() and center["gameid"] == w.selected().gameid
                w.carrousel_move(1)
        fixtures(0)
        w.render_carrousel()
        assert w.empty_state_card.get_visible() and w.empty_primary.get_label() == "Add a game"
        assert not w.carousel_selected_actions.get_visible()
        w.switch_library_view("Covers")
        assert w.empty_state_card.get_parent() is w.flowbox_overlay and w.empty_state_card.get_visible()
        print("PASS: carousel uniqueness, selection and empty state across small libraries", flush=True)

    def carousel_scroll_stability():
        import time
        w = app.window
        viewport = bounds(w.carrousel_fixed)
        original = w.carrousel_slot_size()
        for _ in range(8):
            assert w.on_carrousel_scroll(None, 0, 1)
            deadline = time.monotonic() + 0.15
            while time.monotonic() < deadline:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.005)
            assert w.carrousel_slot_size() == original, (original, w.carrousel_slot_size())
            card = bounds(w.get_carrousel_center_slot()["box"])
            assert card[1] >= viewport[1] and card[1] + card[3] <= viewport[1] + viewport[3], (card, viewport)
        print("PASS: repeated carousel wheel movements preserve cover size and visible borders", flush=True)

    def carousel_animation():
        import time
        w = app.window
        visible = [slot for slot in w.carrousel_slots if slot["box"].get_visible()]
        identities = {id(slot): slot["gameid"] for slot in visible}
        start = {id(slot): slot["visual_offset"] for slot in visible}
        w.on_carrousel_scroll(None, 0, 1)
        assert w._carrousel_anim_id is not None
        deadline = time.monotonic() + 0.18
        while time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.005)
        assert w._carrousel_anim_id is not None
        for slot in visible:
            assert slot["gameid"] == identities[id(slot)]
            assert abs(slot["visual_offset"] - start[id(slot)]) > 0.01
            assert abs(slot["visual_offset"] - slot["offset"]) > 0.01
        deadline = time.monotonic() + 1
        while w._carrousel_anim_id is not None and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.005)
        assert w._carrousel_anim_id is None
        assert all(abs(slot["visual_offset"] - slot["offset"]) < 0.001 for slot in visible)
        print("PASS: small-library carousel animates existing covers through intermediate positions", flush=True)

    steps = []
    for count in (1, 2, 5, 20, 100):
        steps += [lambda n=count: fixtures(n), lambda n=count: layout(n)]
    steps += [interactions, after_switch, running, empty, lambda: fixtures(2), premium_views, sessions_navigation, collections_navigation, storage_navigation, statistics_navigation, import_navigation, settings_navigation, theme_preview_navigation, runner_navigation, backup_navigation, restore_navigation, restore_file_journey, edit_details_journey, details_scroll_preservation, metadata_navigation, bulk_edit_navigation, bulk_edit_discard, diagnostics_navigation, logs_navigation, launch_argument_actions, game_editor_validation, game_editor_navigation, gamepad_editor_navigation, carousel, carousel_and_preferences, carousel_animation, carousel_scroll_stability, carousel_small_libraries]

    def step():
        try:
            if not steps:
                app.quit()
                return False
            steps.pop(0)()
        except Exception:
            failure.append(traceback.format_exc())
            app.quit()
            return False
        return True

    app.connect("activate", lambda *_: GLib.timeout_add(600, step))
    app.run([])
    for message in failure:
        print(message)
    temporary.cleanup()
    return bool(failure)


if __name__ == "__main__":
    raise SystemExit(main())
