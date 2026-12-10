#!/usr/bin/python3

import colorsys
import copy
import filecmp
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import tempfile
import warnings
import weakref
from pathlib import Path
from types import SimpleNamespace

# Some Mesa/Wayland combinations crash GTK's default ngl renderer when the
# Carousel composites multiple transformed cover cards.  Keep the stable GL
# renderer as the default while allowing advanced users to override it.
os.environ.setdefault("GSK_RENDERER", "gl")

import gi
import vdf
from datetime import datetime

warnings.filterwarnings('ignore', category=DeprecationWarning)

gi.require_version('Gtk', '4.0')

from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Gio, GObject, Pango
from faugus.config_manager import *
from faugus.utils import *
from faugus.steam_setup import *
from faugus.ea_fix import *
from faugus.migration import fix_legacy_shortcut_icons
from faugus.main_screen_nav import adjust_widget_value, carrousel_move_coalesced, focus_bottom_bar_by_column, focus_flowbox_child, focus_top_bar, navigate_focus
from faugus.tray_only import spawn as tray_only_spawn
from faugus.import_dialog import LibraryImportPage
from faugus.game_metadata import GameMetadataPage
from faugus.game_catalog import GameCatalog
from faugus.premium_views import GameDetails, HomePage
from faugus.sessions_page import SessionsPage
from faugus.collections_page import CollectionsPage
from faugus.storage_page import StoragePage
from faugus.logs_page import GameLogsPage
from faugus.diagnostics import inspect_game
from faugus.deletion_safety import StagedPrefixRemoval, owned_desktop_shortcut, validate_game_file_id, validate_prefix_removal
from faugus.diagnostics_window import DiagnosticsPage
from faugus.library_filters import game_matches_query
from faugus.library_persistence import change_categories, merge_game_edits, replace_custom_order, replace_list_if_unchanged
from faugus.library_exchange import dumps_game_definition
from faugus.capsules import create_capsule
from faugus.collections import collection_games, load_collections
from faugus.collections_window import CollectionsWindow
from faugus.library_views import VIEW_QUERIES, library_counts, view_query
from faugus.performance_presets import PRESETS, apply_performance_preset
from faugus.prefix_snapshots import create_snapshot
from faugus.relink import apply_relink_candidate, find_relink_candidates
from faugus.source_health import is_missing_executable
from faugus.statistics_window import StatisticsPage
from faugus.storage_window import StorageWindow
from faugus.session_center_window import SessionCenterWindow
from faugus.bulk_edit import UNSET, bulk_edit_games
from faugus.bulk_edit_window import BulkEditPage
from faugus.setup_wizard import SetupWizard, setup_needed
from faugus.log_filter import filter_log_text, log_match_count
from faugus.library_watch import snapshot_roots, diff_snapshots
from faugus.launch_queue import dequeue, enqueue, normalize_queue, remove as remove_from_queue
from faugus.prefix_tools import build_prefix_terminal_command, inspect_prefix, prefix_environment
from faugus.save_backups import create_save_backup, plan_save_backup
from faugus.launch_profiles import profile_names
from faugus.launch_targets import normalize_launch_targets
from faugus.ui_design import (apply_control_help, build_theme_css, build_workspace_css,
                              build_light_workspace_css, workspace_prefers_light)
from faugus.window_utils import LeadingClamp

VERSION = "2.6.1"

GLib.set_prgname(APP_ID)


os.makedirs(COMPATIBILITY_DIR, exist_ok=True)

faugus_backup = False

LAUNCHER_EXE_PATHS = {
    "amazon": "drive_c/users/steamuser/AppData/Local/Amazon Games/App/Amazon Games.exe",
    "battle": "drive_c/Program Files (x86)/Battle.net/Battle.net.exe",
    "ea": "drive_c/Program Files/Electronic Arts/EA Desktop/EA Desktop/EALauncher.exe",
    "epic": "drive_c/Program Files/Epic Games/Launcher/Portal/Binaries/Win64/EpicGamesLauncher.exe",
    "gog": "drive_c/Program Files/GOG Galaxy/GalaxyClient.exe",
    "rockstar": "drive_c/Program Files/Rockstar Games/Launcher/Launcher.exe",
    "ubisoft": "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe",
    "wargaming": "drive_c/ProgramData/Wargaming.net/GameCenter/wgc.exe",
}

os.makedirs(FAUGUS_LAUNCHER_SHARE_DIR, exist_ok=True)
os.makedirs(FAUGUS_LAUNCHER_DIR, exist_ok=True)
os.makedirs(FAUGUS_LAUNCHER_STATE_DIR, exist_ok=True)
# Migrations run before the UI is created.  The old implementation restarted
# the process when artwork moved directories, which was surprising on Wayland
# and could look like a failed app launch.  The migrated paths are consumed by
# the normal startup below, so no replacement process is needed.
fix_legacy_shortcut_icons()

_ = setup_gettext('faugus-launcher')


_banner_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faugus-banner")


class FaugusApp(Gtk.Application):
    def __init__(self, start_hidden=False, console_mode=False):
        super().__init__(application_id=APP_ID)
        self.window = None
        self.start_hidden = start_hidden
        self.console_mode = console_mode

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self.on_quit_action)
        self.add_action(quit_action)

    def on_quit_action(self, action, param):
        if self.window:
            self.window.on_quit()
        else:
            self.quit()

    def do_startup(self):
        Gtk.Application.do_startup(self)

        app_icon_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "assets"
        )
        app_icon_dir = os.path.normpath(app_icon_dir)
        if os.path.isdir(app_icon_dir):
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(app_icon_dir)

        cfg = ConfigManager()
        theme_engine = cfg.config.get('theme-engine', 'adwaita').strip('"')
        apply_theme_engine(theme_engine)
        apply_interface_customization(
            cfg.config.get('interface-theme', 'system'),
            cfg.get_accent_color(),
            theme_engine,
        )

        if cfg.config.get('backup-auto-enabled', 'False') == 'True':
            from faugus.backup_daemon import start_daemon_now
            start_daemon_now()

    def do_activate(self):
        if not self.window:
            self.window = Main(self)

            if self.start_hidden:
                self.window.set_visible(False)
                return

        self.window.present()


class Main(Gtk.ApplicationWindow, HiDpiMixin):
    _background_dirty = False
    _background_time = 0
    _background_source = None
    _background_delay_source = None
    _carrousel_scroll_accum = 0.0
    _carrousel_scroll_time = 0

    def __init__(self, app):
        super().__init__(application=app, title=PRODUCT_NAME)
        apply_titlebar_preference(self)
        self.add_css_class("main-window")
        self.connect("close-request", self.on_close)
        self.cover_textures = TextureCache(build_cover_texture, cover_identity)
        self.icon_textures = TextureCache(build_icon_texture, icon_identity)
        self.lazy_images = LazyImages(self)
        self.auto_hide = AutoHide(self)
        self.connect("notify::scale-factor", self.on_scale_factor_changed)
        print(f"{PRODUCT_NAME} {VERSION}")

        self.fullscreen_activated = False
        self._startup_window_state_applied = False
        self.connect("notify::fullscreened", self._sync_fullscreen_state)
        self.system_tray = False
        self.mono_icon = False

        self.current_prefix = None
        self.games = []
        self.launch_queue = []

        self.catalog = GameCatalog(Path(FAUGUS_LAUNCHER_SHARE_DIR) / "catalog")
        self.launching_games = set()
        self.processes = {}
        self.play_sessions = {}
        self.library_watch_snapshot = None
        self.library_watch_pending = False

        self.running = load_json_file(RUNNING_GAMES, {})
        self._running_saved_snapshot = self.running.copy()

        add_css_once("main_window", """
            .list-row-entry {
                padding: 0;
                min-height: 0;
            }
            /* Larp Launcher visual language: calm surfaces, crisp hierarchy, and
             * small state cues that keep the library readable at a glance. */
            entry.flowbox-entry .game {
                border: 1px solid alpha(@theme_fg_color, 0.10);
                border-radius: 14px;
                background-color: alpha(@window_bg_color, 0.72);
                transition: background-color 150ms ease, border-color 150ms ease,
                            box-shadow 150ms ease;
            }
            entry.flowbox-entry:hover:not(:selected) .game {
                border-color: alpha(@theme_selected_bg_color, 0.55);
                background-color: alpha(@window_bg_color, 0.92);
                box-shadow: 0 5px 18px alpha(black, 0.20);
            }
            entry.flowbox-entry.favorite .game {
                border-color: alpha(@accent_bg_color, 0.48);
            }
            entry.flowbox-entry.missing .game {
                border-color: alpha(@error_color, 0.62);
            }
            entry.flowbox-entry.running .game {
                border-color: alpha(@success_color, 0.72);
            }
            .game-label {
                font-weight: 650;
            }
            .game-meta {
                font-size: 11px;
                color: alpha(@theme_fg_color, 0.68);
            }
            .source-badge {
                margin: 6px 8px;
                padding: 2px 7px;
                border-radius: 99px;
                background-color: alpha(@theme_fg_color, 0.09);
                font-size: 10px;
                font-weight: 700;
            }
            .overview-eyebrow {
                font-size: 11px;
                font-weight: 800;
                letter-spacing: 1.2px;
                opacity: 0.68;
            }
            .overview-panel-status {
                margin-top: 2px;
                padding: 3px 10px;
                border-radius: 99px;
                background-color: alpha(@theme_fg_color, 0.10);
                font-size: 12px;
                font-weight: 700;
            }
            .overview-panel-status.playing {
                background-color: alpha(@success_color, 0.20);
                color: @success_color;
            }
            .overview-panel-status.missing {
                background-color: alpha(@error_color, 0.18);
                color: @error_color;
            }
            .overview-panel-tags {
                margin-top: 3px;
                font-size: 12px;
                opacity: 0.72;
            }
            .overview-hero {
                padding: 3px 8px 3px 8px;
            }
            .overview-cover {
                min-width: 88px;
                min-height: 132px;
                border-radius: 10px;
                box-shadow: 0 7px 18px alpha(black, 0.35);
            }
            .library-header {
                margin: 14px 22px 6px 22px;
                padding: 14px 18px;
                border: 1px solid alpha(@theme_fg_color, 0.12);
                border-radius: 18px;
                background-image: linear-gradient(110deg,
                    alpha(@accent_bg_color, 0.18),
                    alpha(@window_bg_color, 0.82) 48%,
                    alpha(@window_bg_color, 0.68));
                box-shadow: 0 8px 28px alpha(black, 0.22);
            }
            .library-identity {
                min-width: 220px;
            }
            .brand-mark {
                min-width: 48px;
                min-height: 48px;
                padding: 8px;
                border-radius: 15px;
                background-image: linear-gradient(145deg,
                    alpha(@accent_bg_color, 0.95),
                    alpha(@theme_selected_bg_color, 0.45));
                box-shadow: 0 5px 16px alpha(@accent_bg_color, 0.30);
            }
            .brand-kicker {
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 1.4px;
                color: alpha(@theme_fg_color, 0.62);
            }
            .brand-title {
                font-size: 22px;
                font-weight: 850;
                letter-spacing: 0.2px;
            }
            .brand-subtitle {
                font-size: 12px;
                color: alpha(@theme_fg_color, 0.66);
            }
            .library-stat-chip {
                min-width: 64px;
                padding: 7px 8px;
                border-radius: 12px;
                background-color: alpha(@theme_fg_color, 0.075);
                border: 1px solid alpha(@theme_fg_color, 0.09);
            }
            .library-stat-value {
                font-size: 17px;
                font-weight: 800;
            }
            .library-stat-label {
                font-size: 10px;
                font-weight: 700;
                color: alpha(@theme_fg_color, 0.60);
            }
            .library-stat-chip.running {
                background-color: alpha(@success_color, 0.14);
                border-color: alpha(@success_color, 0.34);
            }
            button.library-queue-button {
                min-height: 38px;
                padding: 0 12px;
                border-radius: 12px;
                border: 1px solid alpha(@accent_bg_color, 0.34);
                background-color: alpha(@accent_bg_color, 0.13);
                font-size: 11px;
                font-weight: 800;
            }
            button.library-queue-button:hover {
                background-color: alpha(@accent_bg_color, 0.24);
            }
            .quick-filter-bar {
                padding: 2px 0 7px 0;
            }
            button.quick-filter {
                min-height: 32px;
                padding: 4px 12px;
                border-radius: 999px;
                border: 1px solid alpha(@theme_fg_color, 0.12);
                background-color: alpha(@theme_fg_color, 0.055);
                color: alpha(@theme_fg_color, 0.78);
                font-size: 11px;
                font-weight: 750;
            }
            button.quick-filter:hover {
                border-color: alpha(@accent_bg_color, 0.58);
                background-color: alpha(@accent_bg_color, 0.13);
            }
            button.quick-filter.selected {
                border-color: alpha(@accent_bg_color, 0.78);
                background-color: alpha(@accent_bg_color, 0.24);
                color: @theme_fg_color;
            }
            popover.command-palette contents {
                background-color: alpha(@window_bg_color, 0.97);
                background-image: linear-gradient(145deg,
                    alpha(@accent_bg_color, 0.14),
                    alpha(@window_bg_color, 0.96) 58%);
            }
            .command-palette-heading {
                margin: 3px 6px 7px 6px;
                font-size: 11px;
                font-weight: 850;
                letter-spacing: 1.1px;
                text-transform: uppercase;
                color: alpha(@theme_fg_color, 0.62);
            }
            button.command-palette-row {
                padding: 9px 10px;
                border-radius: 10px;
                border: 1px solid transparent;
            }
            button.command-palette-row:hover,
            button.command-palette-row:focus-visible {
                border-color: alpha(@accent_bg_color, 0.46);
                background-color: alpha(@accent_bg_color, 0.13);
            }
            .command-palette-title {
                font-weight: 760;
            }
            .command-palette-description {
                font-size: 11px;
                color: alpha(@theme_fg_color, 0.62);
            }
            .launcher-toolbar {
                margin: 8px 12px 14px 12px;
                padding: 6px;
                border: 1px solid alpha(@theme_fg_color, 0.13);
                border-radius: 14px;
                background-color: alpha(@window_bg_color, 0.86);
                box-shadow: 0 7px 22px alpha(black, 0.22);
            }
            window.main-window .main-control {
                min-height: 36px;
                border-radius: 9px;
                border: 1px solid alpha(@theme_fg_color, 0.12);
                font-weight: 700;
            }
            window.main-window .launcher-toolbar .main-control {
                padding-left: 13px;
                padding-right: 13px;
            }
            window.main-window .launcher-toolbar .suggested-action {
                background-color: alpha(@accent_bg_color, 0.24);
                border-color: alpha(@accent_bg_color, 0.64);
            }
            window.main-window .launcher-toolbar .destructive-action {
                color: @error_color;
            }
            popover.toolbar-menu contents {
                min-width: 252px;
                padding: 2px;
            }
            popover.toolbar-menu .toolbar-menu-item {
                min-height: 38px;
                border-radius: 8px;
                font-weight: 650;
            }
            popover.toolbar-menu .toolbar-menu-item:hover,
            popover.toolbar-menu .toolbar-menu-item:focus-visible {
                background-color: alpha(@accent_bg_color, 0.16);
            }
            popover.game-context-menu contents {
                min-width: 245px;
            }
            popover.game-context-menu modelbutton {
                min-height: 34px;
                padding-top: 5px;
                padding-bottom: 5px;
            }
            popover.game-context-menu modelbutton.destructive-action {
                color: @error_color;
            }
            window.main-window entry.main-control {
                padding-left: 13px;
                padding-right: 13px;
            }
            window.main-window .main-control:focus-visible {
                border-color: alpha(@accent_bg_color, 0.78);
                box-shadow: 0 0 0 2px alpha(@accent_bg_color, 0.22);
            }
            .empty-state {
                padding: 22px 28px;
                border-radius: 16px;
                font-size: 15px;
                font-weight: 650;
                color: alpha(@theme_fg_color, 0.82);
            }
            .empty-state-card {
                min-width: 390px;
                padding: 28px 34px;
                border-radius: 22px;
                background-image: linear-gradient(145deg,
                    alpha(@accent_bg_color, 0.18),
                    alpha(@window_bg_color, 0.92) 55%,
                    alpha(@window_bg_color, 0.80));
                border: 1px solid alpha(@accent_bg_color, 0.28);
                box-shadow: 0 16px 40px alpha(black, 0.28);
            }
            .dashboard-card {
                border-radius: 14px;
                border: 1px solid alpha(@theme_fg_color, 0.10);
                background-color: alpha(@window_bg_color, 0.72);
            }
            .diagnostic-row {
                border-radius: 12px;
                border: 1px solid alpha(@theme_fg_color, 0.10);
                background-color: alpha(@window_bg_color, 0.65);
            }
            .diagnostic-row.warning {
                border-color: alpha(@warning_color, 0.55);
            }
            .diagnostic-row.error {
                border-color: alpha(@error_color, 0.62);
            }
            .metadata-section-heading {
                margin-top: 8px;
                font-size: 12px;
                font-weight: 800;
                opacity: 0.70;
            }
            .category-list row:selected {
                background-color: @theme_selected_bg_color;
                color: @theme_selected_fg_color;
            }
            .envar-list:selected {
                background-color: @theme_selected_bg_color;
                color: @theme_selected_fg_color;
            }
            entry.flowbox-entry {
                border: none;
                background: none;
                background-color: transparent;
                background-image: none;
                outline: none;
                box-shadow: none;
                padding: 0px;
            }
            entry.flowbox-entry:selected:not(.cover-container) .game {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.5);
                color: @theme_selected_fg_color;
            }
            entry.flowbox-entry:selected:not(.cover-container) .game-label {
                color: @theme_selected_fg_color;
            }
            entry.flowbox-entry:selected:focus:not(.cover-container) .game {
                background-color: @theme_selected_bg_color;
            }
            entry.flowbox-entry:selected:backdrop:not(.cover-container) .game {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.25);
            }
            entry.flowbox-entry.cover-container {
                box-shadow: 0 6px 14px alpha(black, 0.65);
                transition: transform 150ms steps(32, end);
            }
            entry.flowbox-entry.cover-container .game {
                border: none;
            }
            entry.flowbox-entry.cover-container:hover:not(:selected):not(.carrousel-cover-box) {
                transform: scale(1.02);
                box-shadow: 0 6px 14px alpha(black, 0.65),
                            0 0 0 2px @theme_selected_bg_color;
            }
            entry.flowbox-entry.cover-container:selected {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.5);
                transform: scale(1.05);
                box-shadow: 0 6px 14px alpha(black, 0.65),
                            0 0 8px 2px alpha(@theme_selected_bg_color, 0.5),
                            0 0 30px 10px alpha(@theme_selected_bg_color, 0.25);
            }
            entry.flowbox-entry.cover-container:selected .game,
            entry.flowbox-entry.carrousel-current .game {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.5);
                color: @theme_selected_fg_color;
            }
            entry.flowbox-entry.cover-container:selected .game-label,
            entry.flowbox-entry.carrousel-current .game-label {
                color: @theme_selected_fg_color;
            }
            entry.flowbox-entry.cover-container:selected:focus {
                background-color: @theme_selected_bg_color;
                box-shadow: 0 6px 14px alpha(black, 0.65),
                            0 0 8px 2px alpha(@theme_selected_bg_color, 1),
                            0 0 30px 10px alpha(@theme_selected_bg_color, 0.5);
            }
            entry.flowbox-entry.cover-container:selected:focus .game,
            entry.flowbox-entry.carrousel-current.carrousel-focused .game {
                background-color: @theme_selected_bg_color;
            }
            entry.flowbox-entry.cover-container:selected:backdrop {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.25);
                box-shadow: 0 6px 14px alpha(black, 0.65);
            }
            entry.flowbox-entry.cover-container:selected:backdrop .game,
            entry.flowbox-entry.carrousel-current:backdrop .game {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.25);
            }
            entry.flowbox-entry.carrousel-current {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.5);
            }
            entry.flowbox-entry.carrousel-current.carrousel-focused {
                background-color: @theme_selected_bg_color;
            }
            entry.flowbox-entry.carrousel-current:backdrop {
                background-color: mix(@theme_bg_color, @theme_selected_bg_color, 0.25);
            }
            entry.flowbox-entry.carrousel-cover-box .game {
                transition: background-color 150ms, color 150ms;
            }
            entry.flowbox-entry.carrousel-cover-box .game-label {
                transition: color 150ms;
            }
            .spinner-dim-overlay {
                background-color: alpha(black, 0.3);
            }
            .spinner-dim-overlay-icon {
                border-radius: 8px;
            }
            .power-menu-content {
                transition: filter 150ms;
            }
            .power-menu-content.blurred {
                filter: blur(12px);
            }
            button.power-menu-option {
                padding: 20px;
            }
            button.power-menu-option label {
                font-size: 20px;
                font-weight: bold;
            }
            .launch-overlay {
                background-color: @theme_text_color;
                opacity: 0;
                transition: opacity 0.8s ease-out;
            }
            .launch-overlay.playing {
                opacity: 0.5;
                transition: opacity 0.05s ease-in;
            }
            button.flash-btn {
                transition: background-color 0.3s ease-out, opacity 0.3s ease-out;
            }
            button.flash-btn.flashing {
                background-color: alpha(@theme_text_color, 0.3);
                opacity: 0.5;
                transition: background-color 0.05s ease-in, opacity 0.05s ease-in;
            }
            popover.popover-accent-background contents,
            popover.popover-accent-background arrow {
                background-color: @window_bg_color;
                background-image: linear-gradient(alpha(@accent_bg_color, 0.3), alpha(@accent_bg_color, 0.3));
            }
            popover.menu label.title,
            modelbutton.title {
                font-size: inherit;
                font-weight: inherit;
            }
            dropdown popover.menu listview,
            dropdown popover.menu scrolledwindow {
                background: none;
                background-color: transparent;
                background-image: none;
            }
            dropdown popover.menu row:not(:hover):not(:focus) {
                background: none;
                background-color: transparent;
                background-image: none;
                box-shadow: none;
            }
            dropdown button.toggle row:hover {
                background: none;
                background-color: transparent;
                background-image: none;
                box-shadow: none;
            }

        """, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        add_css_once("launcher_design_tokens", build_theme_css(), Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        load_frame_css()

        self.context_menu = None

        self.action_context_play = Gio.SimpleAction.new("context-play", None)
        self.action_context_play.connect("activate", self.on_context_menu_play)
        self.add_action(self.action_context_play)

        self.action_context_queue = Gio.SimpleAction.new("context-queue", None)
        self.action_context_queue.connect("activate", self.on_context_menu_queue)
        self.add_action(self.action_context_queue)

        self.action_context_queue_clear = Gio.SimpleAction.new("context-queue-clear", None)
        self.action_context_queue_clear.connect("activate", self.on_context_menu_queue_clear)
        self.add_action(self.action_context_queue_clear)

        self.action_context_prefix_terminal = Gio.SimpleAction.new("context-prefix-terminal", None)
        self.action_context_prefix_terminal.connect("activate", self.on_context_menu_prefix_terminal)
        self.add_action(self.action_context_prefix_terminal)

        self.action_context_prefix_health = Gio.SimpleAction.new("context-prefix-health", None)
        self.action_context_prefix_health.connect("activate", self.on_context_menu_prefix_health)
        self.add_action(self.action_context_prefix_health)

        self.action_context_save_backup = Gio.SimpleAction.new("context-save-backup", None)
        self.action_context_save_backup.connect("activate", self.on_context_menu_save_backup)
        self.add_action(self.action_context_save_backup)

        self.action_context_edit = Gio.SimpleAction.new("context-edit", None)
        self.action_context_edit.connect("activate", self.on_context_menu_edit)
        self.add_action(self.action_context_edit)

        self.action_context_delete = Gio.SimpleAction.new("context-delete", None)
        self.action_context_delete.connect("activate", self.on_context_menu_delete)
        self.add_action(self.action_context_delete)

        self.action_context_duplicate = Gio.SimpleAction.new("context-duplicate", None)
        self.action_context_duplicate.connect("activate", self.on_context_menu_duplicate)
        self.add_action(self.action_context_duplicate)

        self.action_context_hide = Gio.SimpleAction.new("context-hide", None)
        self.action_context_hide.connect("activate", self.on_context_menu_hide)
        self.add_action(self.action_context_hide)

        self.action_context_favorite = Gio.SimpleAction.new("context-favorite", None)
        self.action_context_favorite.connect("activate", self.on_context_menu_favorite)
        self.add_action(self.action_context_favorite)

        self.action_context_metadata = Gio.SimpleAction.new("context-metadata", None)
        self.action_context_metadata.connect("activate", self.on_context_menu_metadata)
        self.add_action(self.action_context_metadata)

        self.action_context_performance = Gio.SimpleAction.new(
            "context-performance", GLib.VariantType.new("s")
        )
        self.action_context_performance.connect("activate", self.on_context_menu_performance)
        self.add_action(self.action_context_performance)

        self.action_context_diagnostics = Gio.SimpleAction.new("context-diagnostics", None)
        self.action_context_diagnostics.connect("activate", self.on_context_menu_diagnostics)
        self.add_action(self.action_context_diagnostics)

        self.action_context_copy_command = Gio.SimpleAction.new("context-copy-command", None)
        self.action_context_copy_command.connect("activate", self.on_context_menu_copy_command)
        self.add_action(self.action_context_copy_command)

        self.action_context_target = Gio.SimpleAction.new(
            "context-target", GLib.VariantType.new("s")
        )
        self.action_context_target.connect("activate", self.on_context_menu_target)
        self.add_action(self.action_context_target)

        self.action_context_export_definition = Gio.SimpleAction.new(
            "context-export-definition", None
        )
        self.action_context_export_definition.connect(
            "activate", self.on_context_menu_export_definition
        )
        self.add_action(self.action_context_export_definition)

        self.action_context_export_capsule = Gio.SimpleAction.new(
            "context-export-capsule", None
        )
        self.action_context_export_capsule.connect(
            "activate", self.on_context_menu_export_capsule
        )
        self.add_action(self.action_context_export_capsule)

        self.action_context_snapshot_prefix = Gio.SimpleAction.new(
            "context-snapshot-prefix", None
        )
        self.action_context_snapshot_prefix.connect(
            "activate", self.on_context_menu_snapshot_prefix
        )
        self.add_action(self.action_context_snapshot_prefix)

        self.action_context_category = Gio.SimpleAction.new("context-category", GLib.VariantType.new("s"))
        self.action_context_category.connect("activate", self.on_context_menu_category)
        self.add_action(self.action_context_category)

        self.action_context_game_location = Gio.SimpleAction.new("context-game-location", None)
        self.action_context_game_location.connect("activate", self.on_context_menu_game_location)
        self.add_action(self.action_context_game_location)

        self.action_context_prefix_location = Gio.SimpleAction.new("context-prefix-location", None)
        self.action_context_prefix_location.connect("activate", self.on_context_menu_prefix_location)
        self.add_action(self.action_context_prefix_location)

        self.action_context_run = Gio.SimpleAction.new("context-run", None)
        self.action_context_run.connect("activate", self.on_context_menu_run)
        self.add_action(self.action_context_run)

        self.action_context_recent_run = Gio.SimpleAction.new("context-recent-run", GLib.VariantType.new("s"))
        self.action_context_recent_run.connect("activate", self.on_context_menu_recent_run)
        self.add_action(self.action_context_recent_run)

        self.action_context_clear_recent = Gio.SimpleAction.new("context-clear-recent", None)
        self.action_context_clear_recent.connect("activate", self.on_context_menu_clear_recent)
        self.add_action(self.action_context_clear_recent)

        self.action_context_show_logs = Gio.SimpleAction.new("context-show-logs", None)
        self.action_context_show_logs.connect("activate", self.on_context_show_logs)
        self.add_action(self.action_context_show_logs)

        detail_action = Gio.SimpleAction.new("context-details", None)
        detail_action.connect("activate", lambda *_: self.show_game_details(self.selected()))
        self.add_action(detail_action)
        self.load_config()
        self._workspace_style_manager = Adw.StyleManager.get_default()
        self._workspace_style_manager.connect("notify::dark", self._on_workspace_theme_changed)
        self._workspace_gtk_settings = Gtk.Settings.get_default()
        for name in ("gtk-interface-color-scheme", "gtk-application-prefer-dark-theme"):
            if self._workspace_gtk_settings.find_property(name):
                self._workspace_gtk_settings.connect("notify::" + name, self._on_workspace_theme_changed)
        self.apply_workspace_theme()

        if os.path.isdir(LOCALE_DIR):
            run_in_background(get_translation_completions, LOCALE_DIR, "faugus-launcher")

        if app.console_mode:
            self.interface_mode = "Carrousel"
            self.gamepad_navigation = True
            self.startup_window_size = "Fullscreen"

        placeholder_r, placeholder_g, placeholder_b = self.get_accent_rgb()
        self.update_placeholder_accent_css()
        self.update_widget_color_css()

        if self.theme_engine != "adwaita":
            add_css_once(
                "focus_ring_fallback",
                f"""
                button:focus-visible,
                entry:focus-visible:not(.flowbox-entry),
                dropdown > button:focus-visible,
                check:focus-visible,
                radio:focus-visible,
                scale:focus-visible {{
                    outline: 2px solid rgba({placeholder_r}, {placeholder_g}, {placeholder_b}, 0.8);
                    outline-offset: 1px;
                }}
                row:focus-visible,
                modelbutton:focus-visible {{
                    outline: 2px solid rgba({placeholder_r}, {placeholder_g}, {placeholder_b}, 0.8);
                    outline-offset: -2px;
                }}
                """,
                Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
            )

        if self.interface_mode not in ("List", "Grid", "Covers", "Carrousel"):
            self.interface_mode = "List"

        if self.interface_mode == "List":
            self.setup_interface()
        else:
            self.setup_interface(True)

        self._wire_flowbox_runtime()

        file_drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        file_drop_target.connect("drop", self.on_window_file_drop)
        self.add_controller(file_drop_target)

        GLib.idle_add(self.ensure_tray_daemon)

        if self.gamepad_navigation:
            import faugus.gamepad as gamepad
            gamepad.init_gamepad(self)

        GLib.timeout_add(1000, self.check_running)
        GLib.timeout_add_seconds(20, self.poll_library_watch)
        GLib.idle_add(self.maybe_show_setup_wizard)

    def _on_workspace_theme_changed(self, *_args):
        if ((self.theme_engine == "adwaita" and self.interface_theme == "system")
                or self.theme_engine == "system"):
            self.apply_workspace_theme()

    def apply_workspace_theme(self):
        accent = self.accent_color if self.accent_color != "system" else "@accent_bg_color"
        mode = getattr(self, "interface_theme", "system")
        system_dark = get_system_prefers_dark() if self.theme_engine == "system" else None
        light = workspace_prefers_light(self.theme_engine, mode,
                                        self._workspace_style_manager.get_dark(), system_dark)
        css = build_workspace_css(accent)
        if light:
            css += build_light_workspace_css()
        add_css_once("workspace", css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)

    def update_icon(self, carrousel_games=None):
        if hasattr(self, "button_kill"):
            self.button_kill.set_visible(bool(self.running))
        signature = (frozenset(self.running), frozenset(self.launching_games))
        if signature != getattr(self, "_card_running_signature", None) and hasattr(self, "flowbox"):
            self._card_running_signature = signature
            for child in self.flowbox:
                if not hasattr(child, "play_button"):
                    continue
                running = child.game.gameid in self.running
                content = child.play_button.get_child()
                launching = child.game.gameid in self.launching_games
                content.get_first_child().set_from_icon_name("media-playback-stop-symbolic" if running and not launching else "media-playback-start-symbolic")
                content.get_last_child().set_text(_("Launching…") if launching else (_("Stop") if running else _("Play")))
                child.play_button.set_sensitive(not launching)
                child.meta_label.set_text(self.game_card_meta_text(child.game))
                child.play_button.set_tooltip_text((_("Stop %s") if running else _("Play %s")) % child.game.title)
                if running:
                    child.add_css_class("running")
                else:
                    child.remove_css_class("running")
        if hasattr(self, "details_page"):
            self.details_page.refresh_state()
        if hasattr(self, "collections_page"):
            self.collections_page.refresh_game_states()
        if hasattr(self, "home_page") and self.workspace_stack.get_visible_child_name() == "home" and signature != getattr(self, "_home_signature", None):
            self._home_signature = signature
            self.home_page.refresh()
        game = self.selected(carrousel_games)
        gameid = game.gameid if game else None
        if self.carrousel_active() and hasattr(self, "carousel_game_title"):
            self.carousel_game_title.set_text(self.catalog.title(game) if game else "")
            self.button_play.set_sensitive(game is not None)

        is_running = gameid in self.running if gameid else False
        icon = "faugus-stop-symbolic" if is_running else "faugus-play-symbolic"
        if icon == self.play_icon:
            return

        self.play_icon = icon
        # Keep the primary action explicit in the toolbar.  An icon-only stop
        # control was ambiguous (and looked like a stray skull in some themes).
        self.button_play.set_child(None)
        self.button_play.set_label(_("Stop") if is_running else _("Play"))

    def selected(self, carrousel_games=None):
        if hasattr(self, "workspace_stack"):
            if self.workspace_stack.get_visible_child_name() == "details":
                return self.details_page.game
            if self.workspace_stack.get_visible_child_name() in ("home", "sessions", "collections", "storage", "statistics", "import", "settings", "runners", "backups", "restore", "diagnostics", "logs", "metadata", "bulk-edit"):
                return None
        if self.carrousel_active():
            games = carrousel_games if carrousel_games is not None else self.carrousel_visible_games()
            if not games:
                return None
            return games[getattr(self, "carrousel_index", 0) % len(games)]

        selected_items = self.flowbox.get_selected_children()
        if not selected_items:
            return None
        return getattr(selected_items[0], 'game', None)

    def selected_games(self):
        """Return all selected games, including multi-selection in the flowbox."""
        if self.carrousel_active():
            game = self.selected(carrousel_games=None)
            return [game] if game else []
        return [getattr(child, "game", None)
                for child in self.flowbox.get_selected_children()
                if getattr(child, "game", None) is not None]

    def banner_overlay_enabled(self):
        return self.interface_mode in ("Covers", "Carrousel") and self.banner_enabled

    def on_scale_factor_changed(self, window, pspec):
        self.lazy_images.reset()
        self.render_carrousel()

    def carrousel_active(self):
        return self.interface_mode == "Carrousel"

    def grid_position_valign(self):
        position = self.grid_position
        if position.startswith("Top"):
            return Gtk.Align.START
        if position.startswith("Bottom"):
            return Gtk.Align.END
        return Gtk.Align.CENTER

    def grid_position_halign(self):
        position = self.grid_position
        if position.endswith("Left"):
            return Gtk.Align.START
        if position.endswith("Right"):
            return Gtk.Align.END
        return Gtk.Align.CENTER

    def wrap_content_with_position(self, content_widget, overview_panel):
        grid_valign = self.grid_position_valign()

        content_group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content_group.set_hexpand(True)
        if overview_panel is not None:
            content_group.append(overview_panel)
        content_group.append(content_widget)

        position_wrapper = Gtk.CenterBox(orientation=Gtk.Orientation.VERTICAL)
        position_wrapper.set_hexpand(True)
        position_wrapper.set_vexpand(True)
        if grid_valign == Gtk.Align.START:
            position_wrapper.set_start_widget(content_group)
        elif grid_valign == Gtk.Align.END:
            position_wrapper.set_end_widget(content_group)
        else:
            position_wrapper.set_center_widget(content_group)

        return position_wrapper

    def get_named_rgb(self, name, fallback=(30, 30, 34)):
        found, rgba = self.get_style_context().lookup_color(name)
        if not found:
            return fallback
        return (int(rgba.red * 255), int(rgba.green * 255), int(rgba.blue * 255))

    def parse_rgb(self, color):
        rgba = Gdk.RGBA()
        rgba.parse(color)
        return (int(rgba.red * 255), int(rgba.green * 255), int(rgba.blue * 255))

    def fade_rgb(self, rgb):
        window_rgb = self.get_named_rgb("theme_bg_color")
        return tuple(int(w * 0.7 + c * 0.3) for w, c in zip(window_rgb, rgb))

    def dominant_color_source(self, game):
        if self.interface_mode in ("Covers", "Carrousel"):
            return f"{COVERS_DIR}/{game.gameid}.png"
        return f"{ICONS_DIR}/{game.gameid}.png"

    def get_background_rgb(self):
        if self.background_mode == "custom":
            return self.parse_rgb(self.background_color)
        return self.get_accent_rgb()

    def get_accent_rgb(self):
        if self.theme_engine == "adwaita":
            if self.accent_color and self.accent_color != "system":
                return self.parse_rgb(self.accent_color)
            return self.get_named_rgb("accent_bg_color")

        if self.theme_engine == "system":
            system_accent = get_system_accent_rgb()
            if system_accent:
                return system_accent

        return self.get_named_rgb("theme_selected_bg_color")

    def get_overview_rgb(self):
        mode = self.overview_color_mode

        if mode == 'default':
            return self.get_named_rgb("theme_text_color", fallback=(255, 255, 255))

        if mode == 'custom':
            return self.parse_rgb(self.overview_color)

        if mode != 'dominant_color':
            return self.get_accent_rgb()

        game = self.selected()
        if not game:
            return self.get_accent_rgb()

        color_source = self.dominant_color_source(game)
        if not os.path.isfile(color_source):
            return self.get_accent_rgb()

        return self.dominant_rgb(color_source)

    def dominant_rgb(self, color_source):
        h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in get_dominant_color(color_source)))
        if sum(self.get_named_rgb("theme_fg_color")) > 382:
            l += (1 - l) * 0.4
        else:
            l *= 0.6
        return tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, l, s))

    def update_widget_color_css(self):
        if self.widget_color_mode == "accent":
            r, g, b = self.get_accent_rgb()
            color = f"mix(@theme_bg_color, rgb({r}, {g}, {b}), 0.4)"
        elif self.widget_color_mode == "solid":
            color = "@theme_bg_color"
        else:
            add_css_once("widget_color", "")
            return
        controls = "window.main-window windowcontrols.main-window-controls > button"
        if self.theme_engine == "adwaita":
            controls += " > image"
        add_css_once(
            "widget_color",
            f"""
            entry.flowbox-entry:not(:selected):not(.carrousel-current) .game,
            window.main-window .main-control:not(.flashing),
            {controls},
            window.main-window > headerbar,
            window.main-window scale slider,
            popover.widget-color-popover > contents,
            popover.widget-color-popover > arrow {{
                background: {color};
            }}
            window.main-window .main-control:hover:not(.flashing),
            {controls.replace("> button", "> button:hover")} {{
                background-image: linear-gradient(alpha(currentColor, 0.07), alpha(currentColor, 0.07));
            }}
            window.main-window .main-control:active:not(.flashing),
            {controls.replace("> button", "> button:active")} {{
                background-image: linear-gradient(alpha(currentColor, 0.15), alpha(currentColor, 0.15));
            }}
            """,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )

    def update_accent_background_css(self):
        fade_r, fade_g, fade_b = self.fade_rgb(self.get_background_rgb())

        add_css_once(
            "accent_background",
            f".accent-background {{ background-color: rgb({fade_r}, {fade_g}, {fade_b}); }}",
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )

    def update_placeholder_accent_css(self):
        r, g, b = self.placeholder_rgb = self.get_accent_rgb()

        add_css_once(
            "placeholder_accent",
            f"""
            .cover-placeholder,
            .banner-placeholder,
            .cover-empty {{
                background-color: rgba({r}, {g}, {b}, 0.4);
            }}
            """,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )

    def refresh_placeholder_covers(self):
        for child in widget_children(self.flowbox):
            game = child.game
            if not os.path.isfile(game.cover):
                self.update_game_visual(child)

        for slot in getattr(self, 'carrousel_slots', []):
            game = getattr(slot['box'], 'game', None)
            if game and not os.path.isfile(game.cover):
                self.set_carrousel_slot_content(slot, game)

    def apply_popover_background_mode(self, popover, game=None):
        if self.widget_color_mode != "default":
            popover.add_css_class("widget-color-popover")
            return

        if self.theme_engine != "adwaita":
            return

        if self.background_mode == "accent":
            popover.add_css_class("popover-accent-background")
            return

        if self.background_mode == "custom":
            rgb = self.get_background_rgb()
        elif self.background_mode == "dominant_color":
            game = game or self.selected()
            if not game:
                return

            color_source = self.dominant_color_source(game)
            if not os.path.isfile(color_source):
                return

            rgb = self.dominant_rgb(color_source)
        else:
            return

        fade_r, fade_g, fade_b = self.fade_rgb(rgb)

        add_css_once(
            "popover_dominant",
            f"""
            popover.popover-dominant-background contents,
            popover.popover-dominant-background arrow {{
                background-color: rgb({fade_r}, {fade_g}, {fade_b});
            }}
            """,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )
        popover.add_css_class("popover-dominant-background")

    def build_background_container(self, content_widget):
        base_mode = self.background_mode
        show_banner = self.banner_overlay_enabled()

        self._bg_content_widget = content_widget
        self._bg_no_overlay_widget = None
        self._bg_base_box = None
        content_widget.remove_css_class("accent-background")

        if not show_banner and base_mode != "dominant_color":
            if base_mode in ("accent", "custom"):
                content_widget.add_css_class("accent-background")
                self.update_accent_background_css()
            self._bg_no_overlay_widget = content_widget
            return content_widget

        overlay = Gtk.Overlay()

        base_box = Gtk.Box()
        base_box.add_css_class("background")
        base_box.set_hexpand(True)
        base_box.set_vexpand(True)
        if base_mode in ("accent", "custom"):
            base_box.add_css_class("accent-background")
            self.update_accent_background_css()
        overlay.set_child(base_box)
        self._bg_base_box = base_box

        self.stack_banner = Gtk.Stack()
        self.stack_banner.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack_banner.set_transition_duration(150)
        self.stack_banner.set_hexpand(True)
        self.stack_banner.set_vexpand(True)

        self._banner_pages = []

        for i in range(2):
            page = Gtk.Overlay()

            banner_picture = None
            if show_banner:
                banner_image_box = self.add_banner_box(page, f"banner-bg-image-{i}")
                banner_picture = Gtk.Picture()
                banner_picture.set_content_fit(Gtk.ContentFit.FILL)
                banner_picture.set_can_shrink(True)
                banner_picture.set_hexpand(True)
                banner_image_box.append(banner_picture)

            page.banner_picture = banner_picture
            self._banner_pages.append(page)
            self.stack_banner.add_named(page, f"banner-{i}")

        self._banner_page_index = 0
        self.stack_banner.set_visible_child(self._banner_pages[0])

        color_box = Gtk.Box()
        color_box.set_hexpand(True)
        color_box.set_vexpand(True)
        color_box.set_can_target(False)
        color_box.add_css_class("banner-bg-color")
        self._banner_color_provider = Gtk.CssProvider()
        color_box.get_style_context().add_provider(self._banner_color_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        overlay.add_overlay(color_box)
        overlay.set_measure_overlay(color_box, False)

        overlay.add_overlay(self.stack_banner)
        overlay.set_measure_overlay(self.stack_banner, False)

        self._banner_fade_provider = None
        if show_banner:
            banner_fade_box = self.add_banner_box(overlay, "banner-bg-fade")
            banner_fade_box.set_can_target(False)
            self._banner_fade_provider = Gtk.CssProvider()
            banner_fade_box.get_style_context().add_provider(self._banner_fade_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

        overlay.add_overlay(content_widget)
        overlay.set_measure_overlay(content_widget, True)
        return overlay

    def add_banner_layers(self, overlay, image_class, fade_class):
        image_box = self.add_banner_box(overlay, image_class)
        fade_box = self.add_banner_box(overlay, fade_class)
        fade_box.set_can_target(False)
        return image_box, fade_box

    def add_banner_box(self, overlay, css_class):
        box = Gtk.Box()
        box.set_hexpand(True)
        box.set_vexpand(False)
        box.set_halign(Gtk.Align.FILL)
        box.set_valign(Gtk.Align.START)
        box.add_css_class(css_class)
        overlay.add_overlay(box)
        overlay.set_measure_overlay(box, False)

        keep_banner_ratio(overlay, box)
        return box

    def wrap_with_static_banner(self, content_widget, banner_path):
        overlay = Gtk.Overlay()
        overlay.set_hexpand(True)
        overlay.set_vexpand(True)

        base_box = self.setup_launcher_base_box()
        overlay.set_child(base_box)

        banner_image_box, banner_fade_box = self.add_banner_layers(overlay, "launcher-screen-banner-image", "launcher-screen-banner-fade")

        banner_picture = Gtk.Picture()
        banner_picture.set_content_fit(Gtk.ContentFit.FILL)
        banner_picture.set_can_shrink(True)
        banner_picture.set_hexpand(True)
        try:
            banner_picture.set_paintable(load_full_texture(banner_path))
        except GLib.Error:
            pass
        banner_image_box.append(banner_picture)

        overlay.add_overlay(content_widget)
        overlay.set_measure_overlay(content_widget, True)

        fade_provider = Gtk.CssProvider()
        banner_fade_box.get_style_context().add_provider(fade_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

        self.launcher_banner_fade_provider = fade_provider
        self.update_launcher_banner_css()

        return overlay

    def wrap_launcher_no_banner(self, content_widget):
        base_box = self.setup_launcher_base_box(content_widget)

        self.launcher_banner_fade_provider = None
        self.update_launcher_banner_css()

        return base_box

    def setup_launcher_base_box(self, existing_box=None):
        base_box = existing_box if existing_box is not None else Gtk.Box()
        base_box.set_hexpand(True)
        base_box.set_vexpand(True)
        base_box.add_css_class("launcher-screen-base")

        base_provider = Gtk.CssProvider()
        base_box.get_style_context().add_provider(base_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

        self.launcher_banner_base_provider = base_provider
        return base_box

    def update_launcher_banner_css(self):
        base_provider = getattr(self, 'launcher_banner_base_provider', None)
        if base_provider is None:
            return

        base_mode = self.background_mode
        fade_rgb = self.get_named_rgb("theme_bg_color")

        if base_mode == "dominant_color":
            dominant = getattr(self, 'launcher_banner_dominant_rgb', None)
            if dominant is None and self.interface_mode in ("Covers", "Carrousel"):
                color_source = f"{COVERS_DIR}/cover_temp.png"
                if os.path.isfile(color_source):
                    dominant = self.dominant_rgb(color_source)
                    self.launcher_banner_dominant_rgb = dominant

            if dominant:
                fade_rgb = self.fade_rgb(dominant)
        elif base_mode in ("accent", "custom"):
            fade_rgb = self.fade_rgb(self.get_background_rgb())

        fade_r, fade_g, fade_b = fade_rgb

        base_css = f"""
        .launcher-screen-base {{
            background-color: rgb({fade_r}, {fade_g}, {fade_b});
        }}
        """
        self.load_css_if_changed(base_provider, base_css)

        if self.launcher_banner_fade_provider is not None:
            self.load_css_if_changed(self.launcher_banner_fade_provider, self.banner_fade_css("launcher-screen-banner-fade", fade_rgb))

    def banner_fade_rgb(self, game):
        if self.background_mode == "dominant_color":
            color_source = self.dominant_color_source(game)
            if os.path.isfile(color_source):
                return self.fade_rgb(self.dominant_rgb(color_source))
        elif self.background_mode in ("accent", "custom"):
            return self.fade_rgb(self.get_background_rgb())
        return self.get_named_rgb("theme_bg_color")

    def banner_fade_css(self, css_class, rgb):
        r, g, b = rgb
        return f"""
        .{css_class} {{
            color: rgb({r}, {g}, {b});
            background-image: linear-gradient(to bottom, alpha(currentColor, 0) 0%, currentColor 100%);
            background-repeat: no-repeat;
            background-position: center;
            background-size: 100% 100%;
            transform: scaleY(1.015);
        }}
        """

    def apply_background_mode_live(self, new_mode):
        show_banner = self.banner_overlay_enabled()
        old_had_overlay = self.background_mode == "dominant_color" or show_banner
        new_had_overlay = new_mode == "dominant_color" or show_banner

        old_mode = self.background_mode
        self.background_mode = new_mode

        if old_had_overlay != new_had_overlay:
            return self.rebuild_background_container()

        widget = self._bg_no_overlay_widget if not old_had_overlay else self._bg_base_box
        if widget is not None:
            if old_mode in ("accent", "custom"):
                widget.remove_css_class("accent-background")
            if new_mode in ("accent", "custom"):
                widget.add_css_class("accent-background")
                self.update_accent_background_css()

        self.update_launcher_banner_css()

        if old_had_overlay:
            self.update_background()

        return True

    def rebuild_background_container(self):
        content_widget = getattr(self, '_bg_content_widget', None)
        wrapper = self.main_hbox if self.interface_mode != "List" else getattr(self, 'list_hbox', None)
        if content_widget is None or wrapper is None:
            return False

        for child in widget_children(wrapper):
            wrapper.remove(child)

        content_parent = content_widget.get_parent()
        if content_parent is not None:
            if isinstance(content_parent, Gtk.Overlay):
                content_parent.remove_overlay(content_widget)
            else:
                content_parent.remove(content_widget)

        wrapper.append(self.sidebar)
        content_widget.set_hexpand(True)
        wrapper.append(self.build_background_container(content_widget))

        if self.banner_overlay_enabled() or self.background_mode == "dominant_color":
            self.apply_background_update_now()

        return True

    def apply_background_update_now(self):
        self.update_launcher_banner_css()
        self.update_background()
        self.update_overview_panel()

    def schedule_background_update(self):
        self.update_launcher_banner_css()
        self.update_overview_panel()

        if getattr(self, 'stack_banner', None) is None:
            return

        if getattr(self, '_banner_update_source', None):
            GLib.source_remove(self._banner_update_source)

        def fire():
            self._banner_update_source = None
            self.update_background()
            return False

        self._banner_update_source = GLib.timeout_add(120, fire)

    def queue_background_sync(self):
        self._background_dirty = True
        if self._background_delay_source is None:
            self._background_delay_source = GLib.timeout_add(115, self.flush_queued_background_sync)

    def flush_queued_background_sync(self):
        self._background_delay_source = None
        self.sync_background()
        return False

    def sync_background(self, force=False):
        if not self._background_dirty:
            return
        now = GLib.get_monotonic_time()
        remaining = 150000 - (now - self._background_time)
        if remaining > 0 and not force:
            if self._background_source is None:
                self._background_source = GLib.timeout_add(remaining // 1000 + 1, self.flush_background_sync)
            return
        if self._background_source is not None:
            GLib.source_remove(self._background_source)
            self._background_source = None
        self._background_dirty = False
        self._background_time = now
        self.apply_background_update_now()

    def flush_background_sync(self):
        self._background_source = None
        self.sync_background(True)
        return False

    def load_css_if_changed(self, provider, css):
        if getattr(provider, "loaded_css", None) == css:
            return
        provider.loaded_css = css
        provider.load_from_data(css.encode("utf-8"))

    def update_background(self):
        stack_banner = getattr(self, 'stack_banner', None)
        base_mode = self.background_mode
        show_banner = self.banner_overlay_enabled()
        if stack_banner is None or (not show_banner and base_mode != "dominant_color"):
            return

        def apply():
            game = self.selected()
            color_css = ""
            fade_css = ""
            banner_path = None

            next_index = 1 - self._banner_page_index
            page = self._banner_pages[next_index]

            if game:
                if base_mode == "dominant_color":
                    color_source = self.dominant_color_source(game)
                    if os.path.isfile(color_source):
                        r, g, b = self.dominant_rgb(color_source)
                        color_css = f"background-color: rgba({r}, {g}, {b}, 0.3);"

                if show_banner and page.banner_picture is not None:
                    fade_css = self.banner_fade_css("banner-bg-fade", self.banner_fade_rgb(game))
                    candidate = f"{BANNERS_DIR}/{game.gameid}.png"
                    if os.path.isfile(candidate):
                        banner_path = candidate

            self._banner_request = getattr(self, '_banner_request', 0) + 1
            request = self._banner_request

            def show(texture):
                if request != self._banner_request:
                    return False
                if page.banner_picture is not None:
                    page.banner_picture.set_paintable(texture)
                self.load_css_if_changed(
                    self._banner_color_provider,
                    f".banner-bg-color {{ transition: background-color 150ms; {color_css} }}",
                )
                if self._banner_fade_provider is not None:
                    transition = ""
                    if getattr(self._banner_fade_provider, "loaded_css", None) is not None:
                        transition = ".banner-bg-fade { transition: color 150ms; }"
                    self.load_css_if_changed(self._banner_fade_provider, fade_css + transition)
                stack_banner.set_visible_child(page)
                self._banner_page_index = next_index
                return False

            if banner_path is None:
                return show(None)

            def load():
                if request != self._banner_request:
                    return
                try:
                    texture = load_full_texture(banner_path)
                except GLib.Error:
                    texture = None
                GLib.idle_add(show, texture)

            _banner_executor.submit(load)
            return False

        GLib.idle_add(apply)

    def check_running(self):
        changed = False

        try:
            running_mtime = os.stat(RUNNING_GAMES).st_mtime_ns
        except OSError:
            running_mtime = None
        if running_mtime != getattr(self, '_running_file_mtime', 0) or not hasattr(self, '_running_file'):
            self._running_file_mtime = running_mtime
            self._running_file = load_json_file(RUNNING_GAMES, {})
        running_file = self._running_file
        for gameid, pid in running_file.items():
            if gameid not in self.running:
                self.running[gameid] = pid
                changed = True

        for gameid, pid in list(self.running.items()):
            proc = self.processes.get(gameid)
            if proc is not None:
                if proc.poll() is not None:
                    self.on_exit(proc.pid, proc.returncode, gameid)
                    changed = True
                continue

            if isinstance(pid, dict):
                pid = next(iter(pid.values()))

            if gameid not in running_file:
                self.on_exit(pid, None, gameid)
                changed = True
                continue

            try:
                gone = os.waitpid(pid, os.WNOHANG)[0] == pid
            except ChildProcessError:
                gone = False

            if not gone and not IS_FLATPAK:
                try:
                    os.kill(pid, 0)
                except OSError:
                    gone = True

            if gone:
                self.on_exit(pid, None, gameid)
                changed = True

        if changed:
            self.save_running()

        if self.running or changed:
            self.update_icon()

        if (self.running or changed) and self.selected():
            self.update_overview_panel()

        return True

    def save_running(self):
        previous = self._running_saved_snapshot
        current = self.running.copy()
        def merge(data):
            for gameid, pid in current.items():
                if previous.get(gameid) != pid:
                    data[gameid] = pid
            for gameid, pid in previous.items():
                if gameid not in current and data.get(gameid) == pid:
                    data.pop(gameid, None)
        update_json_file(RUNNING_GAMES, dict, merge)
        self._running_saved_snapshot = current

    def tray_daemon_running(self):
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = connection.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", (TRAY_BUS_NAME,)),
            GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, -1, None,
        )
        return connection, result.unpack()[0]

    def call_tray_daemon(self, method, params=None, connection=None):
        try:
            connection = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
            connection.call_sync(
                TRAY_BUS_NAME, TRAY_OBJECT_PATH, TRAY_INTERFACE, method,
                params, None, Gio.DBusCallFlags.NONE, -1, None,
            )
        except GLib.Error:
            pass

    def notify_tray_menu_changed(self):
        if self.system_tray:
            self.call_tray_daemon("RefreshMenu")

    def ensure_tray_daemon(self, force_restart=False):
        connection, running = self.tray_daemon_running()

        if not self.system_tray:
            if running:
                self.call_tray_daemon("Shutdown", connection=connection)
                return False
            return False

        if running and force_restart:
            self.call_tray_daemon("Restart", GLib.Variant("(b)", (True,)), connection)
            return False

        if not running:
            tray_only_spawn(["faugus.tray_only", "--hide"])

    def save_interface_settings(self):
        config = ConfigManager()

        if self.startup_window_size == "Remember":
            config.set_value("width", self.get_width())
            config.set_value("height", self.get_height())

        if self.cover_size:
            config.set_value("cover-size", self.cover_size)

        if hasattr(self, 'current_sort_id'):
            config.set_value("sort", self.current_sort_id)

        if hasattr(self, 'current_category'):
            cat = self.current_category
            if cat == _("All") or cat is None:
                cat_id = "all"
            elif cat == _("Uncategorized"):
                cat_id = "uncategorized"
            else:
                cat_id = cat
            config.set_value("category", cat_id)

        config.save_config()

    def on_close(self, *args):
        if self.defer_settings_navigation(self.close):
            return True
        self.save_interface_settings()

        if self.system_tray:
            self.set_visible(False)
            self.on_quit()
            return True

        self.on_quit()
        return False

    def on_quit(self, *_):
        if self.defer_settings_navigation(self.on_quit):
            return
        runner_page = getattr(self, "runner_page", None)
        if runner_page is not None:
            runner_page.closed_event.set()
        app = self.get_application()
        if app:
            app.quit()
        timer = threading.Timer(2.0, lambda: os._exit(0))
        timer.daemon = True
        timer.start()

    def _focus_flowbox_child(self, child):
        focus_flowbox_child(self.flowbox, child)

    def first_visible_child(self):
        return next((c for c in widget_children(self.flowbox) if c.get_child_visible()), None)

    def select_first_visible_child(self):
        self.flowbox.unselect_all()
        child = self.first_visible_child()
        if child is not None:
            self.flowbox.select_child(child)

    def select_first_child(self):
        if self.carrousel_active():
            self.carrousel_index = 0
            self.render_carrousel()
            if hasattr(self, 'carrousel_fixed'):
                self.carrousel_fixed.grab_focus()
            return

        child = self.first_visible_child()
        if child is not None:
            self._focus_flowbox_child(child)

    def select_first_child_when_ready(self):
        if self.carrousel_active():
            self.carrousel_index = 0
            self.render_carrousel()
            return

        attempts = {"n": 0}

        def try_select():
            attempts["n"] += 1

            child = self.first_visible_child()
            if child is not None:
                self._focus_flowbox_child(child)
                return False

            return attempts["n"] < 100

        GLib.timeout_add(50, try_select)

    def select_game_by_title(self, title):
        if self.carrousel_active():
            games = self.carrousel_visible_games()
            for i, g in enumerate(games):
                if g.title == title:
                    self.carrousel_index = i
                    self.render_carrousel()

                    def grab_carrousel_focus():
                        if hasattr(self, 'carrousel_fixed'):
                            self.carrousel_fixed.grab_focus()
                        return False

                    GLib.idle_add(grab_carrousel_focus)
                    return
            return

        attempts = {"n": 0}

        def do_select():
            attempts["n"] += 1

            for child in widget_children(self.flowbox):
                if child.get_child_visible() and child.game.title == title:
                    self._focus_flowbox_child(child)
                    return False

            return attempts["n"] < 100

        GLib.timeout_add(50, do_select)

    def find_flowbox_child_for_game(self, game):
        for child in widget_children(self.flowbox):
            if child.game is game:
                return child
        return None

    def on_flowbox_keyval_tracker(self, controller, keyval, keycode, state):
        self._last_flowbox_keyval = keyval
        if self.interface_mode == "List" and keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            return True
        return False

    def on_flowbox_keynav_failed(self, flowbox, direction):
        if self._last_flowbox_keyval == Gdk.KEY_Up:
            focus_top_bar(self)
            return True
        if self._last_flowbox_keyval != Gdk.KEY_Down:
            return True
        selected = flowbox.get_selected_children()
        focus_bottom_bar_by_column(self, selected[0] if selected else None)
        return True

    def setup_interface(self, is_big=False):
        # Every interface mode uses a real, resizable application window.  The
        # old List-mode natural-size window could be as small as ~950x610 and
        # made the launcher look like a detached panel on larger desktops.
        if not getattr(self, "_rebuilding_interface", False):
            self.set_default_size(1280, 720)
            self.set_resizable(True)
            if self.startup_window_size == "Remember":
                self.set_default_size(self.window_width, self.window_height)

        self.stack_main = Gtk.Stack()
        self.stack_main.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack_main.set_transition_duration(200)

        def create_button(icon_name, callback, tooltip=None, label=None):
            btn = Gtk.Button()
            btn.add_css_class("flash-btn")
            btn.add_css_class("main-control")

            def trigger_flash(widget):
                widget.add_css_class("flashing")

                def remove_flash():
                    widget.remove_css_class("flashing")
                    return False

                GLib.timeout_add(50, remove_flash)

            btn.connect("clicked", trigger_flash)
            btn.connect("clicked", callback)

            if label:
                btn.set_size_request(-1, 38)
                btn.set_label(label)
            else:
                btn.set_size_request(38, 38)
                btn.set_child(new_icon_image(f"{icon_name}.svg"))
            if tooltip:
                btn.set_tooltip_text(tooltip)
            return btn

        self.button_add = create_button(
            "faugus-add-symbolic", self.on_button_add_clicked, _("Add a game"), _("Add game")
        )
        self.button_bulk_edit = Gtk.Button(label=_("Edit selected"))
        self.button_bulk_edit.add_css_class("main-control")
        self.button_bulk_edit.set_tooltip_text(_("Edit selected games"))
        self.button_bulk_edit.connect("clicked", self.on_button_bulk_edit_clicked)
        self.button_import = create_button(
            "faugus-import-symbolic", self.on_button_import_clicked, _("Import libraries"), _("Import")
        )
        self.button_statistics = create_button(
            "faugus-statistics-symbolic", self.on_button_statistics_clicked, _("Open play statistics"), _("Statistics")
        )
        self.button_storage = create_button(
            "faugus-storage-symbolic", self.on_button_storage_clicked, _("Inspect storage usage"), _("Storage")
        )
        self.button_session_center = create_button(
            "faugus-session-symbolic",
            self.on_button_session_center_clicked,
            _("Active sessions"),
            _("Sessions"),
        )
        self.button_settings = create_button(
            "faugus-settings-symbolic", self.on_button_settings_clicked, _("Open launcher settings"), _("Settings")
        )
        self.button_kill = create_button(
            "faugus-kill-symbolic", self.on_button_kill_clicked,
            _("Stop all running games"), _("Stop all"),
        )
        self.button_play = create_button(
            "faugus-play-symbolic", self.on_button_play_clicked, _("Launch selected game"), _("Play")
        )
        self.button_add.add_css_class("suggested-action")
        self.button_play.add_css_class("suggested-action")
        self.button_kill.add_css_class("destructive-action")
        for button, action in (
            (self.button_add, "add-game"),
            (self.button_import, "import-library"),
            (self.button_statistics, "statistics"),
            (self.button_storage, "storage"),
            (self.button_session_center, "session-history"),
            (self.button_settings, "settings"),
            (self.button_play, "play"),
        ):
            apply_control_help(button, action)
        self.play_icon = "faugus-play-symbolic"

        self.entry_search = Gtk.Entry()
        self.entry_search.add_css_class("main-control")
        self.entry_search.set_placeholder_text(_("Search your library…"))
        self.entry_search.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.entry_search.set_tooltip_text(
            _("Search titles, tags, runners, and smart filters (Ctrl+F). Press Ctrl+K for actions.")
        )
        self.entry_search.connect("changed", self.on_search_changed)
        self.entry_search.connect("activate", self.on_search_activate)
        self.entry_search.set_size_request(260, 38)
        self.entry_search.set_hexpand(True)

        # Smart destinations live in the sidebar; filters only refine them.
        self.button_view = Gtk.MenuButton(label=_("Filters"))
        self.button_view.add_css_class("main-control")
        self.button_view.set_tooltip_text(_("Refine the library by play or installation status"))
        view_popover = Gtk.Popover()
        view_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for edge in ("top", "bottom", "start", "end"):
            getattr(view_box, "set_margin_" + edge)(8)
        self.filter_buttons = {}
        for fid, label, query in (
            ("backlog", _("Never played"), "is:never-played"),
            ("imported", _("Imported games"), "is:imported"),
            ("missing", _("Missing files"), "is:missing"),
        ):
            button = Gtk.CheckButton(label=label)
            button.connect("toggled", lambda b, key=fid, q=query: self.set_context_filter(key, q, b.get_active()))
            self.filter_buttons[fid] = button
            view_box.append(button)
        clear_filters = Gtk.Button(label=_("Clear filters"))
        clear_filters.connect("clicked", lambda *_: [b.set_active(False) for b in self.filter_buttons.values()])
        view_box.append(clear_filters)
        view_popover.set_child(view_box)
        self.button_view.set_popover(view_popover)
        self.context_filters = {}
        self.navigation_query = ""
        self.navigation_id = "all"
        self.custom_collections = load_collections(COLLECTIONS_FILE)
        # Retained as a keyboard-navigation alias for older control bindings.
        self.button_more = self.button_view

        search_key_controller = Gtk.EventControllerKey()
        search_key_controller.connect("key-pressed", self.on_search_entry_key)
        self.entry_search.get_delegate().add_controller(search_key_controller)

        self.sort_map = {
            "alpha": _("Alphabetical"),
            "playtime": _("Playtime"),
            "lastplayed": _("Last played"),
            "custom": _("Custom")
        }

        self.current_sort_id = self.sort

        if self.current_sort_id not in self.sort_map:
            self.current_sort_id = "alpha"

        saved_category = self.category
        if saved_category == "all":
            self.current_category = _("All")
        elif saved_category == "uncategorized":
            self.current_category = _("Uncategorized")
        else:
            self.current_category = saved_category

        self.playtime_data = {}
        self.latest_games_order = {}
        self.custom_order_data = {}
        self._custom_order_snapshot = {}

        self.button_category = Gtk.Button(label=self.current_category)
        self.button_category.add_css_class("main-control")
        self.button_category.set_size_request(110, -1)
        self.button_category.set_tooltip_text(_("Filter by category"))
        self.button_category.connect("clicked", self.on_category_button_clicked)

        self.button_sort = Gtk.Button(label=self.sort_map[self.current_sort_id])
        self.button_sort.add_css_class("main-control")
        self.button_sort.set_size_request(110, -1)
        self.button_sort.set_tooltip_text(_("Change library sort order"))

        def update_sort_data():
            self.playtime_data.clear()
            self.latest_games_order.clear()
            try:
                data = load_json_file(GAMES_JSON, [])
                for item in data:
                    if isinstance(item, dict) and "gameid" in item:
                        self.playtime_data[item["gameid"]] = item.get("playtime", 0)
                        last_played = item.get("last_played")
                        if last_played:
                            try:
                                self.latest_games_order[item["gameid"]] = -datetime.fromisoformat(last_played).timestamp()
                            except ValueError:
                                pass
            except:
                pass

            self.custom_order_data.clear()
            self.custom_order_data.update(load_json_file(CUSTOM_ORDER, default={}))
            self._custom_order_snapshot = copy.deepcopy(self.custom_order_data)

        def on_sort_button_clicked(widget):
            popover = Gtk.Popover()
            popover.set_parent(widget)
            self.apply_popover_background_mode(popover)
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            vbox.set_margin_top(10)
            vbox.set_margin_bottom(10)
            vbox.set_margin_start(10)
            vbox.set_margin_end(10)

            focus_btn = None
            for s_id, s_label in self.sort_map.items():
                btn = Gtk.Button(label=s_label)
                if s_id == self.current_sort_id:
                    focus_btn = btn

                def set_sort(btn_widget, target_id=s_id, target_label=s_label):
                    self.current_sort_id = target_id
                    self.button_sort.set_label(target_label)
                    update_sort_data()
                    if self.carrousel_active():
                        self.render_carrousel()
                    else:
                        self.flowbox.invalidate_sort()
                    popover.popdown()

                btn.connect("clicked", set_sort)
                btn.set_has_frame(False)
                vbox.append(btn)

            popover.set_child(vbox)
            popover.connect("closed", lambda p: p.unparent())
            if self.gamepad_navigation:
                self.active_popover = popover
            popover.popup()

            if focus_btn:
                focus_btn.grab_focus()

        self.button_sort.connect("clicked", on_sort_button_clicked)

        adjustment = Gtk.Adjustment(value=self.cover_size, lower=50, upper=100, step_increment=10, page_increment=10, page_size=0)
        self.scale_zoom = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adjustment)
        self.scale_zoom.set_size_request(150, -1)
        self.scale_zoom.set_tooltip_text(_("Adjust cover size"))
        self.scale_zoom.set_draw_value(True)
        self.scale_zoom.set_value_pos(Gtk.PositionType.LEFT)
        self.scale_zoom.set_digits(0)
        self.scale_zoom.set_margin_end(10)

        def on_zoom_changed(widget):
            val = widget.get_value()
            snapped = round(val / 10.0) * 10.0
            if val != snapped:
                widget.set_value(snapped)
                return

            zoom_pct = int(snapped)

            if hasattr(self, '_last_zoom') and self._last_zoom == zoom_pct:
                return
            self._last_zoom = zoom_pct
            self.cover_size = zoom_pct

            self.schedule_zoom_apply()

        self.scale_zoom.connect("value-changed", on_zoom_changed)

        zoom_key_controller = Gtk.EventControllerKey()
        zoom_key_controller.connect("key-pressed", self.on_zoom_scale_key)
        self.scale_zoom.add_controller(zoom_key_controller)

        scroll_box = Gtk.ScrolledWindow()
        self.scroll_box = scroll_box
        scroll_box.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll_box.set_margin_top(10)
        scroll_box.set_margin_bottom(10)
        scroll_box.set_margin_start(10)
        scroll_box.set_margin_end(10)
        scroll_box.set_hexpand(True)

        self.auto_hide.keep_bottom_anchored(scroll_box.get_vadjustment())
        self.lazy_images.watch(scroll_box)

        self.flowbox = Gtk.FlowBox()
        self.flowbox.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self.empty_state = Gtk.Label(
            label=_("No games yet. Use Add or Import libraries to build your collection."),
            wrap=True,
        )
        self.empty_state.set_margin_top(0)
        self.empty_state.set_margin_start(24)
        self.empty_state.set_margin_end(24)
        self.empty_state.add_css_class("empty-state")
        self.empty_state_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.empty_state_card.add_css_class("empty-state-card")
        self.empty_state_card.set_halign(Gtk.Align.CENTER)
        self.empty_state_card.set_valign(Gtk.Align.CENTER)
        self.empty_icon = Gtk.Image.new_from_icon_name("applications-games-symbolic")
        self.empty_icon.set_pixel_size(28)
        self.empty_icon.set_halign(Gtk.Align.CENTER)
        self.empty_state_card.append(self.empty_icon)
        self.empty_state_card.append(self.empty_state)
        empty_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        empty_actions.set_halign(Gtk.Align.CENTER)
        empty_add = Gtk.Button(label=_("Add a game"))
        empty_add.add_css_class("suggested-action")
        empty_add.set_tooltip_text(_("Create your first Larp Launcher game entry"))
        empty_add.connect("clicked", self.on_empty_state_action)
        self.empty_primary = empty_add
        empty_import = Gtk.Button(label=_("Import libraries"))
        empty_import.set_tooltip_text(_("Scan Steam, Lutris, Heroic, or a folder for games"))
        empty_import.connect("clicked", self.on_button_import_clicked)
        empty_actions.append(empty_add)
        empty_actions.append(empty_import)
        self.empty_secondary = empty_import
        self.empty_state_card.append(empty_actions)
        self.flowbox_overlay = Gtk.Overlay()
        self.flowbox_overlay.set_child(self.flowbox)
        self.flowbox_overlay.add_overlay(self.empty_state_card)
        self.flowbox.connect("keynav-failed", self.on_flowbox_keynav_failed)
        self._last_flowbox_keyval = None
        flowbox_keyval_tracker = Gtk.EventControllerKey()
        flowbox_keyval_tracker.connect("key-pressed", self.on_flowbox_keyval_tracker)
        self.flowbox.add_controller(flowbox_keyval_tracker)
        click_release = Gtk.GestureClick()
        click_release.set_button(Gdk.BUTTON_PRIMARY)
        click_release.connect("released", self.on_item_release_event)
        self.flowbox.add_controller(click_release)

        def setup_dnd_for_widget(fb_child):
            if not isinstance(fb_child, Gtk.FlowBoxChild):
                return
            if getattr(fb_child, '_dnd_ready', False):
                return
            fb_child._dnd_ready = True

            def on_prepare(source, x, y):
                fb_child = source.get_widget()
                self._drag_source_id = fb_child.game.gameid
                self.flowbox.select_child(fb_child)
                return Gdk.ContentProvider.new_for_value(fb_child.game.gameid)

            def on_drag_begin(source, drag):
                fb_child = source.get_widget()
                self.set_drag_icon(source, fb_child.game, fb_child)

            def on_drag_end(source, drag, delete_data):
                self._drag_source_id = None
                if self.current_sort_id == "custom":
                    self._save_custom_order()

            drag_source = Gtk.DragSource()
            drag_source.set_actions(Gdk.DragAction.MOVE)
            drag_source.connect("prepare", on_prepare)
            drag_source.connect("drag-begin", on_drag_begin)
            drag_source.connect("drag-end", on_drag_end)
            fb_child.add_controller(drag_source)

            def on_drop_motion(target, x, y):
                fb_child = target.get_widget()
                if self.current_sort_id != "custom" or not getattr(self, '_drag_source_id', None):
                    return 0

                source_id = self._drag_source_id
                target_id = fb_child.game.gameid

                if source_id == target_id:
                    return Gdk.DragAction.MOVE

                ordered = sorted(
                    (child.game.gameid for child in widget_children(self.flowbox)),
                    key=lambda gid: self.custom_order_data.get(gid, 999999)
                )

                if self.move_custom_order(ordered, source_id, target_id):
                    self.flowbox.invalidate_sort()

                return Gdk.DragAction.MOVE

            drop_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop_target.connect("motion", on_drop_motion)
            drop_target.connect("drop", lambda target, value, x, y: True)
            fb_child.add_controller(drop_target)

        self.setup_dnd_for_widget = setup_dnd_for_widget

        if is_big:
            # Use the available content width instead of floating a small
            # centered cluster in a large empty viewport.
            self.flowbox.set_halign(Gtk.Align.FILL)
            self.flowbox.set_valign(Gtk.Align.CENTER)
        else:
            self.flowbox.set_halign(Gtk.Align.FILL)
            self.flowbox.set_valign(Gtk.Align.START)
            self.flowbox.set_min_children_per_line(1)
            self.flowbox.set_max_children_per_line(1)

        if self.interface_mode == "List":
            self.flowbox.set_row_spacing(5)

        def sort_games(child1, child2, user_data):
            self.lazy_images.geometry = None
            self.lazy_images.schedule(restart=False)
            g1 = child1.game
            g2 = child2.game

            if self.current_sort_id == "playtime":
                pt1 = self.playtime_data.get(g1.gameid, 0)
                pt2 = self.playtime_data.get(g2.gameid, 0)
                if pt1 != pt2:
                    return (pt1 < pt2) - (pt1 > pt2)

            elif self.current_sort_id == "lastplayed":
                idx1 = self.latest_games_order.get(g1.gameid, float('inf'))
                idx2 = self.latest_games_order.get(g2.gameid, float('inf'))
                if idx1 != idx2:
                    return (idx1 > idx2) - (idx1 < idx2)

            elif self.current_sort_id == "custom":
                idx1 = self.custom_order_data.get(g1.gameid, 999999)
                idx2 = self.custom_order_data.get(g2.gameid, 999999)
                if idx1 != idx2:
                    return (idx1 > idx2) - (idx1 < idx2)

            t1, t2 = self.catalog.title(g1).casefold(), self.catalog.title(g2).casefold()
            return (t1 > t2) - (t1 < t2)

        def filter_games(child, user_data):
            self.lazy_images.geometry = None
            self.lazy_images.schedule(restart=False)
            return self.game_matches_filter(child.game, self.entry_search.get_text().lower())

        self.flowbox.set_sort_func(sort_games, None)
        self.flowbox.set_filter_func(filter_games, None)
        scroll_box.set_child(self.flowbox_overlay)
        self.smooth_scroll = SmoothScroll(self, scroll_box, self.flowbox)

        bottom_bar_key_controller = Gtk.EventControllerKey()
        bottom_bar_key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        bottom_bar_key_controller.connect("key-pressed", self.on_bottom_bar_key)

        self.build_library_header()
        self.build_quick_filter_bar()
        self.sidebar = self.build_sidebar()

        # Both compact and cover views share one workspace hierarchy. Only
        # the library representation changes, so toolbar and sidebar never jump.
        self.main_hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.list_hbox = self.main_hbox
        self.stack_main.add_child(self.main_hbox)
        self.right_vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.right_vbox.set_hexpand(True)
        self.right_vbox.set_vexpand(True)
        self.right_vbox.add_css_class("content-shell")
        self.box_top = self.right_vbox
        self.main_hbox.append(self.sidebar)
        self.workspace_stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.workspace_stack.set_hhomogeneous(False)
        self.workspace_stack.set_vhomogeneous(False)
        self.workspace_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.workspace_stack.set_transition_duration(140)
        def style_workspace_page(stack, _property):
            page = stack.get_visible_child()
            if page is not None and page is not self.right_vbox:
                page.add_css_class("workspace-page")
        self.workspace_stack.connect("notify::visible-child", style_workspace_page)
        self.workspace_stack.add_named(self.right_vbox, "library")
        background = self.build_background_container(self.workspace_stack)
        background.set_hexpand(True)
        self.main_hbox.append(background)
        self.bottom_bar = self.build_global_toolbar()
        self.bottom_bar.add_controller(bottom_bar_key_controller)
        self.bottom_bar_wrapper = self.bottom_bar
        self.box_bottom = self.bottom_bar
        self.arrange_main_content()
        if getattr(self, "_columns_tick", None) is None:
            self._columns_tick = self.add_tick_callback(self.sync_library_columns)

        update_sort_data()

        warmup_child = Gtk.FlowBoxChild()
        warmup_child.set_css_name("entry")
        del warmup_child

        self.load_games()

        if self.titlebar_hidden():
            self.set_titlebar(Gtk.Box(visible=False))
            if is_big:
                overlay = Gtk.Overlay()
                overlay.set_child(self.stack_main)
                box_controls = Gtk.Box()
                box_controls.set_margin_top(10)
                box_controls.set_margin_start(10)
                box_controls.set_margin_end(10)
                for side in (Gtk.PackType.START, Gtk.PackType.END):
                    controls = self.build_window_controls(side)
                    controls.set_hexpand(True)
                    box_controls.append(controls)
                handle = Gtk.WindowHandle(child=box_controls)
                handle.set_valign(Gtk.Align.START)
                overlay.add_overlay(handle)
                root = overlay
            else:
                root = self.stack_main
        else:
            root = self.stack_main

        root.add_css_class("power-menu-content")
        self.power_overlay = Gtk.Overlay()
        self.power_overlay.add_css_class("power-menu-root")
        self.power_overlay.set_child(root)
        self.power_overlay.add_overlay(self.build_power_menu())
        self.set_child(self.power_overlay)

        def on_first_map(*args):
            self.disconnect_by_func(on_first_map)
            surface = self.get_surface()

            if not self._startup_window_state_applied:
                self._startup_window_state_applied = True
                # Apply fullscreen/maximized after the surface is mapped.  Some
                # compositors ignore these requests when made during __init__.
                GLib.idle_add(self.apply_startup_window_state)

            attempts = {"n": 0}

            def grab_initial_focus():
                attempts["n"] += 1

                if isinstance(surface, Gdk.Toplevel):
                    surface.focus(Gdk.CURRENT_TIME)

                self.select_first_child()

                if self.carrousel_active():
                    return False

                target = self.first_visible_child()
                matched = target is not None and self.get_focus() is target

                if matched and attempts["n"] >= 3:
                    return False
                if attempts["n"] >= 20:
                    return False
                return True

            GLib.timeout_add(100, grab_initial_focus)

        if not getattr(self, "_startup_map_hook_installed", False):
            self._startup_map_hook_installed = True
            self.connect("map", on_first_map)
        if not getattr(self, "_main_key_controller_installed", False):
            self._main_key_controller_installed = True
            key_controller = Gtk.EventControllerKey()
            key_controller.connect("key-pressed", self.on_key_press_event)
            self.add_controller(key_controller)

    def _wire_flowbox_runtime(self):
        """Attach behavior that must survive an in-place interface rebuild."""
        right_click = Gtk.GestureClick()
        right_click.set_button(Gdk.BUTTON_SECONDARY)

        def on_right_click(gesture, n_press, x, y):
            item = self.flowbox.get_child_at_pos(int(x), int(y))
            self.on_item_right_click(item, x, y)

        right_click.connect("released", on_right_click)
        self.flowbox.add_controller(right_click)

        def on_selected_children_changed(*_):
            GLib.idle_add(self.update_icon)
            GLib.idle_add(self.queue_background_sync)

        self.flowbox.connect("selected-children-changed", on_selected_children_changed)
        self.flowbox.connect("selected-children-changed", lambda *_: self.button_bulk_edit.set_visible(len(self.flowbox.get_selected_children()) > 1))

    def rebuild_interface_mode(self):
        """Rebuild only the central widget tree when the view mode changes.

        GTK keeps the window and its surface alive, so changing List/Grid/Covers/
        Carrousel is a seamless view transition instead of an application restart.
        """
        if getattr(self, "_rebuilding_interface", False):
            return

        search_text = self.entry_search.get_text()
        nav_id = getattr(self, "navigation_id", "all")
        nav_query = getattr(self, "navigation_query", "")
        filters = dict(getattr(self, "context_filters", {}))
        sort_id = self.current_sort_id
        current = self.__dict__.pop("_view_selected_game", None) or self.selected()
        category = self.current_category
        old_stack = getattr(self, "workspace_stack", None)
        visible_page = old_stack.get_visible_child_name() if old_stack else "library"
        selected_sidebar = next((label for label, button in self.sidebar_buttons.items()
                                 if button.has_css_class("selected")), None)
        retained_pages = []
        if old_stack:
            for child in list(widget_children(old_stack)):
                name = old_stack.get_page(child).get_name()
                if name != "library":
                    old_stack.remove(child)
                    retained_pages.append((name, child))
        self._rebuilding_interface = True
        try:
            if self.get_child() is not None:
                self.set_child(None)

            # These references belong to the old mode-specific widget tree.  The
            # next setup creates fresh widgets and avoids stale parent pointers.
            for name in (
                "stack_main", "power_overlay", "main_hbox", "right_vbox",
                "bottom_bar", "bottom_bar_wrapper", "list_hbox", "box_top",
                "box_bottom", "carrousel_box", "overview_panel",
                "library_header", "quick_filter_bar", "sidebar", "empty_state",
                "empty_state_card", "carousel_game_title",
            ):
                self.__dict__.pop(name, None)

            self.setup_interface(self.interface_mode != "List")
            self._wire_flowbox_runtime()
            self._card_running_signature = None
            self.current_category = category
            self.button_category.set_label(category)
            self.apply_quick_filter(nav_id, nav_query, sort_id)
            for key in filters:
                self.filter_buttons[key].set_active(True)
            self.entry_search.set_text(search_text)
            for name, child in retained_pages:
                self.workspace_stack.add_named(child, name)
            if visible_page != "library" and self.workspace_stack.get_child_by_name(visible_page):
                self.activate_primary_page(visible_page, selected_sidebar or "")
            if current:
                self.select_game_by_title(current.title)
            else:
                self.select_first_child_when_ready()
            self.present()
        finally:
            self._rebuilding_interface = False

    def _is_fullscreen(self):
        try:
            return bool(self.get_property("fullscreened"))
        except (AttributeError, TypeError):
            return bool(self.fullscreen_activated)

    def _sync_fullscreen_state(self, *_args):
        self.fullscreen_activated = self._is_fullscreen()

    def apply_startup_window_state(self):
        state = (self.startup_window_size or "").strip().strip('"')
        if state == "Maximized":
            self.maximize()
        elif state == "Fullscreen":
            self.fullscreen()
            self.fullscreen_activated = True
        else:
            self._sync_fullscreen_state()
        return GLib.SOURCE_REMOVE

    def toggle_fullscreen(self):
        if self._is_fullscreen():
            self.unfullscreen()
            self.fullscreen_activated = False
        else:
            self.fullscreen()
            self.fullscreen_activated = True
        return True

    def carrousel_visible_games(self):
        search_text = self.entry_search.get_text().lower() if hasattr(self, 'entry_search') else ''

        if self.current_sort_id == "playtime":
            playtime = self.playtime_data
            ordered = sorted(self.games, key=lambda g: -playtime.get(g.gameid, 0))
        elif self.current_sort_id == "lastplayed":
            order = self.latest_games_order
            ordered = sorted(self.games, key=lambda g: order.get(g.gameid, float('inf')))
        elif self.current_sort_id == "custom":
            order = self.custom_order_data
            ordered = sorted(self.games, key=lambda g: order.get(g.gameid, 999999))
        else:
            ordered = sorted(self.games, key=lambda g: g.title.lower())
        filtering_by_category = self.categories_enabled and self.current_category and self.current_category != _("All")
        if not search_text and not filtering_by_category and not getattr(self, "navigation_query", "") and not getattr(self, "context_filters", {}):
            return ordered
        return [g for g in ordered if self.game_matches_filter(g, search_text)]

    def game_in_category(self, game, category):
        raw_cat = game.category
        if isinstance(raw_cat, str):
            cats = [raw_cat]
        elif isinstance(raw_cat, list):
            cats = raw_cat
        else:
            cats = []

        if category == _("Uncategorized"):
            return not cats or cats == [_("None")]
        return category in (cats or [_("None")])

    def game_matches_filter(self, game, search_text):
        queries = [search_text, getattr(self, "navigation_query", ""), *getattr(self, "context_filters", {}).values()]
        display_game = dict(vars(game), title=f"{game.title} {self.catalog.title(game)}")
        if not all(game_matches_query(display_game, q) for q in queries):
            return False
        if self.categories_enabled and self.current_category and self.current_category != _("All"):
            return self.game_in_category(game, self.current_category)
        return True

    def build_carrousel_slot(self, offset):
        picture = new_picture()
        picture.set_can_shrink(True)

        label = Gtk.Label()
        label.add_css_class("game-label")
        label.set_wrap(True)
        label.set_lines(2)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(1)
        label.set_justify(Gtk.Justification.CENTER)
        label.set_size_request(-1, 50)
        label.set_margin_start(10)
        label.set_margin_end(10)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)

        hbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        hbox.append(picture)
        hbox.append(label)

        deco_entry = GObject.new(Gtk.Box, css_name="entry")
        deco_entry.set_can_target(False)
        deco_entry.set_focusable(False)
        deco_entry.set_hexpand(True)
        deco_entry.set_vexpand(True)
        deco_entry.set_size_request(1, 1)
        deco_entry.add_css_class("game")
        deco_entry.add_css_class("list-row-entry")

        anim_box = Gtk.Box()
        anim_box.add_css_class("launch-overlay")
        anim_box.set_hexpand(True)
        anim_box.set_vexpand(True)
        anim_box.set_can_target(False)

        card_overlay = Gtk.Overlay()
        card_overlay.set_child(deco_entry)
        card_overlay.add_overlay(hbox)
        card_overlay.set_measure_overlay(hbox, True)
        card_overlay.add_overlay(anim_box)

        card = GObject.new(Gtk.Box, css_name="entry")
        card.append(card_overlay)
        card.add_css_class("flowbox-entry")
        card.add_css_class("cover-container")
        card.add_css_class("carrousel-cover-box")
        card.set_overflow(Gtk.Overflow.HIDDEN)
        make_descendants_untargetable(card)

        style_provider = Gtk.CssProvider()
        card.get_style_context().add_provider(style_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 3)

        slot = {
            "box": card,
            "picture": picture,
            "label": label,
            "anim_box": anim_box,
            "style_provider": style_provider,
            "offset": offset,
            "gameid": None,
        }

        click = Gtk.GestureClick()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("released", lambda g, n, x, y, slot=slot: self.on_carrousel_slot_click(slot, n))
        card.add_controller(click)

        right_click = Gtk.GestureClick()
        right_click.set_button(Gdk.BUTTON_SECONDARY)
        right_click.connect("released", lambda g, n, x, y, slot=slot: self.on_carrousel_slot_right_click(slot, x, y))
        card.add_controller(right_click)

        def on_prepare(source, x, y, slot=slot):
            g = getattr(slot["box"], "game", None)
            if not g:
                return None
            self._drag_source_id = g.gameid
            return Gdk.ContentProvider.new_for_value(g.gameid)

        def on_drag_begin(source, drag, slot=slot):
            self.set_drag_icon(source, getattr(slot["box"], "game", None), slot["box"])

        def on_drag_end(source, drag, delete_data):
            self._drag_source_id = None
            if self._carrousel_dnd_timeout_id is not None:
                GLib.source_remove(self._carrousel_dnd_timeout_id)
                self._carrousel_dnd_timeout_id = None
                self.apply_pending_carrousel_reorder()
            if self.current_sort_id == "custom":
                self._save_custom_order()

        drag_source = Gtk.DragSource()
        drag_source.set_actions(Gdk.DragAction.MOVE)
        drag_source.connect("prepare", on_prepare)
        drag_source.connect("drag-begin", on_drag_begin)
        drag_source.connect("drag-end", on_drag_end)
        card.add_controller(drag_source)

        def on_drop_motion(target, x, y, slot=slot):
            if self.current_sort_id != "custom" or not getattr(self, '_drag_source_id', None):
                return 0

            target_g = getattr(slot["box"], "game", None)
            if not target_g:
                return 0

            source_id = self._drag_source_id
            target_id = target_g.gameid
            if source_id != target_id:
                self._carrousel_dnd_pending = (source_id, target_id)
                if self._carrousel_dnd_timeout_id is None:
                    self._carrousel_dnd_timeout_id = GLib.timeout_add(500, self.apply_pending_carrousel_reorder)

            return Gdk.DragAction.MOVE

        drop_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop_target.connect("motion", on_drop_motion)
        drop_target.connect("drop", lambda target, value, x, y: True)
        card.add_controller(drop_target)

        return slot

    def set_drag_icon(self, source, game, widget):
        try:
            if game and game.icon:
                if os.path.isfile(game.icon):
                    scale = self.device_scale()
                    texture = texture_from_pixbuf(load_resized_pixbuf(game.icon, 48 * scale, 48 * scale), True)
                    source.set_icon(HiDpiPaintable(texture, 48, 48), 24, 24)
                else:
                    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
                    icon_paintable = theme.lookup_icon(
                        game.icon, None, 48, widget.get_scale_factor(),
                        Gtk.TextDirection.NONE, 0)
                    source.set_icon(icon_paintable, 24, 24)
        except Exception:
            pass

    def move_custom_order(self, ordered, source_id, target_id):
        try:
            src = ordered.index(source_id)
            dst = ordered.index(target_id)
        except ValueError:
            return False

        if src == dst:
            return False

        ordered.pop(src)
        ordered.insert(dst, source_id)
        for idx, gid in enumerate(ordered):
            self.custom_order_data[gid] = idx
        return True

    def _save_custom_order(self):
        desired = copy.deepcopy(self.custom_order_data)
        def update(current):
            replace_custom_order(current, self._custom_order_snapshot, desired)
        try:
            update_json_file(CUSTOM_ORDER, dict, update)
        except (OSError, ValueError, TypeError) as error:
            self.show_warning_dialog_main(self, _("Could not save custom order"), str(error))
            return False
        self._custom_order_snapshot = desired
        return True

    def carrousel_slot_size(self):
        zoom_pct = self.cover_size
        max_width = max(1, int(230 * (zoom_pct / 100.0)))
        fixed = getattr(self, "carrousel_fixed", None)
        height = fixed.get_height() if fixed is not None else 0
        if height > 0:
            # The selected card is scaled to 105%, including its optional
            # label. Leave room for that scale and the selection outline.
            label_height = 50 if self.labels_enabled else 0
            max_width = min(max_width, max(1, int(((height - 20) / 1.05 - label_height) / 1.5)))
        max_height = int(max_width * 1.5)
        return max_width, max_height

    def carrousel_scale_opacity(self, offset):
        anchors = (
            (0.0, 1.05, 1.0),
            (1.0, 0.82, 0.75),
            (2.0, 0.62, 0.5),
            (3.0, 0.46, 0.25),
            (4.0, 0.3, 0.0),
        )
        d = abs(offset)
        for (d0, s0, o0), (d1, s1, o1) in zip(anchors, anchors[1:]):
            if d <= d1:
                t = (d - d0) / (d1 - d0)
                return s0 + (s1 - s0) * t, o0 + (o1 - o0) * t
        return anchors[-1][1], anchors[-1][2]

    def carrousel_glow_alpha(self, offset):
        return max(0.0, 1.0 - abs(offset))

    def set_carrousel_slot_content(self, slot, game):
        max_width, max_height = self.carrousel_slot_size()
        surface = self.get_cover_paintable(game, max_width, max_height)
        slot["picture"].set_paintable(surface)
        slot["picture"].set_size_request(max_width, max_height)
        slot["gameid"] = game.gameid
        slot["box"].game = game
        slot["label"].set_text(self.catalog.title(game))
        slot["label"].set_visible(self.labels_enabled)

    def carrousel_radius_for_count(self, n):
        return min(3, n // 2)

    def carrousel_fit_radius(self, n, width):
        max_radius = self.carrousel_radius_for_count(n)
        if max_radius <= 1 or not width or not self.carrousel_step:
            return max_radius
        fit = int((width / self.carrousel_step - 1) / 2)
        return max(1, min(max_radius, fit))

    def carrousel_fan_center(self, extent, align):
        if align == Gtk.Align.CENTER:
            return extent / 2
        margin = min(extent / 2, self.carrousel_radius * self.carrousel_step + self.carrousel_step / 2)
        if align == Gtk.Align.START:
            return margin
        return extent - margin

    def place_carrousel_slot_base(self, slot):
        _, natural_w, _, _ = slot["box"].measure(Gtk.Orientation.HORIZONTAL, -1)
        _, natural_h, _, _ = slot["box"].measure(Gtk.Orientation.VERTICAL, natural_w)
        base_x = self.carrousel_center_x - natural_w / 2
        base_y = self.carrousel_center_y - natural_h / 2
        self.carrousel_fixed.move(slot["box"], base_x, base_y)

    def carrousel_layout_extent(self):
        fixed = getattr(self, 'carrousel_fixed', None)
        if fixed is not None:
            allocated = fixed.get_width()
            if allocated:
                return allocated
        return self.get_width() or 0

    def update_carrousel_layout(self, *_args):
        if not self.carrousel_step or not getattr(self, 'carrousel_slots', None):
            return
        if getattr(self, '_carrousel_layout_tick_id', None) is not None:
            return

        def do_layout(_widget, _frame_clock):
            if not self.carrousel_fixed.get_width():
                return GLib.SOURCE_CONTINUE
            self._carrousel_layout_tick_id = None
            self.render_carrousel()
            self.apply_carrousel_layout()
            return GLib.SOURCE_REMOVE

        self._carrousel_layout_tick_id = self.add_tick_callback(do_layout)

    def apply_carrousel_layout(self):
        if not self.carrousel_step or not getattr(self, 'carrousel_slots', None):
            return
        extent = self.carrousel_layout_extent() or self.carrousel_step * 3
        n = len(self.carrousel_visible_games())
        self.carrousel_radius = self.carrousel_fit_radius(n, extent)
        self.carrousel_center_x = self.carrousel_fan_center(extent, self.grid_position_halign())
        for slot in self.carrousel_slots:
            self.place_carrousel_slot_base(slot)
            self.layout_carrousel_slot(slot, slot.get("visual_offset", slot["offset"]))
        self.carrousel_fixed.set_opacity(1.0)

    def on_carrousel_focus_changed(self, widget, pspec):
        for slot in getattr(self, 'carrousel_slots', []):
            self.layout_carrousel_slot(slot, slot.get("visual_offset", slot["offset"]))

    def layout_carrousel_slot(self, slot, offset):
        if getattr(slot["box"], "game", None) is None:
            slot["box"].set_opacity(0.0)
            return

        scale, opacity = self.carrousel_scale_opacity(offset)
        radius = getattr(self, 'carrousel_radius', 3)
        d = abs(offset)
        if d > radius:
            opacity *= max(0.0, radius + 1 - d)
        scale = (int(scale * 400) + 0.5) / 400
        translate_x = offset * self.carrousel_step
        slot["box"].set_opacity(opacity)

        can_target = d <= radius + 0.5
        if slot.get("_can_target") != can_target:
            slot["box"].set_can_target(can_target)
            slot["_can_target"] = can_target

        carrousel_fixed = getattr(self, 'carrousel_fixed', None)
        is_focused = carrousel_fixed is not None and carrousel_fixed.get_property("has-focus")

        classes = (d < 0.5, is_focused)
        if slot.get("_classes") != classes:
            slot["_classes"] = classes
            for css_class, active in zip(("carrousel-current", "carrousel-focused"), classes):
                if active:
                    slot["box"].add_css_class(css_class)
                else:
                    slot["box"].remove_css_class(css_class)

        glow_t = self.carrousel_glow_alpha(offset)
        if not is_focused:
            glow_t *= 0.5
        box_shadow = "0 5px 16px alpha(black, 0.25)"
        if glow_t > 0.0:
            box_shadow += f", 0 0 0 2px alpha(@larp_accent, {glow_t:.3f})"
        sliding = self._carrousel_anim_id is not None
        transition = "background-color 150ms" if sliding else "transform 150ms steps(32, end), background-color 150ms"
        css = (
            f"entry.flowbox-entry.cover-container.carrousel-cover-box {{ "
            f"transition: {transition}; "
            f"transform: translate({translate_x:.3f}px, 0.000px) scale({scale:.4f}); "
            f"box-shadow: {box_shadow}; }}"
        )
        if slot.get("_css") != css:
            slot["_css"] = css
            slot["style_provider"].load_from_data(css.encode("utf-8"))

        slot["visual_offset"] = offset

    def build_carrousel_widget(self):
        outer = Gtk.Fixed()
        outer.set_focusable(True)
        outer.set_halign(Gtk.Align.FILL)
        # Fill the available viewport: sizing the viewport from the cards and
        # then sizing the cards from that viewport creates a shrinking loop.
        outer.set_valign(Gtk.Align.FILL)
        outer.set_hexpand(True)
        outer.set_vexpand(True)
        outer.set_overflow(Gtk.Overflow.HIDDEN)

        carrousel_key = Gtk.EventControllerKey()
        carrousel_key.connect("key-pressed", self.on_carrousel_key)
        outer.add_controller(carrousel_key)
        outer.connect("notify::has-focus", self.on_carrousel_focus_changed)

        carrousel_scroll = Gtk.EventControllerScroll()
        carrousel_scroll.set_flags(Gtk.EventControllerScrollFlags.BOTH_AXES)
        carrousel_scroll.connect("scroll", self.on_carrousel_scroll)
        outer.add_controller(carrousel_scroll)

        self.carrousel_index = 0
        self.carrousel_fixed = outer
        self.carrousel_min_offset = -4
        self.carrousel_max_offset = 4
        self.carrousel_radius = 3
        self._carrousel_anim_id = None
        self._carrousel_dnd_pending = None
        self._carrousel_dnd_timeout_id = None
        self.carrousel_step = 0
        self.carrousel_center_x = 0
        self.carrousel_center_y = 0
        self.carrousel_slots = [
            self.build_carrousel_slot(offset)
            for offset in range(self.carrousel_min_offset, self.carrousel_max_offset + 1)
        ]
        for slot in self.carrousel_slots:
            outer.put(slot["box"], 0, 0)

        self.connect_carrousel_resize()

        return outer

    def connect_carrousel_resize(self):
        surface = self.get_surface()
        if surface is not None:
            surface.connect("notify::width", lambda s, p: self.update_carrousel_layout())
            surface.connect("notify::height", lambda s, p: self.update_carrousel_layout())
        else:
            self.connect("realize", lambda w: self.connect_carrousel_resize())

    def render_carrousel(self):
        if not hasattr(self, 'carrousel_slots'):
            return

        if self._carrousel_anim_id is not None:
            self.carrousel_fixed.remove_tick_callback(self._carrousel_anim_id)
            self._carrousel_anim_id = None

        for slot in self.carrousel_slots:
            slot.pop("_wrap_two", None)

        max_width, max_height = self.carrousel_slot_size()
        glow_margin = 70
        self.carrousel_step = max_width + 20
        cross_size = max_height + 50 + glow_margin * 2
        self.carrousel_fixed.set_size_request(1, 180)

        extent = self.carrousel_layout_extent() or self.carrousel_step * 3
        if not self.carrousel_fixed.get_width():
            self.carrousel_fixed.set_opacity(0.0)
            self.update_carrousel_layout()

        games = self.carrousel_visible_games()
        n = len(games)
        self.carrousel_radius = self.carrousel_fit_radius(n, extent)
        self.carrousel_center_x = self.carrousel_fan_center(extent, self.grid_position_halign())
        height = self.carrousel_fixed.get_height() or cross_size
        card_half = (max_height + (50 if self.labels_enabled else 0)) * 1.05 / 2 + 10
        valign = self.grid_position_valign()
        self.carrousel_center_y = (min(height / 2, card_half) if valign == Gtk.Align.START
                                   else max(height / 2, height - card_half) if valign == Gtk.Align.END
                                   else height / 2)

        if n == 0:
            for slot in self.carrousel_slots:
                slot["picture"].set_paintable(None)
                slot["gameid"] = None
                slot["label"].set_text("")
                slot["box"].game = None
                self.place_carrousel_slot_base(slot)
                slot["box"].set_opacity(0.0)
                slot["box"].set_can_target(False)
                slot["_can_target"] = False
                slot["_css"] = None
                slot["style_provider"].load_from_data(
                    b"entry.flowbox-entry.cover-container.carrousel-cover-box { transition: none; box-shadow: none; }"
                )
            self.schedule_background_update()
            self.update_icon()
            self.update_empty_state()
            return

        self.carrousel_index %= n
        for slot in self.carrousel_slots:
            # A small library cannot fill both sides by wrapping without
            # displaying the same game twice. Keep each visible slot unique.
            offset = slot["offset"]
            unique = -(n - 1) // 2 <= offset <= n // 2 if n % 2 else -(n // 2 - 1) <= offset <= n // 2
            slot["box"].set_visible(unique)
            if not unique:
                slot["box"].set_can_target(False)
                slot["_can_target"] = False
                continue
            idx = (self.carrousel_index + offset) % n
            self.set_carrousel_slot_content(slot, games[idx])
            self.place_carrousel_slot_base(slot)
            self.layout_carrousel_slot(slot, slot["offset"])
        self.prefetch_carrousel_covers(games)

        self.schedule_background_update()
        self.update_icon()
        self.update_empty_state()

    def carrousel_move(self, delta):
        games = self.carrousel_visible_games()
        n = len(games)
        if not games:
            return

        interrupted = self._carrousel_anim_id is not None
        if interrupted:
            self.carrousel_fixed.remove_tick_callback(self._carrousel_anim_id)
            self._carrousel_anim_id = None
            for slot in self.carrousel_slots:
                settle_offset = slot.pop("_settle_offset", None)
                if settle_offset is not None:
                    self.layout_carrousel_slot(slot, settle_offset)

        self.carrousel_radius = self.carrousel_fit_radius(n, self.carrousel_layout_extent())
        self.carrousel_index = (self.carrousel_index + delta) % n
        if n < len(self.carrousel_slots):
            if n == 1:
                self.update_icon(games)
                return
            # Move the existing unique cards to their new positions. Rebinding
            # the pictures here makes small libraries jump instead of animate.
            first = -(n - 1) // 2 if n % 2 else -(n // 2 - 1)
            for slot in self.carrousel_slots:
                old_offset = slot["offset"]
                slot["anim_from"] = slot.get("visual_offset", old_offset)
                if slot["box"].get_visible():
                    slot["offset"] = first + (old_offset - delta - first) % n
                slot["anim_to"] = slot["offset"]
                slot["_wrap_two"] = n == 2 and old_offset == 0
                slot["_settle_offset"] = None
            self._background_dirty = True
            self.carrousel_start_animation(interrupted)
            self.update_icon(games)
            self.prefetch_carrousel_covers(games)
            return

        span = self.carrousel_max_offset - self.carrousel_min_offset + 1

        for slot in self.carrousel_slots:
            old_offset = slot["offset"]
            slot.pop("_wrap_two", None)
            raw_offset = old_offset - delta

            if raw_offset < self.carrousel_min_offset or raw_offset > self.carrousel_max_offset:
                new_offset = self.carrousel_min_offset + (raw_offset - self.carrousel_min_offset) % span
                edge = self.carrousel_max_offset if raw_offset > self.carrousel_max_offset else self.carrousel_min_offset
                idx = (self.carrousel_index + new_offset) % n
                self.set_carrousel_slot_content(slot, games[idx])
                slot["anim_from"] = edge
                slot["anim_to"] = edge
                slot["_settle_offset"] = new_offset
            else:
                new_offset = raw_offset
                slot["anim_from"] = slot.get("visual_offset", old_offset)
                slot["anim_to"] = new_offset
                slot["_settle_offset"] = None

            slot["offset"] = new_offset

        self._background_dirty = True
        self.carrousel_start_animation(interrupted)
        self.update_icon(games)
        self.prefetch_carrousel_covers(games)

    def apply_pending_carrousel_reorder(self):
        self._carrousel_dnd_timeout_id = None
        pending = self._carrousel_dnd_pending
        self._carrousel_dnd_pending = None
        if not pending:
            return False

        source_id, target_id = pending
        ordered = [g.gameid for g in self.carrousel_visible_games()]

        if self.move_custom_order(ordered, source_id, target_id):
            self.carrousel_resync_after_reorder(source_id)

        return False

    def carrousel_resync_after_reorder(self, anchor_gameid):
        games = self.carrousel_visible_games()
        n = len(games)
        if n == 0:
            return

        for idx, g in enumerate(games):
            if g.gameid == anchor_gameid:
                self.carrousel_index = idx
                break

        for slot in self.carrousel_slots:
            idx = (self.carrousel_index + round(slot["offset"])) % n
            game = games[idx]
            if slot.get("gameid") != game.gameid:
                self.set_carrousel_slot_content(slot, game)

        self.schedule_background_update()
        self.update_icon()

    def carrousel_start_animation(self, interrupted=False):
        if self._carrousel_anim_id is not None:
            self.carrousel_fixed.remove_tick_callback(self._carrousel_anim_id)

        start = GLib.get_monotonic_time()
        duration = 380000

        def step(widget, frame_clock):
            elapsed = GLib.get_monotonic_time() - start
            t = min(1.0, elapsed / duration)
            eased = 1.0 - (1.0 - t) ** 3 if interrupted else t * t * (3.0 - 2.0 * t)
            for slot in self.carrousel_slots:
                wrap_two = slot.get("_wrap_two", False)
                if wrap_two and eased < 0.5:
                    current = slot["anim_from"] - 1.2 * eased
                elif wrap_two:
                    current = slot["anim_to"] + 0.3 * (2 - 2 * eased)
                else:
                    current = slot["anim_from"] + (slot["anim_to"] - slot["anim_from"]) * eased
                self.layout_carrousel_slot(slot, current)
                if wrap_two:
                    slot["box"].set_opacity(slot["box"].get_opacity() * abs(2 * eased - 1))
            if elapsed >= duration - 60000:
                self.sync_background()
            if t >= 1.0:
                for slot in self.carrousel_slots:
                    slot.pop("_wrap_two", None)
                    settle_offset = slot.pop("_settle_offset", None)
                    if settle_offset is not None:
                        self.layout_carrousel_slot(slot, settle_offset)
                self._carrousel_anim_id = None
                self.sync_background(True)
                return False
            return True

        self._carrousel_anim_id = self.carrousel_fixed.add_tick_callback(step)

    def get_carrousel_center_slot(self):
        for slot in self.carrousel_slots:
            if abs(slot["offset"]) < 0.5:
                return slot
        return None

    def on_bottom_bar_key(self, controller, keyval, keycode, state):
        if keyval != Gdk.KEY_Up:
            return False
        return navigate_focus(Gtk.DirectionType.UP)

    def on_zoom_scale_key(self, controller, keyval, keycode, state):
        if keyval not in (Gdk.KEY_Left, Gdk.KEY_Right):
            return False
        direction = Gtk.DirectionType.LEFT if keyval == Gdk.KEY_Left else Gtk.DirectionType.RIGHT
        if adjust_widget_value(self.scale_zoom, "left" if keyval == Gdk.KEY_Left else "right"):
            return True
        return navigate_focus(direction)

    def on_search_entry_key(self, controller, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape:
            self.leave_search()
            return True

        if keyval not in (Gdk.KEY_Left, Gdk.KEY_Right):
            return False

        pos = self.entry_search.get_position()
        if keyval == Gdk.KEY_Left and pos != 0:
            return False
        if keyval == Gdk.KEY_Right and pos != len(self.entry_search.get_text()):
            return False

        direction = Gtk.DirectionType.LEFT if keyval == Gdk.KEY_Left else Gtk.DirectionType.RIGHT
        return navigate_focus(direction)

    def on_carrousel_key(self, controller, keyval, keycode, state):
        if not self.carrousel_active():
            return False
        direction = {
            Gdk.KEY_Right: Gtk.DirectionType.RIGHT,
            Gdk.KEY_Left: Gtk.DirectionType.LEFT,
            Gdk.KEY_Down: Gtk.DirectionType.DOWN,
            Gdk.KEY_Up: Gtk.DirectionType.UP,
        }.get(keyval)
        if direction is None:
            return False
        return navigate_focus(direction)

    def on_carrousel_scroll(self, controller, dx, dy):
        if not self.carrousel_active():
            return False

        delta = dy if dy != 0 else dx
        if delta == 0:
            return False

        now = GLib.get_monotonic_time()
        if now - self._carrousel_scroll_time < 40000:
            return True

        if self._carrousel_scroll_accum * delta < 0:
            self._carrousel_scroll_accum = 0.0
        self._carrousel_scroll_accum += delta
        if abs(self._carrousel_scroll_accum) < 0.999:
            return True

        self._carrousel_scroll_accum = 0.0
        self._carrousel_scroll_time = now
        self.carrousel_fixed.grab_focus()
        self.on_carrousel_focus_changed(self.carrousel_fixed, None)
        carrousel_move_coalesced(self, 1 if delta > 0 else -1)
        return True

    def on_carrousel_slot_click(self, slot, n_press):
        self.carrousel_fixed.grab_focus()
        self.on_carrousel_focus_changed(self.carrousel_fixed, None)

        offset = round(slot["offset"])
        if offset != 0:
            self.carrousel_move(offset)
            return
        if n_press == 2:
            game = self.selected()
            if not game:
                return
            self.play_or_notify(game)

    def on_carrousel_slot_right_click(self, slot, x=None, y=None):
        offset = round(slot["offset"])
        if offset != 0:
            self.carrousel_move(offset)

        game = self.selected()
        if not game:
            return

        rect = self.pointing_rect(0, 0, slot["box"].get_width() or 1)
        self.open_context_menu(game, slot["box"], rect)

        def on_menu_closed(popover):
            self.carrousel_fixed.grab_focus()
            self.on_carrousel_focus_changed(self.carrousel_fixed, None)

        self.context_menu.connect("closed", on_menu_closed)
        self.context_menu.popup()

    def on_category_button_clicked(self, button):
        popover = Gtk.Popover()
        popover.set_parent(button)
        popover.connect("closed", lambda p: p.unparent())
        self.apply_popover_background_mode(popover)
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        vbox.set_margin_top(10)
        vbox.set_margin_bottom(10)
        vbox.set_margin_start(10)
        vbox.set_margin_end(10)

        categories = [_("All"), _("Uncategorized")] + self._get_current_categories()
        current_label = self.button_category.get_label()
        focus_btn = None

        for cat_name in categories:
            count = self._count_games_in_category(cat_name)
            btn = Gtk.Button(label=f"{cat_name} ({count})")
            if cat_name == current_label:
                focus_btn = btn
            btn.set_has_frame(False)

            def set_category(btn_widget, cat=cat_name):
                self.on_category_menu_item_selected(btn_widget, cat)
                popover.popdown()
            btn.connect("clicked", set_category)
            vbox.append(btn)

        separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        separator.set_margin_top(5)
        separator.set_margin_bottom(5)
        vbox.append(separator)

        btn_manage = Gtk.Button(label=_("Manage categories..."))
        btn_manage.set_has_frame(False)

        def manage_categories(btn_widget):
            popover.popdown()
            GLib.idle_add(self.on_manage_categories_clicked, btn_widget)

        btn_manage.connect("clicked", manage_categories)
        vbox.append(btn_manage)

        popover.set_child(vbox)
        if self.gamepad_navigation:
            self.active_popover = popover
        popover.popup()

        if focus_btn:
            focus_btn.grab_focus()

    def on_category_menu_item_selected(self, menu_item, category_name):
        self.button_category.set_label(category_name)
        self.current_category = category_name
        self.update_library_header()

        if self.carrousel_active():
            self.carrousel_index = 0
            self.render_carrousel()
            return

        self.flowbox.invalidate_filter()
        if hasattr(self, "empty_state"):
            # FlowBox updates child visibility asynchronously; refresh the
            # state after the filter has been applied.
            GLib.idle_add(self.update_empty_state)
        self.select_first_visible_child()

    def on_manage_categories_clicked(self, widget):
        dialog = Gtk.Dialog(title=_("Manage Categories"), transient_for=self)
        apply_titlebar_preference(dialog)
        hide_dialog_action_area(dialog)
        dialog.set_modal(True)
        dialog.set_resizable(False)
        dialog.set_default_size(300, 400)

        box = dialog.get_content_area()

        frame = Gtk.Frame()
        frame.set_margin_start(10)
        frame.set_margin_end(10)
        frame.set_margin_top(10)
        frame.set_margin_bottom(10)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)

        listbox = Gtk.ListBox()
        listbox.add_css_class("category-list")
        scroll.set_child(listbox)
        frame.set_child(scroll)

        box.append(frame)

        def populate_dialog_list():
            for child in widget_children(listbox):
                listbox.remove(child)

            for c in self._get_current_categories():
                row = Gtk.ListBoxRow()
                row.set_size_request(-1, 40)
                lbl = Gtk.Label(label=c, xalign=0)
                lbl.set_margin_start(10)
                row.set_child(lbl)
                row.category_name = c
                listbox.append(row)

        populate_dialog_list()

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_box.set_margin_start(10)
        btn_box.set_margin_end(10)
        btn_box.set_margin_bottom(10)

        btn_add = Gtk.Button(label=_("Add"))
        btn_edit = Gtk.Button(label=_("Edit"))
        btn_remove = Gtk.Button(label=_("Remove"))

        btn_add.set_hexpand(True)
        btn_edit.set_hexpand(True)
        btn_remove.set_hexpand(True)

        btn_box.append(btn_add)
        btn_box.append(btn_edit)
        btn_box.append(btn_remove)

        box.append(btn_box)

        def on_add(b):
            row = Gtk.ListBoxRow()
            row.set_size_request(-1, 40)
            entry = Gtk.Entry()
            entry.set_margin_start(10)
            entry.set_margin_end(10)
            row.set_child(entry)
            row.category_name = None

            listbox.append(row)
            listbox.select_row(row)
            entry.grab_focus()

            finished = False

            def finish_add():
                nonlocal finished
                if finished:
                    return False
                finished = True

                new_cat = entry.get_text().strip()
                reserved_names = [_("None"), _("All"), _("Uncategorized")]
                cats = self._get_current_categories()

                if not new_cat or new_cat in reserved_names or new_cat in cats:
                    if row.get_parent():
                        listbox.remove(row)
                    return False

                if not self._change_categories(None, new_cat):
                    populate_dialog_list()
                    return False
                populate_dialog_list()
                return False

            entry.connect("activate", lambda e: finish_add())
            focus_controller = Gtk.EventControllerFocus()
            focus_controller.connect("leave", lambda c: GLib.idle_add(finish_add))
            entry.add_controller(focus_controller)

        def on_edit(b):
            selected_row = listbox.get_selected_row()
            if not selected_row:
                return

            old_cat = getattr(selected_row, 'category_name', None)
            if not old_cat:
                return

            old_child = selected_row.get_child()
            if isinstance(old_child, Gtk.Entry):
                return

            old_label = old_child.get_text()

            entry = Gtk.Entry()
            entry.set_margin_start(10)
            entry.set_margin_end(10)
            entry.set_text(old_label)
            selected_row.set_child(entry)

            entry.grab_focus()
            entry.set_position(-1)

            finished = False

            def restore_label(text):
                lbl = Gtk.Label(label=text, xalign=0)
                lbl.set_margin_start(10)
                selected_row.set_child(lbl)
                selected_row.category_name = text

            def finish_edit():
                nonlocal finished
                if finished:
                    return False
                finished = True

                new_cat = entry.get_text().strip()
                reserved_names = [_("None"), _("All"), _("Uncategorized")]
                cats = self._get_current_categories()

                if not new_cat or new_cat == old_cat or new_cat in reserved_names or new_cat in cats:
                    restore_label(old_label)
                    return False

                if old_cat in cats:
                    if not self._change_categories(old_cat, new_cat):
                        populate_dialog_list()
                        return False
                    self._update_games_category(old_cat, new_cat)

                    if self.current_category == old_cat:
                        self.current_category = new_cat
                        self.button_category.set_label(new_cat)

                    if self.carrousel_active():
                        self.render_carrousel()
                    else:
                        self.flowbox.invalidate_filter()

                populate_dialog_list()
                return False

            entry.connect("activate", lambda e: finish_edit())
            focus_controller = Gtk.EventControllerFocus()
            focus_controller.connect("leave", lambda c: GLib.idle_add(finish_edit))
            entry.add_controller(focus_controller)

        def on_remove(b):
            selected_row = listbox.get_selected_row()
            if not selected_row:
                return

            cat_to_remove = getattr(selected_row, 'category_name', None)
            if not cat_to_remove:
                return

            cats = self._get_current_categories()
            if cat_to_remove in cats:
                if not self._change_categories(cat_to_remove, None):
                    populate_dialog_list()
                    return
                self._remove_games_category(cat_to_remove)

                if self.current_category == cat_to_remove:
                    self.current_category = _("None")
                    self.button_category.set_label(_("All"))

                populate_dialog_list()
                if self.carrousel_active():
                    self.render_carrousel()
                else:
                    self.flowbox.invalidate_filter()

        btn_add.connect("clicked", on_add)
        btn_edit.connect("clicked", on_edit)
        btn_remove.connect("clicked", on_remove)

        dialog.connect("response", lambda d, r: destroy_and_release(d))
        dialog.present()

    def _change_categories(self, old, new):
        def update(categories):
            change_categories(categories, old, new)
        try:
            update_json_file(CATEGORIES_FILE, list, update)
        except (OSError, ValueError, TypeError) as error:
            self.show_warning_dialog_main(self, _("Could not save categories"), str(error))
            return False
        return True

    def _get_current_categories(self):
        return [cat.strip() for cat in load_json_file(CATEGORIES_FILE, default=[]) if cat.strip()]

    def _count_games_in_category(self, category_name):
        if category_name == _("All"):
            return len(self.games)

        return sum(1 for game in self.games if self.game_in_category(game, category_name))

    def _update_games_category(self, old_cat, new_cat):
        try:
            def update(data):
                changed = False
                for item in data:
                    raw_cat = item.get("category", [])
                    if isinstance(raw_cat, str) and raw_cat == old_cat:
                        item["category"] = [new_cat]
                        changed = True
                    elif isinstance(raw_cat, list) and old_cat in raw_cat:
                        item["category"] = list(dict.fromkeys(new_cat if c == old_cat else c for c in raw_cat))
                        changed = True
                return changed
            if update_json_file(GAMES_JSON, list, update):
                for g in self.games:
                    child_cat = g.category
                    if isinstance(child_cat, str) and child_cat == old_cat:
                        g.category = [new_cat]
                    elif isinstance(child_cat, list) and old_cat in child_cat:
                        child_cat = [new_cat if c == old_cat else c for c in child_cat]
                        g.category = list(dict.fromkeys(child_cat))
        except Exception:
            pass

    def _remove_games_category(self, cat_to_remove):
        try:
            def update(data):
                changed = False
                for item in data:
                    raw_cat = item.get("category", [])
                    if isinstance(raw_cat, str) and raw_cat == cat_to_remove:
                        item.pop("category", None)
                        changed = True
                    elif isinstance(raw_cat, list) and cat_to_remove in raw_cat:
                        raw_cat = [value for value in raw_cat if value != cat_to_remove]
                        if raw_cat:
                            item["category"] = raw_cat
                        else:
                            item.pop("category", None)
                        changed = True
                return changed
            if update_json_file(GAMES_JSON, list, update):
                for g in self.games:
                    child_cat = g.category
                    if isinstance(child_cat, str) and child_cat == cat_to_remove:
                        g.category = []
                    elif isinstance(child_cat, list) and cat_to_remove in child_cat:
                        child_cat.remove(cat_to_remove)
                        g.category = child_cat
        except Exception:
            pass

    def build_power_menu(self):
        backdrop = Gtk.Box()
        backdrop.add_css_class("power-menu-backdrop")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=40)
        box.set_hexpand(True)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        for label, icon, handler in (
            (_("Shut down"), "faugus-shutdown-symbolic", self.on_shutdown),
            (_("Reboot"), "faugus-reboot-symbolic", self.on_reboot),
            (_(f"Close {PRODUCT_NAME}"), "faugus-close-symbolic", self.on_close_fullscreen),
        ):
            image = new_icon_image(f"{icon}.svg", 64)
            text = Gtk.Label(label=label)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            content.append(image)
            content.append(text)
            btn = Gtk.Button(child=content)
            btn.add_css_class("flat")
            btn.add_css_class("power-menu-option")
            btn.set_size_request(180, -1)
            btn.connect("clicked", lambda w, h=handler: (self.hide_power_menu(), h(w)))
            box.append(btn)

        backdrop.append(box)

        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        stack.set_transition_duration(150)
        stack.set_can_target(False)
        stack.add_named(Gtk.Box(), "hidden")
        stack.add_named(backdrop, "menu")
        stack.set_visible_child_name("hidden")

        self.power_menu = stack
        self.power_menu_buttons = box
        return stack

    def power_menu_visible(self):
        return getattr(self, "power_menu", None) is not None and self.power_menu.get_visible_child_name() == "menu"

    def show_power_menu(self, widget):
        if self.power_menu_visible():
            self.hide_power_menu()
            return
        self._power_menu_prev_focus = self.get_focus()
        game = self.selected()
        if game or self.background_mode != "dominant_color":
            r, g, b = self.banner_fade_rgb(game)
        else:
            r, g, b = self.get_named_rgb("theme_bg_color")
        or_, og, ob = self.get_overview_rgb()
        add_css_once(
            "power_menu",
            f"""
            .power-menu-root {{ background-color: rgb({r}, {g}, {b}); }}
            .power-menu-backdrop {{ background-color: rgba({r}, {g}, {b}, 0.9); }}
            button.power-menu-option {{ color: rgb({or_}, {og}, {ob}); }}
            """,
            Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
        )
        is_list = self.interface_mode == "List"
        self.power_menu_buttons.set_orientation(Gtk.Orientation.VERTICAL if is_list else Gtk.Orientation.HORIZONTAL)
        self.power_menu_buttons.set_spacing(10 if is_list else 40)
        self.power_overlay.get_child().set_sensitive(False)
        self.power_overlay.get_child().add_css_class("blurred")
        self.power_menu.set_can_target(True)
        self.power_menu.set_visible_child_name("menu")
        self.power_menu_buttons.get_first_child().grab_focus()

    def hide_power_menu(self):
        if not self.power_menu_visible():
            return
        self.power_menu.set_can_target(False)
        self.power_menu.set_visible_child_name("hidden")
        self.power_overlay.get_child().set_sensitive(True)
        self.power_overlay.get_child().remove_css_class("blurred")
        prev = getattr(self, "_power_menu_prev_focus", None)
        if prev is not None and prev.get_root() is self:
            prev.grab_focus()

    def on_shutdown(self, widget):
        subprocess.run(["pkexec", "shutdown", "-h", "now"])

    def on_reboot(self, widget):
        subprocess.run(["pkexec", "reboot"])

    def on_close_fullscreen(self, widget):
        self.get_application().quit()

    def build_context_menu(self, game):
        title = self.catalog.title(game)

        label_menu_title = Gtk.Label(label=title)
        label_menu_title.set_halign(Gtk.Align.START)
        label_menu_title.add_css_class("heading")
        label_menu_title.set_wrap(True)
        label_menu_title.set_max_width_chars(30)
        label_menu_title.set_tooltip_text(title)
        label_menu_title.set_margin_bottom(4)

        is_running = game.gameid in self.running

        last_played_text = None
        last_played_exact = None
        data = load_json_file(GAMES_JSON, [])
        for item_data in data:
            if isinstance(item_data, dict) and item_data.get("gameid") == game.gameid:
                last_played_iso = item_data.get("last_played")
                last_played_text = self.format_last_played(last_played_iso)
                if last_played_iso:
                    try:
                        last_played_exact = datetime.fromisoformat(last_played_iso).strftime("%Y-%m-%d %H:%M")
                    except ValueError:
                        pass
                if game.runner != "Steam":
                    game.playtime = item_data.get("playtime", 0)
                break

        if game.runner == "Steam":
            steam_minutes = get_steam_app_playtime_minutes(game.path, game.steam_user)
            formatted = self.format_playtime_display(steam_minutes * 60)
        else:
            formatted = self.format_playtime_display(game.playtime)

        label_menu_playtime = Gtk.Label(label=_("Playtime: {}").format(formatted) if formatted else "")
        label_menu_playtime.set_halign(Gtk.Align.START)
        label_menu_playtime.set_margin_bottom(4)
        label_menu_playtime.set_visible(bool(formatted))

        if is_running:
            session_start = self.get_play_session(game)[0]
            playing_for_text = self.format_playing_for(session_start)
            last_played_label_text = _("Playing for: {}").format(playing_for_text) if playing_for_text else ""
            last_played_label_visible = bool(playing_for_text)
        else:
            never_played = not formatted and not last_played_text
            last_played_label_text = (
                _("Last played: {}").format(last_played_text) if last_played_text
                else (_("Never played") if never_played else "")
            )
            last_played_label_visible = bool(last_played_text) or never_played

        label_menu_last_played = Gtk.Label(label=last_played_label_text)
        label_menu_last_played.set_halign(Gtk.Align.START)
        label_menu_last_played.set_margin_bottom(4)
        label_menu_last_played.set_visible(last_played_label_visible)
        if last_played_exact and not is_running:
            label_menu_last_played.set_tooltip_text(last_played_exact)

        header_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        header_box.set_margin_start(6)
        header_box.set_margin_end(6)
        header_box.set_margin_top(6)
        header_box.append(label_menu_title)
        header_box.append(label_menu_playtime)
        header_box.append(label_menu_last_played)

        self.proton_log = f"{LOGS_DIR}/{game.gameid}/proton.log"
        self.umu_log = f"{LOGS_DIR}/{game.gameid}/umu.log"

        if os.path.exists(self.proton_log) or os.path.exists(self.umu_log):
            self.action_context_show_logs.set_enabled(True)
            self.current_title = title
        else:
            self.action_context_show_logs.set_enabled(False)

        hide_label = _("Remove from hidden") if game.hidden else _("Hide")
        supports_logs = game.runner not in ("Steam", "Linux-Native")
        if is_running:
            play_label = _("Stop")
        elif supports_logs:
            play_label = _("Play with logs")
        else:
            play_label = _("Play")

        categories = sorted(self._get_current_categories(), key=str.lower)

        categories.insert(0, _("None"))

        raw_cat = game.category
        if isinstance(raw_cat, str):
            current_cats = [raw_cat]
        elif isinstance(raw_cat, list):
            current_cats = raw_cat
        else:
            current_cats = []

        if not current_cats:
            current_cats = [_("None")]

        category_menu = Gio.Menu()
        for cat in categories:
            label_text = f"✓ {cat}" if cat in current_cats else f"   {cat}"
            cat_item = Gio.MenuItem.new(label_text, None)
            cat_item.set_action_and_target_value("win.context-category", GLib.Variant.new_string(cat))
            category_menu.append_item(cat_item)

        show_duplicate = game.runner != "Steam"
        show_prefix_location = game.runner != "Linux-Native"

        if game.runner == "Steam":
            steam_game_dir, steam_prefix_dir = get_steam_app_paths(game.path)
            self.current_game = str(steam_game_dir) if steam_game_dir and os.path.isdir(steam_game_dir) else None
            self.current_prefix = str(steam_prefix_dir) if steam_prefix_dir and os.path.isdir(steam_prefix_dir) else None
        else:
            game_prefix = expand_path(game.prefix)
            self.current_game = os.path.dirname(expand_path(game.path)) or None
            self.current_prefix = game_prefix if os.path.isdir(game_prefix) else None

        self.action_context_game_location.set_enabled(self.current_game is not None)
        self.action_context_prefix_location.set_enabled(self.current_prefix is not None)

        root = Gio.Menu()

        header_section = Gio.Menu()
        header_item = Gio.MenuItem.new()
        header_item.set_attribute_value("custom", GLib.Variant.new_string("header"))
        header_section.append_item(header_item)
        root.append_section(None, header_section)

        # Keep the first level focused on actions people use every time.
        # Less frequent maintenance and filesystem operations live in grouped
        # submenus so the menu remains usable on short Wayland workspaces.
        primary_section = Gio.Menu()
        primary_section.append(play_label, "win.context-play")
        primary_section.append(_("View game details"), "win.context-details")
        primary_section.append(_("Game settings"), "win.context-edit")
        favorite_label = _("Remove favorite") if game.favorite else _("Add favorite")
        primary_section.append(favorite_label, "win.context-favorite")
        queue_label = _("Remove from launch queue") if game.gameid in self.launch_queue else _("Add to launch queue")
        primary_section.append(queue_label, "win.context-queue")
        if self.launch_queue:
            primary_section.append(_("Clear launch queue"), "win.context-queue-clear")
        root.append_section(None, primary_section)

        organize_menu = Gio.Menu()
        organize_menu.append(_("Tags and notes"), "win.context-metadata")
        if show_duplicate:
            organize_menu.append(_("Duplicate"), "win.context-duplicate")
        organize_menu.append(hide_label, "win.context-hide")
        organize_menu.append_submenu(_("Category"), category_menu)
        root.append_submenu(_("Organize"), organize_menu)

        tools_menu = Gio.Menu()
        performance_menu = Gio.Menu()
        for preset_name in PRESETS:
            label = f"✓ {preset_name}" if game.performance_preset == preset_name else preset_name
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(
                "win.context-performance", GLib.Variant.new_string(preset_name)
            )
            performance_menu.append_item(item)
        tools_menu.append_submenu(_("Performance preset"), performance_menu)
        tools_menu.append(_("Launch diagnostics"), "win.context-diagnostics")
        tools_menu.append(_("Copy launch command"), "win.context-copy-command")
        launch_targets = normalize_launch_targets(getattr(game, "launch_targets", []))
        if launch_targets and game.runner != "Steam":
            target_menu = Gio.Menu()
            for target in launch_targets:
                item = Gio.MenuItem.new(target["name"], None)
                item.set_action_and_target_value(
                    "win.context-target", GLib.Variant.new_string(target["name"])
                )
                target_menu.append_item(item)
            tools_menu.append_submenu(_("Launch target"), target_menu)
        if supports_logs:
            tools_menu.append(_("Run file in the prefix"), "win.context-run")

            recent_files = load_json_file(RECENT_RUN_FILES, {}).get(game.gameid, [])
            recent_files = [f for f in recent_files if os.path.isfile(f)]
            if recent_files:
                recent_menu = Gio.Menu()
                recent_files_section = Gio.Menu()
                for file_run in recent_files:
                    file_item = Gio.MenuItem.new(os.path.basename(file_run), None)
                    file_item.set_action_and_target_value("win.context-recent-run", GLib.Variant.new_string(file_run))
                    recent_files_section.append_item(file_item)
                recent_menu.append_section(None, recent_files_section)

                recent_clear_section = Gio.Menu()
                recent_clear_section.append(_("Clear recent"), "win.context-clear-recent")
                recent_menu.append_section(None, recent_clear_section)

                tools_menu.append_submenu(_("Recent files"), recent_menu)
            tools_menu.append(_("Show logs"), "win.context-show-logs")
        root.append_submenu(_("Tools"), tools_menu)

        files_menu = Gio.Menu()
        files_menu.append(_("Open game location"), "win.context-game-location")
        if show_prefix_location:
            files_menu.append(_("Open prefix location"), "win.context-prefix-location")
            files_menu.append(_("Open prefix terminal"), "win.context-prefix-terminal")
            files_menu.append(_("Check prefix health"), "win.context-prefix-health")
        files_menu.append(_("Back up save files"), "win.context-save-backup")
        root.append_submenu(_("Files & backups"), files_menu)

        export_menu = Gio.Menu()
        export_menu.append(_("Export game definition"), "win.context-export-definition")
        export_menu.append(_("Export game capsule"), "win.context-export-capsule")
        if show_prefix_location:
            export_menu.append(_("Create prefix snapshot"), "win.context-snapshot-prefix")
        root.append_submenu(_("Export & snapshots"), export_menu)

        delete_section = Gio.Menu()
        delete_section.append(_("Delete"), "win.context-delete")
        root.append_section(None, delete_section)

        popover = Gtk.PopoverMenu.new_from_model(root)
        popover.set_has_arrow(False)
        popover.add_css_class("game-context-menu")
        popover.add_child(header_box, "header")
        self.apply_popover_background_mode(popover, game)

        def find_label_text(widget):
            if type(widget).__name__ == "Label":
                return widget.get_text()
            for child in widget_children(widget):
                text = find_label_text(child)
                if text is not None:
                    return text
            return None

        def find_stack(widget):
            if type(widget).__name__ == "Stack":
                return widget
            for child in widget_children(widget):
                found = find_stack(child)
                if found:
                    return found
            return None

        def find_submenu_page(stack, target_label):
            if not stack:
                return None
            for page in widget_children(stack):
                for header in widget_children(page):
                    if type(header).__name__ == "GtkModelButton" and "title" in header.get_css_classes():
                        if find_label_text(header) == target_label:
                            return page
                        break
            return None

        def collect_model_buttons(widget, out):
            if type(widget).__name__ == "GtkModelButton":
                if "title" not in widget.get_css_classes():
                    out.append(widget)
                return
            for child in widget_children(widget):
                collect_model_buttons(child, out)

        if supports_logs and recent_files:
            recent_page = find_submenu_page(find_stack(popover), _("Recent"))
            if recent_page:
                recent_buttons = []
                collect_model_buttons(recent_page, recent_buttons)
                for button, file_run in zip(recent_buttons, recent_files):
                    button.set_tooltip_text(file_run)

        return popover

    def on_item_right_click(self, item=None, x=None, y=None):
        if item is None:
            selected = self.flowbox.get_selected_children()
            item = selected[0] if selected else None

        if not item:
            return

        self.flowbox.emit('child-activated', item)
        self.flowbox.select_child(item)

        game = self.selected()

        rect = self.pointing_rect(0, 0, item.get_width() or 1)
        self.open_context_menu(game, item, rect)
        self.context_menu.popup()

    def pointing_rect(self, x, y, width=1):
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), width, 1
        return rect

    def anchor_menu_to_base(self, popover, parent, rect):
        ok, bounds = popover.get_child().compute_bounds(parent)
        if ok and bounds.get_y() < rect.y:
            rect.y = max(parent.get_height() - 1, 0)
            popover.set_pointing_to(rect)
            popover.set_position(Gtk.PositionType.TOP)
        return GLib.SOURCE_REMOVE

    def open_context_menu(self, game, parent, rect):
        if self.context_menu is not None and self.context_menu.get_parent():
            self.context_menu.popdown()
            self.context_menu.unparent()

        self.context_menu = self.build_context_menu(game)
        self.context_menu.set_parent(parent)
        if rect is not None:
            self.context_menu.set_pointing_to(rect)
            self.context_menu.connect("map", lambda popover: GLib.idle_add(self.anchor_menu_to_base, popover, parent, rect))

    def format_playtime(self, seconds):
        if not seconds:
            return None

        try:
            seconds = int(seconds)
        except (ValueError, TypeError):
            seconds = 0

        hours = seconds // 3600
        minutes = (seconds % 3600) // 60

        if hours == 0 and minutes == 0:
            return None

        parts = []

        if hours > 0:
            parts.append((_("{} hour") if hours == 1 else _("{} hours")).format(hours))

        if minutes > 0:
            parts.append((_("{} minute") if minutes == 1 else _("{} minutes")).format(minutes))

        return " ".join(parts)

    def format_playtime_display(self, seconds):
        if not seconds:
            return None
        return self.format_playtime(seconds) or _("Less than a minute")

    def elapsed_seconds_since(self, start_iso):
        if not start_iso:
            return None

        try:
            started_at = datetime.fromisoformat(start_iso)
        except ValueError:
            return None

        return max(0, (datetime.now() - started_at).total_seconds())

    def format_playing_for(self, start_iso):
        seconds = self.elapsed_seconds_since(start_iso)
        if seconds is None:
            return None
        return self.format_playtime(seconds) or _("Less than a minute")

    def get_play_session(self, game):
        session = self.play_sessions.get(game.gameid)
        if session is not None:
            return session

        if game.gameid not in self.running:
            return None, game.playtime

        pid = self.running.get(game.gameid)
        if isinstance(pid, dict):
            pid = next(iter(pid.values()), None)

        session_start = None
        if pid:
            try:
                import psutil
                session_start = datetime.fromtimestamp(psutil.Process(pid).create_time()).isoformat()
            except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError, OSError):
                pass

        session = (session_start, game.playtime)
        self.play_sessions[game.gameid] = session
        return session

    def format_last_played(self, last_played_iso):
        seconds = self.elapsed_seconds_since(last_played_iso)
        if seconds is None:
            return None

        if seconds < 60:
            return _("Just now")

        minutes = int(seconds // 60)
        if minutes < 60:
            if minutes == 1:
                return _("A minute ago")
            return _("{} minutes ago").format(minutes)

        hours = int(seconds // 3600)
        if hours < 24:
            if hours == 1:
                return _("An hour ago")
            return _("{} hours ago").format(hours)

        days = int(seconds // 86400)
        if days < 7:
            if days == 1:
                return _("Yesterday")
            return _("{} days ago").format(days)

        weeks = int(days // 7)
        if weeks < 4:
            if weeks == 1:
                return _("A week ago")
            return _("{} weeks ago").format(weeks)

        months = int(days // 30)
        if months < 12:
            if months == 1:
                return _("A month ago")
            return _("{} months ago").format(months)

        years = int(days // 365)
        if years == 1:
            return _("A year ago")
        return _("{} years ago").format(years)

    def build_overview_panel(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_margin_top(20)
        box.set_margin_bottom(10)
        box.set_margin_start(30)
        box.set_margin_end(30)
        box.set_halign(Gtk.Align.CENTER)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        card.add_css_class("overview-panel")

        deco_entry = GObject.new(Gtk.Box, css_name="entry")
        deco_entry.set_can_target(False)
        deco_entry.set_focusable(False)
        deco_entry.add_css_class("overview-entry")
        deco_entry.add_css_class("list-row-entry")
        self._overview_entry_provider = Gtk.CssProvider()
        deco_entry.get_style_context().add_provider(self._overview_entry_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)

        card_overlay = Gtk.Overlay()
        card_overlay.set_halign(Gtk.Align.CENTER)
        card_overlay.set_child(deco_entry)
        card_overlay.add_overlay(card)
        card_overlay.set_measure_overlay(card, True)
        box.append(card_overlay)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        hero.add_css_class("overview-hero")
        hero.set_halign(Gtk.Align.CENTER)
        self.overview_cover = new_picture()
        self.overview_cover.add_css_class("overview-cover")
        self.overview_cover.set_size_request(88, 132)
        self.overview_cover.set_content_fit(Gtk.ContentFit.COVER)
        hero.append(self.overview_cover)
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        details.set_valign(Gtk.Align.CENTER)
        details.set_hexpand(True)
        hero.append(details)
        card.append(hero)

        self.label_overview_eyebrow = Gtk.Label(label=_("SELECTED GAME"))
        self.label_overview_eyebrow.add_css_class("overview-eyebrow")
        self.label_overview_eyebrow.set_halign(Gtk.Align.CENTER)
        details.append(self.label_overview_eyebrow)

        self.label_overview_title = Gtk.Label()
        self.label_overview_title.add_css_class("overview-panel-title")
        self.label_overview_title.set_halign(Gtk.Align.CENTER)
        self.label_overview_title.set_ellipsize(Pango.EllipsizeMode.END)
        details.append(self.label_overview_title)

        self.label_overview_status = Gtk.Label()
        self.label_overview_status.add_css_class("overview-panel-status")
        self.label_overview_status.set_halign(Gtk.Align.CENTER)
        details.append(self.label_overview_status)

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        stats_row.set_halign(Gtk.Align.CENTER)

        self.label_overview_categories = Gtk.Label()
        self.label_overview_categories.add_css_class("overview-panel-stat")
        stats_row.append(self.label_overview_categories)

        self.label_overview_sep1 = Gtk.Label(label="·")
        self.label_overview_sep1.add_css_class("overview-panel-stat")
        self.label_overview_sep1.add_css_class("overview-panel-dot")
        stats_row.append(self.label_overview_sep1)

        self.label_overview_playtime = Gtk.Label()
        self.label_overview_playtime.add_css_class("overview-panel-stat")
        stats_row.append(self.label_overview_playtime)

        self.label_overview_sep2 = Gtk.Label(label="·")
        self.label_overview_sep2.add_css_class("overview-panel-stat")
        self.label_overview_sep2.add_css_class("overview-panel-dot")
        stats_row.append(self.label_overview_sep2)

        self.label_overview_last_played = Gtk.Label()
        self.label_overview_last_played.add_css_class("overview-panel-stat")
        stats_row.append(self.label_overview_last_played)

        details.append(stats_row)

        self.label_overview_tags = Gtk.Label()
        self.label_overview_tags.add_css_class("overview-panel-tags")
        self.label_overview_tags.set_halign(Gtk.Align.CENTER)
        self.label_overview_tags.set_ellipsize(Pango.EllipsizeMode.END)
        details.append(self.label_overview_tags)

        self.overview_panel = box
        self.connect_overview_panel_resize()
        self.apply_overview_panel_width()
        self.update_overview_panel()
        return box

    def connect_overview_panel_resize(self):
        if getattr(self, "_overview_resize_connected", False):
            return
        surface = self.get_surface()
        if surface is not None:
            self._overview_resize_connected = True
            surface.connect("notify::width", lambda s, p: self.update_overview_panel_width())
            surface.connect("notify::height", lambda s, p: self.update_overview_panel_width())
        else:
            self.connect("realize", lambda w: self.connect_overview_panel_resize())

    def update_overview_panel_width(self):
        if getattr(self, '_overview_width_tick_id', None) is not None:
            return

        def do_resize(_widget, _frame_clock):
            self._overview_width_tick_id = None
            self.apply_overview_panel_width()
            return GLib.SOURCE_REMOVE

        self._overview_width_tick_id = self.add_tick_callback(do_resize)

    def apply_flowbox_layout(self):
        self.flowbox.set_orientation(Gtk.Orientation.HORIZONTAL)
        self.flowbox.set_halign(Gtk.Align.START if self.interface_mode != "List" else Gtk.Align.FILL)
        self.flowbox.set_valign(Gtk.Align.START)
        self.flowbox.set_hexpand(self.interface_mode == "List")
        self.flowbox.set_vexpand(False)
        self.flowbox.set_homogeneous(True)
        self.flowbox.set_min_children_per_line(1)
        self.flowbox.set_max_children_per_line(1)
        self.flowbox.set_column_spacing(20)
        self.flowbox.set_row_spacing(24 if self.interface_mode != "List" else 8)
        self.scroll_box.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll_box.set_vexpand(True)
        self.scroll_box.set_hexpand(True)
        self.scroll_box.set_halign(Gtk.Align.FILL)
        self.scroll_box.set_propagate_natural_height(False)
        self.scroll_box.set_propagate_natural_width(False)
        for edge in ("top", "bottom", "start", "end"):
            getattr(self.flowbox, "set_margin_" + edge)(0)
            getattr(self.scroll_box, "set_margin_" + edge)(28 if edge != "top" else 12)
        self._library_columns = None
        return False

    def sync_library_columns(self, widget, clock):
        if getattr(self, "_rebuilding_interface", False):
            return True
        if self.interface_mode in ("Covers", "Grid"):
            width = self.cover_dimensions(self.cover_size)[0] if self.interface_mode == "Covers" else 200
            available = self.scroll_box.get_width()
            columns = max(1, min(self.grid_max_children_per_line, (available + 20) // (width + 20)))
            if columns != getattr(self, "_library_columns", None):
                self._library_columns = columns
                self.flowbox.set_max_children_per_line(columns)
        return True

    def titlebar_hidden(self):
        return self.hide_title_bar and not self.header_bar

    def build_window_controls(self, side):
        layout = Gtk.Settings.get_default().get_property("gtk-decoration-layout") or ""
        layout = ":".join(",".join(b for b in part.split(",") if b and b != "icon") for part in layout.split(":"))
        controls = Gtk.WindowControls(side=side, decoration_layout=layout)
        controls.add_css_class("main-window-controls")
        controls.set_halign(Gtk.Align.START if side == Gtk.PackType.START else Gtk.Align.END)
        self.bind_property("fullscreened", controls, "visible", GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.INVERT_BOOLEAN)
        return controls

    def arrange_action_buttons(self):
        # These controls belong to the library, never to global search/actions.
        if hasattr(self, "library_controls"):
            self.button_sort.set_visible(True)
            self.button_category.set_visible(self.categories_enabled)

    def build_global_toolbar(self):
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        toolbar.add_css_class("global-toolbar")
        search = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        search.set_size_request(360, -1)
        search.set_hexpand(True)
        search.set_halign(Gtk.Align.START)
        search.append(self.entry_search)
        toolbar.append(search)
        self.button_bulk_edit.set_size_request(-1, 38)
        self.button_bulk_edit.set_visible(False)
        self.button_kill.set_size_request(-1, 38)
        self.button_kill.set_visible(bool(self.running))
        toolbar.append(self.button_bulk_edit)
        toolbar.append(self.button_kill)
        toolbar.append(self.button_add)
        return toolbar

    def switch_library_view(self, mode):
        if mode != self.interface_mode:
            self._view_selected_game = self.selected()
            self.interface_mode = mode
            cfg = ConfigManager()
            cfg.set_value("interface-mode", mode)
            cfg.save_config()
            self.rebuild_interface_mode()

    def build_sidebar(self):
        """Build the focused primary navigation for the library workspace."""
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sidebar.add_css_class("launcher-sidebar")
        sidebar.set_vexpand(True)
        sidebar.set_hexpand(False)
        sidebar.set_halign(Gtk.Align.START)
        sidebar.set_size_request(220, -1)
        self.sidebar_buttons = {}

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.add_css_class("sidebar-brand")
        mark = Gtk.Label(label="L")
        mark.add_css_class("sidebar-brand-mark")
        brand.append(mark)
        brand_copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        name = Gtk.Label(label="LARP", xalign=0)
        name.add_css_class("sidebar-brand-name")
        caption = Gtk.Label(label=_("GAME LAUNCHER"), xalign=0)
        caption.add_css_class("sidebar-brand-caption")
        brand_copy.append(name)
        brand_copy.append(caption)
        brand.append(brand_copy)
        sidebar.append(brand)

        section = Gtk.Label(label=_("LIBRARY"), xalign=0)
        section.add_css_class("sidebar-section-label")
        sidebar.append(section)

        def item(label, icon, callback, tooltip, selected=False):
            button = Gtk.Button()
            button.add_css_class("sidebar-item")
            if selected:
                button.add_css_class("selected")
            content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            content.set_halign(Gtk.Align.START)
            image = Gtk.Image.new_from_icon_name(icon)
            image.set_pixel_size(17)
            content.append(image)
            text = Gtk.Label(label=label, xalign=0)
            text.set_hexpand(False)
            content.append(text)
            button.set_child(content)
            button.set_tooltip_text(tooltip)
            try:
                button.update_property([Gtk.AccessibleProperty.LABEL], [label])
            except Exception:
                pass
            button.connect("clicked", callback)
            sidebar.append(button)
            self.sidebar_buttons[label] = button
            return button

        self.home_button = item(_("Home"), "go-home-symbolic", lambda *_: self.show_home(),
             _("Continue playing and manage your next session"))
        self.home_button.set_visible(ConfigManager().config.get("home-enabled", "False") in (True, "True"))
        item(_("All games"), "view-grid-symbolic", lambda *_: self.apply_quick_filter("all", ""),
             _("Browse every game in your library"), selected=True)
        item(_("Favorites"), "starred-symbolic", lambda *_: self.apply_quick_filter("favorites", "is:favorite"),
             _("Show games you marked as favorites"))
        item(_("Recently played"), "document-open-recent-symbolic",
             lambda *_: self.apply_quick_filter("recent", "", "lastplayed"),
             _("Show your most recently played games"))
        item(_("Collections"), "folder-symbolic", lambda *_: self.on_button_manage_collections(),
             _("Organize games into collections"))
        item(_("Import games"), "document-open-symbolic", lambda *_: self.on_button_import_clicked(None),
             _("Scan Steam, Lutris, Heroic, or a folder for games"))

        tools_label = Gtk.Label(label=_("TOOLS"), xalign=0)
        tools_label.add_css_class("sidebar-section-label")
        sidebar.append(tools_label)
        item(_("Sessions"), "media-playlist-repeat-symbolic", lambda *_: self.on_button_session_center_clicked(None),
             _("Review active and recent game sessions"))
        item(_("Statistics"), "view-list-symbolic", lambda *_: self.on_button_statistics_clicked(None),
             _("Review playtime and library activity"))
        item(_("Storage"), "drive-harddisk-symbolic", lambda *_: self.on_button_storage_clicked(None),
             _("Inspect tracked game and prefix storage"))

        spacer = Gtk.Box()
        spacer.add_css_class("sidebar-spacer")
        spacer.set_vexpand(True)
        sidebar.append(spacer)
        item(_("Settings"), "preferences-system-symbolic", lambda *_: self.on_button_settings_clicked(None),
             _("Configure appearance, behavior, and launch options"))
        return sidebar

    def defer_settings_navigation(self, continuation):
        """Keep unsaved preferences intact until the user chooses what to do."""
        stack = getattr(self, "workspace_stack", None)
        current = stack.get_visible_child_name() if stack else None
        game_editor = stack.get_child_by_name("game-editor") if current == "game-editor" else None
        if game_editor:
            def leave(response):
                game_editor.after_close = continuation
                game_editor.response(response)
                if stack.get_child_by_name("game-editor") is game_editor and response == Gtk.ResponseType.OK:
                    game_editor.after_close = None
            if not game_editor.has_unsaved_changes():
                leave(Gtk.ResponseType.CANCEL)
                return True
            if getattr(self, "settings_navigation_prompt", None):
                return True
            dialog = Gtk.Dialog(title=_("Unsaved game configuration"), transient_for=self, modal=True)
            dialog.add_css_class("launcher-dialog")
            dialog.add_button(_("Keep editing"), Gtk.ResponseType.CANCEL)
            dialog.add_button(_("Discard changes"), Gtk.ResponseType.REJECT)
            dialog.add_button(_("Save game"), Gtk.ResponseType.ACCEPT)
            message = Gtk.Label(label=_("Save your game configuration before leaving?"), wrap=True, xalign=0)
            for edge in ("top", "bottom", "start", "end"):
                getattr(message, "set_margin_" + edge)(24)
            dialog.get_content_area().append(message)
            self.settings_navigation_prompt = dialog
            def response(prompt, choice):
                self.settings_navigation_prompt = None
                prompt.destroy()
                if choice == Gtk.ResponseType.ACCEPT:
                    leave(Gtk.ResponseType.OK)
                elif choice == Gtk.ResponseType.REJECT:
                    leave(Gtk.ResponseType.CANCEL)
            dialog.connect("response", response)
            dialog.present()
            return True
        editor = stack.get_child_by_name(current) if current in ("metadata", "bulk-edit") else None
        if editor and editor.has_unsaved_changes():
            if getattr(self, "settings_navigation_prompt", None):
                return True
            bulk = current == "bulk-edit"
            dialog = Gtk.Dialog(title=_("Unsaved bulk changes") if bulk else _("Unsaved game details"), transient_for=self, modal=True)
            dialog.add_css_class("launcher-dialog")
            dialog.add_button(_("Keep editing"), Gtk.ResponseType.CANCEL)
            dialog.add_button(_("Discard changes"), Gtk.ResponseType.REJECT)
            dialog.add_button(_("Apply changes") if bulk else _("Save changes"), Gtk.ResponseType.ACCEPT)
            message = Gtk.Label(label=_("Apply these changes to the selected games before leaving?") if bulk else _("Save your game details before leaving?"), wrap=True, xalign=0)
            for edge in ("top", "bottom", "start", "end"):
                getattr(message, "set_margin_" + edge)(24)
            dialog.get_content_area().append(message)
            self.settings_navigation_prompt = dialog
            def editor_response(prompt, choice):
                self.settings_navigation_prompt = None
                prompt.destroy()
                if choice == Gtk.ResponseType.ACCEPT:
                    if not (editor._apply(None) if bulk else editor._save(None)):
                        return
                elif choice == Gtk.ResponseType.REJECT:
                    editor.close()
                else:
                    return
                continuation()
            dialog.connect("response", editor_response)
            dialog.present()
            return True
        if editor:
            editor.close()
        page = stack.get_child_by_name("settings") if stack else None
        restore = stack.get_child_by_name("restore") if stack else None
        if restore and stack.get_visible_child_name() == "restore" and restore.restoring:
            restore.progress_label.set_text(_("Restoring backup… Please wait."))
            return True
        if page and stack.get_visible_child_name() == "runners":
            self.refresh_settings_runners()
        backup = stack.get_child_by_name("backups") if stack else None
        if backup and backup.has_unsaved_changes():
            if getattr(self, "settings_navigation_prompt", None):
                return True
            dialog = Gtk.Dialog(title=_("Unsaved backup settings"), transient_for=self, modal=True)
            dialog.add_css_class("launcher-dialog")
            dialog.add_button(_("Keep editing"), Gtk.ResponseType.CANCEL)
            dialog.add_button(_("Discard changes"), Gtk.ResponseType.REJECT)
            dialog.add_button(_("Save changes"), Gtk.ResponseType.ACCEPT)
            message = Gtk.Label(label=_("Save your backup settings before leaving?"), wrap=True, xalign=0)
            for edge in ("top", "bottom", "start", "end"):
                getattr(message, "set_margin_" + edge)(24)
            dialog.get_content_area().append(message)
            self.settings_navigation_prompt = dialog
            def backup_response(prompt, choice):
                self.settings_navigation_prompt = None
                prompt.destroy()
                if choice == Gtk.ResponseType.ACCEPT:
                    backup.on_ok_clicked(None)
                elif choice == Gtk.ResponseType.REJECT:
                    backup.close_dialog()
                else:
                    return
                continuation()
            dialog.connect("response", backup_response)
            dialog.present()
            return True
        if not page or stack.get_visible_child_name() not in ("settings", "runners", "backups", "restore") or not page.modified:
            return False
        if getattr(self, "settings_navigation_prompt", None):
            return True
        dialog = Gtk.Dialog(title=_("Unsaved changes"), transient_for=self, modal=True)
        dialog.add_css_class("launcher-dialog")
        dialog.set_resizable(False)
        dialog.add_button(_("Keep editing"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("Discard changes"), Gtk.ResponseType.REJECT)
        dialog.add_button(_("Save changes"), Gtk.ResponseType.ACCEPT)
        content = dialog.get_content_area()
        message = Gtk.Label(label=_("Save your settings before leaving this page?"), wrap=True, xalign=0)
        for edge in ("top", "bottom", "start", "end"):
            getattr(message, "set_margin_" + edge)(24)
        content.append(message)
        self.settings_navigation_prompt = dialog
        def response(prompt, choice):
            self.settings_navigation_prompt = None
            prompt.destroy()
            if choice not in (Gtk.ResponseType.ACCEPT, Gtk.ResponseType.REJECT):
                return
            action = Gtk.ResponseType.OK if choice == Gtk.ResponseType.ACCEPT else Gtk.ResponseType.CANCEL
            if self.on_settings_dialog_response(page, action, page):
                continuation()
        dialog.connect("response", response)
        dialog.present()
        return True

    def activate_primary_page(self, page_name, sidebar_label, factory=None):
        """Switch an existing shell destination, creating it once on demand."""
        page = self.workspace_stack.get_child_by_name(page_name)
        if page is None and factory is not None:
            page = factory()
            self.workspace_stack.add_named(page, page_name)
        if page is None:
            return None
        if page_name != "library":
            page.add_css_class("workspace-page")
        for item in self.sidebar_buttons.values():
            item.remove_css_class("selected")
        selected = self.sidebar_buttons.get(sidebar_label)
        if selected is not None:
            selected.add_css_class("selected")
        self.workspace_stack.set_visible_child_name(page_name)
        return page

    def show_library(self):
        if self.defer_settings_navigation(self.show_library):
            return
        if not hasattr(self, "workspace_stack"):
            return
        labels = {"all": _("All games"), "favorites": _("Favorites"), "recent": _("Recently played")}
        self.activate_primary_page("library", labels.get(getattr(self, "navigation_id", "all"), _("All games")))

    def show_game_details(self, game):
        if not game:
            return
        if self.defer_settings_navigation(lambda: self.show_game_details(game)):
            return
        current_page = self.workspace_stack.get_visible_child_name()
        if current_page != "details":
            self._details_return_page = current_page
        child = self.find_flowbox_child_for_game(game)
        if child is not None:
            self.flowbox.unselect_all()
            self.flowbox.select_child(child)
        if self.context_menu:
            self.context_menu.popdown()
        old = self.workspace_stack.get_child_by_name("details")
        if old:
            self.workspace_stack.remove(old)
        self.details_page = GameDetails(self, game)
        self.workspace_stack.add_named(self.details_page, "details")
        self.workspace_stack.set_visible_child_name("details")

    def return_from_details(self):
        previous = getattr(self, "_details_return_page", "library")
        labels = {"home": _("Home"), "sessions": _("Sessions"),
                  "collections": _("Collections"), "storage": _("Storage")}
        if previous == "library" or previous not in labels or not self.workspace_stack.get_child_by_name(previous):
            self.show_library()
        else:
            self.activate_primary_page(previous, labels[previous])

    def show_home(self):
        if self.defer_settings_navigation(self.show_home):
            return
        self.home_page = self.activate_primary_page("home", _("Home"), lambda: HomePage(self))
        self.home_page.refresh()

    def toggle_game_favorite(self, game):
        self._save_user_metadata(game, not game.favorite, game.tags, game.notes)

    def open_game_actions(self, game, anchor):
        self.open_context_menu(game, anchor, None)
        self.context_menu.set_position(Gtk.PositionType.BOTTOM)
        self.context_menu.popup()

    def refresh_catalog_titles(self):
        for child in self.flowbox:
            title = self.catalog.title(child.game)
            child.label.set_text(title)
            child.set_tooltip_text(title)
            child.set_tooltip_text(self.catalog.title(child.game))
        self.flowbox.invalidate_sort()
        if self.carrousel_active():
            self.render_carrousel()
        if hasattr(self, "home_page"):
            self.home_page.refresh()

    def build_library_header(self):
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        header.add_css_class("library-header")
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        identity.set_hexpand(True)
        self.library_title = Gtk.Label(label=_("Library"), xalign=0)
        self.library_title.add_css_class("brand-title")
        self.label_library_games = Gtk.Label(xalign=0)
        self.label_library_games.add_css_class("brand-subtitle")
        identity.append(self.library_title)
        identity.append(self.label_library_games)
        header.append(identity)
        self.button_queue = Gtk.Button()
        self.button_queue.add_css_class("main-control")
        self.button_queue.connect("clicked", lambda *_: self.show_launch_queue())
        self.button_queue.set_tooltip_text(_("View and manage your launch queue"))
        header.append(self.button_queue)
        self.library_header = header
        self.update_library_header()
        return header

    def update_library_header(self):
        if not hasattr(self, "label_library_games"):
            return
        games = list(getattr(self, "games", []) or [])
        query = self.entry_search.get_text().lower() if hasattr(self, "entry_search") else ""
        visible = sum(self.game_matches_filter(g, query) for g in games)
        filtered = visible != len(games)
        self.label_library_games.set_text(
            _("%d of %d games") % (visible, len(games)) if filtered
            else (_("1 game in your collection") if len(games) == 1 else _("%d games in your collection") % len(games)))
        queued = len(getattr(self, "launch_queue", []) or [])
        self.button_queue.set_label(_("Queue · %d") % queued)
        self.button_queue.set_visible(queued > 0)
        self.update_quick_filter_counts()

    def show_launch_queue(self):
        popover = Gtk.Popover()
        popover.add_css_class("command-palette")
        popover.set_parent(self.button_queue)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)
        heading = Gtk.Label(label=_("Launch queue"), xalign=0)
        heading.add_css_class("command-palette-heading")
        content.append(heading)

        by_id = {str(game.gameid): game for game in getattr(self, "games", [])}
        queued = list(getattr(self, "launch_queue", []) or [])
        if not queued:
            empty = Gtk.Label(label=_("Nothing queued yet. Right-click a game to add it."), xalign=0)
            empty.add_css_class("command-palette-description")
            content.append(empty)
        else:
            for game_id in queued:
                game = by_id.get(str(game_id))
                title = getattr(game, "title", str(game_id))
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                row.add_css_class("command-palette-row")
                label = Gtk.Label(label=title, xalign=0)
                label.set_hexpand(True)
                row.append(label)
                remove = Gtk.Button(label=_("Remove"))
                remove.set_tooltip_text(_("Remove this game from the launch queue"))
                remove.connect("clicked", lambda _button, gid=game_id: self.remove_from_launch_queue(gid, popover))
                row.append(remove)
                content.append(row)

        clear = Gtk.Button(label=_("Clear queue"))
        clear.set_sensitive(bool(queued))
        clear.set_tooltip_text(_("Remove all queued games"))
        clear.connect("clicked", lambda *_: self.clear_launch_queue(popover))
        content.append(clear)
        popover.set_child(content)
        popover.connect("closed", lambda _popover: popover.unparent())
        popover.popup()

    def remove_from_launch_queue(self, game_id, popover=None):
        self.launch_queue = remove_from_queue(self.launch_queue, game_id)
        self._save_launch_queue()
        self.update_library_header()
        if popover is not None:
            popover.popdown()

    def clear_launch_queue(self, popover=None):
        self.launch_queue = []
        self._save_launch_queue()
        self.update_library_header()
        if popover is not None:
            popover.popdown()

    def build_quick_filter_bar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("library-controls")
        bar.append(self.button_view)
        self.button_category.set_size_request(-1, 36)
        self.button_category.set_visible(self.categories_enabled)
        bar.append(self.button_category)
        self.filter_summary = Gtk.Label(xalign=0)
        self.filter_summary.add_css_class("brand-subtitle")
        self.filter_summary.set_hexpand(True)
        bar.append(self.filter_summary)
        self.button_sort.set_size_request(-1, 36)
        bar.append(self.button_sort)
        views = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        views.add_css_class("view-switcher")
        self.view_buttons = {}
        for mode, icon, label in (
            ("Covers", "view-grid-symbolic", _("Cover view")),
            ("List", "view-list-symbolic", _("List view")),
            ("Grid", "view-app-grid-symbolic", _("Icon view")),
            ("Carrousel", "view-dual-symbolic", _("Carousel view")),
        ):
            button = Gtk.Button(icon_name=icon)
            button.set_tooltip_text(label)
            button.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if self.interface_mode == mode:
                button.add_css_class("selected")
            button.connect("clicked", lambda b, m=mode: self.switch_library_view(m))
            views.append(button)
            self.view_buttons[mode] = button
        bar.append(views)
        self.scale_zoom.set_draw_value(False)
        self.scale_zoom.set_visible(self.interface_mode in ("Covers", "Carrousel"))
        size_button = Gtk.MenuButton(icon_name="zoom-fit-best-symbolic")
        size_button.set_tooltip_text(_("Cover size"))
        size_button.set_visible(self.interface_mode in ("Covers", "Carrousel"))
        zoom = Gtk.Popover()
        zoom.set_child(self.scale_zoom)
        size_button.set_popover(zoom)
        bar.append(size_button)
        self.quick_filter_buttons = {}
        self.quick_filter_bar = self.library_controls = bar
        return bar

    def reset_library_filters(self):
        for button in self.filter_buttons.values():
            button.set_active(False)
        self.current_category = _("All")
        self.button_category.set_label(self.current_category)
        self.entry_search.set_text("")
        self.apply_quick_filter("all", "")

    def set_context_filter(self, key, query, enabled):
        if enabled:
            self.context_filters[key] = query
        else:
            self.context_filters.pop(key, None)
        self.filter_summary.set_text(_("%d active") % len(self.context_filters) if self.context_filters else "")
        if self.context_filters:
            self.button_view.add_css_class("active-filter")
        else:
            self.button_view.remove_css_class("active-filter")
        self.flowbox.invalidate_filter()
        if self.carrousel_active():
            self.render_carrousel()
        self.update_library_header()
        self.update_empty_state()

    def apply_quick_filter(self, filter_id, query, sort_id=None):
        if self.defer_settings_navigation(lambda: self.apply_quick_filter(filter_id, query, sort_id)):
            return
        self.show_library()
        self.navigation_id = filter_id
        self.navigation_query = query
        if filter_id == "recent":
            self.navigation_query = "is:played"
        if sort_id:
            self.current_sort_id = sort_id
        elif filter_id in ("all", "favorites"):
            self.current_sort_id = "alpha"
        self.button_sort.set_label(self.sort_map[self.current_sort_id])
        titles = {"all": _("Library"), "favorites": _("Favorites"), "recent": _("Recently played")}
        labels = {"all": _("All games"), "favorites": _("Favorites"), "recent": _("Recently played")}
        self.library_title.set_text(titles.get(filter_id, _("Library")))
        for label, button in self.sidebar_buttons.items():
            if label == labels.get(filter_id):
                button.add_css_class("selected")
            else:
                button.remove_css_class("selected")
        self.flowbox.invalidate_filter()
        self.flowbox.invalidate_sort()
        if self.carrousel_active():
            self.render_carrousel()
        self.update_library_header()
        self.update_empty_state()

    def update_quick_filter_counts(self):
        pass  # Counts belong in the page caption, not in repeated filter chips.

    def arrange_main_content(self):
        for child in widget_children(self.right_vbox):
            self.right_vbox.remove(child)
        for widget in (self.bottom_bar_wrapper, self.library_header, self.quick_filter_bar, self.scroll_box, getattr(self, "carrousel_box", None), getattr(self, "overview_panel", None)):
            if widget is not None and widget.get_parent() is not None:
                parent = widget.get_parent()
                if isinstance(parent, Gtk.Overlay) and parent.get_child() is widget:
                    parent.set_child(None)
                else:
                    parent.remove(widget)
        self.apply_flowbox_layout()
        self.arrange_action_buttons()
        self.right_vbox.append(self.bottom_bar_wrapper)
        self.right_vbox.append(self.library_header)
        self.right_vbox.append(self.quick_filter_bar)
        if self.carrousel_active():
            if not hasattr(self, "carrousel_box"):
                self.carrousel_box = self.build_carrousel_widget()
            self.carrousel_box.set_vexpand(True)
            old_parent = self.empty_state_card.get_parent()
            if isinstance(old_parent, Gtk.Overlay):
                old_parent.remove_overlay(self.empty_state_card)
            self.carousel_overlay = Gtk.Overlay(vexpand=True, hexpand=True)
            self.carousel_overlay.set_child(self.carrousel_box)
            self.carousel_overlay.add_overlay(self.empty_state_card)
            self.right_vbox.append(self.carousel_overlay)
            selected_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16, halign=Gtk.Align.CENTER)
            selected_actions.add_css_class("carousel-actions")
            self.carousel_selected_actions = selected_actions
            self.carousel_game_title = Gtk.Label(xalign=0)
            self.carousel_game_title.add_css_class("game-label")
            self.carousel_game_title.set_ellipsize(Pango.EllipsizeMode.END)
            self.carousel_game_title.set_max_width_chars(40)
            selected_actions.append(self.carousel_game_title)
            if self.button_play.get_parent():
                self.button_play.get_parent().remove(self.button_play)
            selected_actions.append(self.button_play)
            self.right_vbox.append(selected_actions)
        else:
            old_parent = self.empty_state_card.get_parent()
            if isinstance(old_parent, Gtk.Overlay) and old_parent is not self.flowbox_overlay:
                old_parent.remove_overlay(self.empty_state_card)
                self.flowbox_overlay.add_overlay(self.empty_state_card)
            self.right_vbox.append(self.scroll_box)
        if self.overview_enabled and self.interface_mode in ("Grid", "Covers", "Carrousel"):
            panel = getattr(self, "overview_panel", None) or self.build_overview_panel()
            self.right_vbox.append(panel)

    def apply_interface_options(self, **new_options):
        changed = {key for key, value in new_options.items() if getattr(self, key) != value}
        if "interface_mode" in changed:
            self._view_selected_game = self.selected()
        for key in changed:
            setattr(self, key, new_options[key])

        if "interface_mode" in changed and not getattr(self, "_rebuilding_interface", False):
            self.rebuild_interface_mode()

        if changed & {"categories_enabled", "sort_enabled"}:
            self.arrange_action_buttons()

        if self.interface_mode != "List" and changed & {"grid_position", "grid_orientation",
                                                        "grid_max_children_per_line", "overview_enabled"}:
            self.arrange_main_content()

        if changed & {"labels_enabled", "zoom_enabled"}:
            self.apply_labels_and_zoom_visibility()

        if "auto_hide_enabled" in changed:
            self.auto_hide.apply()

        if "show_hidden" in changed:
            self.apply_show_hidden_change()

        if "banner_enabled" in changed:
            self.rebuild_background_container()

        if changed & {"categories_enabled", "sort_enabled"}:
            if self.carrousel_active():
                self.render_carrousel()
            else:
                self.flowbox.invalidate_filter()
                self.flowbox.invalidate_sort()

        if "gamepad_navigation" in changed:
            import faugus.gamepad as gamepad
            if self.gamepad_navigation:
                gamepad.init_gamepad(self)
            else:
                gamepad.shutdown_gamepad(self)

    def apply_labels_and_zoom_visibility(self):
        if self.interface_mode in ("Covers", "Carrousel"):
            for child in self.flowbox:
                child.label.set_visible(self.labels_enabled)
                details_box = getattr(child, "details_box", None)
                if details_box is not None:
                    details_box.set_visible(self.labels_enabled)
            for slot in getattr(self, "carrousel_slots", []):
                if slot["gameid"] is not None:
                    slot["label"].set_visible(self.labels_enabled)
            self.scale_zoom.set_visible(self.zoom_enabled)

    def apply_overview_panel_width(self):
        panel = getattr(self, 'overview_panel', None)
        if panel is None:
            return
        width = self.get_width() or self.window_width
        panel.set_size_request(min(1200, max(240, width - 80)), -1)

        overview_r, overview_g, overview_b = self.get_overview_rgb()
        overview_rgb = f"rgb({overview_r}, {overview_g}, {overview_b})"
        entry_css = ""
        game = self.selected()
        if game:
            r, g, b = self.banner_fade_rgb(game)
            entry_css = f".overview-entry {{ background: rgba({r}, {g}, {b}, 0.5); }}"
        self.load_css_if_changed(self._overview_entry_provider, entry_css)
        add_css_once("overview_panel", f"""
            .overview-panel {{
                padding: 14px 32px 16px 32px;
            }}
            .overview-panel-title {{
                font-size: 56px;
                font-weight: 800;
                color: {overview_rgb};
            }}
            .overview-panel-stat {{
                margin-top: 4px;
                font-size: 22px;
                font-weight: 600;
                color: {overview_rgb};
            }}
            .overview-panel-dot {{
                font-weight: 900;
            }}
        """)

    def update_overview_panel(self):
        self.update_library_header()
        panel = getattr(self, 'overview_panel', None)
        if panel is None:
            return

        game = self.selected() if getattr(self, 'overview_enabled', False) else None
        if not game:
            panel.set_visible(False)
            return

        panel.set_visible(True)
        self.apply_overview_panel_width()
        if hasattr(self, "overview_cover"):
            cover_width, cover_height = self.cover_dimensions(42)
            self.overview_cover.set_paintable(
                self.get_cover_paintable(game, cover_width, cover_height)
            )
        self.label_overview_title.set_text(game.title)
        self.label_overview_title.set_tooltip_text(game.title)

        is_running = game.gameid in self.running
        is_missing = bool(getattr(game, "missing_executable", False))
        self.label_overview_status.remove_css_class("playing")
        self.label_overview_status.remove_css_class("missing")
        if is_running:
            status_text = _("Currently playing")
            self.label_overview_status.add_css_class("playing")
        elif is_missing:
            status_text = _("Missing executable")
            self.label_overview_status.add_css_class("missing")
        else:
            status_text = _("Ready to play")
        self.label_overview_status.set_text(status_text)
        session_start, session_baseline_playtime = self.get_play_session(game)

        if is_running:
            elapsed = self.elapsed_seconds_since(session_start) or 0
            formatted_playtime = self.format_playtime_display(session_baseline_playtime + elapsed)
        elif game.runner == "Steam":
            steam_minutes = get_steam_app_playtime_minutes(game.path, game.steam_user)
            formatted_playtime = self.format_playtime_display(steam_minutes * 60)
        else:
            formatted_playtime = self.format_playtime_display(game.playtime)
        playtime_visible = bool(formatted_playtime)
        self.label_overview_playtime.set_text(
            _("Playtime: {}").format(formatted_playtime) if formatted_playtime else ""
        )
        self.label_overview_playtime.set_visible(playtime_visible)

        categories = game.category if isinstance(game.category, list) else ([game.category] if game.category else [])
        categories_visible = bool(categories)
        self.label_overview_categories.set_text(", ".join(sorted(categories, key=str.lower)) if categories else "")
        self.label_overview_categories.set_visible(categories_visible)

        if is_running:
            playing_for_text = self.format_playing_for(session_start)
            last_played_visible = bool(playing_for_text)
            self.label_overview_last_played.set_text(
                _("Playing for: {}").format(playing_for_text) if playing_for_text else ""
            )
            self.label_overview_last_played.set_tooltip_text(None)
        else:
            last_played_text = self.format_last_played(game.last_played)
            never_played = not formatted_playtime and not last_played_text
            last_played_visible = bool(last_played_text) or never_played
            self.label_overview_last_played.set_text(
                _("Last played: {}").format(last_played_text) if last_played_text
                else (_("Never played") if never_played else "")
            )
            if game.last_played:
                self.label_overview_last_played.set_tooltip_text(
                    datetime.fromisoformat(game.last_played).strftime("%Y-%m-%d %H:%M")
                )
            else:
                self.label_overview_last_played.set_tooltip_text(None)
        self.label_overview_last_played.set_visible(last_played_visible)

        tags = [str(tag).strip() for tag in getattr(game, "tags", []) if str(tag).strip()]
        self.label_overview_tags.set_text(" • ".join(tags[:4]))
        self.label_overview_tags.set_visible(bool(tags))

        self.label_overview_sep1.set_visible(playtime_visible and categories_visible)
        self.label_overview_sep2.set_visible((playtime_visible or categories_visible) and last_played_visible)

    def on_context_menu_play(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            supports_logs = game.runner not in ("Steam", "Linux-Native")
            self.on_button_play_clicked(None, game, with_logs=supports_logs)

    def _save_launch_queue(self):
        cfg = ConfigManager()
        cfg.set_value("launch-queue", json.dumps(normalize_queue(self.launch_queue)))
        cfg.save_config()

    def on_context_menu_queue(self, action, param):
        if self.context_menu:
            self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        known_ids = [item.gameid for item in self.games if hasattr(item, "gameid")]
        if game.gameid in self.launch_queue:
            self.launch_queue = remove_from_queue(self.launch_queue, game.gameid)
        else:
            self.launch_queue = enqueue(self.launch_queue, game.gameid, known_ids)
        self._save_launch_queue()
        self.update_icon()
        self.update_library_header()

    def on_context_menu_queue_clear(self, action, param):
        if self.context_menu:
            self.context_menu.popdown()
        self.launch_queue = []
        self._save_launch_queue()
        self.update_icon()
        self.update_library_header()

    def on_context_menu_edit(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            self.on_button_edit_clicked(game)

    def on_context_menu_delete(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            self.on_button_delete_clicked(game)

    def on_context_menu_duplicate(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            self.on_duplicate_clicked()

    def on_context_menu_hide(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return

        try:
            def update(data):
                for item in data:
                    if item.get("gameid") == game.gameid:
                        item["hidden"] = not item.get("hidden", False)
                        return item["hidden"], True
                return False
            result = update_json_file(GAMES_JSON, list, update)
            if result is False:
                return
            game.hidden = result[0]

        except Exception:
            return

        if game.hidden and not self.show_hidden:
            hidden_child = self.find_flowbox_child_for_game(game)
            if hidden_child is not None:
                self.flowbox.remove(hidden_child)
            if game in self.games:
                self.games.remove(game)

            self.select_first_child_when_ready()

    def _save_user_metadata(
        self, game, favorite, tags, notes, rating=None, launch_profile=None,
        save_paths=None, launch_targets=None,
    ):
        def update(data):
            for item in data:
                if isinstance(item, dict) and item.get("gameid") == game.gameid:
                    item["favorite"] = bool(favorite)
                    item["tags"] = list(tags or [])
                    item["notes"] = str(notes or "")
                    item["rating"] = max(0, min(5, int(rating if rating is not None else getattr(game, "rating", 0) or 0)))
                    if launch_profile is not None:
                        item["launch_profile"] = str(launch_profile or "")
                    if save_paths is not None:
                        item["save_paths"] = list(save_paths or [])
                    if launch_targets is not None:
                        item["launch_targets"] = normalize_launch_targets(launch_targets)
                    return True
            return False
        try:
            saved = update_json_file(GAMES_JSON, list, update)
        except (OSError, ValueError, TypeError):
            return False
        if not saved:
            return False
        game.favorite = bool(favorite)
        game.tags = list(tags or [])
        game.notes = str(notes or "")
        game.rating = max(0, min(5, int(rating if rating is not None else getattr(game, "rating", 0) or 0)))
        if launch_profile is not None:
            game.launch_profile = str(launch_profile or "")
        if save_paths is not None:
            game.save_paths = list(save_paths or [])
        if launch_targets is not None:
            game.launch_targets = normalize_launch_targets(launch_targets)
        child = self.find_flowbox_child_for_game(game)
        if child is not None:
            child.label.set_text(self.catalog.title(game))
            if hasattr(child, "meta_label"):
                meta_text = self.game_card_meta_text(game)
                child.meta_label.set_text(meta_text)
                child.meta_label.set_tooltip_text(meta_text)
            child.remove_css_class("favorite")
            if game.favorite:
                child.add_css_class("favorite")
        if child is not None and hasattr(child, "favorite_button"):
            child.favorite_button.set_active(game.favorite)
        if hasattr(self, "details_page") and self.details_page.game.gameid == game.gameid:
            self.details_page.render()
        if hasattr(self, "home_page"):
            self.home_page.refresh()
        self.flowbox.invalidate_filter()
        self.update_library_header()
        self.update_empty_state()
        if self.carrousel_active():
            self.render_carrousel()
        return True

    def on_context_menu_favorite(self, _action, _param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            self._save_user_metadata(game, not game.favorite, game.tags, game.notes)

    def on_context_menu_metadata(self, _action, _param):
        self.context_menu.popdown()
        self.edit_library_metadata(self.selected())

    def edit_library_metadata(self, game):
        if not game:
            return

        if self.defer_settings_navigation(lambda: self.edit_library_metadata(game)):
            return

        def save(favorite, tags, notes, rating, launch_profile, save_paths, launch_targets):
            return self._save_user_metadata(
                game, favorite, tags, notes, rating, launch_profile,
                save_paths, launch_targets,
            )

        profile_catalog = load_json_file(LAUNCH_PROFILES_FILE, {})
        self._metadata_return_page = self.workspace_stack.get_visible_child_name()
        page = GameMetadataPage(self, game, save, profile_names(profile_catalog))
        self.metadata_page = page
        self.workspace_stack.add_named(page, "metadata")
        self.workspace_stack.set_visible_child_name("metadata")

    def return_from_metadata(self):
        page = self.workspace_stack.get_child_by_name("metadata")
        if page is None:
            return
        if self.defer_settings_navigation(lambda: self.close_metadata_page(page)):
            return
        self.close_metadata_page(page)

    def close_metadata_page(self, page):
        if self.workspace_stack.get_child_by_name("metadata") is not page:
            return
        if self.workspace_stack.get_visible_child_name() == "metadata":
            previous = getattr(self, "_metadata_return_page", "library")
            if self.workspace_stack.get_child_by_name(previous) is None:
                previous = "library"
            self.workspace_stack.set_visible_child_name(previous)
        self.workspace_stack.remove(page)
        self.metadata_page = None

    def on_context_menu_performance(self, _action, param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        preset_name = param.get_string()
        def update(data):
            for item in data:
                if item.get("gameid") == game.gameid:
                    apply_performance_preset(item, preset_name)
                    return True
            return False
        if update_json_file(GAMES_JSON, list, update):
            for field, value in PRESETS[preset_name].items():
                setattr(game, field, value)
            game.performance_preset = preset_name

    def on_context_menu_diagnostics(self, _action, _param):
        self.context_menu.popdown()
        self.open_game_diagnostics(self.selected())

    def open_game_diagnostics(self, game):
        if not game:
            return
        if self.defer_settings_navigation(lambda: self.open_game_diagnostics(game)):
            return
        game_data = next((item for item in load_json_file(GAMES_JSON, [])
                          if item.get("gameid") == game.gameid), None)
        if game_data is None:
            return
        current = self.workspace_stack.get_visible_child_name()
        if current != "diagnostics":
            self._diagnostics_return_page = current
        old = self.workspace_stack.get_child_by_name("diagnostics")
        if old is not None:
            self.workspace_stack.remove(old)
        page = DiagnosticsPage(self, self.catalog.title(game))
        page.game = game
        self.diagnostics_page = page
        self.workspace_stack.add_named(page, "diagnostics")
        self.workspace_stack.set_visible_child_name("diagnostics")
        import_roots = ConfigManager().config.get("import-folders", [])
        if isinstance(import_roots, str):
            import_roots = [import_roots] if import_roots else []

        def relink(path):
            apply_relink_candidate(game_data, path)
            self.backup_games()
            def update(data):
                for item in data:
                    if item.get("gameid") == game.gameid:
                        item["path"] = game_data["path"]
                        return True
                return False
            if not update_json_file(GAMES_JSON, list, update):
                return
            self.load_games()
            self.notify_tray_menu_changed()
            self.open_game_diagnostics(game)

        def finished(result):
            if self.workspace_stack.get_child_by_name("diagnostics") is not page:
                return False
            if result is None:
                page.show_error()
            else:
                diagnostics, command, candidates = result
                page.build_content(self.catalog.title(game), diagnostics, command,
                                   bundle_game=game_data, logs_root=LOGS_DIR,
                                   relink_candidates=candidates, on_relink=relink)
            return False

        def worker():
            try:
                from faugus.runner import build_launch_command
                candidates = find_relink_candidates(game_data, import_roots)
                diagnostics = inspect_game(game_data, search_roots=import_roots,
                                           relink=lambda *_: candidates,
                                           runner_roots=COMPATIBILITY_DIRS)
                result = (diagnostics, build_launch_command(game_data), candidates)
            except Exception:
                result = None
            GLib.idle_add(finished, result)

        threading.Thread(target=worker, daemon=True, name="larp-diagnostics").start()

    def return_from_diagnostics(self):
        previous = getattr(self, "_diagnostics_return_page", "library")
        if self.workspace_stack.get_child_by_name(previous) is None:
            self.show_library()
        else:
            self.workspace_stack.set_visible_child_name(previous)

    def on_context_menu_copy_command(self, _action, _param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        from faugus.runner import build_launch_command
        command = build_launch_command(game_to_dict(game))
        self.get_clipboard().set_text(command)
        print(f"Launch command copied for {game.title}")

    def on_context_menu_target(self, _action, param):
        self.context_menu.popdown()
        game = self.selected()
        target_name = param.get_string() if param else ""
        if not game or not target_name:
            return
        supports_logs = game.runner not in ("Steam", "Linux-Native")
        self.on_button_play_clicked(None, game, with_logs=supports_logs, launch_target=target_name)

    def on_context_menu_export_definition(self, _action, _param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        chooser = Gtk.FileChooserNative(
            title="Export game definition",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label="Export",
            cancel_label="Cancel",
        )
        safe_title = "".join(char if char.isalnum() or char in "-_." else "_" for char in game.title)
        chooser.set_current_name(f"{safe_title or game.gameid}.faugus-game.json")

        def on_response(dialog, response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path:
                        Path(path).write_text(dumps_game_definition(game), encoding="utf-8")
            except OSError:
                pass
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def on_context_menu_export_capsule(self, _action, _param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        chooser = Gtk.FileChooserNative(
            title="Export game capsule",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label="Export",
            cancel_label="Cancel",
        )
        safe_title = "".join(char if char.isalnum() or char in "-_." else "_" for char in game.title)
        chooser.set_current_name(f"{safe_title or game.gameid}.faugus-capsule.zip")

        def on_response(dialog, response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path:
                        artwork = [getattr(game, "cover", ""), getattr(game, "icon", "")]
                        create_capsule(path, game, artwork_paths=[item for item in artwork if item])
            except (OSError, ValueError):
                pass
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def on_context_menu_snapshot_prefix(self, _action, _param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        prefix = expand_path(getattr(game, "prefix", ""))
        if not prefix or not os.path.isdir(prefix):
            return
        chooser = Gtk.FileChooserNative(
            title="Create prefix snapshot",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label="Create",
            cancel_label="Cancel",
        )
        safe_title = "".join(char if char.isalnum() or char in "-_." else "_" for char in game.title)
        chooser.set_current_name(f"{safe_title or game.gameid}.prefix.tar.gz")

        def on_response(dialog, response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path:
                        create_snapshot(prefix, path, label=game.title)
            except (OSError, ValueError):
                pass
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def on_context_menu_category(self, action, param):
        category_name = param.get_string()
        game = self.selected()
        selected_gameid = game.gameid if game else None
        self.context_menu.popdown()
        if not selected_gameid:
            return
        try:
            def update(data):
                for item in data:
                    if item.get("gameid") == selected_gameid:
                        raw_cat = item.get("category", [])
                        current_cats = [raw_cat] if isinstance(raw_cat, str) else list(raw_cat) if isinstance(raw_cat, list) else []
                        if category_name == _("None"):
                            current_cats = []
                        elif category_name in current_cats:
                            current_cats.remove(category_name)
                        else:
                            current_cats.append(category_name)
                        if current_cats:
                            item["category"] = current_cats
                        else:
                            item.pop("category", None)
                        return (current_cats,)
                return False
            result = update_json_file(GAMES_JSON, list, update)
            if result is False:
                return
            game.category = result[0] or None

        except Exception:
            return

        if self.carrousel_active():
            games = self.carrousel_visible_games()
            for idx, g in enumerate(games):
                if g.gameid == selected_gameid:
                    self.carrousel_index = idx
                    break
            self.render_carrousel()
            return

        self.flowbox.invalidate_filter()

        self.flowbox.unselect_all()

        child_to_select = next((c for c in widget_children(self.flowbox) if c.get_child_visible() and c.game.gameid == selected_gameid), None)
        if child_to_select is None:
            child_to_select = self.first_visible_child()
        if child_to_select is not None:
            self._focus_flowbox_child(child_to_select)

    def on_context_menu_game_location(self, action, param):
        self.context_menu.popdown()
        subprocess.Popen(["xdg-open", self.current_game])

    def on_context_menu_prefix_location(self, action, param):
        self.context_menu.popdown()
        subprocess.Popen(["xdg-open", self.current_prefix])

    def on_context_menu_prefix_terminal(self, action, param):
        if self.context_menu:
            self.context_menu.popdown()
        if not self.current_prefix or not os.path.isdir(self.current_prefix):
            return
        command = build_prefix_terminal_command(self.current_prefix)
        if command:
            subprocess.Popen(
                command,
                cwd=self.current_prefix,
                env=prefix_environment(self.current_prefix, subprocess_env()),
            )

    def on_context_menu_prefix_health(self, action, param):
        if self.context_menu:
            self.context_menu.popdown()
        report = inspect_prefix(self.current_prefix)
        status = "healthy" if report["complete"] else "incomplete"
        print(
            f"Prefix {status}: {report['path']} "
            f"({', '.join(report['present']) or 'no standard files detected'})"
        )

    def on_context_menu_save_backup(self, action, param):
        if self.context_menu:
            self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        plan = plan_save_backup(vars(game), prefix=expand_path(game.prefix))
        if not plan.has_saves:
            print(f"No save files found for {game.title}: {'; '.join(plan.warnings)}")
            return
        safe_title = "".join(char if char.isalnum() or char in "-_" else "_" for char in game.title)
        destination = Path(SAVE_BACKUP_DIR) / f"{safe_title or game.gameid}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.tar.gz"
        try:
            create_save_backup(plan, destination)
            print(f"Save backup created: {destination}")
        except (OSError, ValueError) as error:
            print(f"Save backup failed for {game.title}: {error}")

    def run_file_in_prefix(self, game, file_run):
        prefix = expand_path(game.prefix)
        runner = resolve_game_runner(game.runner)
        title_formatted = game.gameid
        game_directory = os.path.dirname(expand_path(game.path))
        cwd = game_directory if game_directory and os.path.isdir(game_directory) else None
        escaped_file_run = file_run.replace("'", "'\\''")
        command_parts = []

        command_parts.append("FAUGUS_DISABLE_UPDATES=1")
        if title_formatted:
            command_parts.append(f"LOG_DIR={title_formatted}")
        if prefix:
            command_parts.append(f"WINEPREFIX='{prefix}'")
        if runner:
            command_parts.append(f"PROTONPATH='{resolve_protonpath(runner)}'")
        for arg in expand_path(game.launch_arguments).splitlines():
            arg = arg.strip()
            if is_env_assignment(arg):
                command_parts.append(arg)
        if escaped_file_run.endswith(".reg"):
            command_parts.append(f"'{UMU_RUN}' regedit '{escaped_file_run}'")
        else:
            command_parts.append(f"'{UMU_RUN}' '{escaped_file_run}'")

        command = ' '.join(command_parts)
        cmd = (sys.executable, "-m", "faugus.runner", command)
        subprocess.Popen(cmd, cwd=cwd, env=subprocess_env())

        self.record_recent_run_file(game.gameid, file_run)

    def record_recent_run_file(self, gameid, file_run):
        def update(data):
            files = [f for f in data.get(gameid, []) if f != file_run]
            data[gameid] = [file_run, *files][:5]
        update_json_file(RECENT_RUN_FILES, dict, update)

    def on_context_menu_run(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        filechooser = new_file_chooser(
            self,
            _("Select a file to run in the prefix"),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, "run_in_prefix")

        add_windows_file_filters(filechooser)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                file_run = dialog_fc.get_file().get_path()
                self.run_file_in_prefix(game, file_run)

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def on_context_menu_recent_run(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        file_run = param.get_string()
        if os.path.isfile(file_run):
            self.run_file_in_prefix(game, file_run)

    def on_context_menu_clear_recent(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if not game:
            return
        def update(data):
            if game.gameid not in data:
                return False
            del data[game.gameid]
        update_json_file(RECENT_RUN_FILES, dict, update)

    def on_context_show_logs(self, action, param):
        self.context_menu.popdown()
        game = self.selected()
        if game:
            self.on_show_logs_clicked()

    def on_show_logs_clicked(self):
        self.show_game_logs(self.selected())

    def show_game_logs(self, game):
        if not game:
            return
        if self.defer_settings_navigation(lambda: self.show_game_logs(game)):
            return
        current = self.workspace_stack.get_visible_child_name()
        if current != "logs":
            self._logs_return_page = current
        old = self.workspace_stack.get_child_by_name("logs")
        if old is not None and old.game.gameid == game.gameid:
            self.logs_page = old
            old.refresh()
            self.workspace_stack.set_visible_child_name("logs")
            return
        if old is not None:
            old.generation += 1
            old.render_generation += 1
            self.workspace_stack.remove(old)
        self.logs_page = GameLogsPage(self, game, LOGS_DIR)
        self.workspace_stack.add_named(self.logs_page, "logs")
        self.workspace_stack.set_visible_child_name("logs")

    def return_from_logs(self):
        previous = getattr(self, "_logs_return_page", "library")
        if self.workspace_stack.get_child_by_name(previous) is None:
            self.show_library()
        else:
            self.workspace_stack.set_visible_child_name(previous)

    def _existing_gameids(self):
        ids = {g.gameid for g in self.games}
        ids.update(g.get("gameid") for g in load_json_file(GAMES_JSON, []))
        return ids

    def on_duplicate_clicked(self):
        game = self.selected()

        load_red_entry_css()

        dup_dialog = DuplicateDialog(self, game.title)
        dup_dialog.connect("response", self._on_confirm_duplicate_response, game)

    def _on_confirm_duplicate_response(self, dialog, response, game):
        if response != Gtk.ResponseType.OK:
            destroy_and_release(dialog)
            return

        new_title = dialog.entry_title.get_text().strip()
        title_formatted = format_title(new_title)

        if not new_title or not title_formatted:
            mark_invalid_widget(dialog.entry_title)
            return

        if any(new_title.casefold() == g.title.casefold() for g in self.games):
            self.show_warning_dialog_main(
                dialog,
                _("%s already exists") % new_title,
                ""
            )
            return

        base_gameid = title_formatted
        title_formatted = unique_gameid(base_gameid, self._existing_gameids())
        if title_formatted != base_gameid:
            print(f"{PRODUCT_NAME}: game ID '{base_gameid}' already in use, assigned '{title_formatted}'")

        icon = game.icon
        new_icon = f"{ICONS_DIR}/{title_formatted}.png"
        if os.path.exists(icon):
            shutil.copyfile(icon, new_icon)

        cover = game.cover
        new_cover = f"{COVERS_DIR}/{title_formatted}.png"
        if os.path.exists(cover):
            shutil.copyfile(cover, new_cover)
        else:
            new_cover = ""

        banner = f"{BANNERS_DIR}/{game.gameid}.png"
        if os.path.isfile(banner):
            shutil.copyfile(banner, f"{BANNERS_DIR}/{title_formatted}.png")

        new_addapp_bat = f"{os.path.dirname(expand_path(game.path))}/faugus-{title_formatted}.bat"
        if os.path.exists(expand_path(game.addapp_bat)):
            shutil.copyfile(expand_path(game.addapp_bat), new_addapp_bat)

        game_dict = game_to_dict(game)
        if isinstance(game_dict["category"], list):
            game_dict["category"] = list(game_dict["category"])
        game_dict["gameid"] = title_formatted
        game_dict["title"] = new_title
        game_dict["icon"] = new_icon
        game_dict["cover"] = new_cover
        game_dict["addapp_bat"] = new_addapp_bat

        new_game = Game(**game_dict)

        self.games.append(new_game)
        if not self.save_games():
            self.games.remove(new_game)
            return

        self.show_new_game(new_game)

        destroy_and_release(dialog)

    def on_item_release_event(self, gesture, n_press, x, y):
        current_item = self.flowbox.get_child_at_pos(int(x), int(y))
        if not current_item:
            return

        self.flowbox.select_child(current_item)
        if n_press == 2:
            self.on_item_double_click(current_item)

    def on_item_double_click(self, item):
        self.play_or_notify(self.selected())

    def leave_search(self):
        game = self.selected()
        self.entry_search.set_text("")
        if getattr(self, '_carrousel_search_source', None):
            GLib.source_remove(self._carrousel_search_source)
            self._carrousel_search_source = None
        if game:
            self.select_game_by_title(game.title)
        else:
            self.select_first_child()

    def on_key_press_event(self, controller, keyval, keycode, state):
        if self.power_menu_visible():
            if keyval == Gdk.KEY_Escape:
                self.hide_power_menu()
                return True
            return False

        if keyval == Gdk.KEY_d and state & Gdk.ModifierType.CONTROL_MASK:
            self.show_game_details(self.selected())
            return True

        if keyval == Gdk.KEY_k and state & Gdk.ModifierType.CONTROL_MASK:
            self.show_command_palette()
            return True

        if keyval == Gdk.KEY_n and state & Gdk.ModifierType.CONTROL_MASK:
            self.on_button_add_clicked(self.button_add)
            return True

        if keyval == Gdk.KEY_i and state & Gdk.ModifierType.CONTROL_MASK:
            self.on_button_import_clicked(self.button_import)
            return True

        if keyval == Gdk.KEY_r and state & Gdk.ModifierType.CONTROL_MASK:
            self.load_games()
            self.update_library_header()
            return True

        if keyval == Gdk.KEY_comma and state & Gdk.ModifierType.CONTROL_MASK:
            self.on_button_settings_clicked(self.button_settings)
            return True

        if keyval == Gdk.KEY_f and state & Gdk.ModifierType.CONTROL_MASK:
            self.show_library()
            self.entry_search.grab_focus()
            return True

        if keyval == Gdk.KEY_h and state & Gdk.ModifierType.CONTROL_MASK:
            try:
                config = ConfigManager()
                current = config.config.get("show-hidden", "False")
                new_value = "False" if current == "True" else "True"
                config.set_value("show-hidden", new_value)
                config.save_config()

                self.show_hidden = new_value == "True"
                self.apply_show_hidden_change()
                self.select_first_child_when_ready()
                return True
            except Exception:
                return False

        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.ALT_MASK:
            return self.toggle_fullscreen()

        if keyval == Gdk.KEY_Escape:
            if self.workspace_stack.get_visible_child_name() != "library":
                if self.workspace_stack.get_visible_child_name() == "details":
                    self.return_from_details()
                else:
                    self.show_library()
                return True
            if self._is_fullscreen():
                self.unfullscreen()
                self.fullscreen_activated = False
                return True
            self.show_power_menu(self)
            return True

        game = self.selected()
        if not game:
            return False

        selected_children = self.flowbox.get_selected_children()
        if not self.carrousel_active() and (
            not selected_children or not selected_children[0].is_focus()
        ):
            return False

        if keyval == Gdk.KEY_Return:
            self.play_or_notify(game)

        if keyval == Gdk.KEY_Delete:
            self.on_button_delete_clicked()

        return False

    def running_dialog(self, title):
        show_message_dialog(_("%s is running") % title, parent=self)

    def play_or_notify(self, game):
        if game.gameid in self.running:
            self.running_dialog(game.title)
        else:
            self.on_button_play_clicked()

    def load_config(self):
        cfg = ConfigManager()

        self.system_tray = cfg.config.get('system-tray', 'False') == 'True'
        self.mono_icon = cfg.config.get('mono-icon', 'False') == 'True'
        self.auto_close_on_launch = cfg.config.get('auto-close-on-launch', 'False') == 'True'
        self.interface_mode = cfg.config.get('interface-mode', '').strip('"')
        self.background_mode = cfg.config.get('background-mode', 'default').strip('"')
        self.overview_color_mode = cfg.config.get('overview-color-mode', 'default').strip('"')
        self.widget_color_mode = cfg.config.get('widget-color-mode', 'default').strip('"')
        self.background_color = cfg.config.get('background-color', 'rgb(61,174,233)').strip('"')
        self.overview_color = cfg.config.get('overview-color', 'rgb(61,174,233)').strip('"')
        self.theme_engine = cfg.config.get('theme-engine', 'adwaita').strip('"')
        self.interface_theme = cfg.config.get('interface-theme', 'system').strip('"')
        self.accent_color = cfg.get_accent_color()
        self.banner_enabled = cfg.config.get('banner-enabled', 'True') == 'True'
        self.steamgriddb_enabled = cfg.config.get('steamgriddb-enabled', 'False') == 'True'
        self.labels_enabled = cfg.config.get('labels-enabled', 'False') == 'True'
        self.zoom_enabled = cfg.config.get('zoom-enabled', 'True') == 'True'
        self.auto_hide_enabled = cfg.config.get('auto-hide-enabled', 'False') == 'True'
        self.gamepad_navigation = cfg.config.get('gamepad-navigation', 'False') == 'True'
        self.language = cfg.config.get('language', '')
        self.show_hidden = cfg.config.get('show-hidden', 'False') == 'True'
        self.categories_enabled = cfg.config.get('categories-enabled', 'False') == 'True'
        self.sort_enabled = cfg.config.get('sort-enabled', 'False') == 'True'
        self.header_bar = cfg.config.get('header-bar', 'False') == 'True'
        self.hide_title_bar = cfg.config.get('hide-title-bar', 'False') == 'True'
        self.startup_window_size = cfg.config.get('startup-window-size', '').strip('"')
        try:
            self.window_width = max(800, int(cfg.config.get('width', 1280)))
        except (TypeError, ValueError):
            self.window_width = 1280
        try:
            self.window_height = max(600, int(cfg.config.get('height', 720)))
        except (TypeError, ValueError):
            self.window_height = 720
        self.cover_size = int(cfg.config.get('cover-size', 100))
        self.grid_position = cfg.config.get('grid-position', 'Middle').strip('"')
        self.grid_orientation = cfg.config.get('grid-orientation', 'Vertical').strip('"')
        grid_max_children_enabled = cfg.config.get('grid-max-children-enabled', 'False') == 'True'
        self.grid_max_children_per_line = int(cfg.config.get('grid-max-children-per-line', 20)) if grid_max_children_enabled else 20
        self.overview_enabled = cfg.config.get('overview-enabled', 'False') == 'True'
        self.sort = cfg.config.get('sort', '')
        self.category = cfg.config.get('category', '')
        self.steam_user = cfg.config.get('steam-user', 'all')
        try:
            persisted_queue = json.loads(cfg.config.get('launch-queue', '[]'))
        except (TypeError, ValueError, json.JSONDecodeError):
            persisted_queue = []
        self.launch_queue = normalize_queue(persisted_queue)

    def load_games(self):
        schedule_malloc_trim()
        games_data = load_json_file(GAMES_JSON, [])

        self.games.clear()
        for game_data in games_data:
            game = Game(**prepare_game_kwargs(game_data))

            if not self.show_hidden and game.hidden:
                continue

            self.games.append(game)

        self.games = sorted(self.games, key=lambda x: self.catalog.title(x).casefold())
        self._game_save_snapshot = {game.gameid: copy.deepcopy(game_to_save_dict(game)) for game in self.games}
        if hasattr(self, "details_page"):
            current = next((g for g in self.games if g.gameid == self.details_page.game.gameid), None)
            if current:
                self.details_page.game = current
                self.details_page.render()
            elif self.workspace_stack.get_visible_child_name() == "details":
                self.show_library()
        if hasattr(self, "home_page"):
            self.home_page.refresh()
        self.update_library_header()
        if hasattr(self, "empty_state"):
            empty_visible = not self.games
            self.empty_state.set_visible(empty_visible)
            getattr(self, "empty_state_card", self.empty_state).set_visible(empty_visible)

        if self.carrousel_active():
            self.render_carrousel()
            return

        w = self.get_focus()
        while w is not None:
            if w is self.flowbox:
                self.set_focus(None)
                break
            w = w.get_parent()

        self.flowbox.remove_all()
        self.populate_flowbox_incremental()

    def populate_flowbox_incremental(self, batch_size=8):
        games_iter = iter(self.games)

        generation = object()
        self._flowbox_populate_generation = generation

        def step():
            if getattr(self, '_flowbox_populate_generation', None) is not generation:
                return False

            done = False
            for _ in range(batch_size):
                game = next(games_iter, None)
                if game is None:
                    done = True
                    break
                self.add_item_list(game)

            self.lazy_images.schedule()
            if not self.flowbox.get_selected_children():
                self.select_first_visible_child()
                self.update_overview_panel()
            if done:
                self.update_empty_state()

            return not done

        GLib.idle_add(step)

    def on_empty_state_action(self, button):
        action = getattr(self, "_empty_action", "add")
        if action == "browse":
            self.reset_library_filters()
        elif action == "clear":
            for filter_button in self.filter_buttons.values():
                filter_button.set_active(False)
            self.current_category = _("All")
            self.button_category.set_label(self.current_category)
            self.entry_search.set_text("")
            self.flowbox.invalidate_filter()
            self.update_empty_state()
        else:
            self.on_button_add_clicked(button)

    def update_empty_state(self):
        """Explain the current empty state and offer a relevant next action."""
        empty_state = getattr(self, "empty_state", None)
        if empty_state is None:
            return False
        carousel = self.carrousel_active()
        visible = bool(self.carrousel_visible_games()) if carousel else any(child.get_child_visible() for child in self.flowbox)
        if carousel and hasattr(self, "carousel_selected_actions"):
            self.carousel_selected_actions.set_visible(visible)
        if visible:
            empty_state.set_visible(False)
            self.empty_state_card.set_visible(False)
            return False
        search = self.entry_search.get_text().strip()
        filtered = bool(search or self.context_filters or (self.categories_enabled and self.current_category != _("All")))
        destination = getattr(self, "navigation_id", "all")
        if filtered:
            message, action, button_text, icon = (_("No games match the current filters."), "clear", _("Clear filters"), "system-search-symbolic")
        elif destination == "favorites":
            message, action, button_text, icon = (_("No favorites yet. Mark a game as a favorite from its menu."), "browse", _("Browse library"), "starred-symbolic")
        elif destination == "recent":
            message, action, button_text, icon = (_("No recently played games yet. Your next session will appear here."), "browse", _("Browse library"), "document-open-recent-symbolic")
        else:
            message, action, button_text, icon = (_("No games yet. Use Add or Import libraries to build your collection."), "add", _("Add a game"), "applications-games-symbolic")
        self._empty_action = action
        self.empty_state.set_text(message)
        self.empty_icon.set_from_icon_name(icon)
        self.empty_primary.set_label(button_text)
        self.empty_secondary.set_visible(action == "add")
        empty_state.set_visible(True)
        self.empty_state_card.set_visible(True)
        return False

    def schedule_zoom_apply(self):
        if getattr(self, '_zoom_apply_source', None):
            GLib.source_remove(self._zoom_apply_source)

        def fire():
            self._zoom_apply_source = None
            self.apply_zoom()
            return False

        self._zoom_apply_source = GLib.timeout_add(150, fire)

    def apply_zoom(self):
        if self.carrousel_active():
            self.render_carrousel()
            return

        if self.interface_mode != "Covers":
            return

        self.cover_textures.textures.clear()
        for child in self.flowbox:
            width, height = self.cover_dimensions(self.cover_size)
            child.set_size_request(width, -1)
            if hasattr(child, "cover"):
                child.cover.set_size_request(width, height)
            self.lazy_images.unload(child)
        self.lazy_images.schedule()

    def game_card_meta_text(self, game):
        """Build the compact metadata line used by every library card."""
        playtime = self.format_playtime_display(getattr(game, "playtime", 0))
        tags = [str(tag).strip() for tag in getattr(game, "tags", []) if str(tag).strip()]
        try:
            rating = max(0, min(5, int(getattr(game, "rating", 0) or 0)))
        except (TypeError, ValueError):
            rating = 0
        parts = []
        if playtime:
            parts.append(_("Played {}").format(playtime))
        if rating:
            parts.append(_("Rating {}/5").format(rating))
        if tags:
            parts.append(" • ".join(tags[:2]))
        if game.gameid in self.launching_games:
            return _("Starting game…")
        if game.gameid in self.running:
            return _("Running")
        return "  ·  ".join(parts) if parts else _("Never played")

    def add_item_list(self, game):
        zoom_pct = self.cover_size

        if self.interface_mode == "List":
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        if self.interface_mode == "Grid":
            hbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            hbox.set_size_request(200, -1)
        if self.interface_mode in ("Covers", "Carrousel"):
            hbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        game_label = Gtk.Label.new(self.catalog.title(game))
        game_label.add_css_class("game-label")

        source_name = getattr(game, "source", "") or getattr(game, "runner", "")
        source_label = Gtk.Label.new(str(source_name).replace("-", " ").title() if source_name else "")
        source_label.add_css_class("dim-label")
        source_label.add_css_class("source-badge")
        source_label.set_visible(bool(source_name) and str(source_name).lower() != "default")
        source_label.set_ellipsize(Pango.EllipsizeMode.END)

        meta_text = self.game_card_meta_text(game)
        meta_label = Gtk.Label.new(meta_text)
        meta_label.add_css_class("game-meta")
        meta_label.set_ellipsize(Pango.EllipsizeMode.END)
        meta_label.set_xalign(0)
        meta_label.set_tooltip_text(meta_text)

        details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        details_box.set_valign(Gtk.Align.CENTER)
        title_button = Gtk.Button(child=game_label)
        title_button.add_css_class("game-title-button")
        title_button.set_tooltip_text(_("View game details"))
        title_button.connect("clicked", lambda *_: self.show_game_details(game))
        details_box.append(title_button)
        details_box.append(meta_label)
        details_box.append(source_label)

        if self.interface_mode in ("Grid", "Covers", "Carrousel"):
            game_label.set_wrap(True)
            game_label.set_lines(2)
            game_label.set_ellipsize(Pango.EllipsizeMode.END)
            game_label.set_max_width_chars(1)
            game_label.set_justify(Gtk.Justification.CENTER)

        child = Gtk.FlowBoxChild()
        child.game = game
        child.label = game_label
        child.hbox = hbox
        child.details_box = details_box
        child.meta_label = meta_label
        child.add_css_class("flowbox-entry")
        child.set_css_name("entry")
        if getattr(game, "favorite", False):
            child.add_css_class("favorite")
        if getattr(game, "missing_executable", False):
            child.add_css_class("missing")
        if game.gameid in self.running:
            child.add_css_class("running")
        child.set_tooltip_text(self.catalog.title(game))

        anim_box = Gtk.Box()
        anim_box.add_css_class("launch-overlay")
        anim_box.set_hexpand(True)
        anim_box.set_vexpand(True)
        child.anim_box = anim_box

        if self.interface_mode == "List":
            image = Gtk.Image()
            image.set_pixel_size(40)
            image.set_size_request(40, 40)

            child.image = image

            image.set_margin_start(10)
            image.set_margin_end(10)
            image.set_margin_top(10)
            image.set_margin_bottom(10)

            details_box.set_margin_start(10)
            details_box.set_margin_end(10)
            details_box.set_margin_top(8)
            details_box.set_margin_bottom(8)
            game_label.set_ellipsize(Pango.EllipsizeMode.END)
            game_label.set_max_width_chars(1)
            game_label.set_hexpand(True)
            game_label.set_xalign(0)
            details_box.set_hexpand(True)

            hbox.append(image)
            hbox.append(details_box)

            child.set_size_request(300, -1)
            self.flowbox.set_homogeneous(True)
            child.set_valign(Gtk.Align.START)
            child.set_halign(Gtk.Align.FILL)

        if self.interface_mode == "Grid":
            child.set_hexpand(False)
            child.set_vexpand(False)

            block_size = 100

            image = Gtk.Image()
            image.set_pixel_size(block_size)
            image.set_size_request(block_size, block_size)

            child.image = image

            image.set_margin_top(10)
            details_box.set_margin_top(10)
            details_box.set_margin_start(10)
            details_box.set_margin_end(10)
            details_box.set_margin_bottom(10)

            hbox.append(image)
            details_box.set_vexpand(True)
            details_box.set_halign(Gtk.Align.CENTER)
            details_box.set_valign(Gtk.Align.CENTER)
            game_label.set_justify(Gtk.Justification.CENTER)
            meta_label.set_xalign(0.5)
            source_label.set_halign(Gtk.Align.CENTER)
            hbox.append(details_box)

            child.set_valign(Gtk.Align.START)
            child.set_halign(Gtk.Align.START)

        if self.interface_mode in ("Covers", "Carrousel"):
            child.add_css_class("cover-container")
            width, height = self.cover_dimensions(zoom_pct)
            child.set_size_request(width, -1)
            child.set_hexpand(False)
            child.set_vexpand(False)
            child.set_halign(Gtk.Align.START)
            child.set_valign(Gtk.Align.START)
            image2 = new_picture()
            image2.set_size_request(width, height)
            image2.set_content_fit(Gtk.ContentFit.COVER)
            image2.set_can_shrink(True)
            image2.add_css_class("cover-art")
            image2.set_paintable(self.get_cover_placeholder(width, height))
            child.cover = image2
            artwork = Gtk.Overlay()
            artwork.set_child(image2)
            if not os.path.isfile(game.cover):
                fallback = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
                fallback.add_css_class("missing-cover")
                fallback.set_halign(Gtk.Align.FILL)
                fallback.set_valign(Gtk.Align.FILL)
                identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
                identity.set_halign(Gtk.Align.CENTER)
                identity.set_valign(Gtk.Align.CENTER)
                identity.set_vexpand(True)
                monogram = "".join(word[0] for word in game.title.split()[:2]).upper()
                mark = Gtk.Label(label=monogram)
                mark.add_css_class("cover-monogram")
                identity.append(mark)
                caption = Gtk.Label(label=_("No cover art"))
                caption.add_css_class("game-meta")
                identity.append(caption)
                fallback.append(identity)
                artwork.add_overlay(fallback)
            hbox.append(artwork)
            details_box.set_margin_top(10)
            details_box.set_size_request(-1, 48)
            details_box.set_visible(True)
            game_label.set_xalign(0)
            game_label.set_justify(Gtk.Justification.LEFT)
            game_label.set_lines(1)
            game_label.set_size_request(-1, 22)
            meta_label.set_xalign(0)
            source_label.set_visible(False)
            hbox.append(details_box)

        overlay = Gtk.Overlay()
        deco_entry = GObject.new(Gtk.Box, css_name="entry")
        deco_entry.set_can_target(False)
        deco_entry.set_focusable(False)
        deco_entry.set_hexpand(True)
        deco_entry.set_vexpand(True)
        deco_entry.add_css_class("game")
        deco_entry.add_css_class("list-row-entry")
        overlay.set_child(deco_entry)
        overlay.add_overlay(hbox)
        overlay.set_measure_overlay(hbox, True)
        overlay.add_overlay(anim_box)
        anim_box.set_can_target(False)
        child.set_child(overlay)

        make_descendants_untargetable(child)
        overlay.set_can_target(True)
        hbox.set_can_target(True)
        title_button.set_can_target(True)
        game_label.set_can_target(True)
        details_box.set_can_target(True)
        if self.interface_mode in ("Covers", "Carrousel"):
            artwork.set_can_target(True)
            favorite = Gtk.ToggleButton(icon_name="starred-symbolic", active=game.favorite)
            favorite.add_css_class("card-favorite")
            favorite.set_halign(Gtk.Align.END)
            favorite.set_valign(Gtk.Align.START)
            favorite.set_tooltip_text(_("Toggle favorite"))
            favorite.update_property([Gtk.AccessibleProperty.LABEL], [_("Toggle favorite")])
            favorite.connect("toggled", lambda b: self.toggle_game_favorite(game) if b.get_active() != game.favorite else None)
            artwork.add_overlay(favorite)
            child.favorite_button = favorite
            detail_button = Gtk.Button(label=_("Details"))
            detail_button.add_css_class("card-details")
            detail_button.set_halign(Gtk.Align.START)
            detail_button.set_valign(Gtk.Align.END)
            detail_button.set_tooltip_text(_("View game details"))
            detail_button.connect("clicked", lambda *_: self.show_game_details(game))
            artwork.add_overlay(detail_button)
            child.details_button = detail_button
        # Interactive controls are appended after passive descendants are made
        # untargetable. A card click selects; its buttons act on that exact game.
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.add_css_class("card-actions")
        play = Gtk.Button()
        play.add_css_class("card-play")
        playing = game.gameid in self.running
        play_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        play_content.set_halign(Gtk.Align.CENTER)
        play_content.append(Gtk.Image.new_from_icon_name("media-playback-stop-symbolic" if playing else "media-playback-start-symbolic"))
        play_content.append(Gtk.Label(label=_("Stop") if playing else _("Play")))
        play.set_child(play_content)
        play.set_hexpand(True)
        play.set_tooltip_text((_("Stop %s") if playing else _("Play %s")) % game.title)
        def select_game():
            self.flowbox.unselect_all()
            self.flowbox.select_child(child)
        def play_game(*_):
            select_game()
            self.on_button_play_clicked()
        play.connect("clicked", play_game)
        actions.append(play)
        more = Gtk.Button(icon_name="view-more-symbolic")
        more.add_css_class("card-overflow")
        more.set_tooltip_text(_("Actions for %s") % game.title)
        more.update_property([Gtk.AccessibleProperty.LABEL], [_("Actions for %s") % game.title])
        def show_card_menu(*_):
            self.flowbox.unselect_all()
            self.flowbox.select_child(child)
            self.open_context_menu(game, more, None)
            self.context_menu.set_position(Gtk.PositionType.RIGHT)
            self.context_menu.popup()
        more.connect("clicked", show_card_menu)
        actions.append(more)
        child.play_button = play
        child.overflow_button = more
        child.actions = actions
        if self.interface_mode == "List":
            actions.set_hexpand(False)
            play.set_hexpand(False)
            play.set_size_request(84, -1)
            actions.set_valign(Gtk.Align.CENTER)
            actions.set_margin_end(12)
            hbox.append(actions)
        else:
            hbox.append(actions)
        self.flowbox.append(child)
        self.setup_dnd_for_widget(child)

    def update_game_visual(self, flowbox_child):
        game = flowbox_child.game

        self.lazy_images.mark_loaded(flowbox_child)

        if hasattr(flowbox_child, "image"):
            size = 40 if self.interface_mode == "List" else 100
            flowbox_child.image.set_from_paintable(self.get_game_artwork(game, size, size))

        if hasattr(flowbox_child, "play_button"):
            running = game.gameid in self.running
            content = flowbox_child.play_button.get_child()
            content.get_first_child().set_from_icon_name("media-playback-stop-symbolic" if running else "media-playback-start-symbolic")
            content.get_last_child().set_text(_("Stop") if running else _("Play"))
        if hasattr(flowbox_child, "cover"):
            zoom_width, zoom_height = self.cover_dimensions(getattr(self, "cover_size", 100))

            surface = self.get_cover_paintable(game, zoom_width, zoom_height)
            flowbox_child.cover.set_paintable(surface)
            self.lazy_images.schedule()

    def cover_dimensions(self, zoom_pct):
        zoom_width = max(140, int(184 * (zoom_pct / 100.0)))
        return zoom_width, int(zoom_width * 1.5)

    def icon_path(self, game):
        if self.interface_mode in ("List", "Grid") and os.path.isfile(game.cover):
            return game.cover
        if os.path.isfile(game.icon):
            return game.icon
        return game.cover if os.path.isfile(game.cover) else FAUGUS_PNG

    def icon_texture_key(self, game, width, height):
        scale = self.device_scale()
        return icon_key(self.icon_path(game), self.is_game_installed(game), int(width * scale), int(height * scale))

    def cover_texture_key(self, path, installed):
        width, height = self.cover_dimensions(self.cover_size)
        scale = self.device_scale()
        return cover_key(path, installed, int(width * scale), int(height * scale))

    def get_game_artwork(self, game, width, height):
        texture = self.icon_textures.get(self.icon_texture_key(game, width, height))
        return HiDpiPaintable(texture, width, height)

    def set_icon_async(self, child, size):
        def apply(texture):
            if child in self.lazy_images.loaded and child.get_parent() is not None:
                child.image.set_from_paintable(HiDpiPaintable(texture, size, size))

        self.icon_textures.load(self.icon_texture_key(child.game, size, size), apply, self.lazy_images.schedule)

    def get_cover_texture(self, path, installed):
        return self.cover_textures.get(self.cover_texture_key(path, installed))

    def set_cover_async(self, picture, game, width, height):
        picture.set_paintable(self.get_cover_placeholder(width, height))
        if not os.path.isfile(game.cover):
            return

        def apply(texture):
            width, height = self.cover_dimensions(self.cover_size)
            picture.set_paintable(HiDpiPaintable(texture, width, height))

        key = self.cover_texture_key(game.cover, self.is_game_installed(game))
        self.cover_textures.load(key, apply, self.lazy_images.schedule)

    def prefetch_carrousel_covers(self, games):
        n = len(games)
        if not n:
            return
        window_paths = set()
        for offset in range(-7, 8):
            game = games[(self.carrousel_index + offset) % n]
            window_paths.add(game.cover)
            if os.path.isfile(game.cover):
                self.cover_textures.load(self.cover_texture_key(game.cover, self.is_game_installed(game)), lambda texture: None)
        self.cover_textures.trim(window_paths, 40)

    def load_child_image(self, child):
        if self.interface_mode == "Covers":
            width, height = self.cover_dimensions(self.cover_size)
            self.set_cover_async(child.cover, child.game, width, height)
        else:
            self.set_icon_async(child, 40 if self.interface_mode == "List" else 100)

    def unload_child_image(self, child):
        if getattr(child, "cover", None) is not None:
            width, height = self.cover_dimensions(self.cover_size)
            child.cover.set_paintable(self.get_cover_placeholder(width, height))
        elif getattr(child, "image", None) is not None:
            child.image.set_from_paintable(None)

    def trim_image_caches(self, near, tight=False):
        if self.interface_mode == "Covers":
            keep = {child.game.cover for child in near}
            self.cover_textures.trim(keep, len(keep) if tight else len(keep) * 2 + 64)
        else:
            keep = {self.icon_path(child.game) for child in near}
            self.icon_textures.trim(keep, len(keep) if tight else len(keep) * 2 + 64)

    def get_cover_placeholder(self, width, height):
        rgb = self.placeholder_rgb
        scale = self.device_scale()
        key = (width, height, tuple(rgb), scale)
        if not hasattr(self, '_cover_placeholders'):
            self._cover_placeholders = {}
        placeholder = self._cover_placeholders.get(key)
        if placeholder is None:
            self._cover_placeholders.clear()
            placeholder = create_accent_placeholder_paintable(width, height, scale, rgb=rgb)
            self._cover_placeholders[key] = placeholder
        return placeholder

    def get_cover_paintable(self, game, width, height):
        if not os.path.isfile(game.cover):
            return self.get_cover_placeholder(width, height)

        texture = self.get_cover_texture(game.cover, self.is_game_installed(game))
        return HiDpiPaintable(texture, width, height)

    def is_game_installed(self, game):
        if game.runner == "Steam":
            steam_user = game.steam_user or None
            cache = getattr(self, '_installed_games_cache', None)
            if cache is None:
                cache = {}
                self._installed_games_cache = cache

            now = GLib.get_monotonic_time()
            entry = cache.get(steam_user)
            if entry is None or (now - entry[0]) > 3_000_000:
                installed = read_installed_games(steam_user)
                entry = (now, {str(appid) for appid, _ in installed}, {name.lower() for _, name in installed})
                cache[steam_user] = entry

            return str(game.path) in entry[1] or game.title.lower() in entry[2]

        return os.path.exists(expand_path(game.path))

    def on_search_changed(self, entry):
        if self.carrousel_active():
            if getattr(self, '_carrousel_search_source', None):
                GLib.source_remove(self._carrousel_search_source)

            def fire():
                self._carrousel_search_source = None
                self.carrousel_index = 0
                self.render_carrousel()
                self.update_library_header()
                return False

            self._carrousel_search_source = GLib.timeout_add(150, fire)
            return

        self.flowbox.invalidate_filter()

        self.select_first_visible_child()
        self.update_overview_panel()
        GLib.idle_add(self.update_empty_state)

        self.update_library_header()

    def on_search_activate(self, entry):
        game = self.selected()
        if not game:
            return

        self.play_or_notify(game)

    def show_command_palette(self):
        """Open a compact keyboard-friendly action palette (Ctrl+K)."""
        existing = getattr(self, "command_palette", None)
        if existing is not None:
            if existing.get_visible():
                existing.popdown()
            else:
                existing.popup()
            return

        palette = Gtk.Popover()
        palette.add_css_class("command-palette")
        palette.set_parent(self.entry_search)
        palette.set_position(Gtk.PositionType.BOTTOM)
        palette.set_size_request(340, -1)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)

        heading = Gtk.Label(label=_("Quick actions"), xalign=0)
        heading.add_css_class("command-palette-heading")
        content.append(heading)

        actions = (
            (_("Add a game"), _("Create a new library entry"), self.on_button_add_clicked),
            (_("Import libraries"), _("Scan folders for installed games"), self.on_button_import_clicked),
            (_("Open statistics"), _("Review playtime and session trends"), self.on_button_statistics_clicked),
            (_("Open settings"), _("Tune appearance, runners, and behavior"), self.on_button_settings_clicked),
            (_("Show launch queue"), _("Review or clear games queued to play next"), lambda _widget: self.show_launch_queue()),
            (_("Surprise me"), _("Pick a playable game and launch it immediately"), lambda _widget: self.surprise_me()),
            (
                _("Toggle fullscreen"),
                _("Switch between windowed and fullscreen mode"),
                lambda _widget: self.toggle_fullscreen(),
            ),
        )
        for title, description, callback in actions:
            row = Gtk.Button()
            row.add_css_class("command-palette-row")
            row.set_tooltip_text(description)
            copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            title_label = Gtk.Label(label=title, xalign=0)
            title_label.add_css_class("command-palette-title")
            description_label = Gtk.Label(label=description, xalign=0)
            description_label.add_css_class("command-palette-description")
            copy.append(title_label)
            copy.append(description_label)
            row.set_child(copy)
            row.connect("clicked", lambda _button, cb=callback: (palette.popdown(), cb(self)))
            content.append(row)

        palette.set_child(content)

        def on_palette_closed(_popover):
            palette.unparent()
            self.command_palette = None

        palette.connect("closed", on_palette_closed)
        self.command_palette = palette
        palette.popup()

    def surprise_me(self):
        """Choose a playable game for users who want a quick recommendation."""
        candidates = [
            game for game in getattr(self, "games", [])
            if not getattr(game, "hidden", False)
            and not getattr(game, "missing_executable", False)
        ]
        if not candidates:
            if hasattr(self, "empty_state"):
                self.empty_state.set_text(_("No playable games are available yet."))
                self.empty_state.set_visible(True)
                getattr(self, "empty_state_card", self.empty_state).set_visible(True)
            return False
        game = random.choice(candidates)
        self.on_button_play_clicked(game=game)
        return True

    def on_button_settings_clicked(self, widget):
        if (hasattr(self, "workspace_stack") and self.workspace_stack.get_visible_child_name() in ("metadata", "bulk-edit")
                and self.defer_settings_navigation(lambda: self.on_button_settings_clicked(None))):
            return
        if hasattr(self, "workspace_stack"):
            current = self.workspace_stack.get_visible_child_name()
            if current == "runners":
                self.return_from_runners()
                return
            if current == "backups":
                self.return_from_backup()
                return
            if current == "restore":
                self.return_from_restore()
                return
        self.settings_page = self.activate_primary_page(
            "settings", _("Settings"), lambda: SettingsPage(self))

    def show_backup_page(self):
        from faugus.backup import BackupPage
        self.backup_page = self.activate_primary_page("backups", _("Settings"), lambda: BackupPage(self))

    def return_from_backup(self):
        self.activate_primary_page("settings", _("Settings"))

    def close_backup_page(self, page):
        if self.workspace_stack.get_visible_child_name() == "backups":
            self.return_from_backup()
        if self.workspace_stack.get_child_by_name("backups") is page:
            self.workspace_stack.remove(page)
        self.backup_page = None

    def show_restore_page(self, on_response=None):
        from faugus.backup import RestorePage
        page = self.workspace_stack.get_child_by_name("restore")
        if page is None and on_response is not None:
            page = RestorePage(self, on_response)
            self.workspace_stack.add_named(page, "restore")
        if page is not None:
            self.restore_page = page
            self.activate_primary_page("restore", _("Settings"))
        return page

    def return_from_restore(self):
        page = self.workspace_stack.get_child_by_name("restore")
        if page is not None and page.restoring:
            return
        self.activate_primary_page("settings", _("Settings"))

    def close_restore_page(self, page):
        if self.workspace_stack.get_visible_child_name() == "restore":
            self.return_from_restore()
        if self.workspace_stack.get_child_by_name("restore") is page:
            self.workspace_stack.remove(page)
        self.restore_page = None

    def show_runner_manager(self):
        from faugus.proton_manager import RunnerPage
        self.runner_page = self.activate_primary_page("runners", _("Settings"), lambda: RunnerPage(self))

    def refresh_settings_runners(self):
        page = self.workspace_stack.get_child_by_name("settings")
        if page is None:
            return
        current = page.combobox_runner.get_active_id()
        page._suppress_modified = True
        try:
            page.combobox_runner.remove_all()
            page.populate_combobox_with_runners()
            if current and not page.combobox_runner.set_active_id(current):
                page.combobox_runner.set_active(0)
        finally:
            page._suppress_modified = False
        if page.combobox_runner.get_active_id() != current:
            page.mark_modified()

    def return_from_runners(self):
        page = self.workspace_stack.get_child_by_name("settings")
        if page is None:
            self.on_button_settings_clicked(None)
            return
        self.refresh_settings_runners()
        self.activate_primary_page("settings", _("Settings"))

    def apply_tray_settings(self, new_system_tray, new_mono_icon):
        tray_needs_reload = (
            self.system_tray != new_system_tray or
            self.mono_icon != new_mono_icon
        )

        self.system_tray = new_system_tray
        self.mono_icon = new_mono_icon

        # Starting or stopping the tray daemon is independent of the launcher
        # surface.  Never replace this process when a setting changes; the
        # daemon can be started/stopped over D-Bus in place.
        if not tray_needs_reload:
            return False
        self.ensure_tray_daemon(force_restart=True)
        return False

    def on_settings_dialog_response(self, dialog, response_id, settings_dialog):
        if faugus_backup:
            fix_legacy_shortcut_icons()
            cfg = ConfigManager()
            if self.apply_tray_settings(
                cfg.config.get('system-tray', 'False') == 'True',
                cfg.config.get('mono-icon', 'False') == 'True',
            ):
                return
            os.execv(sys.executable, [sys.executable, '-m', 'faugus.launcher'] + sys.argv[1:])

        if response_id == Gtk.ResponseType.OK:
            settings_dialog.commit_pending_envar_edit()
            if not self.validate_settings_fields(settings_dialog, settings_dialog.entry_default_prefix.get_text()):
                return False

            next_theme_engine = settings_dialog.combobox_theme_engine.get_active_id()
            self.theme_engine = next_theme_engine
            apply_theme_engine(next_theme_engine)
            apply_interface_customization(
                settings_dialog.interface_theme,
                settings_dialog.accent_color,
                next_theme_engine,
            )
            self.interface_theme = settings_dialog.interface_theme
            self.accent_color = settings_dialog.accent_color
            self.apply_workspace_theme()
            self.update_placeholder_accent_css()
            self.update_widget_color_css()

            next_title_mode = settings_dialog.combobox_title_bar.get_active_id()
            self.header_bar = next_title_mode == "gtk"
            self.hide_title_bar = next_title_mode == "hidden"
            if next_title_mode == "gtk":
                self.set_titlebar(Gtk.HeaderBar())
            elif next_title_mode == "hidden":
                self.set_titlebar(Gtk.Box(visible=False))
            else:
                self.set_titlebar(None)

            self.background_color = settings_dialog.background_color_button.get_rgba().to_string()
            self.apply_background_mode_live(settings_dialog.combobox_background.get_active_id())
            self.widget_color_mode = settings_dialog.combobox_widget_color.get_active_id()
            self.update_widget_color_css()

            interface_options = settings_dialog.get_interface_options()
            try:
                settings_dialog.update_envar_file()
                settings_dialog.update_config_file()
            except (OSError, ValueError, TypeError) as error:
                self.show_warning_dialog_main(self, _("Could not save settings"), str(error))
                return False
            self.apply_interface_options(**interface_options)
            self.apply_overview_panel_width()
            self.save_interface_settings()
            self.manage_autostart_file(settings_dialog.checkbox_autostart.get_active(), settings_dialog.checkbox_minimized_startup.get_active())

            self.apply_tray_settings(settings_dialog.checkbox_system_tray.get_active(), settings_dialog.checkbox_mono_icon.get_active())

            self.language = settings_dialog.combobox_language.get_active_id()
            self.startup_window_size = settings_dialog.combobox_startup_window_size.get_active_id()

            if isinstance(settings_dialog, SettingsPage):
                settings_dialog.set_sensitive(True)
                settings_dialog.load_config()
                settings_dialog.modified = False
                settings_dialog.button_ok.set_sensitive(False)
                settings_dialog.feedback.set_text(_("Changes saved"))
                def hide_saved_feedback():
                    if not settings_dialog.modified:
                        settings_dialog.settings_footer.set_visible(False)
                    return GLib.SOURCE_REMOVE
                GLib.timeout_add_seconds(3, hide_saved_feedback)
                return True
            destroy_and_release(settings_dialog)

        else:
            self.interface_theme = settings_dialog.original_interface_theme
            self.accent_color = settings_dialog.original_accent_color
            self.theme_engine = settings_dialog.original_theme_engine
            apply_theme_engine(settings_dialog.original_theme_engine)
            apply_interface_customization(
                settings_dialog.original_interface_theme,
                settings_dialog.original_accent_color,
                settings_dialog.original_theme_engine,
            )
            self.apply_workspace_theme()
            self.background_color = settings_dialog.original_background_color
            self.overview_color = settings_dialog.original_overview_color
            self.apply_background_mode_live(settings_dialog.original_background_mode)
            self.overview_color_mode = settings_dialog.original_overview_color_mode
            self.apply_overview_panel_width()
            self.widget_color_mode = settings_dialog.original_widget_color_mode
            self.update_placeholder_accent_css()
            self.update_widget_color_css()
            self.apply_interface_options(**settings_dialog.original_interface_options)
            if isinstance(settings_dialog, SettingsPage):
                settings_dialog.set_sensitive(True)
                settings_dialog.load_config()
                settings_dialog.modified = False
                settings_dialog.button_ok.set_sensitive(False)
                settings_dialog.feedback.set_text("")
                settings_dialog.settings_footer.set_visible(False)
                return True
            destroy_and_release(settings_dialog)
        return True

    def validate_settings_fields(self, settings_dialog, default_prefix):
        settings_dialog.entry_default_prefix.remove_css_class("entry")
        settings_dialog.entry_steamgriddb_key.remove_css_class("entry")

        valid = True

        missing_prefix = not default_prefix
        missing_key = (settings_dialog.checkbox_steamgriddb.get_active()
                       and not settings_dialog.entry_steamgriddb_key.get_text().strip())
        if missing_prefix:
            mark_invalid_widget(settings_dialog.entry_default_prefix)
            valid = False
        if missing_key:
            mark_invalid_widget(settings_dialog.entry_steamgriddb_key)
            valid = False
        if not valid:
            category = "compatibility" if missing_prefix else "artwork"
            field = settings_dialog.entry_default_prefix if missing_prefix else settings_dialog.entry_steamgriddb_key
            settings_dialog.tab_button_widgets[settings_dialog.tab_names.index(category)].set_active(True)
            settings_dialog.feedback.set_text(_("Choose a default prefix location.") if missing_prefix
                                              else _("Enter a SteamGridDB API key or turn off the integration."))
            field.grab_focus()
        return valid

    def manage_autostart_file(self, autostart_enabled, minimized_startup_enabled):
        autostart_path = PathManager.user_home('.config/autostart/faugus-launcher.desktop')
        os.makedirs(os.path.dirname(autostart_path), exist_ok=True)

        if autostart_enabled:
            hide_arg = " --hide" if minimized_startup_enabled else ""
            if IS_FLATPAK:
                exec_cmd = "flatpak run io.github.faugus.faugus-launcher"
                icon = "io.github.faugus.faugus-launcher"
            else:
                exec_cmd = f"{LAUNCHER_PATH} {LAUNCHER_MODULE_ARGS}"
                icon = "faugus-launcher"

            with open(autostart_path, "w") as f:
                f.write(
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    f"Name={PRODUCT_NAME}\n"
                    f"Exec={exec_cmd}{hide_arg}\n"
                    f"Icon={icon}\n"
                    "Categories=Game;\n"
                    "StartupWMClass=faugus-launcher\n"
                )
        else:
            if os.path.exists(autostart_path):
                os.remove(autostart_path)

    def on_button_play_clicked(self, widget=None, game=None, with_logs=False, launch_target=""):
        self.button_play.set_sensitive(False)

        def reenable():
            self.button_play.set_sensitive(True)
            return False
        GLib.timeout_add(1000, reenable)

        if game is None:
            game = self.selected()

        if not game:
            return


        if self.carrousel_active():
            center_slot = self.get_carrousel_center_slot() if hasattr(self, 'carrousel_slots') else None
            anim_box = center_slot.get("anim_box") if center_slot else None
        else:
            anim_box = None
            selected = self.flowbox.get_selected_children()
            if selected:
                self.update_game_visual(selected[0])
                anim_box = getattr(selected[0], 'anim_box', None)

        if anim_box:
            anim_box.add_css_class("playing")

            def remove_anim():
                anim_box.remove_css_class("playing")
                return False
            GLib.timeout_add(150, remove_anim)

        gameid = game.gameid
        game_directory = os.path.dirname(expand_path(game.path))
        cwd = game_directory if game_directory and os.path.isdir(game_directory) else None

        if APPIMAGE_PATH:
            cmd = [APPIMAGE_PATH, "--game", gameid]
            run_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        else:
            cmd = [sys.executable, "-m", "faugus.runner", "--game", gameid]
            run_env = subprocess_env()
        if with_logs:
            cmd.append("--logs")
        if launch_target:
            cmd.extend(["--target", launch_target])

        if game.runner == "Steam":
            self.update_last_played(gameid)
            self.sync_last_played_order(gameid)
            subprocess.Popen(cmd, cwd=cwd, env=run_env)
            return

        if gameid in self.running:
            self.stop_running_game(gameid)
            self.update_icon()
            return

        proc = subprocess.Popen(cmd, cwd=cwd, env=run_env)
        self.launching_games.add(gameid)
        def settle_launch():
            self.launching_games.discard(gameid)
            self.update_icon()
            return False
        GLib.timeout_add(900, settle_launch)

        if not IS_FLATPAK or not self.auto_close_on_launch:
            self.running[gameid] = proc.pid
            self.processes[gameid] = proc
            self.play_sessions[gameid] = (datetime.now().isoformat(), game.playtime)
            self.save_running()
            self.update_overview_panel()

        if self.auto_close_on_launch:
            sys.exit()

        self.update_icon()

    def stop_running_game(self, gameid):
        request_game_stop(gameid)
        pidfds = kill_by_faugusid(gameid, retain_pidfds=True)
        if pidfds:
            GLib.timeout_add_seconds(3, force_terminate_pidfds, pidfds)

    def _launch_next_queued_game(self):
        if self.running or not self.launch_queue:
            return False
        game_id, remaining = dequeue(self.launch_queue)
        self.launch_queue = remaining
        self._save_launch_queue()
        self.update_library_header()
        game_object = next(
            (item for item in self.games if getattr(item, "gameid", None) == game_id),
            None,
        )
        if game_object:
            supports_logs = game_object.runner not in ("Steam", "Linux-Native")
            self.on_button_play_clicked(None, game_object, with_logs=supports_logs)
        return False

    def on_exit(self, pid, status, game):
        self.launching_games.discard(game)
        self.running.pop(game, None)
        self.processes.pop(game, None)
        self.play_sessions.pop(game, None)
        self.save_running()

        self.reload_playtimes()
        self.sync_last_played_order(game)

        if self.current_sort_id == "playtime":
            try:
                data = load_json_file(GAMES_JSON, [])
                for item in data:
                    if isinstance(item, dict) and "gameid" in item:
                        self.playtime_data[item["gameid"]] = item.get("playtime", 0)
            except:
                pass

            GLib.idle_add(self.flowbox.invalidate_sort)

        if not self.running and self.launch_queue:
            GLib.idle_add(self._launch_next_queued_game)

        GLib.idle_add(self.update_icon)
        GLib.idle_add(self.update_overview_panel)

    def update_last_played(self, gameid, playtime=None):
        timestamp = datetime.now().isoformat()
        def update(games):
            for entry in games:
                if isinstance(entry, dict) and entry.get("gameid") == gameid:
                    entry["last_played"] = timestamp
                    if playtime is not None:
                        entry["playtime"] = max(entry.get("playtime", 0) or 0, playtime)
                    break
        update_json_file(GAMES_JSON, list, update)
        self.notify_tray_menu_changed()

        for game in self.games:
            if game.gameid == gameid:
                game.last_played = timestamp
                if playtime is not None:
                    game.playtime = playtime
                break
        self.update_overview_panel()

    def sync_last_played_order(self, gameid):
        if self.current_sort_id != "lastplayed":
            return

        self.latest_games_order.clear()
        try:
            for item in load_json_file(GAMES_JSON, default=[]):
                if not isinstance(item, dict) or "gameid" not in item:
                    continue
                last_played = item.get("last_played")
                if last_played:
                    try:
                        self.latest_games_order[item["gameid"]] = -datetime.fromisoformat(last_played).timestamp()
                    except ValueError:
                        pass
        except:
            pass

        self.flowbox.invalidate_sort()
        if self.carrousel_active() and getattr(self, 'carrousel_slots', None):
            self.carrousel_resync_after_reorder(gameid)

    def on_button_kill_clicked(self, widget):
        for gameid in list(self.running):
            self.stop_running_game(gameid)

        self.update_icon()

    def show_game_editor(self, page):
        page.return_page = self.workspace_stack.get_visible_child_name()
        page.after_close = None
        self.workspace_stack.add_named(page, "game-editor")
        page.add_css_class("workspace-page")
        page.add_css_class("game-editor-page")
        page.remember_initial_state()
        self.workspace_stack.set_visible_child_name("game-editor")
        def focus_editor():
            if (self.workspace_stack.get_visible_child() is page
                    and not getattr(self, "settings_navigation_prompt", None)):
                page.entry_title.grab_focus()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(focus_editor)

    def close_game_editor(self, page):
        previous = page.return_page
        continuation = page.after_close
        if self.workspace_stack.get_child_by_name(previous):
            self.workspace_stack.set_visible_child_name(previous)
        else:
            self.workspace_stack.set_visible_child_name("library")
        popover = getattr(page, "popover_suggestion", None)
        if popover and hasattr(popover, "cleanup"):
            popover.cleanup()
        self.workspace_stack.remove(page)
        if continuation:
            GLib.idle_add(lambda: (continuation(), False)[1])

    def on_button_add_clicked(self, widget):
        if self.defer_settings_navigation(lambda: self.on_button_add_clicked(None)):
            return

        add_game_dialog = GameEditorPage(self, self.interface_mode)
        add_game_dialog.connect("response", self.on_dialog_response, add_game_dialog)
        self.show_game_editor(add_game_dialog)

    def set_game_install_directory(self, gameid, path):
        """Update only the selected game's installation root in the latest library."""
        try:
            self.backup_games()
            def update(data):
                record = next((item for item in data if isinstance(item, dict) and str(item.get("gameid")) == str(gameid)), None)
                if record is None:
                    return False
                record["install_directory"] = path
                return True
            if not update_json_file(GAMES_JSON, list, update):
                return False
        except (OSError, ValueError, TypeError):
            return False
        for game in self.games:
            if str(game.gameid) == str(gameid):
                game.install_directory = path
                break
        return True

    def on_button_bulk_edit_clicked(self, _widget):
        if self.defer_settings_navigation(lambda: self.on_button_bulk_edit_clicked(None)):
            return
        games = self.selected_games()
        if not games:
            return
        selected_ids = {game.gameid for game in games}

        def apply_changes(fields):
            kwargs = {key: (UNSET if value is None else value)
                      for key, value in fields.items() if key != "replace_tags"}
            try:
                self.backup_games()
                def update(data):
                    bulk_edit_games(data, selected_ids, replace_tags=fields["replace_tags"], **kwargs)
                update_json_file(GAMES_JSON, list, update)
            except (OSError, ValueError, TypeError):
                return False
            self.load_games()
            self.notify_tray_menu_changed()
            return True

        self._bulk_edit_return_page = self.workspace_stack.get_visible_child_name()
        self.bulk_edit_page = BulkEditPage(self, len(games), apply_changes, [self.catalog.title(game) for game in games])
        self.workspace_stack.add_named(self.bulk_edit_page, "bulk-edit")
        self.workspace_stack.set_visible_child_name("bulk-edit")

    def return_from_bulk_edit(self):
        page = self.workspace_stack.get_child_by_name("bulk-edit")
        if page is None:
            return
        if self.defer_settings_navigation(lambda: self.close_bulk_edit_page(page)):
            return
        self.close_bulk_edit_page(page)

    def close_bulk_edit_page(self, page):
        if self.workspace_stack.get_child_by_name("bulk-edit") is not page:
            return
        if self.workspace_stack.get_visible_child_name() == "bulk-edit":
            previous = getattr(self, "_bulk_edit_return_page", "library")
            if self.workspace_stack.get_child_by_name(previous) is None:
                previous = "library"
            self.workspace_stack.set_visible_child_name(previous)
        self.workspace_stack.remove(page)
        self.bulk_edit_page = None

    def on_button_import_clicked(self, _widget):
        if self.defer_settings_navigation(lambda: self.on_button_import_clicked(None)):
            return
        self.library_watch_pending = False
        if hasattr(self, "button_import"):
            self.button_import.remove_css_class("attention")
            self.button_import.set_tooltip_text(_("Import libraries"))
        existing_library = load_json_file(GAMES_JSON, [])
        prefix_root = expand_path(ConfigManager().config.get("default-prefix", "")) or None

        def apply_import(merged_library):
            self.backup_games()
            baseline = {entry.get("gameid"): entry for entry in self.library_import_page.existing_library
                        if isinstance(entry, dict) and entry.get("gameid")}
            update_json_file(GAMES_JSON, list, lambda current: merge_game_edits(current, merged_library, baseline))
            self.load_games()
            self.notify_tray_menu_changed()

        existing = self.workspace_stack.get_child_by_name("import")
        self.library_import_page = self.activate_primary_page(
            "import", _("Import games"), lambda: LibraryImportPage(
                self, existing_library=existing_library, prefix_root=prefix_root,
                on_apply=apply_import, on_import_definition=apply_import,
                folder_snapshot=self.library_watch_snapshot))
        if existing is not None and self.library_import_page.existing_library != existing_library:
            self.library_import_page.existing_library = existing_library
            self.library_import_page.prefix_root = prefix_root
            self.library_import_page.refresh()

    def maybe_show_setup_wizard(self):
        if getattr(self, "_setup_wizard_shown", False):
            return False
        self._setup_wizard_shown = True
        if getattr(self.get_application(), "console_mode", False):
            return False
        if setup_needed(ConfigManager().config):
            self.setup_wizard = SetupWizard(self, lambda: None)
            self.setup_wizard.present()
        return False

    def poll_library_watch(self):
        """Poll configured roots and mark Import for review when they change."""
        roots = ConfigManager().config.get("import-folders", [])
        if not isinstance(roots, list) or not roots:
            return True
        current = snapshot_roots(roots)
        if self.library_watch_snapshot is None:
            self.library_watch_snapshot = current
            return True
        changes = diff_snapshots(self.library_watch_snapshot, current)
        self.library_watch_snapshot = current
        if changes:
            self.library_watch_pending = True
            if hasattr(self, "button_import"):
                self.button_import.add_css_class("attention")
                self.button_import.set_tooltip_text(
                    _("Library folders changed — open Import libraries to review")
                )
        return True

    def on_button_manage_collections(self):
        if self.defer_settings_navigation(lambda: self.on_button_manage_collections()):
            return
        self.collections_page = self.activate_primary_page(
            "collections", _("Collections"), lambda: CollectionsPage(self, COLLECTIONS_FILE))

    def on_button_statistics_clicked(self, _widget):
        if self.defer_settings_navigation(lambda: self.on_button_statistics_clicked(None)):
            return
        games = load_json_file(GAMES_JSON, [])
        for game in games:
            if game.get("runner") == "Steam":
                game["playtime"] = get_steam_app_playtime_minutes(
                    game.get("path", ""), game.get("steam_user") or None
                ) * 60
        history_path = os.path.join(FAUGUS_LAUNCHER_SHARE_DIR, "session-history.jsonl")
        existing = self.workspace_stack.get_child_by_name("statistics")
        self.statistics_page = self.activate_primary_page(
            "statistics", _("Statistics"), lambda: StatisticsPage(self, games, history_path))
        if existing is not None:
            self.statistics_page.games = [
                dict(game, title=self.catalog.title(SimpleNamespace(**game))) for game in games
            ]
            self.statistics_page.stack.set_visible_child_name("overview")
            self.statistics_page._reload()

    def on_button_storage_clicked(self, _widget):
        if self.defer_settings_navigation(lambda: self.on_button_storage_clicked(None)):
            return
        self.storage_page = self.activate_primary_page(
            "storage", _("Storage"), lambda: StoragePage(self, BACKUP_DIR, LOGS_DIR))

    def on_button_session_center_clicked(self, _widget):
        if self.defer_settings_navigation(lambda: self.on_button_session_center_clicked(None)):
            return
        self.session_history_path = os.path.join(FAUGUS_LAUNCHER_SHARE_DIR, "session-history.jsonl")
        self.sessions_page = self.activate_primary_page(
            "sessions", _("Sessions"), lambda: SessionsPage(self))

    def stop_session_from_center(self, gameid):
        """Stop one session from the explicitly opened Session Center."""
        self.stop_running_game(gameid)
        self.update_icon()
        self.update_overview_panel()

    def on_window_file_drop(self, drop_target, value, x, y):
        files = value.get_files()
        if not files:
            return False

        file_path = files[0].get_path()
        if not file_path or not os.path.isfile(file_path):
            return False
        if self.defer_settings_navigation(lambda: self.add_game_from_file(file_path)):
            return True
        self.add_game_from_file(file_path)
        return True

    def add_game_from_file(self, file_path):
        windows_extensions = (".exe", ".msi", ".bat", ".lnk", ".reg")
        launcher_id = "windows" if file_path.lower().endswith(windows_extensions) else "linux"

        add_game_dialog = GameEditorPage(self, self.interface_mode)
        add_game_dialog.connect("response", self.on_dialog_response, add_game_dialog)

        add_game_dialog.combobox_launcher.set_active_id_silent(launcher_id)
        add_game_dialog.on_combobox_changed(add_game_dialog.combobox_launcher, skip_cleanup=True)

        add_game_dialog.fill_from_executable(file_path)

        add_game_dialog.entry_path.set_text(file_path)
        self.show_game_editor(add_game_dialog)

    def on_button_edit_clicked(self, widget):
        game = self.selected()
        if not game:
            return
        if self.defer_settings_navigation(lambda: self.on_button_edit_clicked(None)):
            return
        edit_game_dialog = GameEditorPage(self, self.interface_mode)
        edit_game_dialog.connect("response", self.on_edit_dialog_response, edit_game_dialog, game)

        game_runner = game.runner

        if game_runner == "Linux-Native":
            edit_game_dialog.combobox_launcher.set_active_id_silent("linux")
            edit_game_dialog.on_combobox_changed(edit_game_dialog.combobox_launcher, skip_cleanup=True)
            edit_game_dialog.combobox_runtime.set_active_id_silent(
                game.runtime or ("disable-runtime" if game.disable_umu else "umu-steamrt4")
            )
        if game_runner == "Steam":
            edit_game_dialog.combobox_launcher.set_active_id_silent("steam")
            edit_game_dialog.on_combobox_changed(edit_game_dialog.combobox_launcher, skip_cleanup=True)

        if getattr(game, 'steam_user', ''):
            persona_name = dict(edit_game_dialog.steam_users).get(game.steam_user, game.steam_user)
            edit_game_dialog.combobox_steam_user.append(
                game.steam_user, f"{persona_name} ({game.steam_user})", short_text=persona_name)
            edit_game_dialog.combobox_steam_user.set_active_id_silent(game.steam_user)
            edit_game_dialog.populate_steam_title_combobox(game.steam_user)

        if game_runner == "Steam" and game.path:
            edit_game_dialog.combobox_steam_title.set_active_id_silent(game.path)

        if game_runner != "Default":
            edit_game_dialog.checkbox_custom_runner.set_active(True)
            if not edit_game_dialog.combobox_runner.set_active_id(game_runner):
                edit_game_dialog.combobox_runner.set_active(0)
        edit_game_dialog.set_title_silently(game.title)
        edit_game_dialog._artwork_title = game.title
        edit_game_dialog._steamgriddb_suggestion_id = getattr(game, "steamgriddb_id", "") or None
        edit_game_dialog._steamgriddb_steam_appid = game.path if game_runner == "Steam" else None
        edit_game_dialog.entry_path.set_text(game.path)
        edit_game_dialog.entry_prefix.set_text(game.prefix)
        edit_game_dialog.launch_arguments = game.launch_arguments
        edit_game_dialog.pre_launch = game.pre_launch
        edit_game_dialog.post_launch = game.post_launch
        edit_game_dialog.entry_game_arguments.set_text(game.game_arguments)
        edit_game_dialog.set_title(_("Edit %s") % game.title)
        edit_game_dialog.grid_launcher.set_visible(False)
        edit_game_dialog.button_path_action.set_visible(False)
        edit_game_dialog.button_search.set_visible(True)

        edit_game_dialog.addapp_enabled = game.addapp_enabled
        edit_game_dialog.addapp = game.addapp
        edit_game_dialog.addapp_delay = game.addapp_delay
        edit_game_dialog.addapp_first = game.addapp_first

        edit_game_dialog.lossless_enabled = game.lossless_enabled
        edit_game_dialog.lossless_multiplier = game.lossless_multiplier
        edit_game_dialog.lossless_flow = game.lossless_flow
        edit_game_dialog.lossless_performance = game.lossless_performance
        edit_game_dialog.lossless_hdr = game.lossless_hdr
        edit_game_dialog.lossless_present = game.lossless_present

        if os.path.isfile(game.cover):
            shutil.copyfile(game.cover, edit_game_dialog.cover_path_temp)
        elif os.path.isfile(edit_game_dialog.cover_path_temp):
            os.remove(edit_game_dialog.cover_path_temp)
        edit_game_dialog.update_image_cover()

        banner_path = f"{BANNERS_DIR}/{game.gameid}.png"
        if os.path.isfile(banner_path):
            shutil.copyfile(banner_path, edit_game_dialog.banner_path_temp)
            edit_game_dialog.update_banner_preview(edit_game_dialog.banner_path_temp)

        icon_path = game.icon
        if not os.path.isfile(icon_path):
            icon_path = FAUGUS_PNG

        shutil.copyfile(icon_path, edit_game_dialog.icon_temp)
        surface = self.new_texture_from_image(icon_path, 50, 50)
        image = new_icon(surface)
        edit_game_dialog.button_shortcut_icon.set_child(image)

        if os.path.exists(MANGOHUD_DIR):
            edit_game_dialog.checkbox_mangohud.set_active(game.mangohud == True)

        if os.path.exists(GAMEMODERUN) or os.path.exists("/usr/games/gamemoderun"):
            edit_game_dialog.checkbox_gamemode.set_active(game.gamemode == True)

        edit_game_dialog.checkbox_sdl.set_active(game.sdl_enabled == True)
        edit_game_dialog.checkbox_no_sleep.set_active(game.no_sleep == True)
        edit_game_dialog.checkbox_discord_rpc.set_active(game.discord_rpc == True)
        edit_game_dialog.checkbox_wayland.set_active(game.wayland == True)
        edit_game_dialog.checkbox_wow64.set_active(game.wow64 == True)
        if not edit_game_dialog.combobox_gpu.set_active_id(game.gpu or ""):
            edit_game_dialog.combobox_gpu.set_active(0)

        if edit_game_dialog.steam_shortcut_users:
            matched_user = self.find_steam_shortcut_user(game.title)
            if matched_user:
                edit_game_dialog.combobox_steam_shortcut_user.set_active_id(matched_user)
                edit_game_dialog.checkbox_shortcut_steam.set_active(True)
            else:
                edit_game_dialog.checkbox_shortcut_steam.set_active(False)

        edit_game_dialog.check_existing_shortcut(game.gameid)

        edit_game_dialog.dialog_heading.set_text(_("Edit game"))
        edit_game_dialog.combobox_steam_title.set_sensitive(False)
        edit_game_dialog.combobox_steam_user.set_sensitive(False)
        edit_game_dialog.entry_title.handler_block(edit_game_dialog.update_prefix_entry_handler_id)

        if game.gameid in self.running:
            edit_game_dialog.button_winetricks.set_sensitive(False)
            edit_game_dialog.button_winetricks.set_tooltip_text(_("%s is running") % game.title)
        self.show_game_editor(edit_game_dialog)

    def check_steam_shortcut(self, title, steam_user=None):
        for path in get_all_shortcut_paths(steam_user if steam_user is not None else self.steam_user):
            if os.path.exists(path):
                try:
                    with open(path, 'rb') as f:
                        shortcuts = normalize_shortcuts(vdf.binary_load(f))
                    if "shortcuts" in shortcuts:
                        for game in shortcuts["shortcuts"].values():
                            if isinstance(game, dict) and game.get("AppName") == title:
                                return True
                except SyntaxError:
                    continue
        return False

    def find_steam_shortcut_user(self, title):
        for account_id, _ in read_steam_users():
            if self.check_steam_shortcut(title, account_id):
                return account_id
        return None

    def on_button_delete_clicked(self, *_):
        self.reload_playtimes()
        game = self.selected()
        delete_dialog = DeleteDialog(self, game.title, game.prefix, game.runner)
        delete_dialog.connect("response", self._on_confirm_delete_response, game)

    def _on_confirm_delete_response(self, dialog, response, game):
        remove_prefix = dialog.checkbox_remove_prefix.get_active()
        destroy_and_release(dialog)

        if response == Gtk.ResponseType.YES:
            gameid = game.gameid
            title = game.title

            try:
                validate_game_file_id(gameid)
            except ValueError as error:
                self.show_warning_dialog_main(self, _("Could not remove game"), str(error))
                return

            if gameid in self.running:
                self.show_warning_dialog_main(self, _("Game is still running"), _("Stop the game before removing it or its prefix."))
                return

            staged = StagedPrefixRemoval()
            def stage_prefix(library):
                if not remove_prefix:
                    return
                current = next((item for item in library if item.get("gameid") == gameid), None)
                if current is None or current.get("prefix", "") != game.prefix:
                    raise ValueError("The game's prefix changed elsewhere; reload before removing it")
                others = [item.get("prefix", "") for item in library if item.get("gameid") != gameid]
                try:
                    target = validate_prefix_removal(game.prefix, ConfigManager().config.get("default-prefix", ""), others)
                except FileNotFoundError:
                    return
                staged.stage(target)

            self._deleted_gameid = gameid
            if not self.save_games(before_commit=stage_prefix):
                try:
                    staged.rollback()
                except OSError as error:
                    self.show_warning_dialog_main(self, _("Could not restore the prefix"),
                                                  f"{error}\n{staged.directory}")
                return

            try:
                staged.commit()
            except OSError as error:
                self.show_warning_dialog_main(self, _("Could not finish removing the prefix"),
                                              f"{error}\n{staged.directory}")
            self.remove_shortcut(game, "both")
            self.remove_steam_shortcut(gameid)
            self.remove_cover_icon(game)

            deleted_child = self.find_flowbox_child_for_game(game)
            if deleted_child is not None:
                self.flowbox.remove(deleted_child)
            if game in self.games:
                self.games.remove(game)

            self.remove_latest_and_order(gameid)
            self.select_first_child_when_ready()

    def reload_playtimes(self):
        games_data = load_json_file(GAMES_JSON, [])
        if not games_data:
            return

        data_map = {g["gameid"]: g for g in games_data if isinstance(g, dict) and "gameid" in g}

        for game in self.games:
            entry = data_map.get(game.gameid)
            if entry:
                game.playtime = entry.get("playtime", 0)
                game.last_played = entry.get("last_played", game.last_played)

    def remove_steam_shortcut(self, gameid, steam_user=None):
        for path in get_all_shortcut_paths(steam_user if steam_user is not None else self.steam_user):
            if os.path.exists(path):
                try:
                    with open(path, 'rb') as f:
                        shortcuts = normalize_shortcuts(vdf.binary_load(f))

                    if "shortcuts" not in shortcuts:
                        continue

                    to_remove = [app_id for app_id, game in shortcuts["shortcuts"].items() if
                                 is_launcher_shortcut(game, gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS)]

                    if to_remove:
                        for app_id in to_remove:
                            del shortcuts["shortcuts"][app_id]

                        renumber_shortcuts(shortcuts)

                        save_steam_shortcuts(shortcuts, path)
                except SyntaxError:
                    pass

    def remove_latest_and_order(self, gameid):
        def update(data):
            if gameid not in data:
                return False
            del data[gameid]
        update_json_file(CUSTOM_ORDER, dict, update)

        self.notify_tray_menu_changed()

    def show_warning_dialog_main(self, parent, text1, text2, callback=None):
        show_message_dialog(text1, text2, parent=parent, callback=callback)

    def on_dialog_response(self, dialog, response_id, add_game_dialog):
        cover_path_temp = add_game_dialog.cover_path_temp
        dialog_destroyed = False

        def destroy_add_game_dialog():
            add_game_dialog.closed_event.set()
            if isinstance(add_game_dialog, GameEditorPage):
                self.close_game_editor(add_game_dialog)
            else:
                destroy_and_release(add_game_dialog)

        if response_id == Gtk.ResponseType.OK:
            if not add_game_dialog.validate_fields(entry="path+prefix") or not add_game_dialog.validate_lossless():
                return True
            add_game_dialog.lossless_panel.save_location()
            launcher_id = add_game_dialog.combobox_launcher.get_active_id()

            prefix = os.path.normpath(add_game_dialog.entry_prefix.get_text())
            if launcher_id in ("windows", "linux", "steam"):
                title = add_game_dialog.entry_title.get_text()
            else:
                title = add_game_dialog.combobox_launcher.get_active_text()

            games = load_json_file(GAMES_JSON, [])

            if any(game.get("title", "").casefold() == title.casefold() for game in games):
                    self.show_warning_dialog_main(
                        add_game_dialog,
                        _("%s already exists") % title,
                        ""
                    )
                    return True

            path = add_game_dialog.entry_path.get_text()
            try:
                add_game_dialog.launch_arguments_editor.save_presets()
            except (OSError, ValueError, TypeError) as error:
                self.show_warning_dialog_main(add_game_dialog, _("Could not save presets"), str(error))
                return True
            launch_arguments = add_game_dialog.launch_arguments
            game_arguments = add_game_dialog.entry_game_arguments.get_text()
            runner = add_game_dialog.selected_runner()
            addapp = add_game_dialog.addapp
            addapp_delay = add_game_dialog.addapp_delay
            addapp_first = add_game_dialog.addapp_first
            lossless_enabled = add_game_dialog.lossless_enabled
            lossless_multiplier = add_game_dialog.lossless_multiplier
            lossless_flow = add_game_dialog.lossless_flow
            lossless_performance = add_game_dialog.lossless_performance
            lossless_hdr = add_game_dialog.lossless_hdr
            lossless_present = add_game_dialog.lossless_present
            playtime = 0
            hidden = False
            category = False

            if launcher_id in LAUNCHER_EXE_PATHS:
                path = f"{prefix}/{LAUNCHER_EXE_PATHS[launcher_id]}"

            base_gameid = format_title(title)
            title_formatted = unique_gameid(base_gameid, self._existing_gameids())
            if title_formatted != base_gameid:
                print(f"{PRODUCT_NAME}: game ID '{base_gameid}' already in use, assigned '{title_formatted}'")

            addapp_bat = f"{os.path.dirname(expand_path(path))}/faugus-{title_formatted}.bat"

            if self.interface_mode in ("Covers", "Carrousel"):
                temp_cover_path = add_game_dialog.cover_path_temp
                if os.path.isfile(temp_cover_path):
                    cover = os.path.join(COVERS_DIR, f"{title_formatted}.png")
                    self.resize_temp_image(temp_cover_path, cover, 460, 690, "cover")
                else:
                    cover = ""

                self.save_temp_banner(add_game_dialog.banner_path_temp, title_formatted)
            else:
                cover = ""

            icon_temp = os.path.expanduser(add_game_dialog.icon_temp)
            icon_final = f'{add_game_dialog.icons_path}/{title_formatted}.png'
            icon = icon_final

            if launcher_id == "linux":
                runner = "Linux-Native"
            if launcher_id == "steam":
                runner = "Steam"

            if runner == "Steam":
                mangohud = ""
                gamemode = ""
                sdl_enabled = ""
                addapp_enabled = ""
                no_sleep = ""
                discord_rpc = ""
                wayland = ""
                wow64 = ""
                gpu = ""
            else:
                mangohud = True if add_game_dialog.checkbox_mangohud.get_active() else ""
                gamemode = True if add_game_dialog.checkbox_gamemode.get_active() else ""
                sdl_enabled = True if add_game_dialog.checkbox_sdl.get_active() else ""
                addapp_enabled = "addapp_enabled" if add_game_dialog.addapp_enabled else ""
                no_sleep = True if add_game_dialog.checkbox_no_sleep.get_active() else ""
                discord_rpc = True if add_game_dialog.checkbox_discord_rpc.get_active() else ""
                wayland = True if add_game_dialog.checkbox_wayland.get_active() and launcher_id != "linux" else ""
                wow64 = True if add_game_dialog.checkbox_wow64.get_active() and launcher_id != "linux" else ""
                gpu = add_game_dialog.combobox_gpu.get_active_id() or ""

            disable_umu = True if (
                launcher_id == "linux" and add_game_dialog.combobox_runtime.get_active_id() == "disable-runtime"
            ) else ""

            game = Game(
                title_formatted,
                title,
                path,
                prefix,
                launch_arguments,
                game_arguments,
                mangohud,
                gamemode,
                sdl_enabled,
                runner,
                addapp_enabled,
                addapp,
                addapp_bat,
                addapp_delay,
                addapp_first,
                cover,
                lossless_enabled,
                lossless_multiplier,
                lossless_flow,
                lossless_performance,
                lossless_hdr,
                lossless_present,
                playtime,
                hidden,
                no_sleep,
                category,
                icon,
                steamgriddb_id=add_game_dialog._steamgriddb_suggestion_id or "",
                pre_launch=add_game_dialog.pre_launch,
                post_launch=add_game_dialog.post_launch,
                steam_user=add_game_dialog.combobox_steam_user.get_active_id() if launcher_id == "steam" else "",
                disable_umu=disable_umu,
                discord_rpc=discord_rpc,
                runtime=add_game_dialog.combobox_runtime.get_active_id(),
                wayland=wayland,
                wow64=wow64,
                gpu=gpu,
            )

            desktop_shortcut_state = add_game_dialog.checkbox_shortcut_desktop.get_active()
            appmenu_shortcut_state = add_game_dialog.checkbox_shortcut_appmenu.get_active()
            steam_shortcut_state = add_game_dialog.checkbox_shortcut_steam.get_active()
            steam_shortcut_user_selected = add_game_dialog.combobox_steam_shortcut_user.get_active_id()

            def check_internet_connection():
                import socket
                try:
                    socket.gethostbyname("github.com")
                    return True
                except socket.gaierror:
                    return False

            if launcher_id not in ("windows", "linux", "steam"):
                if not check_internet_connection():
                    self.show_warning_dialog_main(add_game_dialog, _("No internet connection"), "")
                    return True

                destroy_add_game_dialog()
                dialog_destroyed = True
                self.launcher_screen(
                    title, launcher_id, title_formatted, runner, prefix,
                    game, desktop_shortcut_state, appmenu_shortcut_state,
                    steam_shortcut_state, icon_temp, icon_final, steam_shortcut_user_selected
                )

            self.games.append(game)
            if not self.save_games():
                self.games.remove(game)
                return True

            if launcher_id in ("windows", "linux", "steam"):
                self.add_game_shortcuts(game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_shortcut_user_selected)

                if addapp_enabled == "addapp_enabled":
                    write_addapp_bat(addapp_bat, path, addapp, addapp_delay, addapp_first, game_arguments)

                self.show_new_game(game)

        else:
            def finish_cancel():
                if os.path.isfile(add_game_dialog.icon_temp):
                    os.remove(add_game_dialog.icon_temp)
                if os.path.isdir(add_game_dialog.icon_directory):
                    shutil.rmtree(add_game_dialog.icon_directory)
                destroy_add_game_dialog()

            prefixes = add_game_dialog.created_prefixes
            if prefixes:
                prefix_list = "\n".join(prefixes)
                question = (
                    _("Do you want to discard these prefixes?") if len(prefixes) > 1
                    else _("Do you want to discard this prefix?")
                )

                def on_discard_confirmed(confirmed):
                    if confirmed:
                        for prefix in prefixes:
                            try:
                                records = load_json_file(GAMES_JSON, [])
                                others = [item.get("prefix", "") for item in records if isinstance(item, dict)]
                                target = validate_prefix_removal(prefix, ConfigManager().config.get("default-prefix", ""), others)
                                shutil.rmtree(target)
                            except (OSError, ValueError, TypeError) as error:
                                self.show_warning_dialog_main(self, _("Failed to remove prefix"), str(error))
                    finish_cancel()

                show_message_dialog(
                    question,
                    prefix_list,
                    parent=add_game_dialog,
                    confirm_label=_("Yes"),
                    cancel_label=_("No"),
                    callback=on_discard_confirmed,
                )
            else:
                finish_cancel()
            dialog_destroyed = True
        if os.path.isfile(cover_path_temp):
            os.remove(cover_path_temp)
        if not dialog_destroyed:
            destroy_add_game_dialog()

    def launcher_screen(self, title, launcher, title_formatted, runner, prefix, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_user=None):
        self.box_launcher = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.box_launcher.set_hexpand(True)
        self.box_launcher.set_vexpand(True)

        self.bar_download = Gtk.ProgressBar()
        self.bar_download.set_margin_start(20)
        self.bar_download.set_margin_end(20)
        self.bar_download.set_margin_bottom(40)

        grid_launcher = Gtk.Grid()
        grid_launcher.set_halign(Gtk.Align.CENTER)
        grid_launcher.set_valign(Gtk.Align.CENTER)

        sizer_labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sizer_labels.set_size_request(-1, 128)

        grid_labels = Gtk.Grid()
        grid_labels.set_vexpand(True)
        grid_labels.set_valign(Gtk.Align.CENTER)

        self.box_launcher.append(grid_launcher)

        self.label_download = Gtk.Label()
        self.label_download.set_margin_start(20)
        self.label_download.set_margin_end(20)
        self.label_download.set_margin_bottom(20)
        self.label_download.set_size_request(256, -1)

        self.label_download2 = Gtk.Label()
        self.label_download2.set_margin_start(20)
        self.label_download2.set_margin_end(20)
        self.label_download2.set_margin_bottom(20)
        self.label_download2.set_visible(False)
        self.label_download2.set_size_request(256, -1)

        launcher_names = {
            "amazon": "Amazon Games",
            "battle": "Battle.net",
            "ea": "EA App",
            "epic": "Epic Games",
            "gog": "GOG Galaxy",
            "rockstar": "Rockstar Launcher",
            "ubisoft": "Ubisoft Connect",
            "wargaming": "Wargaming Game Center",
        }
        self.label_download.set_text(_("Downloading") + f" {launcher_names[launcher]}...")
        self.download_launcher(launcher, title, title_formatted, runner, prefix, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_user)

        if self.steamgriddb_enabled and os.path.isfile(icon_temp):
            icon_surface = self.new_texture_from_image(icon_temp, 256, 256)
            icon_picture = new_icon(icon_surface)
            icon_picture.set_margin_bottom(20)
            grid_launcher.attach(icon_picture, 0, 0, 1, 1)

        grid_launcher.attach(sizer_labels, 0, 1, 1, 1)
        sizer_labels.append(grid_labels)
        grid_labels.attach(self.label_download, 0, 0, 1, 1)
        grid_labels.attach(self.bar_download, 0, 1, 1, 1)
        grid_labels.attach(self.label_download2, 0, 2, 1, 1)

        banner_path = f"{BANNERS_DIR}/{title_formatted}.png"
        if self.banner_overlay_enabled() and os.path.isfile(banner_path):
            self.box_launcher_display = self.wrap_with_static_banner(self.box_launcher, banner_path)
        else:
            self.box_launcher_display = self.wrap_launcher_no_banner(self.box_launcher)
        self.stack_main.add_child(self.box_launcher_display)
        self.stack_main.set_visible_child(self.box_launcher_display)

    def monitor_process(self, processo, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, title, steam_user=None, installer_temp=None):
        retcode = processo.poll()

        if retcode is not None:
            if installer_temp:
                shutil.rmtree(installer_temp, ignore_errors=True)
            self.launcher_banner_base_provider = None
            self.launcher_banner_fade_provider = None
            self.launcher_banner_dominant_rgb = None
            launcher_display = self.box_launcher_display
            self.stack_main.set_visible_child(self.main_hbox if self.interface_mode != "List" else self.list_hbox)
            if self.stack_main.get_transition_running():
                def remove_launcher_display(stack, _pspec):
                    if not stack.get_transition_running():
                        stack.disconnect(handler)
                        stack.remove(launcher_display)
                handler = self.stack_main.connect("notify::transition-running", remove_launcher_display)
            else:
                self.stack_main.remove(launcher_display)

            if game.gameid == "ea-app":
                game.path = update_ea_path(game.prefix)

            if os.path.exists(expand_path(game.path)):
                if not self.steamgriddb_enabled:
                    extracted_icon = self.extract_best_icon(expand_path(game.path), game.gameid)

                    if extracted_icon:
                        icon_temp = extracted_icon
                        icon_final = icon_temp
                print(f"{title} installed.")
                self.add_game_shortcuts(game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_user)
                self.show_new_game(game)
            else:
                self.remove_shortcut(game, "both")
                self.remove_steam_shortcut(game.gameid)
                self.remove_cover_icon(game)

                removed_child = self.find_flowbox_child_for_game(game)
                if removed_child is not None:
                    self.flowbox.remove(removed_child)
                self.games.remove(game)

                self._deleted_gameid = game.gameid
                self.save_games()
                self.remove_latest_and_order(game.gameid)
                self.show_warning_dialog_main(self, _("%s was not installed!") % title, "")

            return False

        return True

    def extract_best_icon(self, exe_path, gameid):
        os.makedirs(ICONS_DIR, exist_ok=True)
        final = os.path.join(ICONS_DIR, f"{gameid}.png")
        status = extract_ico(exe_path, final)
        return final if status == "ok" else None

    def download_launcher(self, launcher, title, title_formatted, runner, prefix, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_user=None):
            runner = resolve_game_runner(runner)
            urls = {"amazon": "https://download.amazongames.com/AmazonGamesSetup.exe",
                "battle": "https://downloader.battle.net/download/getInstaller?os=win&installer=Battle.net-Setup.exe",
                "ea": "https://origin-a.akamaihd.net/EA-Desktop-Client-Download/installer-releases/EAappInstaller.exe",
                "epic": "https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/download/EpicGamesLauncherInstaller.msi",
                "gog": "https://github.com/Faugus/components/releases/download/v1.0.1/gog.tar.gz",
                "rockstar": "https://gamedownloads.rockstargames.com/public/installer/Rockstar-Games-Launcher.exe",
                "ubisoft": "https://static3.cdn.ubi.com/orbit/launcher_installer/UbisoftConnectInstaller.exe",
                "wargaming": "https://redirect.wargaming.net/WGC/Wargaming_Game_Center_Install_NA.exe"}

            file_name = {"amazon": "AmazonGamesSetup.exe", "battle": "Battle.net-Setup.exe", "ea": "EAappInstaller.exe",
                "epic": "EpicGamesLauncherInstaller.msi", "gog": "gog.tar.gz",
                "rockstar": "Rockstar-Games-Launcher.exe", "ubisoft": "UbisoftConnectInstaller.exe",
                "wargaming": "wargaming_game_center_install_na_dgp3m1ci2u7l.exe"}

            os.makedirs(FAUGUS_TEMP, exist_ok=True)
            installer_temp = tempfile.mkdtemp(prefix="launcher-install-", dir=FAUGUS_TEMP)
            file_path = os.path.join(installer_temp, file_name[launcher])

            last_percent = {"value": -1}

            def report_progress(block_num, block_size, total_size):
                if total_size > 0:
                    downloaded = block_num * block_size
                    percent = min(downloaded / total_size, 1.0)
                    if int(percent * 100) == last_percent["value"]:
                        return
                    last_percent["value"] = int(percent * 100)
                    GLib.idle_add(self.bar_download.set_fraction, percent)
                    GLib.idle_add(self.bar_download.set_text, f"{int(percent * 100)}%")

            def start_download():
                try:
                    import urllib.request
                    urllib.request.urlretrieve(urls[launcher], file_path, reporthook=report_progress)
                    GLib.idle_add(self.bar_download.set_fraction, 1.0)
                    GLib.idle_add(self.bar_download.set_text, _("Download complete"))
                    GLib.idle_add(on_download_complete)
                except Exception as e:
                    shutil.rmtree(installer_temp, ignore_errors=True)
                    GLib.idle_add(self.show_warning_dialog_main, self, _("Error during download: %s") % e, "")

            def on_download_complete():
                self.label_download.set_text(_("Installing %s...") % title)
                if launcher == "amazon":
                    self.label_download2.set_text(_("Please close the login window and wait."))
                    command = f"PROTON_ENABLE_WAYLAND=0 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}'"
                elif launcher == "battle":
                    self.label_download2.set_text(_("Please close the login window and wait."))
                    command = f"PROTON_ENABLE_WAYLAND=0 WINE_SIMULATE_WRITECOPY=1 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}' --installpath='C:\\Program Files (x86)\\Battle.net' --lang=enUS"
                elif launcher == "ea":
                    self.label_download2.set_text(_("Please close the login window and wait."))
                    command = f"PROTON_ENABLE_WAYLAND=0 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}' /S"
                elif launcher == "epic":
                    self.label_download2.set_text("")
                    command = f"PROTON_ENABLE_WAYLAND=0 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} msiexec /i '{file_path}' /passive"
                elif launcher == "gog":
                    self.label_download2.set_text("")
                    import tarfile
                    try:
                        with tarfile.open(file_path, "r:gz") as tar:
                            tar.extractall(path=installer_temp, filter="data")
                    except (OSError, tarfile.TarError) as error:
                        shutil.rmtree(installer_temp, ignore_errors=True)
                        self.show_warning_dialog_main(self, _("Error during download: %s") % error, "")
                        return False

                    installer_path = os.path.join(installer_temp, "gog", "GalaxySetup.exe")
                    command = f"LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{installer_path}' /VERYSILENT /NORESTART /SUPPRESSMSGBOXES"
                elif launcher == "rockstar":
                    self.label_download.set_text(_("Please don't change the installation path."))
                    self.label_download2.set_text(_("Please close the login window and wait."))
                    command = f"PROTON_ENABLE_WAYLAND=0 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}'"
                elif launcher == "ubisoft":
                    self.label_download2.set_text("")
                    command = f"PROTON_ENABLE_WAYLAND=0 LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}' /S"
                elif launcher == "wargaming":
                    self.label_download2.set_text(_("Please close Wargaming to finish the installation."))
                    command = f"LOG_DIR='{title_formatted}' WINEPREFIX='{prefix}' {UMU_RUN} '{file_path}' /SILENT"

                if runner:
                    command = f"PROTONPATH='{resolve_protonpath(runner)}' {command}"

                self.bar_download.set_visible(False)
                self.label_download2.set_visible(True)
                processo = subprocess.Popen([sys.executable, "-m", "faugus.runner", command], env=subprocess_env())
                GLib.timeout_add(100, self.monitor_process, processo, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, title, steam_user, installer_temp)

            run_in_background(start_download)

    def on_edit_dialog_response(self, dialog, response_id, edit_game_dialog, game):
        if response_id == Gtk.ResponseType.OK:
            if not edit_game_dialog.validate_fields(entry="path+prefix") or not edit_game_dialog.validate_lossless():
                return True
            try:
                edit_game_dialog.launch_arguments_editor.save_presets()
            except (OSError, ValueError, TypeError) as error:
                self.show_warning_dialog_main(edit_game_dialog, _("Could not save presets"), str(error))
                return True
            edit_game_dialog.lossless_panel.save_location()
            game.title = edit_game_dialog.entry_title.get_text()
            game.path = edit_game_dialog.entry_path.get_text()
            game.prefix = os.path.normpath(edit_game_dialog.entry_prefix.get_text())
            game.launch_arguments = edit_game_dialog.launch_arguments
            game.pre_launch = edit_game_dialog.pre_launch
            game.post_launch = edit_game_dialog.post_launch
            game.game_arguments = edit_game_dialog.entry_game_arguments.get_text()
            game.mangohud = edit_game_dialog.checkbox_mangohud.get_active()
            game.gamemode = edit_game_dialog.checkbox_gamemode.get_active()
            game.sdl_enabled = edit_game_dialog.checkbox_sdl.get_active()
            game.wayland = edit_game_dialog.checkbox_wayland.get_active()
            game.wow64 = edit_game_dialog.checkbox_wow64.get_active()
            game.gpu = edit_game_dialog.combobox_gpu.get_active_id() or ""
            game.runner = edit_game_dialog.selected_runner()
            game.addapp_enabled = edit_game_dialog.addapp_enabled
            game.addapp = edit_game_dialog.addapp
            game.addapp_delay = edit_game_dialog.addapp_delay
            game.addapp_first = edit_game_dialog.addapp_first
            game.lossless_enabled = edit_game_dialog.lossless_enabled
            game.lossless_multiplier = edit_game_dialog.lossless_multiplier
            game.lossless_flow = edit_game_dialog.lossless_flow
            game.lossless_performance = edit_game_dialog.lossless_performance
            game.lossless_hdr = edit_game_dialog.lossless_hdr
            game.lossless_present = edit_game_dialog.lossless_present
            game.no_sleep = edit_game_dialog.checkbox_no_sleep.get_active()
            game.discord_rpc = edit_game_dialog.checkbox_discord_rpc.get_active()
            game.steamgriddb_id = edit_game_dialog._steamgriddb_suggestion_id or ""

            game.addapp_bat = f"{os.path.dirname(expand_path(game.path))}/faugus-{game.gameid}.bat"

            if self.interface_mode in ("Covers", "Carrousel"):
                temp_cover_path = edit_game_dialog.cover_path_temp
                if os.path.isfile(temp_cover_path):
                    cover = os.path.join(COVERS_DIR, f"{game.gameid}.png")
                    if self.resize_temp_image(temp_cover_path, cover, 460, 690, "cover"):
                        game.cover = cover
                else:
                    game.cover = ""

                self.save_temp_banner(edit_game_dialog.banner_path_temp, game.gameid)

            icon_temp = os.path.expanduser(edit_game_dialog.icon_temp)
            icon_final = f'{edit_game_dialog.icons_path}/{game.gameid}.png'
            game.icon = icon_final

            legacy_icon = f'{edit_game_dialog.icons_path}/{game.gameid}.ico'
            if os.path.isfile(legacy_icon):
                os.remove(legacy_icon)

            if edit_game_dialog.combobox_launcher.get_active_id() == "linux":
                game.runner = "Linux-Native"
                game.runtime = edit_game_dialog.combobox_runtime.get_active_id()
                game.disable_umu = True if game.runtime == "disable-runtime" else ""
            else:
                game.disable_umu = ""
            if edit_game_dialog.combobox_launcher.get_active_id() == "steam":
                game.runner = "Steam"
                game.steam_user = edit_game_dialog.combobox_steam_user.get_active_id()

            desktop_shortcut_state = edit_game_dialog.checkbox_shortcut_desktop.get_active()
            appmenu_shortcut_state = edit_game_dialog.checkbox_shortcut_appmenu.get_active()
            steam_shortcut_state = edit_game_dialog.checkbox_shortcut_steam.get_active()

            self.add_game_shortcuts(game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, edit_game_dialog.combobox_steam_shortcut_user.get_active_id())

            if game.addapp_enabled:
                write_addapp_bat(game.addapp_bat, game.path, game.addapp, game.addapp_delay, game.addapp_first, game.game_arguments)

            if not self.save_games():
                return

            edited_child = self.find_flowbox_child_for_game(game)
            if edited_child is not None:
                display_title = self.catalog.title(game)
                edited_child.label.set_text(display_title)
                edited_child.set_tooltip_text(display_title)
                self.update_game_visual(edited_child)

            self.flowbox.invalidate_sort()
            self.flowbox.invalidate_filter()
            self.update_library_header()
            self.update_empty_state()

            if (self.workspace_stack.get_visible_child_name() == "library"
                    and (self.carrousel_active() or (edited_child and edited_child.get_child_visible()))):
                self.select_game_by_title(game.title)
            self.launcher_banner_dominant_rgb = None
            self.apply_background_update_now()
            if (hasattr(self, "details_page")
                    and self.details_page.game.gameid == game.gameid):
                self.details_page.game = game
                self.details_page.render()
        else:
            if os.path.isfile(edit_game_dialog.icon_temp):
                os.remove(edit_game_dialog.icon_temp)

        if os.path.isdir(edit_game_dialog.icon_directory):
            shutil.rmtree(edit_game_dialog.icon_directory)
        if os.path.isfile(edit_game_dialog.cover_path_temp):
            os.remove(edit_game_dialog.cover_path_temp)
        edit_game_dialog.closed_event.set()
        if isinstance(edit_game_dialog, GameEditorPage):
            self.close_game_editor(edit_game_dialog)
        else:
            destroy_and_release(edit_game_dialog)

    def resize_temp_image(self, temp_path, dest, width, height, kind):
        try:
            if os.path.isfile(dest) and filecmp.cmp(temp_path, dest, shallow=False):
                return True
            resize_image_file(temp_path, dest, width, height)
            return True
        except Exception as e:
            print(f"Error resizing {kind}: {e}")
            return False

    def save_temp_banner(self, temp_banner_path, gameid):
        if os.path.isfile(temp_banner_path):
            self.resize_temp_image(temp_banner_path, os.path.join(BANNERS_DIR, f"{gameid}.png"), 1920, 620, "banner")

    def show_new_game(self, game):
        self.add_item_list(game)
        self.flowbox.invalidate_sort()
        self.entry_search.set_text("")
        self.select_game_by_title(game.title)

    def add_game_shortcuts(self, game, desktop_shortcut_state, appmenu_shortcut_state, steam_shortcut_state, icon_temp, icon_final, steam_user):
        self.add_shortcut(game, desktop_shortcut_state, "desktop", icon_temp, icon_final)
        self.add_shortcut(game, appmenu_shortcut_state, "appmenu", icon_temp, icon_final)
        self.add_steam_shortcut(game, steam_shortcut_state, icon_temp, icon_final, steam_user)

    def add_shortcut(self, game, shortcut_state, shortcut, icon_temp, icon_final):
        validate_game_file_id(game.gameid)
        if os.path.isfile(os.path.expanduser(icon_temp)):
            os.rename(os.path.expanduser(icon_temp), icon_final)

        if not shortcut_state:
            self.remove_shortcut(game, shortcut)
            return

        new_icon_path = f"{ICONS_DIR}/{game.gameid}.png"
        if not os.path.exists(new_icon_path):
            new_icon_path = FAUGUS_PNG

        game_directory = os.path.dirname(expand_path(game.path))
        desktop_file_content = build_desktop_file_content(
            game.title, f'--game {game.gameid}', new_icon_path, game_directory,
            game_wm_class({"gameid": game.gameid, "runner": game.runner, "launch_arguments": game.launch_arguments})
        )

        os.makedirs(APP_DIR, exist_ok=True)
        os.makedirs(DESKTOP_DIR, exist_ok=True)

        shortcut_path = f"{DESKTOP_DIR}/{game.gameid}.desktop" if shortcut == 'desktop' else appmenu_shortcut_path(game.gameid)
        if os.path.lexists(shortcut_path) and not owned_desktop_shortcut(shortcut_path, game.gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
            self.show_warning_dialog_main(self, _("Could not create shortcut"),
                                          _("A different shortcut already exists at %s") % shortcut_path)
            return
        try:
            atomic_write(shortcut_path, lambda output: output.write(desktop_file_content))
            os.chmod(shortcut_path, 0o755)
        except OSError as error:
            self.show_warning_dialog_main(self, _("Could not create shortcut"), str(error))

    def add_steam_shortcut(self, game, steam_shortcut_state, icon_temp, icon_final, steam_user=None):
        steam_user = steam_user if steam_user is not None else self.steam_user

        def add_game_to_steam(title, game_directory, icon):
            for path in get_all_shortcut_paths(steam_user):
                shortcuts = load_shortcuts(path)

                if "shortcuts" not in shortcuts:
                    shortcuts["shortcuts"] = {}

                existing_app_id = None
                for app_id, game_info in shortcuts["shortcuts"].items():
                    if is_launcher_shortcut(game_info, game.gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
                        existing_app_id = app_id
                        break

                if IS_FLATPAK:
                    if IS_STEAM_FLATPAK:
                        exe = '"flatpak-spawn"'
                        launch_options = f'--host flatpak run --command=/app/bin/faugus-launcher io.github.faugus.faugus-launcher --game {game.gameid}'
                    else:
                        exe = '"flatpak"'
                        launch_options = f'run --command=/app/bin/faugus-launcher io.github.faugus.faugus-launcher --game {game.gameid}'
                else:
                    if IS_STEAM_FLATPAK:
                        exe = '"flatpak-spawn"'
                        launch_options = f'--host {LAUNCHER_PATH} {LAUNCHER_MODULE_ARGS}--game {game.gameid}'
                    else:
                        exe = f'"{LAUNCHER_PATH}"'
                        launch_options = f'{LAUNCHER_MODULE_ARGS}--game {game.gameid}'

                asset_id = generate_steam_shortcut_id(exe, title)

                if existing_app_id:
                    game_info = shortcuts["shortcuts"][existing_app_id]
                    game_info.update({
                        "appid": to_signed_int32(asset_id),
                        "Exe": exe,
                        "StartDir": game_directory,
                        "icon": icon,
                        "LaunchOptions": launch_options
                    })
                else:
                    new_app_id = max([int(k) for k in shortcuts["shortcuts"].keys() if k.isdigit()] or [0]) + 1

                    shortcuts["shortcuts"][str(new_app_id)] = {
                        "appid": to_signed_int32(asset_id),
                        "AppName": title,
                        "Exe": exe,
                        "StartDir": game_directory,
                        "icon": icon,
                        "ShortcutPath": "",
                        "LaunchOptions": launch_options,
                        "IsHidden": 0,
                        "AllowDesktopConfig": 1,
                        "AllowOverlay": 1,
                        "OpenVR": 0,
                        "Devkit": 0,
                        "DevkitGameID": "",
                        "LastPlayTime": 0,
                        "FlatpakAppID": "",
                    }
                save_shortcuts(shortcuts, path)

                grid_dir = os.path.join(os.path.dirname(path), "grid")
                os.makedirs(grid_dir, exist_ok=True)

                cover_src = f"{COVERS_DIR}/{game.gameid}.png"
                banner_src = f"{BANNERS_DIR}/{game.gameid}.png"

                if os.path.isfile(cover_src):
                    shutil.copy2(cover_src, os.path.join(grid_dir, f"{asset_id}p.png"))

                if os.path.isfile(banner_src):
                    shutil.copy2(banner_src, os.path.join(grid_dir, f"{asset_id}_hero.png"))

        def load_shortcuts(path):
            if os.path.exists(path):
                try:
                    with open(path, 'rb') as f:
                        return normalize_shortcuts(vdf.binary_load(f))
                except SyntaxError as error:
                    raise ValueError(f"Cannot read Steam shortcuts: {path}") from error
            return {"shortcuts": {}}

        def save_shortcuts(shortcuts, path):
            save_steam_shortcuts(shortcuts, path)

        if os.path.isfile(os.path.expanduser(icon_temp)):
            os.rename(os.path.expanduser(icon_temp), icon_final)

        if not steam_shortcut_state:
            self.remove_steam_shortcut(game.gameid, steam_user)
            return

        new_icon_path = f"{ICONS_DIR}/{game.gameid}.png"
        if not os.path.exists(new_icon_path):
            new_icon_path = FAUGUS_PNG

        game_directory = os.path.dirname(expand_path(game.path))

        add_game_to_steam(game.title, game_directory, new_icon_path)

    def remove_cover_icon(self, game):
        validate_game_file_id(game.gameid)
        for directory in (COVERS_DIR, ICONS_DIR, BANNERS_DIR):
            file_path = f"{directory}/{game.gameid}.png"
            if os.path.exists(file_path):
                os.remove(file_path)

    def remove_shortcut(self, game, shortcut):
        validate_game_file_id(game.gameid)
        applications_shortcut_path = appmenu_shortcut_path(game.gameid)
        desktop_shortcut_path = f"{DESKTOP_DIR}/{game.gameid}.desktop"

        if shortcut in ("appmenu", "both") and owned_desktop_shortcut(applications_shortcut_path, game.gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
            os.remove(applications_shortcut_path)
        if shortcut in ("desktop", "both") and owned_desktop_shortcut(desktop_shortcut_path, game.gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
            os.remove(desktop_shortcut_path)

    def apply_show_hidden_change(self):
        if self.show_hidden:
            existing_ids = {g.gameid for g in self.games}
            games_data = load_json_file(GAMES_JSON, [])

            for game_data in games_data:
                if game_data.get("hidden") and game_data.get("gameid") not in existing_ids:
                    game = Game(**prepare_game_kwargs(game_data))
                    self.games.append(game)
                    self._game_save_snapshot[game.gameid] = copy.deepcopy(game_to_save_dict(game))
                    self.add_item_list(game)

            self.flowbox.invalidate_sort()
        else:
            for game in [g for g in self.games if g.hidden]:
                child = self.find_flowbox_child_for_game(game)
                if child is not None:
                    self.flowbox.remove(child)
                self.games.remove(game)

    def save_games(self, before_commit=None):
        deleted_id = getattr(self, "_deleted_gameid", None)
        edited = [game_to_save_dict(game) for game in self.games if game.gameid != deleted_id]
        baseline = getattr(self, "_game_save_snapshot", {})
        try:
            self.backup_games()
            def merge(current):
                if before_commit is not None:
                    before_commit(current)
                merge_game_edits(current, edited, baseline, deleted_id)
            update_json_file(GAMES_JSON, list, merge)
        except (OSError, ValueError, TypeError) as error:
            if hasattr(self, "_deleted_gameid"):
                del self._deleted_gameid
            self.show_warning_dialog_main(self, _("Could not save the game library"), str(error))
            return False
        self._game_save_snapshot = {game["gameid"]: copy.deepcopy(game) for game in edited}
        if hasattr(self, "_deleted_gameid"):
            del self._deleted_gameid
        return True

    def backup_games(self):
        if os.path.isfile(GAMES_JSON):
            os.makedirs(BACKUP_DIR, exist_ok=True)

            now = GLib.DateTime.new_now_local()
            timestamp = now.format("%Y-%m-%d_%H-%M-%S")

            backup_file = os.path.join(
                BACKUP_DIR,
                f"games-data-{timestamp}.json"
            )

            shutil.copy2(GAMES_JSON, backup_file)

            backups = sorted(
                f for f in os.listdir(BACKUP_DIR)
                if f.startswith("games-data-") and f.endswith(".json")
            )

            while len(backups) > 20:
                oldest = backups.pop(0)
                os.remove(os.path.join(BACKUP_DIR, oldest))


class SettingsContent:
    CHECKBOX_SETTINGS = (
        ("auto-close-on-launch", "checkbox_auto_close_on_launch", False),
        ("mangohud", "checkbox_mangohud", False),
        ("gamemode", "checkbox_gamemode", False),
        ("discord-rpc-enabled", "checkbox_discord_rpc", False),
        ("sdl-enabled", "checkbox_sdl", False),
        ("no-sleep-enabled", "checkbox_no_sleep", False),
        ("splash-window-enabled", "checkbox_splash_window", True),
        ("automatic-updates", "checkbox_automatic_updates", True),
        ("system-tray", "checkbox_system_tray", False),
        ("autostart-enabled", "checkbox_autostart", False),
        ("mono-icon", "checkbox_mono_icon", False),
        ("labels-enabled", "checkbox_labels", False),
        ("zoom-enabled", "checkbox_zoom", True),
        ("auto-hide-enabled", "checkbox_auto_hide", False),
        ("steamgriddb-enabled", "checkbox_steamgriddb", False),
        ("auto-create-shortcuts", "checkbox_auto_create_shortcuts", False),
        ("show-hidden", "checkbox_hidden_games", False),
        ("overview-enabled", "checkbox_overview", False),
        ("home-enabled", "checkbox_home", False),
        ("gamepad-navigation", "checkbox_gamepad_navigation", False),
        ("wayland", "checkbox_wayland", False),
        ("wow64", "checkbox_wow64", False),
        ("banner-enabled", "checkbox_banner", True),
        ("grid-max-children-enabled", "checkbox_grid_max_children", False),
        ("minimized-startup-enabled", "checkbox_minimized_startup", False),
        ("categories-enabled", "checkbox_categories", False),
        ("sort-enabled", "checkbox_sort", False),
    )

    def build_settings(self, parent):
        self.parent = parent
        self.modified = False

        add_css_once("settings_dialog", """
        .entry {
            border: 1px solid red;
        }
        .paypal {
            color: white;
            background: #001C64;
        }
        .kofi {
            color: white;
            background: #1AC0FF;
        }
        """, Gtk.STYLE_PROVIDER_PRIORITY_USER)

        self.LANG_NAMES = {
            "af": "Afrikaans",
            "am": "Amharic",
            "ar": "Arabic",
            "az": "Azerbaijani",
            "be": "Belarusian",
            "bg": "Bulgarian",
            "bn": "Bengali",
            "bs": "Bosnian",
            "ca": "Catalan",
            "cs": "Czech",
            "cy": "Welsh",
            "da": "Danish",
            "de": "German",
            "el": "Greek",
            "en_US": "English",
            "eo": "Esperanto",
            "es": "Spanish",
            "et": "Estonian",
            "eu": "Basque",
            "fa": "Persian",
            "fi": "Finnish",
            "fil": "Filipino",
            "fr": "French",
            "ga": "Irish",
            "gl": "Galician",
            "gu": "Gujarati",
            "he": "Hebrew",
            "hi": "Hindi",
            "hr": "Croatian",
            "ht": "Haitian Creole",
            "hu": "Hungarian",
            "hy": "Armenian",
            "id": "Indonesian",
            "is": "Icelandic",
            "it": "Italian",
            "ja": "Japanese",
            "jv": "Javanese",
            "ka": "Georgian",
            "kk": "Kazakh",
            "km": "Khmer",
            "kn": "Kannada",
            "ko": "Korean",
            "ku": "Kurdish (Kurmanji)",
            "ky": "Kyrgyz",
            "lo": "Lao",
            "lt": "Lithuanian",
            "lv": "Latvian",
            "mg": "Malagasy",
            "mi": "Maori",
            "mk": "Macedonian",
            "ml": "Malayalam",
            "mn": "Mongolian",
            "mr": "Marathi",
            "ms": "Malay",
            "mt": "Maltese",
            "my": "Burmese",
            "nb": "Norwegian (Bokmål)",
            "ne": "Nepali",
            "nl": "Dutch",
            "nn": "Norwegian (Nynorsk)",
            "pa": "Punjabi",
            "pl": "Polish",
            "ps": "Pashto",
            "pt": "Portuguese (Portugal)",
            "pt_BR": "Portuguese (Brazil)",
            "ro": "Romanian",
            "ru": "Russian",
            "sd": "Sindhi",
            "si": "Sinhala",
            "sk": "Slovak",
            "sl": "Slovenian",
            "so": "Somali",
            "sq": "Albanian",
            "sr": "Serbian",
            "sv": "Swedish",
            "sw": "Swahili",
            "ta": "Tamil",
            "te": "Telugu",
            "tg": "Tajik",
            "th": "Thai",
            "tk": "Turkmen",
            "tl": "Tagalog",
            "tr": "Turkish",
            "tt": "Tatar",
            "ug": "Uyghur",
            "uk": "Ukrainian",
            "ur": "Urdu",
            "uz": "Uzbek",
            "vi": "Vietnamese",
            "xh": "Xhosa",
            "yi": "Yiddish",
            "zh_CN": "Chinese (Simplified)",
            "zh_TW": "Chinese (Traditional)",
            "zu": "Zulu",
        }

        self.label_language = Gtk.Label(label=_("Language") + " *")
        self.label_language.set_halign(Gtk.Align.START)
        self.combobox_language = IdComboBox()

        self.label_interface = Gtk.Label(label=_("Interface Mode") + " *")
        self.label_interface.set_halign(Gtk.Align.START)
        self.combobox_interface = IdComboBox()
        self.combobox_interface.connect("changed", self.on_combobox_interface_changed)
        self.combobox_interface.append("List", _("List"))
        self.combobox_interface.append("Grid", _("Grid"))
        self.combobox_interface.append("Covers", _("Covers"))
        self.combobox_interface.append("Carrousel", _("Carrousel"))

        self.label_background = Gtk.Label(label=_("Background Color"))
        self.label_background.set_halign(Gtk.Align.START)
        self.combobox_background = IdComboBox()
        self.combobox_background.append("default", _("Default"))
        self.combobox_background.append("accent", _("Accent color"))
        self.combobox_background.append("dominant_color", _("Dominant color"))
        self.combobox_background.append("custom", _("Custom"))
        self.combobox_background.connect("changed", self.on_background_changed)
        self.background_color_button, self.box_background = self.create_color_picker(
            self.combobox_background, self.on_background_changed
        )

        self.label_overview_color = Gtk.Label(label=_("Overview Color"))
        self.label_overview_color.set_halign(Gtk.Align.START)
        self.combobox_overview_color = IdComboBox()
        self.combobox_overview_color.append("default", _("Default"))
        self.combobox_overview_color.append("accent", _("Accent color"))
        self.combobox_overview_color.append("dominant_color", _("Dominant color"))
        self.combobox_overview_color.append("custom", _("Custom"))
        self.combobox_overview_color.connect("changed", self.on_overview_color_changed)
        self.overview_color_button, self.box_overview_color = self.create_color_picker(
            self.combobox_overview_color, self.on_overview_color_changed
        )

        self.label_widget_color = Gtk.Label(label=_("Widget Color"))
        self.label_widget_color.set_halign(Gtk.Align.START)
        self.combobox_widget_color = IdComboBox()
        self.combobox_widget_color.append("default", _("Default"))
        self.combobox_widget_color.append("accent", _("Accent color"))
        self.combobox_widget_color.append("solid", _("Solid color"))
        self.combobox_widget_color.connect("changed", self.on_widget_color_changed)

        self.checkbox_banner = Gtk.CheckButton(label=_("Banner"))
        self.checkbox_banner.set_tooltip_text(_("Displays a banner for the currently selected game"))

        self.label_theme_engine = Gtk.Label(label=_("Theme") + " *")
        self.label_theme_engine.set_halign(Gtk.Align.START)
        self.combobox_theme_engine = IdComboBox()
        self.combobox_theme_engine.append("adwaita", "Adwaita ({})".format(_("Default")), "Adwaita")
        self.combobox_theme_engine.append("system", _("System Theme"))
        for theme_name in list_gtk4_themes():
            self.combobox_theme_engine.append(theme_name, theme_name)
        self.combobox_theme_engine.connect("changed", self.on_theme_engine_changed)

        self.label_theme = Gtk.Label(label=_("Color Scheme"))
        self.label_theme.set_halign(Gtk.Align.START)
        self.combobox_theme = IdComboBox()
        self.combobox_theme.append("system", _("Default"))
        self.combobox_theme.append("light", _("Light"))
        self.combobox_theme.append("dark", _("Dark"))
        self._combobox_theme_handler = self.combobox_theme.connect("changed", self.on_theme_accent_changed)

        self.label_accent = Gtk.Label(label=_("Accent Color"))
        self.label_accent.set_halign(Gtk.Align.START)
        self.combobox_accent = IdComboBox()
        self.combobox_accent.append("launcher", _("Larp · Periwinkle"))
        self.combobox_accent.append("system", _("Desktop accent"))
        self.combobox_accent.append("custom", _("Custom"))
        self._combobox_accent_handler = self.combobox_accent.connect("changed", self.on_theme_accent_changed)
        self.color_button, self.box_accent = self.create_color_picker(
            self.combobox_accent, self.on_theme_accent_changed
        )
        self.color_button.set_sensitive(False)

        self.label_startup_window_size = Gtk.Label(label=_("Startup Window Size"))
        self.label_startup_window_size.set_halign(Gtk.Align.START)

        self.combobox_startup_window_size = IdComboBox()
        self.combobox_startup_window_size.append("None", _("Default size"))
        self.combobox_startup_window_size.append("Remember", _("Remember size"))
        self.combobox_startup_window_size.append("Maximized", _("Maximized"))
        self.combobox_startup_window_size.append("Fullscreen", _("Fullscreen"))
        self.combobox_startup_window_size.set_tooltip_text(_("Alt+Enter toggles fullscreen"))

        self.checkbox_labels = Gtk.CheckButton(label=_("Labels"))
        self.checkbox_labels.set_tooltip_text(_("Displays the game title below the cover"))

        self.checkbox_zoom = Gtk.CheckButton(label=_("Zoom"))
        self.checkbox_zoom.set_tooltip_text(_("Displays a zoom slider to adjust the size of games"))
        self.checkbox_zoom.set_active(True)

        self.checkbox_auto_hide = Gtk.CheckButton(label=_("Auto-hide"))
        self.checkbox_auto_hide.set_tooltip_text(_("Automatically hides widgets"))

        self.label_grid_position = Gtk.Label(label=_("Position"))
        self.label_grid_position.set_halign(Gtk.Align.START)
        self.combobox_grid_position = IdComboBox()
        self.combobox_grid_position.set_tooltip_text(_("Sets how games are positioned on the screen"))
        self.combobox_grid_position.append("Top", _("Top"))
        self.combobox_grid_position.append("Middle", _("Middle"))
        self.combobox_grid_position.append("Bottom", _("Bottom"))

        self.label_grid_orientation = Gtk.Label(label=_("Orientation"))
        self.label_grid_orientation.set_halign(Gtk.Align.START)
        self.combobox_grid_orientation = IdComboBox()
        self.combobox_grid_orientation.set_tooltip_text(_("Sets how games are scrolled through"))
        self.combobox_grid_orientation.append("Vertical", _("Vertical"))
        self.combobox_grid_orientation.append("Horizontal", _("Horizontal"))

        self.checkbox_grid_max_children = Gtk.CheckButton(label=_("Maximum Columns"))

        adjustment_grid_max_children = Gtk.Adjustment(
            value=getattr(self.parent, 'grid_max_children_per_line', 20),
            lower=1, upper=50, step_increment=1, page_increment=5, page_size=0
        )
        self.entry_grid_max_children = Gtk.SpinButton(adjustment=adjustment_grid_max_children, climb_rate=1, digits=0)
        self.entry_grid_max_children.set_hexpand(True)
        self.entry_grid_max_children.set_sensitive(False)

        def on_checkbox_grid_max_children_toggled(checkbox):
            self.entry_grid_max_children.set_sensitive(checkbox.get_active())

        self.checkbox_grid_max_children.connect("toggled", on_checkbox_grid_max_children_toggled)

        def on_grid_orientation_changed(combobox):
            if combobox.get_active_id() == "Horizontal":
                self.checkbox_grid_max_children.set_label(_("Maximum Rows"))
            else:
                self.checkbox_grid_max_children.set_label(_("Maximum Columns"))

        self.combobox_grid_orientation.connect("changed", on_grid_orientation_changed)

        self.checkbox_steamgriddb = Gtk.CheckButton(label=_("SteamGridDB"))
        self.checkbox_steamgriddb.set_tooltip_text(_("Sends game titles to SteamGridDB to fetch icons, covers, and banners"))
        self.checkbox_steamgriddb.connect("toggled", self.on_checkbox_steamgriddb_toggled)

        self.entry_steamgriddb_key = Gtk.Entry()
        self.entry_steamgriddb_key.set_placeholder_text(_("API Key"))

        self.button_steamgriddb_key = Gtk.Button()
        self.button_steamgriddb_key.set_child(Gtk.Image.new_from_icon_name("system-search-symbolic"))
        self.button_steamgriddb_key.connect("clicked", self.on_button_steamgriddb_key_clicked)
        self.button_steamgriddb_key.set_size_request(50, -1)

        self.label_default_prefix = Gtk.Label(label=_("Default Prefixes Location"))
        self.label_default_prefix.set_halign(Gtk.Align.START)

        self.entry_default_prefix = Gtk.Entry()
        self.entry_default_prefix.set_tooltip_text(_("The location where prefixes are created"))
        self.entry_default_prefix.connect("query-tooltip", on_entry_query_tooltip)
        self.entry_default_prefix.connect("changed", on_entry_changed)

        self.button_search_prefix = Gtk.Button()
        self.button_search_prefix.set_child(Gtk.Image.new_from_icon_name("system-search-symbolic"))
        self.button_search_prefix.connect("clicked", self.on_button_search_prefix_clicked)
        self.button_search_prefix.set_size_request(50, -1)

        self.label_default_prefix_tools = Gtk.Label(label=_("Default Prefix Tools"))
        self.label_default_prefix_tools.set_halign(Gtk.Align.START)
        self.label_default_prefix_tools.set_margin_start(10)
        self.label_default_prefix_tools.set_margin_end(10)
        self.label_default_prefix_tools.set_margin_top(10)

        self.label_runner = Gtk.Label(label=_("Default Proton"))
        self.label_runner.set_halign(Gtk.Align.START)
        self.combobox_runner = IdComboBox()

        self.button_proton_manager = Gtk.Button(label=_("Proton Manager"))
        self.button_proton_manager.set_tooltip_text(
            _("Download compatibility runners and inspect local runner readiness")
        )
        self.button_proton_manager.connect("clicked", self.on_button_proton_manager_clicked)

        self.label_miscellaneous = Gtk.Label(label=_("Miscellaneous"))
        self.label_miscellaneous.set_halign(Gtk.Align.START)

        self.label_display = Gtk.Label(label=_("Display"))
        self.label_display.set_halign(Gtk.Align.START)

        self.label_gpu = Gtk.Label(label=_("GPU"))
        self.label_gpu.set_halign(Gtk.Align.START)
        self.combobox_gpu = IdComboBox()
        self.combobox_gpu.append("", _("Default"))
        for gpu in get_gpus():
            self.combobox_gpu.append(gpu["slot"], gpu["name"])
        self.combobox_gpu.set_hexpand(True)


        self.checkbox_auto_close_on_launch = Gtk.CheckButton(label=_("Auto-close"))
        self.checkbox_auto_close_on_launch.set_tooltip_text(_("Automatically closes the application when launching a game"))

        self.checkbox_autostart = Gtk.CheckButton(label=_("Autostart"))
        self.checkbox_autostart.set_tooltip_text(_("Automatically starts the application with the system"))

        self.checkbox_system_tray = Gtk.CheckButton(label=_("System tray icon"))
        self.checkbox_system_tray.set_tooltip_text(_("Displays the application icon in the system tray"))
        self.checkbox_system_tray.connect("toggled", self.on_checkbox_system_tray_toggled)

        self.checkbox_minimized_startup = Gtk.CheckButton(label=_("Minimized startup"))
        self.checkbox_minimized_startup.set_tooltip_text(_("Starts the application minimized to the system tray"))
        self.checkbox_minimized_startup.set_sensitive(False)

        self.checkbox_mono_icon = Gtk.CheckButton(label=_("Monochrome icon"))
        self.checkbox_mono_icon.set_tooltip_text(_("Displays a monochrome application icon in the system tray"))
        self.checkbox_mono_icon.set_sensitive(False)

        self.checkbox_splash_window = Gtk.CheckButton(label=_("Splash window"))
        self.checkbox_splash_window.set_tooltip_text(_("Displays a splash window with information about Proton, Steam Linux Runtime, and other required components when launching a game"))
        self.checkbox_splash_window.set_active(True)

        self.checkbox_automatic_updates = Gtk.CheckButton(label=_("Automatic updates"))
        self.checkbox_automatic_updates.set_tooltip_text(_("Checks for and updates Proton, Steam Linux Runtime, and other required components when launching a game"))
        self.checkbox_automatic_updates.set_active(True)

        self.checkbox_auto_create_shortcuts = Gtk.CheckButton(label=_("Auto-create shortcuts"))
        self.checkbox_auto_create_shortcuts.set_tooltip_text(
            _("Automatically creates shortcuts when installing something through the file manager")
        )

        self.checkbox_categories = Gtk.CheckButton(label=_("Categories"))
        self.checkbox_categories.set_tooltip_text(_("Displays a button to manage game categories"))

        self.checkbox_sort = Gtk.CheckButton(label=_("Sort"))
        self.checkbox_sort.set_tooltip_text(_("Displays a button to change the game sorting order"))

        self.label_title_bar = Gtk.Label(label=_("Title Bar") + " *")
        self.label_title_bar.set_halign(Gtk.Align.START)
        self.combobox_title_bar = IdComboBox()
        self.combobox_title_bar.append("system", _("System"))
        self.combobox_title_bar.append("gtk", "GTK")
        self.combobox_title_bar.append("hidden", _("Hidden"))
        self.combobox_title_bar.set_hexpand(True)
        self.combobox_title_bar.set_tooltip_text(_("System: title bar drawn by the window manager") + "\n" + _("GTK: default GTK header bar") + "\n" + _("Hidden: hides the title bar of the main window, keeping only the window buttons"))

        self.checkbox_hidden_games = Gtk.CheckButton(label=_("Hidden games"))
        self.checkbox_hidden_games.set_tooltip_text(_("Displays hidden games") + "\n" + _("Ctrl+H toggles hidden games"))

        self.checkbox_home = Gtk.CheckButton(label=_("Show Home in navigation"))
        self.checkbox_home.set_tooltip_text(_("An optional view of recent games, running sessions, and your launch queue"))
        self.checkbox_overview = Gtk.CheckButton(label=_("Overview"))
        self.checkbox_overview.set_tooltip_text(_("Displays a panel with the game title, categories, playtime, and last played date"))
        self.checkbox_overview.connect("toggled", self.on_checkbox_overview_toggled)

        self.checkbox_gamepad_navigation = Gtk.CheckButton(label=_("Gamepad navigation"))
        self.checkbox_gamepad_navigation.set_tooltip_text(_("Allows navigation through the application using a gamepad"))

        self.checkbox_wayland = Gtk.CheckButton(label=_("Wayland driver"))
        self.checkbox_wayland.set_tooltip_text(_("Runs games using the Wine Wayland driver"))

        self.checkbox_wow64 = Gtk.CheckButton(label="WOW64")
        self.checkbox_wow64.set_tooltip_text(_("Runs 32-bit games using the 64-bit driver"))

        self.button_winetricks_default = Gtk.Button(label="Winetricks")
        self.button_winetricks_default.connect("clicked", self.on_button_winetricks_default_clicked)
        self.button_winetricks_default.set_size_request(120, -1)

        self.button_winecfg_default = Gtk.Button(label="Winecfg")
        self.button_winecfg_default.connect("clicked", self.on_button_winecfg_default_clicked)
        self.button_winecfg_default.set_size_request(120, -1)

        self.button_run_default = Gtk.Button(label=_("Run"))
        self.button_run_default.set_size_request(120, -1)
        self.button_run_default.connect("clicked", self.on_button_run_default_clicked)
        self.button_run_default.set_tooltip_text(_("Run a file in the prefix"))

        create_mangohud_gamemode_checkboxes(self)
        self.checkbox_sdl = Gtk.CheckButton(label="SDL")
        self.checkbox_sdl.set_tooltip_text(_("May fix gamepad issues with some games"))
        self.checkbox_no_sleep = Gtk.CheckButton(label=_("No Sleep"))
        self.checkbox_no_sleep.set_tooltip_text(_("Prevents the system from suspending while gaming"))
        self.checkbox_discord_rpc = Gtk.CheckButton(label="Discord RPC")
        self.checkbox_discord_rpc.set_tooltip_text(_("Shows the running game as your Discord activity"))

        self.label_support = Gtk.Label(label=_("Support the Project"))
        self.label_support.set_halign(Gtk.Align.START)
        self.label_support.set_margin_end(10)

        button_kofi, button_paypal = make_donate_buttons()

        self.button_cancel = Gtk.Button(label=_("Cancel"))
        self.button_cancel.connect("clicked", lambda widget: self.response(Gtk.ResponseType.CANCEL))
        self.button_cancel.set_hexpand(True)

        self.button_ok = Gtk.Button(label=_("Ok"))
        self.button_ok.connect("clicked", lambda widget: self.response(Gtk.ResponseType.OK))
        self.button_ok.set_hexpand(True)
        self.button_ok.set_focus_on_click(False)

        button_backup = Gtk.Button(label=_("Backup"))
        button_backup.connect("clicked", self.on_button_backup_clicked)

        button_restore = Gtk.Button(label=_("Restore"))
        button_restore.connect("clicked", self.on_button_restore_clicked)

        self.button_clearlogs = Gtk.Button()
        self.update_button_label()
        self.button_clearlogs.connect("clicked", self.on_clear_logs_clicked)

        self.label_envar = Gtk.Label(label=_("Global Environment Variables"))
        self.label_envar.set_halign(Gtk.Align.START)

        self.liststore = Gtk.ListStore(str)
        self.liststore.append([""])

        treeview = Gtk.TreeView(model=self.liststore)
        treeview.add_css_class("envar-list")
        treeview.set_has_tooltip(True)
        treeview.connect("query-tooltip", on_treeview_query_tooltip, self.liststore)
        envar_key_controller = Gtk.EventControllerKey()
        envar_key_controller.connect("key-pressed", self.on_envar_key_press)
        treeview.add_controller(envar_key_controller)

        renderer = Gtk.CellRendererText()
        renderer.set_property("editable", True)
        renderer.set_property("ellipsize", 3)
        renderer.connect("edited", self.on_cell_edited, 0)
        self.commit_pending_envar_edit = track_cell_editing(renderer)

        column = Gtk.TreeViewColumn("", renderer, text=0)
        treeview.set_headers_visible(False)

        treeview.append_column(column)

        scrolled_window = Gtk.ScrolledWindow()
        scrolled_window.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled_window.set_min_content_height(130)
        scrolled_window.set_vexpand(True)
        scrolled_window.set_child(treeview)

        self.box = self.get_content_area()
        self.box.set_margin_start(0)
        self.box.set_margin_end(0)
        self.box.set_margin_top(0)
        self.box.set_margin_bottom(0)
        self.box.set_halign(Gtk.Align.CENTER)
        self.box.set_valign(Gtk.Align.CENTER)
        self.box.set_vexpand(True)
        self.box.set_hexpand(True)

        frame = Gtk.Frame()

        frame.set_margin_top(10)
        frame.set_margin_start(10)
        frame.set_margin_end(10)

        label_version = Gtk.Label()
        label_version.set_markup(
            '<a href="https://github.com/scriptotaku/larp-launcher/releases/tag/{0}">{1} {0}</a>'.format(VERSION, PRODUCT_NAME)
        )
        label_version.set_use_markup(True)
        label_version.set_halign(Gtk.Align.START)

        grid_page_general = Gtk.Grid()
        grid_page_general.set_column_homogeneous(True)
        grid_page_general.set_column_spacing(10)
        grid_page_interface = Gtk.Grid()
        grid_page_interface.set_column_homogeneous(True)
        grid_page_interface.set_column_spacing(10)

        box_general_col1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_general_col2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_general_col3 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        box_interface_col1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_interface_col2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_interface_col3 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        grid_language = build_grid()

        grid_prefix = build_grid()

        grid_runner = build_grid()

        grid_tools = build_grid()

        grid_logs = build_grid()

        grid_gpu = build_grid()

        grid_miscellaneous = build_grid()

        grid_envar = build_grid()

        grid_interface_mode = build_grid()

        grid_steamgriddb = build_grid(margin_top=False)

        grid_theme_colors = build_grid()

        grid_interface_checkboxes = build_grid()

        grid_support = build_grid(column_homogeneous=True)
        grid_support.set_vexpand(True)
        grid_support.set_valign(Gtk.Align.END)

        grid_backup = build_grid(column_homogeneous=True)
        grid_backup.set_vexpand(True)
        grid_backup.set_valign(Gtk.Align.END)

        self.grid_big_interface = build_grid(margin_top=False)

        grid_language.attach(self.label_language, 0, 0, 1, 1)
        grid_language.attach(self.combobox_language, 0, 1, 1, 1)
        self.combobox_language.set_hexpand(True)

        grid_prefix.attach(self.label_default_prefix, 0, 0, 1, 1)
        grid_prefix.attach(self.entry_default_prefix, 0, 1, 3, 1)
        self.entry_default_prefix.set_hexpand(True)
        grid_prefix.attach(self.button_search_prefix, 3, 1, 1, 1)

        grid_runner.attach(self.label_runner, 0, 6, 1, 1)
        grid_runner.attach(self.combobox_runner, 0, 7, 1, 1)
        grid_runner.attach(self.button_proton_manager, 0, 8, 1, 1)

        self.combobox_runner.set_hexpand(True)
        self.button_proton_manager.set_hexpand(True)

        grid_tools.attach(self.checkbox_mangohud, 0, 0, 1, 1)
        self.checkbox_mangohud.set_hexpand(True)
        grid_tools.attach(self.checkbox_gamemode, 0, 1, 1, 1)
        grid_tools.attach(self.checkbox_discord_rpc, 0, 2, 1, 1)
        grid_tools.attach(self.checkbox_no_sleep, 0, 3, 1, 1)
        grid_tools.attach(self.checkbox_sdl, 0, 4, 1, 1)
        grid_tools.attach(self.checkbox_wayland, 2, 0, 1, 1)
        grid_tools.attach(self.checkbox_wow64, 2, 1, 1, 1)
        grid_tools.attach(self.button_winetricks_default, 2, 2, 1, 1)
        grid_tools.attach(self.button_winecfg_default, 2, 3, 1, 1)
        grid_tools.attach(self.button_run_default, 2, 4, 1, 1)

        grid_logs.attach(self.button_clearlogs, 0, 0, 1, 1)
        self.button_clearlogs.set_hexpand(True)

        grid_miscellaneous.attach(self.label_miscellaneous, 0, 0, 1, 1)
        grid_miscellaneous.attach(self.checkbox_splash_window, 0, 1, 1, 1)
        grid_miscellaneous.attach(self.checkbox_automatic_updates, 0, 2, 1, 1)
        grid_miscellaneous.attach(self.checkbox_auto_close_on_launch, 0, 3, 1, 1)
        grid_miscellaneous.attach(self.checkbox_gamepad_navigation, 0, 4, 1, 1)
        grid_miscellaneous.attach(self.checkbox_autostart, 0, 5, 1, 1)
        grid_miscellaneous.attach(self.checkbox_system_tray, 0, 6, 1, 1)
        grid_miscellaneous.attach(self.checkbox_minimized_startup, 0, 7, 1, 1)
        grid_miscellaneous.attach(self.checkbox_mono_icon, 0, 8, 1, 1)
        grid_miscellaneous.attach(self.checkbox_auto_create_shortcuts, 0, 9, 1, 1)

        grid_gpu.attach(self.label_gpu, 0, 0, 1, 1)
        grid_gpu.attach(self.combobox_gpu, 0, 1, 1, 1)

        grid_interface_mode.attach(self.label_interface, 0, 0, 1, 1)
        grid_interface_mode.attach(self.combobox_interface, 0, 1, 1, 1)
        self.combobox_interface.set_hexpand(True)

        grid_theme_colors.attach(self.label_theme_engine, 0, 0, 2, 1)
        grid_theme_colors.attach(self.combobox_theme_engine, 0, 1, 2, 1)
        self.combobox_theme_engine.set_hexpand(True)

        grid_theme_colors.attach(self.label_theme, 0, 2, 2, 1)
        grid_theme_colors.attach(self.combobox_theme, 0, 3, 2, 1)
        self.combobox_theme.set_hexpand(True)
        grid_theme_colors.attach(self.label_accent, 0, 4, 2, 1)
        grid_theme_colors.attach(self.box_accent, 0, 5, 2, 1)
        self.combobox_accent.set_hexpand(True)

        grid_theme_colors.attach(self.label_widget_color, 0, 6, 2, 1)
        grid_theme_colors.attach(self.combobox_widget_color, 0, 7, 2, 1)
        self.combobox_widget_color.set_hexpand(True)

        grid_theme_colors.attach(self.label_background, 0, 8, 2, 1)
        grid_theme_colors.attach(self.box_background, 0, 9, 2, 1)
        self.combobox_background.set_hexpand(True)

        grid_theme_colors.attach(self.label_overview_color, 0, 10, 2, 1)
        grid_theme_colors.attach(self.box_overview_color, 0, 11, 2, 1)
        self.combobox_overview_color.set_hexpand(True)

        grid_interface_checkboxes.attach(self.label_title_bar, 0, 0, 1, 1)
        grid_interface_checkboxes.attach(self.combobox_title_bar, 0, 1, 1, 1)
        grid_interface_checkboxes.attach(self.label_display, 0, 2, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_labels, 0, 3, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_zoom, 0, 4, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_sort, 0, 5, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_categories, 0, 6, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_banner, 0, 7, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_overview, 0, 8, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_hidden_games, 0, 9, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_auto_hide, 0, 10, 1, 1)
        grid_interface_checkboxes.attach(self.checkbox_home, 0, 11, 1, 1)

        grid_envar.attach(self.label_envar, 0, 0, 1, 1)
        grid_envar.attach(scrolled_window, 0, 1, 1, 1)
        scrolled_window.set_hexpand(True)

        grid_backup.attach(label_version, 0, 0, 2, 1)
        grid_backup.attach(button_backup, 0, 1, 1, 1)
        grid_backup.attach(button_restore, 1, 1, 1, 1)

        grid_steamgriddb.attach(self.checkbox_steamgriddb, 0, 0, 2, 1)
        grid_steamgriddb.attach(self.entry_steamgriddb_key, 0, 1, 1, 1)
        grid_steamgriddb.attach(self.button_steamgriddb_key, 1, 1, 1, 1)
        self.entry_steamgriddb_key.set_hexpand(True)

        self.grid_big_interface.attach(self.label_startup_window_size, 0, 0, 2, 1)
        self.grid_big_interface.attach(self.combobox_startup_window_size, 0, 1, 2, 1)
        self.combobox_startup_window_size.set_hexpand(True)
        self.grid_big_interface.attach(self.label_grid_position, 0, 2, 2, 1)
        self.grid_big_interface.attach(self.combobox_grid_position, 0, 3, 2, 1)
        self.combobox_grid_position.set_hexpand(True)
        self.grid_big_interface.attach(self.label_grid_orientation, 0, 4, 2, 1)
        self.grid_big_interface.attach(self.combobox_grid_orientation, 0, 5, 2, 1)
        self.combobox_grid_orientation.set_hexpand(True)
        self.grid_big_interface.attach(self.checkbox_grid_max_children, 0, 6, 2, 1)
        self.grid_big_interface.attach(self.entry_grid_max_children, 0, 7, 2, 1)

        grid_support.attach(self.label_support, 0, 0, 2, 1)
        grid_support.attach(button_kofi, 0, 1, 1, 1)
        grid_support.attach(button_paypal, 1, 1, 1, 1)

        # Reuse the existing controls and persistence handlers in a focused
        # preferences layout. Each destination has one readable scrolling column.
        def section(title, description, *widgets):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            card.add_css_class("preferences-section")
            heading = Gtk.Label(label=title, xalign=0)
            heading.add_css_class("preferences-section-title")
            card.append(heading)
            if description:
                subtitle = Gtk.Label(label=description, xalign=0, wrap=True)
                subtitle.add_css_class("preferences-description")
                card.append(subtitle)
            for widget in widgets:
                parent_widget = widget.get_parent()
                if parent_widget:
                    parent_widget.remove(widget)
                widget.set_vexpand(False)
                widget.set_valign(Gtk.Align.START)
                widget.set_hexpand(True)
                for edge in ("top", "bottom", "start", "end"):
                    getattr(widget, "set_margin_" + edge)(0)
                card.append(widget)
            return card

        self.box.set_halign(Gtk.Align.FILL)
        self.box.set_valign(Gtk.Align.FILL)
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        header.add_css_class("preferences-header")
        heading = Gtk.Label(label=_("Settings"), xalign=0)
        heading.add_css_class("dialog-title")
        header.append(heading)
        caption = Gtk.Label(label=_("Make the launcher your own."), xalign=0)
        caption.add_css_class("preferences-description")
        header.append(caption)
        self.box.append(header)
        embedded = isinstance(self, SettingsPage)
        workspace = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if embedded else Gtk.Orientation.HORIZONTAL)
        workspace.set_vexpand(True)
        if embedded:
            navigation = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            navigation.set_halign(Gtk.Align.START)
            navigation.set_valign(Gtk.Align.START)
        else:
            navigation = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            navigation.set_hexpand(False)
            navigation.set_size_request(175, -1)
        navigation.add_css_class("preferences-navigation")
        workspace.append(navigation)
        self.view_stack = Gtk.Stack()
        self.view_stack.set_vhomogeneous(False)
        self.view_stack.set_hhomogeneous(False)
        self.view_stack.set_hexpand(True)
        self.view_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.view_stack.set_transition_duration(120)
        def preference_row(label, description, control):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
            row.add_css_class("preference-row")
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            text.append(Gtk.Label(label=label, xalign=0, wrap=True))
            if description:
                detail = Gtk.Label(label=description, xalign=0, wrap=True)
                detail.add_css_class("preferences-description")
                text.append(detail)
            row.append(text)
            control.set_halign(Gtk.Align.END)
            control.set_valign(Gtk.Align.CENTER)
            control.set_hexpand(False)
            control.update_property([Gtk.AccessibleProperty.LABEL], [label])
            row.append(control)
            return row

        self.preference_switches = {}
        def toggle_row(checkbox, title, description):
            grid_miscellaneous.remove(checkbox)
            switch = Gtk.Switch()
            self.preference_switches[checkbox] = switch
            checkbox.bind_property("active", switch, "active", GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
            checkbox.bind_property("sensitive", switch, "sensitive", GObject.BindingFlags.SYNC_CREATE)
            checkbox.connect("toggled", self.mark_modified)
            return preference_row(title, description, switch)

        startup_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        desktop_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        update_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for container, control, title, description in (
            (startup_rows, self.checkbox_autostart, _("Launch at startup"), _("Open Larp when you sign in.")),
            (startup_rows, self.checkbox_minimized_startup, _("Start minimized"), _("Start in the system tray.")),
            (startup_rows, self.checkbox_splash_window, _("Show launch progress"), _("Show component status when launching a game.")),
            (startup_rows, self.checkbox_auto_close_on_launch, _("Close after launching"), _("Close the launcher when a game starts.")),
            (desktop_rows, self.checkbox_system_tray, _("System tray icon"), _("Show Larp in the system tray.")),
            (desktop_rows, self.checkbox_mono_icon, _("Monochrome tray icon"), _("Use a monochrome icon in the system tray.")),
            (desktop_rows, self.checkbox_gamepad_navigation, _("Gamepad navigation"), _("Navigate the launcher using a gamepad.")),
            (desktop_rows, self.checkbox_auto_create_shortcuts, _("Automatic shortcuts"), _("Create shortcuts for software installed through the file manager.")),
            (update_rows, self.checkbox_automatic_updates, _("Automatic component updates"), _("Update required components when launching a game.")),
        ):
            container.append(toggle_row(control, title, description))
        grid_language.remove(self.combobox_language)
        self.combobox_language.set_size_request(200, -1)
        language_row = preference_row(_("Language"), _("Application display language."), self.combobox_language)

        for combo in (self.combobox_runner, self.combobox_gpu, self.combobox_interface,
                      self.combobox_theme_engine, self.combobox_theme, self.combobox_accent,
                      self.combobox_widget_color, self.combobox_background, self.combobox_overview_color,
                      self.combobox_title_bar, self.combobox_startup_window_size):
            combo.set_hexpand(False)
            combo.set_halign(Gtk.Align.START)
            combo.set_size_request(220, -1)
        self.button_proton_manager.set_hexpand(False)
        self.button_proton_manager.set_halign(Gtk.Align.START)
        self.button_clearlogs.set_hexpand(False)
        self.button_clearlogs.set_halign(Gtk.Align.START)
        def move_preference_row(label_widget, control, title, description=""):
            for widget in (label_widget, control):
                if widget.get_parent():
                    widget.get_parent().remove(widget)
            row = preference_row(title, description, control)
            label_widget.bind_property("visible", row, "visible", GObject.BindingFlags.SYNC_CREATE)
            return row

        theme_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for label_widget, control, title in (
            (self.label_theme_engine, self.combobox_theme_engine, _("Theme")),
            (self.label_theme, self.combobox_theme, _("Color scheme")),
            (self.label_accent, self.box_accent, _("Accent color")),
            (self.label_widget_color, self.combobox_widget_color, _("Widget color")),
            (self.label_background, self.box_background, _("Library background")),
            (self.label_overview_color, self.box_overview_color, _("Overview color")),
        ):
            theme_rows.append(move_preference_row(label_widget, control, title))
        runner_row = move_preference_row(self.label_runner, self.combobox_runner,
                                         _("Default compatibility runner"),
                                         _("Used for new Windows games unless overridden."))
        self.button_search_prefix.set_child(Gtk.Image.new_from_icon_name("folder-open-symbolic"))
        self.button_search_prefix.set_tooltip_text(_("Choose the default prefix folder"))
        self.button_search_prefix.update_property([Gtk.AccessibleProperty.LABEL], [_ ("Choose the default prefix folder")])
        grid_support.set_column_homogeneous(False)
        grid_backup.set_column_homogeneous(False)
        grid_support.set_halign(Gtk.Align.START)
        grid_backup.set_halign(Gtk.Align.START)

        pages = (
            ("general", _("General"), "preferences-system-symbolic", (
                section(_("Startup"), "", startup_rows),
                section(_("Desktop integration"), "", desktop_rows),
                section(_("Updates"), "", update_rows),
                section(_("Language"), "", language_row),
            )),
            ("compatibility", _("Compatibility"), "applications-system-symbolic", (
                section(_("Runner & prefixes"), _("Defaults for new Windows games. Individual games can override these."), runner_row, grid_runner, grid_prefix),
                section(_("Runtime tools"), "", grid_tools, grid_gpu),
                section(_("Environment"), _("Variables applied when launching games."), grid_envar),
            )),
            ("interface", _("Appearance"), "applications-graphics-symbolic", (
                section(_("Theme & color"), _("Use Larp’s periwinkle accent, your desktop accent, or a custom color."), theme_rows),
                section(_("Library view"), "", grid_interface_mode, self.grid_big_interface),
                section(_("Window & display"), "", grid_interface_checkboxes),
            )),
            ("artwork", _("Artwork"), "image-x-generic-symbolic", (
                section(_("Game artwork"), _("Connect SteamGridDB to discover covers and banners."), grid_steamgriddb),
            )),
            ("data", _("Data & backups"), "drive-harddisk-symbolic", (
                section(_("Backups"), _("Keep a copy of your library and launcher configuration."), grid_backup),
                section(_("Logs"), "", grid_logs),
                section(_("Support Larp"), "", grid_support),
            )),
        )
        # Library alignment and ordinary browsing controls now have one sensible
        # invariant. Hide legacy switches that no longer change that layout.
        for control in (self.label_grid_position, self.combobox_grid_position,
                        self.label_grid_orientation, self.combobox_grid_orientation,
                        self.checkbox_labels, self.checkbox_zoom, self.checkbox_sort,
                        self.checkbox_auto_hide):
            control.set_visible(False)
        self.label_miscellaneous.set_visible(False)
        self.tab_button_widgets = []
        self.tab_names = []
        for name, label, icon, sections in pages:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
            page.add_css_class("preferences-page")
            for card in sections:
                page.append(card)
            scroll = Gtk.ScrolledWindow(vexpand=True)
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_child(LeadingClamp(page, maximum=940))
            self.view_stack.add_titled(scroll, name, label)
            button = Gtk.ToggleButton()
            content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            if not embedded:
                content.append(Gtk.Image.new_from_icon_name(icon))
            content.append(Gtk.Label(label=label, xalign=0))
            button.set_child(content)
            button.add_css_class("preferences-nav-item")
            if self.tab_button_widgets:
                button.set_group(self.tab_button_widgets[0])
            else:
                button.set_active(True)
            button.connect("toggled", lambda btn, n=name: self.view_stack.set_visible_child_name(n) if btn.get_active() else None)
            navigation.append(button)
            self.tab_button_widgets.append(button)
            self.tab_names.append(name)
        workspace.append(self.view_stack)
        self.box.append(workspace)
        self.button_ok.set_label(_("Save changes"))
        self.button_ok.add_css_class("suggested-action")
        self.button_cancel.set_hexpand(False)
        self.button_ok.set_hexpand(False)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.settings_footer = footer
        footer.add_css_class("dialog-footer")
        spacer = Gtk.Box(hexpand=True)
        self.feedback = Gtk.Label(xalign=0, hexpand=True)
        self.feedback.add_css_class("preferences-description")
        footer.append(self.feedback)
        footer.append(self.button_cancel)
        footer.append(self.button_ok)
        self.box.append(footer)

        self.populate_combobox_with_runners()
        self.populate_languages()
        self.load_config()

        self.on_combobox_interface_changed(self.combobox_interface)

        for checkbox in (self.checkbox_labels, self.checkbox_zoom, self.checkbox_auto_hide, self.checkbox_banner,
                         self.checkbox_gamepad_navigation, self.checkbox_categories, self.checkbox_sort,
                         self.checkbox_overview, self.checkbox_grid_max_children, self.checkbox_hidden_games):
            checkbox.connect("toggled", self.on_interface_option_changed)
        for combobox in (self.combobox_grid_position, self.combobox_grid_orientation):
            combobox.connect("changed", self.on_interface_option_changed)
        self.entry_grid_max_children.connect("value-changed", self.on_interface_option_changed)

        disable_mangohud_gamemode_if_missing(self)
        self.track_modifications(self.box)
        for signal in ("row-changed", "row-inserted", "row-deleted"):
            self.liststore.connect(signal, self.mark_modified)
        for color_button in (self.color_button, self.background_color_button, self.overview_color_button):
            color_button.connect("color-set", self.mark_modified)
        self.modified = False
        self.button_ok.set_sensitive(False)
        if isinstance(self, SettingsPage):
            self.settings_footer.set_visible(False)

    def dialog_parent(self):
        return self if isinstance(self, Gtk.Window) else self.parent

    def on_envar_key_press(self, controller, keyval, keycode, state):
        if keyval == Gdk.KEY_Delete:
            widget = controller.get_widget()
            selection = widget.get_selection()
            model, treeiter = selection.get_selected()

            if not treeiter:
                return False

            path = model.get_path(treeiter)
            index = path.get_indices()[0]

            if index == len(model) - 1:
                return True

            model.remove(treeiter)
            return True

        return False

    def get_dir_size(self, path):
        total = 0
        for dirpath, _, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                if os.path.isfile(fp):
                    total += os.path.getsize(fp)
        for unit in ['B', 'KB', 'MB', 'GB']:
            if total < 1024.0:
                return f"{total:.1f} {unit}"
            total /= 1024.0
        return f"{total:.1f} TB"

    def update_button_label(self):
        if os.path.exists(LOGS_DIR):
            size = self.get_dir_size(LOGS_DIR)
            self.button_clearlogs.set_label(_("Clear Logs (%s)") % size)
            self.button_clearlogs.set_sensitive(True)
        else:
            self.button_clearlogs.set_label(_("Clear Logs"))
            self.button_clearlogs.set_sensitive(False)

    def on_clear_logs_clicked(self, button):
        if os.path.exists(LOGS_DIR):
            shutil.rmtree(LOGS_DIR)
        self.update_button_label()

    def on_cell_edited(self, widget, path, text, column_index):
        self.liststore[path][column_index] = text
        self.adjust_rows()

    def adjust_rows(self):
        filled_rows = [row[0] for row in self.liststore if row[0].strip() != ""]
        self.liststore.clear()

        for value in filled_rows:
            self.liststore.append([value])

        self.liststore.append([""])

    def populate_languages(self):
        self.combobox_language.remove_all()

        available_langs = [("English", "en_US")]

        if os.path.isdir(LOCALE_DIR):
            completions = get_translation_completions(LOCALE_DIR, "faugus-launcher")
            for lang, completion in completions.items():
                if lang == "en_US" or completion < MIN_TRANSLATION_PERCENT:
                    continue
                lang_name = self.LANG_NAMES.get(lang, lang)
                available_langs.append((lang_name, lang))

        available_langs.sort(key=lambda x: x[0])

        for lang_name, lang_code in available_langs:
            self.combobox_language.append(lang_code, lang_name)

        self.combobox_language.set_active(0)

    def on_combobox_interface_changed(self, combobox):
        active_id = combobox.get_active_id()

        # View changes are safe to apply while the settings window is open.
        # Rebuilding the central widget tree keeps the existing application
        # surface alive and avoids the disruptive old process restart.
        if active_id and active_id != self.parent.interface_mode:
            self.parent.apply_interface_options(interface_mode=active_id)

        covers_or_carrousel = active_id in ("Covers", "Carrousel")
        covers_carrousel_tip = _("Covers or Carrousel mode")

        labels_zoom_tips = {
            self.checkbox_labels: _("Displays the game title below the cover"),
            self.checkbox_zoom: _("Displays a zoom slider to adjust the size of games"),
        }
        for checkbox in (self.checkbox_labels, self.checkbox_zoom):
            checkbox.set_sensitive(covers_or_carrousel)
            checkbox.set_tooltip_text(
                labels_zoom_tips[checkbox] if covers_or_carrousel else covers_carrousel_tip
            )

        self._refresh_banner_checkbox_sensitivity()

        covers_carrousel_or_grid = active_id in ("Covers", "Carrousel", "Grid")
        covers_carrousel_grid_tip = _("Grid, Covers or Carrousel mode")
        self.label_grid_position.set_sensitive(covers_carrousel_or_grid)
        self.combobox_grid_position.set_sensitive(covers_carrousel_or_grid)
        self.combobox_grid_position.set_tooltip_text(
            _("Sets how games are positioned on the screen") if covers_carrousel_or_grid else covers_carrousel_grid_tip
        )

        self.checkbox_overview.set_sensitive(covers_carrousel_or_grid)
        self.checkbox_overview.set_tooltip_text(
            _("Displays a panel with the game title, categories, playtime, and last played date")
            if covers_carrousel_or_grid else covers_carrousel_grid_tip
        )

        grid_or_covers = active_id in ("Grid", "Covers")
        grid_covers_tip = _("Grid or Covers mode")
        self.label_grid_orientation.set_sensitive(grid_or_covers)
        self.combobox_grid_orientation.set_sensitive(grid_or_covers)
        self.combobox_grid_orientation.set_tooltip_text(
            _("Sets how games are scrolled through") if grid_or_covers else grid_covers_tip
        )

        self.checkbox_grid_max_children.set_sensitive(grid_or_covers)
        self.entry_grid_max_children.set_sensitive(grid_or_covers and self.checkbox_grid_max_children.get_active())
        self.checkbox_grid_max_children.set_tooltip_text(None if grid_or_covers else grid_covers_tip)

        # Window state applies to every interface, including List mode.  List
        # used to disable this control because it forced a small fixed window.
        self.label_startup_window_size.set_sensitive(True)
        self.combobox_startup_window_size.set_sensitive(True)
        self.combobox_startup_window_size.set_tooltip_text(
            _("Alt+Enter toggles fullscreen")
        )

    def on_checkbox_steamgriddb_toggled(self, checkbox):
        self.entry_steamgriddb_key.set_sensitive(checkbox.get_active())
        self._refresh_banner_checkbox_sensitivity()

    def on_button_steamgriddb_key_clicked(self, widget):
        open_uri(widget, "https://www.steamgriddb.com/profile/preferences/api")

    def _refresh_banner_checkbox_sensitivity(self):
        covers_or_carrousel = self.combobox_interface.get_active_id() in ("Covers", "Carrousel")
        enabled = covers_or_carrousel and self.checkbox_steamgriddb.get_active()
        self.checkbox_banner.set_sensitive(enabled)
        self.checkbox_banner.set_tooltip_text(
            _("Displays a banner for the currently selected game") if enabled
            else _("Covers or Carrousel mode with SteamGridDB")
        )

    def create_color_picker(self, combobox, on_changed):
        button = Gtk.ColorButton()
        button.connect("color-set", on_changed)
        button.get_first_child().connect_after("clicked", self.on_color_button_clicked)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.append(combobox)
        box.append(button)
        return button, box

    def set_button_color(self, button, color):
        rgba = Gdk.RGBA()
        rgba.parse(color)
        button.set_rgba(rgba)

    def on_color_button_clicked(self, button):
        for window in Gtk.Window.get_toplevels():
            if isinstance(window, Gtk.ColorChooserDialog):
                window.get_content_area().get_first_child().set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)

    def on_theme_accent_changed(self, widget):
        self.color_button.set_sensitive(self.combobox_accent.get_active_id() == "custom")
        self.color_button.set_visible(self.combobox_accent.get_active_id() == "custom")

        self.interface_theme = self.combobox_theme.get_active_id() or "system"
        if self.combobox_accent.get_active_id() == "custom":
            self.accent_color = self.color_button.get_rgba().to_string()
        elif self.combobox_accent.get_active_id() == "launcher":
            self.accent_color = "rgb(145, 145, 247)"
        else:
            self.accent_color = "system"

        apply_interface_customization(self.interface_theme, self.accent_color, self.parent.theme_engine)

        self.parent.interface_theme = self.interface_theme
        self.parent.accent_color = self.accent_color

        self.parent.apply_workspace_theme()
        self.parent.update_placeholder_accent_css()
        self.parent.update_widget_color_css()
        self.parent.refresh_placeholder_covers()
        self.parent.apply_overview_panel_width()
        if self.parent.background_mode in ("accent", "custom"):
            self.parent.update_accent_background_css()
        self.parent.apply_background_update_now()

    def on_background_changed(self, widget):
        new_mode = self.combobox_background.get_active_id()
        self.background_color_button.set_sensitive(new_mode == "custom")
        self.background_color_button.set_visible(new_mode == "custom")
        self.parent.background_color = self.background_color_button.get_rgba().to_string()
        self.parent.apply_background_mode_live(new_mode)

    def on_overview_color_changed(self, widget):
        self.parent.overview_color_mode = self.combobox_overview_color.get_active_id()
        self.overview_color_button.set_sensitive(self.parent.overview_color_mode == "custom")
        self.overview_color_button.set_visible(self.parent.overview_color_mode == "custom")
        self.parent.overview_color = self.overview_color_button.get_rgba().to_string()
        self.parent.apply_overview_panel_width()

    def get_interface_options(self):
        if self.checkbox_grid_max_children.get_active():
            max_children = int(self.entry_grid_max_children.get_value())
        else:
            max_children = 20
        return {
            "interface_mode": self.combobox_interface.get_active_id(),
            "labels_enabled": self.checkbox_labels.get_active(),
            "zoom_enabled": self.checkbox_zoom.get_active(),
            "auto_hide_enabled": self.checkbox_auto_hide.get_active(),
            "banner_enabled": self.checkbox_banner.get_active(),
            "gamepad_navigation": self.checkbox_gamepad_navigation.get_active(),
            "categories_enabled": self.checkbox_categories.get_active(),
            "sort_enabled": self.checkbox_sort.get_active(),
            "overview_enabled": self.checkbox_overview.get_active(),
            "show_hidden": self.checkbox_hidden_games.get_active(),
            "grid_position": self.combobox_grid_position.get_active_id(),
            "grid_orientation": self.combobox_grid_orientation.get_active_id(),
            "grid_max_children_per_line": max_children,
        }

    def on_interface_option_changed(self, widget):
        self.parent.apply_interface_options(**self.get_interface_options())

    def on_widget_color_changed(self, widget):
        self.parent.widget_color_mode = self.combobox_widget_color.get_active_id()
        self.parent.update_widget_color_css()

    def on_checkbox_overview_toggled(self, widget):
        enabled = widget.get_active()
        self.label_overview_color.set_sensitive(enabled)
        self.box_overview_color.set_sensitive(enabled)

    def on_theme_engine_changed(self, widget):
        self.theme_engine = self.combobox_theme_engine.get_active_id()
        is_adwaita = self.theme_engine == "adwaita"
        adwaita_tip = None if is_adwaita else _("Adwaita theme")
        self.label_theme.set_sensitive(is_adwaita)
        self.combobox_theme.set_sensitive(is_adwaita)
        self.combobox_theme.set_tooltip_text(adwaita_tip)
        self.label_accent.set_sensitive(is_adwaita)
        self.box_accent.set_sensitive(is_adwaita)
        self.box_accent.set_tooltip_text(adwaita_tip)

    def on_checkbox_system_tray_toggled(self, widget):
        active = widget.get_active()
        self.checkbox_minimized_startup.set_sensitive(active)
        self.checkbox_mono_icon.set_sensitive(active)

    def populate_combobox_with_runners(self):
        populate_combobox_with_runners(self.combobox_runner)

    def update_config_file(self):
        config = ConfigManager()
        for key, attr, _default in self.CHECKBOX_SETTINGS:
            config.set_value(key, getattr(self, attr).get_active())
        config.set_value("language", self.combobox_language.get_active_id())
        config.set_value("default-prefix", self.entry_default_prefix.get_text())
        config.set_value("default-runner", self.get_default_runner())
        config.set_value("gpu", self.combobox_gpu.get_active_id())
        config.set_value("interface-mode", self.combobox_interface.get_active_id())
        config.set_value("background-mode", self.combobox_background.get_active_id())
        config.set_value("overview-color-mode", self.combobox_overview_color.get_active_id())
        config.set_value("widget-color-mode", self.combobox_widget_color.get_active_id())
        config.set_value("background-color", self.background_color_button.get_rgba().to_string())
        config.set_value("overview-color", self.overview_color_button.get_rgba().to_string())
        config.set_value("grid-position", self.combobox_grid_position.get_active_id())
        config.set_value("grid-orientation", self.combobox_grid_orientation.get_active_id())
        config.set_value("grid-max-children-per-line", int(self.entry_grid_max_children.get_value()))
        config.set_value("steamgriddb-api-key", self.entry_steamgriddb_key.get_text().strip())
        config.set_value("startup-window-size", self.combobox_startup_window_size.get_active_id())
        config.set_value("interface-theme", self.interface_theme)
        config.set_value("accent-mode", self.combobox_accent.get_active_id())
        config.set_value("accent-color", self.color_button.get_rgba().to_string())
        config.set_value("theme-engine", self.combobox_theme_engine.get_active_id())
        title_bar = self.combobox_title_bar.get_active_id()
        config.set_value("header-bar", title_bar == "gtk")
        config.set_value("hide-title-bar", title_bar == "hidden")
        config.save_config()
        self.parent.home_button.set_visible(self.checkbox_home.get_active())
        if not self.checkbox_home.get_active() and self.parent.workspace_stack.get_visible_child_name() == "home":
            self.parent.show_library()

        self.set_sensitive(False)

    def get_default_runner(self):
        return self.combobox_runner.get_active_id()

    def update_envar_file(self):
        values = [row[0] for row in self.liststore if row[0].strip() != ""]
        update_json_file(ENVAR_DIR, list, lambda current: replace_list_if_unchanged(current, self._envar_snapshot, values, "Environment variables"))
        self._envar_snapshot = values

    def on_button_proton_manager_clicked(self, widget):
        if isinstance(self, SettingsPage):
            self.parent.show_runner_manager()
            return
        current_runner = self.combobox_runner.get_active_id()

        from faugus.proton_manager import ProtonDownloader
        dialog = ProtonDownloader()
        dialog.set_transient_for(self.dialog_parent())

        def on_response(dialog, response_id):
            dialog.closed_event.set()
            destroy_and_release(dialog)

            self.combobox_runner.remove_all()
            self.populate_combobox_with_runners()

            if current_runner:
                self.combobox_runner.set_active_id(current_runner)

        dialog.connect("response", on_response)
        dialog.present()

    def mark_modified(self, *_):
        if getattr(self, "_suppress_modified", False):
            return
        self.modified = True
        if hasattr(self, "feedback"):
            self.button_ok.set_sensitive(True)
            self.settings_footer.set_visible(True)
            self.feedback.set_text("")

    def track_modifications(self, container):
        for child in widget_children(container):
            if isinstance(child, Gtk.SpinButton):
                child.connect("value-changed", self.mark_modified)
            elif isinstance(child, (Gtk.Entry, IdComboBox)):
                child.connect("changed", self.mark_modified)
            elif isinstance(child, Gtk.CheckButton):
                child.connect("toggled", self.mark_modified)
            elif isinstance(child, Gtk.Range):
                child.connect("value-changed", self.mark_modified)
            elif isinstance(child, Gtk.TreeView):
                child.get_selection().connect("changed", self.mark_modified)
            else:
                self.track_modifications(child)

    def check_modified(self, callback=None):
        if not self.modified:
            if callback:
                callback()
            return

        def on_proceed(proceed):
            if proceed:
                if self.entry_default_prefix.get_text() == "":
                    mark_invalid_widget(self.entry_default_prefix)
                    return
                apply_interface_customization(self.interface_theme, self.accent_color, self.parent.theme_engine)
                try:
                    self.update_envar_file()
                    self.update_config_file()
                except (OSError, ValueError, TypeError) as error:
                    show_message_dialog(_("Could not save settings"), str(error), parent=self.dialog_parent())
                    return
                self.parent.manage_autostart_file(self.checkbox_autostart.get_active(), self.checkbox_minimized_startup.get_active())
                if self.parent.apply_tray_settings(self.checkbox_system_tray.get_active(), self.checkbox_mono_icon.get_active()):
                    return
            else:
                self.load_config()

            self.modified = False
            if callback:
                callback()

        self.show_warning_dialog_settings(self.parent, _("Do you want to save the changes?"), True, on_proceed)

    def on_button_winetricks_default_clicked(self, widget):
        def proceed():
            self.set_sensitive(False)

            default_runner = self.get_default_runner()
            command_parts = []

            command_parts.append("GAMEID=winetricks-gui")
            command_parts.append("STORE=none")
            if default_runner:
                command_parts.append(f"PROTONPATH='{resolve_protonpath(default_runner)}'")

            command_parts.append(f"'{UMU_RUN}'")
            command_parts.append("''")
            command = ' '.join(command_parts)

            def run_command():
                process = subprocess.Popen([sys.executable, "-m", "faugus.runner", command, "winetricks"], env=subprocess_env())
                process.wait()
                GLib.idle_add(self.set_sensitive, True)

            run_in_background(run_command)

        self.check_modified(proceed)

    def on_button_winecfg_default_clicked(self, widget):
        def proceed():
            self.set_sensitive(False)

            default_runner = self.get_default_runner()
            command_parts = []

            if default_runner:
                command_parts.append(f"PROTONPATH='{resolve_protonpath(default_runner)}'")

            command_parts.append(f"'{UMU_RUN}'")
            command_parts.append("'winecfg'")
            command = ' '.join(command_parts)

            def run_command():
                process = subprocess.Popen([sys.executable, "-m", "faugus.runner", command], env=subprocess_env())
                process.wait()
                GLib.idle_add(self.set_sensitive, True)

            run_in_background(run_command)

        self.check_modified(proceed)

    def on_button_run_default_clicked(self, widget):
        def proceed():
            default_runner = self.get_default_runner()

            filechooser = new_file_chooser(
                self.dialog_parent(),
                _("Select a file to run in the prefix"),
                Gtk.FileChooserAction.OPEN,
            )
            set_file_chooser_start_folder(filechooser, "run_in_prefix")

            add_windows_file_filters(filechooser)

            def on_response(dialog_fc, response):
                if response == Gtk.ResponseType.ACCEPT:
                    file_run = dialog_fc.get_file().get_path()
                    game_directory = os.path.dirname(file_run)
                    cwd = game_directory if game_directory and os.path.isdir(game_directory) else None
                    escaped_file_run = file_run.replace("'", "'\\''")
                    command_parts = []

                    if default_runner:
                        command_parts.append(f"PROTONPATH='{resolve_protonpath(default_runner)}'")
                    if escaped_file_run.endswith(".reg"):
                        command_parts.append(f"'{UMU_RUN}' regedit '{escaped_file_run}'")
                    else:
                        command_parts.append(f"'{UMU_RUN}' '{escaped_file_run}'")

                    command = ' '.join(command_parts)
                    cmd = (sys.executable, "-m", "faugus.runner", command)

                    def run_command():
                        process = subprocess.Popen(cmd, cwd=cwd, env=subprocess_env())
                        process.wait()

                    run_in_background(run_command)
                else:
                    self.set_sensitive(True)

                destroy_and_release(dialog_fc)

            filechooser.connect("response", on_response)
            filechooser.present()

        self.check_modified(proceed)

    def on_button_backup_clicked(self, widget):
        if isinstance(self, SettingsPage):
            self.parent.show_backup_page()
            return
        def proceed():
            from faugus.backup import BackupWindow

            backup_win = BackupWindow(self.dialog_parent())
            backup_win.present()

        self.check_modified(proceed)

    def on_button_restore_clicked(self, widget):
        if isinstance(self, SettingsPage) and self.parent.workspace_stack.get_child_by_name("restore") is not None:
            self.parent.show_restore_page()
            return
        filechooser = new_file_chooser(
            self.dialog_parent(),
            _("Select a backup file to restore"),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, "restore_backup")

        zip_filter = Gtk.FileFilter()
        zip_filter.set_name(_(f"{PRODUCT_NAME} backup files"))
        zip_filter.add_pattern("*.tar")
        zip_filter.add_pattern("*.zip")
        filechooser.add_filter(zip_filter)
        filechooser.set_filter(zip_filter)

        def on_fc_response(dialog_fc, response):
            if response != Gtk.ResponseType.ACCEPT:
                destroy_and_release(dialog_fc)
                return

            zip_file = dialog_fc.get_file().get_path()
            destroy_and_release(dialog_fc)

            if not os.path.isfile(zip_file):
                self.show_warning_dialog_settings(
                    self, _(f"This is not a valid {PRODUCT_NAME} backup file."), False, lambda ok: None)
                return

            from faugus.backup import RestoreWindow, restore_legacy_flat
            from faugus.backup_archive import extract_backup_archive
            from faugus.backup_daemon import validate_restore_manifest
            import tempfile

            def on_restore_response(dialog, response_id):
                if response_id == Gtk.ResponseType.OK:
                    global faugus_backup
                    faugus_backup = True
                    self.response(Gtk.ResponseType.OK)
                dialog.discard()

            if isinstance(self, SettingsPage):
                restore_dialog = self.parent.show_restore_page(on_restore_response)
            else:
                restore_dialog = RestoreWindow(self.dialog_parent())
                restore_dialog.connect("response", on_restore_response)
                restore_dialog.present()

            try:
                os.makedirs(FAUGUS_TEMP, exist_ok=True)
                temp_dir = tempfile.mkdtemp(prefix="temp-restore-", dir=FAUGUS_TEMP)
            except OSError:
                restore_dialog.discard()
                self.show_warning_dialog_settings(
                    self, _("Could not create a temporary folder for this backup."), False, lambda ok: None)
                return
            restore_dialog.temp_dir = temp_dir
            cancel_event = threading.Event()
            restore_dialog.extract_cancel_event = cancel_event

            def extract_worker():
                error = None
                try:
                    extract_backup_archive(zip_file, temp_dir, cancelled=cancel_event.is_set)
                except Exception as e:
                    error = e
                GLib.idle_add(on_extracted, error)

            def on_extracted(error):
                if cancel_event.is_set() or restore_dialog.is_closed:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    return False
                restore_dialog.extract_cancel_event = None

                if error is not None:
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    restore_dialog.discard()
                    self.show_warning_dialog_settings(
                        self, _("This backup could not be opened safely. No files were restored."), False, lambda ok: None)
                    return False

                if not os.path.isfile(os.path.join(temp_dir, ".faugus_marker")):
                    shutil.rmtree(temp_dir, ignore_errors=True)
                    restore_dialog.discard()
                    self.show_warning_dialog_settings(
                        self, _(f"This is not a valid {PRODUCT_NAME} backup file."), False, lambda ok: None)
                    return False

                manifest_path = os.path.join(temp_dir, "manifest.json")

                if os.path.isfile(manifest_path):
                    manifest = load_json_file(manifest_path, default={})
                    if not validate_restore_manifest(manifest):
                        shutil.rmtree(temp_dir, ignore_errors=True)
                        restore_dialog.discard()
                        self.show_warning_dialog_settings(
                            self, _("This backup has an invalid manifest and cannot be restored."), False, lambda ok: None)
                        return False
                    restore_dialog.load_content(temp_dir, manifest)
                    return False

                restore_dialog.discard()

                def on_confirm(ok):
                    if not ok:
                        shutil.rmtree(temp_dir)
                        return

                    restore_legacy_flat(temp_dir)
                    shutil.rmtree(temp_dir)
                    global faugus_backup
                    faugus_backup = True
                    self.response(Gtk.ResponseType.OK)

                self.show_warning_dialog_settings(
                    self, _("Are you sure you want to overwrite the settings?"), True, on_confirm)
                return False

            run_in_background(extract_worker)

        filechooser.connect("response", on_fc_response)
        filechooser.present()

    def show_warning_dialog_settings(self, parent, title, buttons, callback):
        if parent is self:
            parent = self.dialog_parent()
        show_message_dialog(
            title,
            parent=parent,
            confirm_label=_("Yes") if buttons else _("Ok"),
            cancel_label=_("No") if buttons else None,
            callback=callback,
        )

    def on_button_search_prefix_clicked(self, widget):
        filechooser = new_file_chooser(
            self.dialog_parent(),
            _("Select a prefix location"),
            Gtk.FileChooserAction.SELECT_FOLDER,
        )
        entry_value = self.entry_default_prefix.get_text()
        preferred_path = expand_path(entry_value) if entry_value else None
        set_file_chooser_start_folder(filechooser, "settings_default_prefix", preferred_path)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                folder = dialog_fc.get_file().get_path()
                if folder:
                    self.entry_default_prefix.set_text(folder)
            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def load_config(self):
        cfg = ConfigManager()

        default_prefix = cfg.config.get('default-prefix', '').strip('"')
        default_runner = cfg.config.get('default-runner', '').strip('"')
        interface_mode = cfg.config.get('interface-mode', '').strip('"')
        background_mode = cfg.config.get('background-mode', 'default').strip('"')
        overview_color_mode = cfg.config.get('overview-color-mode', 'default').strip('"')
        widget_color_mode = cfg.config.get('widget-color-mode', 'default').strip('"')
        background_color = cfg.config.get('background-color', 'rgb(61,174,233)').strip('"')
        overview_color = cfg.config.get('overview-color', 'rgb(61,174,233)').strip('"')
        steamgriddb_api_key = cfg.config.get('steamgriddb-api-key', '').strip('"')
        language = cfg.config.get('language', '')
        startup_window_size = cfg.config.get('startup-window-size', '')
        grid_position = cfg.config.get('grid-position', 'Middle').strip('"')
        grid_orientation = cfg.config.get('grid-orientation', 'Vertical').strip('"')
        grid_max_children_per_line = int(cfg.config.get('grid-max-children-per-line', 20))
        self.interface_theme = cfg.config.get('interface-theme', 'system')
        self.accent_color = cfg.get_accent_color()
        accent_color = cfg.config.get('accent-color', 'rgb(61,174,233)')
        self.theme_engine = cfg.config.get('theme-engine', 'adwaita').strip('"')
        self.original_interface_theme = self.interface_theme
        self.original_accent_color = self.accent_color
        self.original_background_mode = background_mode
        self.original_overview_color_mode = overview_color_mode
        self.original_widget_color_mode = widget_color_mode
        self.original_background_color = background_color
        self.original_overview_color = overview_color
        self.original_theme_engine = self.theme_engine

        self.entry_default_prefix.set_text(default_prefix)

        if not self.combobox_runner.set_active_id(default_runner):
            self.combobox_runner.set_active(0)
        if not self.combobox_gpu.set_active_id(cfg.config.get('gpu', '').strip('"')):
            self.combobox_gpu.set_active(0)
        self.entry_steamgriddb_key.set_text(steamgriddb_api_key)
        self.combobox_interface.set_active_id(interface_mode)
        self.set_button_color(self.background_color_button, background_color)
        self.background_color_button.set_sensitive(background_mode == "custom")
        self.background_color_button.set_visible(background_mode == "custom")
        self.set_button_color(self.overview_color_button, overview_color)
        self.overview_color_button.set_sensitive(overview_color_mode == "custom")
        self.overview_color_button.set_visible(overview_color_mode == "custom")
        self.combobox_background.set_active_id(background_mode)
        self.combobox_overview_color.set_active_id(overview_color_mode)
        self.combobox_widget_color.set_active_id(widget_color_mode)
        self.combobox_grid_position.set_active_id(grid_position)
        self.combobox_grid_orientation.set_active_id(grid_orientation)
        self.entry_grid_max_children.set_value(grid_max_children_per_line)

        self.combobox_theme.handler_block(self._combobox_theme_handler)
        self.combobox_accent.handler_block(self._combobox_accent_handler)

        if not self.combobox_theme_engine.set_active_id(self.theme_engine):
            self.combobox_theme_engine.set_active_id("adwaita")
        self.on_theme_engine_changed(self.combobox_theme_engine)

        accent_mode = cfg.config.get("accent-mode", "launcher")
        is_custom_accent = accent_mode == "custom"
        self.set_button_color(self.color_button, accent_color)
        self.color_button.set_sensitive(is_custom_accent)
        self.color_button.set_visible(is_custom_accent)

        self.combobox_theme.set_active_id(self.interface_theme)
        self.combobox_accent.set_active_id(accent_mode)

        self.combobox_theme.handler_unblock(self._combobox_theme_handler)
        self.combobox_accent.handler_unblock(self._combobox_accent_handler)

        for key, attr, default in self.CHECKBOX_SETTINGS:
            getattr(self, attr).set_active(cfg.config.get(key, str(default)) == 'True')
        self.on_checkbox_steamgriddb_toggled(self.checkbox_steamgriddb)
        self.on_checkbox_overview_toggled(self.checkbox_overview)
        if cfg.config.get('header-bar', 'False') == 'True':
            self.combobox_title_bar.set_active_id("gtk")
        elif cfg.config.get('hide-title-bar', 'False') == 'True':
            self.combobox_title_bar.set_active_id("hidden")
        else:
            self.combobox_title_bar.set_active_id("system")
        self.combobox_startup_window_size.set_active_id(startup_window_size)

        index_language = 0
        for i, lang_code in enumerate(self.combobox_language.get_ids()):
            if lang_code == "en_US":
                index_language = i
                break

        if language != "":
            language_primary = language.split("_")[0].split("-")[0].lower()
            for i, lang_code in enumerate(self.combobox_language.get_ids()):
                if lang_code == language or (lang_code or "").lower() == language_primary:
                    index_language = i
                    break

        self.combobox_language.set_active(index_language)
        self.original_interface_options = self.get_interface_options()
        self.load_liststore_from_file(ENVAR_DIR)

    def load_liststore_from_file(self, filename=ENVAR_DIR):
        self.liststore.clear()

        stored = load_json_file(filename, default=[])
        if not all(isinstance(line, str) for line in stored):
            raise ValueError("Environment variables contain an invalid entry")
        self._envar_snapshot = stored[:]
        lines = [line.strip() for line in stored if line.strip()]

        for line in lines:
            self.liststore.append([line])

        self.liststore.append([""])



class Settings(SettingsContent, Gtk.Dialog):
    """Standalone compatibility entry point for settings."""
    def __init__(self, parent):
        super().__init__(title=_("Settings"), transient_for=parent)
        apply_titlebar_preference(self)
        hide_dialog_action_area(self)
        self.add_css_class("launcher-dialog")
        self.add_css_class("settings-window")
        self.set_modal(True)
        self.set_default_size(920, 720)
        self.set_resizable(True)
        self.build_settings(parent)


class SettingsPage(SettingsContent, Gtk.Box):
    """Settings as a persistent destination in the application shell."""
    def __init__(self, parent):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.add_css_class("settings-page")
        self.content_area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.append(self.content_area)
        self.build_settings(parent)

    def get_content_area(self):
        return self.content_area

    def response(self, response_id):
        result = self.parent.on_settings_dialog_response(self, response_id, self)
        if result and response_id != Gtk.ResponseType.OK:
            self.parent.show_library()
        return result

class Game:
    def __init__(
        self,
        gameid,
        title,
        path,
        prefix,
        launch_arguments,
        game_arguments,
        mangohud,
        gamemode,
        sdl_enabled,
        runner,
        addapp_enabled,
        addapp,
        addapp_bat,
        addapp_delay,
        addapp_first,
        cover,
        lossless_enabled,
        lossless_multiplier,
        lossless_flow,
        lossless_performance,
        lossless_hdr,
        lossless_present,
        playtime,
        hidden,
        no_sleep,
        category,
        icon,
        steamgriddb_id="",
        pre_launch="",
        post_launch="",
        steam_user="",
        disable_umu="",
        runtime="",
        last_played="",
        discord_rpc="",
        wayland="",
        wow64="",
        gpu="",
        source="",
        source_id="",
        source_fingerprint="",
        launch_uri="",
        imported_at="",
        favorite=False,
        tags=None,
        notes="",
        rating=0,
        performance_preset="",
        launch_profile="",
        save_paths=None,
        launch_targets=None,
        install_directory="",
    ):
        self.gameid = gameid
        self.title = title
        self.path = path
        self.launch_arguments = launch_arguments
        self.game_arguments = game_arguments
        self.mangohud = mangohud
        self.gamemode = gamemode
        self.discord_rpc = discord_rpc
        self.prefix = prefix
        self.sdl_enabled = sdl_enabled
        self.runner = runner
        self.addapp_enabled = addapp_enabled
        self.addapp = addapp
        self.addapp_bat = addapp_bat
        self.addapp_delay = addapp_delay
        self.addapp_first = addapp_first
        self.cover = cover
        self.lossless_enabled = lossless_enabled
        self.lossless_multiplier = lossless_multiplier
        self.lossless_flow = lossless_flow
        self.lossless_performance = lossless_performance
        self.lossless_hdr = lossless_hdr
        self.lossless_present = lossless_present
        self.playtime = playtime
        self.hidden = hidden
        self.no_sleep = no_sleep
        self.category = category
        self.icon = icon
        self.runtime = runtime
        self.steamgriddb_id = steamgriddb_id
        self.pre_launch = pre_launch
        self.post_launch = post_launch
        self.steam_user = steam_user
        self.disable_umu = disable_umu
        self.last_played = last_played
        self.wayland = wayland
        self.wow64 = wow64
        self.gpu = gpu
        self.source = source
        self.source_id = source_id
        self.source_fingerprint = source_fingerprint
        self.launch_uri = launch_uri
        self.install_directory = install_directory
        self.imported_at = imported_at
        self.favorite = favorite
        self.tags = list(tags or [])
        self.notes = notes
        try:
            self.rating = max(0, min(5, int(rating or 0)))
        except (TypeError, ValueError):
            self.rating = 0
        self.performance_preset = performance_preset
        self.launch_profile = launch_profile
        self.save_paths = list(save_paths or [])
        self.launch_targets = normalize_launch_targets(launch_targets)
        self.missing_executable = is_missing_executable(self)


class DuplicateDialog(Gtk.Dialog):
    def __init__(self, parent, title):
        super().__init__(title=_("Duplicate %s") % title, transient_for=parent)
        apply_titlebar_preference(self)
        hide_dialog_action_area(self)
        self.set_modal(True)
        self.set_resizable(False)

        label_title = Gtk.Label(label=_("Title"))
        label_title.set_halign(Gtk.Align.START)
        self.entry_title = Gtk.Entry()
        self.entry_title.set_has_tooltip(True)
        self.entry_title.set_hexpand(True)
        self.entry_title.connect("query-tooltip", on_entry_query_tooltip)

        button_cancel = Gtk.Button(label=_("Cancel"))
        button_cancel.connect("clicked", lambda widget: self.response(Gtk.ResponseType.CANCEL))
        button_cancel.set_hexpand(True)

        button_ok = Gtk.Button(label=_("Ok"))
        button_ok.connect("clicked", lambda widget: self.response(Gtk.ResponseType.OK))
        button_ok.set_hexpand(True)

        content_area = self.get_content_area()
        content_area.set_halign(Gtk.Align.FILL)
        content_area.set_valign(Gtk.Align.CENTER)
        content_area.set_vexpand(True)
        content_area.set_hexpand(True)

        box_top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box_top.set_hexpand(True)
        box_top.set_size_request(320, -1)
        box_top.set_margin_start(10)
        box_top.set_margin_end(10)
        box_top.set_margin_top(10)
        box_top.set_margin_bottom(20)

        box_bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box_bottom.set_homogeneous(True)
        box_bottom.set_hexpand(True)
        box_bottom.set_margin_start(10)
        box_bottom.set_margin_end(10)
        box_bottom.set_margin_bottom(10)

        box_top.append(label_title)
        box_top.append(self.entry_title)

        box_bottom.append(button_cancel)
        box_bottom.append(button_ok)

        content_area.append(box_top)
        content_area.append(box_bottom)

        self.present()


class DeleteDialog(Gtk.Dialog):
    def __init__(self, parent, title, prefix, runner):
        super().__init__(title=_("Delete %s") % title, transient_for=parent)
        apply_titlebar_preference(self)
        hide_dialog_action_area(self)
        self.set_modal(True)
        self.set_resizable(False)
        play_system_bell()

        label = Gtk.Label()
        label.set_label(_("Are you sure you want to delete %s?") % title)
        label.set_halign(Gtk.Align.CENTER)

        prefix_label = Gtk.Label()
        prefix_label.set_label(prefix)
        prefix_label.set_halign(Gtk.Align.CENTER)

        pfx_count = prefixes_count(prefix)
        if pfx_count > 0:
            warn_msg = _("WARNING: This prefix is used by %d other games.") % pfx_count
            if pfx_count == 1:
                warn_msg = _("WARNING: This prefix is used by 1 other game.")
            warn_label = Gtk.Label()
            warn_label.set_markup(f'<span color="red">{warn_msg}</span>')
            warn_label.set_use_markup(True)
            warn_label.set_halign(Gtk.Align.CENTER)

        button_no = Gtk.Button(label=_("No"))
        button_no.set_hexpand(True)
        button_no.connect("clicked", lambda x: self.response(Gtk.ResponseType.NO))

        button_yes = Gtk.Button(label=_("Yes"))
        button_yes.set_hexpand(True)
        button_yes.connect("clicked", lambda x: self.response(Gtk.ResponseType.YES))

        self.checkbox_remove_prefix = Gtk.CheckButton(label=_("Also remove the prefix:"))
        self.checkbox_remove_prefix.set_halign(Gtk.Align.CENTER)

        content_area = self.get_content_area()
        content_area.set_halign(Gtk.Align.CENTER)
        content_area.set_valign(Gtk.Align.CENTER)
        content_area.set_vexpand(True)
        content_area.set_hexpand(True)

        frame = Gtk.Frame()
        frame.set_margin_start(10)
        frame.set_margin_end(10)
        frame.set_margin_top(10)
        frame.set_margin_bottom(10)

        box_top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box_top.set_margin_start(20)
        box_top.set_margin_end(20)
        box_top.set_margin_top(20)
        box_top.set_margin_bottom(20)

        box_top.append(label)
        if os.path.basename(prefix) != "default" and runner != "Linux-Native" and runner != "Steam":
            box_top.append(self.checkbox_remove_prefix)
            box_top.append(prefix_label)
            if pfx_count > 0:
                box_top.append(warn_label)

        frame.set_child(box_top)

        content_area.append(frame)
        content_area.append(build_bottom_button_box(button_no, button_yes))

        self.present()


class GameEditorContent(HiDpiMixin, HookEntriesMixin, LaunchArgumentsMixin, AddAppMixin, LosslessMixin):
    """Shared game editor fields and behavior for presentation hosts."""
    def build_game_editor(self, parent, interface_mode):
        self.connect("notify::scale-factor", self.on_scale_factor_changed)
        self.closed_event = threading.Event()

        self.parent_window = parent
        self.interface_mode = interface_mode
        self.created_prefixes = []

        cfg = ConfigManager()
        self.steamgriddb_enabled = (
            cfg.config.get('steamgriddb-enabled', 'False') == 'True'
            and bool(cfg.config.get('steamgriddb-api-key', '').strip('"'))
        )

        self.addapp_panel = AddAppPanel(self)
        self.lossless_panel = LosslessPanel(self)

        os.makedirs(COVERS_DIR, exist_ok=True)
        os.makedirs(BANNERS_DIR, exist_ok=True)

        self.cover_path_temp = os.path.join(COVERS_DIR, "cover_temp.png")
        if os.path.isfile(self.cover_path_temp):
            os.remove(self.cover_path_temp)
        self.banner_path_temp = os.path.join(BANNERS_DIR, "banner_temp.png")
        if os.path.isfile(self.banner_path_temp):
            os.remove(self.banner_path_temp)
        self.icon_directory = f"{ICONS_DIR}/icon_temp/"
        os.makedirs(self.icon_directory, exist_ok=True)

        self.icons_path = ICONS_DIR
        self.icon_converted = os.path.expanduser(f'{self.icons_path}/icon_temp/icon.png')
        self.icon_temp = f'{self.icons_path}/icon_temp.png'

        self.box = self.get_content_area()
        self.box.set_margin_start(0)
        self.box.set_margin_end(0)
        self.box.set_margin_top(0)
        self.box.set_margin_bottom(0)
        self.box.set_halign(Gtk.Align.FILL)
        self.box.set_valign(Gtk.Align.FILL)
        self.box.set_vexpand(True)
        self.box.set_hexpand(True)

        heading_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        heading_box.add_css_class("preferences-header")
        if isinstance(self, Gtk.Box):
            heading_box.set_margin_start(28)
            heading_box.set_margin_end(28)
            heading_box.set_margin_top(24)
        self.dialog_heading = Gtk.Label(label=_("Add a game"), xalign=0)
        self.dialog_heading.add_css_class("brand-title" if isinstance(self, Gtk.Box) else "dialog-title")
        heading_box.append(self.dialog_heading)
        caption = Gtk.Label(label=_("Choose a game, then make it yours."), xalign=0)
        caption.add_css_class("preferences-description")
        heading_box.append(caption)
        self.box.append(heading_box)

        self.grid_page1 = Gtk.Grid()
        self.grid_page1.set_column_homogeneous(False)
        self.grid_page2 = Gtk.Grid()
        self.grid_page2.set_column_homogeneous(True)
        self.launch_arguments_editor = LaunchArgumentsEditor()

        self.grid_launcher = build_grid(margin_bottom=False)

        self.grid_title = build_grid(margin_bottom=False)

        self.grid_steam_user = build_grid(margin_bottom=False)

        self.grid_steam_title = build_grid(margin_bottom=False)

        self.grid_path = build_grid(margin_bottom=False)

        self.grid_runtime = build_grid(margin_bottom=False)
        self.grid_runtime.set_visible(False)

        self.grid_prefix = build_grid(margin_bottom=False)

        self.grid_runner = build_grid(margin_bottom=False)

        self.grid_shortcut = build_grid(column_homogeneous=True)

        self.grid_shortcut_icon = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.grid_shortcut_icon.set_valign(Gtk.Align.CENTER)

        self.grid_pre_launch, self.entry_pre_launch = build_hook_command_grid(
            self, _("Pre-launch"), "pre_launch", _("Command or script to run before the game"))
        self.grid_post_launch, self.entry_post_launch = build_hook_command_grid(
            self, _("Post-launch"), "post_launch", _("Command or script to run after the game"))

        self.grid_gpu = build_grid(margin_bottom=False)

        self.grid_game_arguments = build_grid(margin_bottom=False)

        self.grid_tools = build_grid()

        add_css_once("addgame_dialog", """
        .entry {
            border: 1px solid red;
        }
        .combobox {
            border: 1px solid red;
        }
        .add-game-media-button {
            padding: 0;
            margin: 0;
            border: none;
            box-shadow: none;
        }
        .add-game-banner-button {
            border-radius: 0;
        }
        .suggestion-popover list,
        .suggestion-popover row {
            background: transparent;
        }
        .suggestion-popover row:hover {
            background-color: alpha(@accent_bg_color, 0.15);
        }
        .suggestion-popover row:active {
            background-color: alpha(@accent_bg_color, 0.25);
        }
        """, Gtk.STYLE_PROVIDER_PRIORITY_USER)

        self.combobox_launcher = IdComboBox()

        self.label_steam_user = Gtk.Label(label=_("Steam User"))
        self.label_steam_user.set_halign(Gtk.Align.START)

        def build_steam_user_combobox(users):
            combobox = IdComboBox()
            for account_id, persona_name in users:
                combobox.append(account_id, f"{persona_name} ({account_id})", short_text=persona_name)
            if not users:
                combobox.append(None, "")
            combobox.set_active(0)
            return combobox

        steam_users = read_steam_users()
        self.steam_users = steam_users
        self.combobox_steam_user = build_steam_user_combobox(steam_users)
        self.combobox_steam_user.set_sensitive(bool(steam_users))
        if not steam_users:
            self.combobox_steam_user.set_tooltip_text(_("No Steam users found"))
        self.combobox_steam_user.connect("changed", self.on_combobox_steam_user_changed)

        self.label_steam_title = Gtk.Label(label=_("Title"))
        self.label_steam_title.set_halign(Gtk.Align.START)
        self.combobox_steam_title = None

        self.steam_title_filter_keywords = [
            "Proton",
            "Steam Linux Runtime",
            "Steamworks Common Redistributables",
        ]

        initial_steam_user = self.combobox_steam_user.get_active_id() if steam_users else 'all'
        self.populate_steam_title_combobox(initial_steam_user)

        self.label_title = Gtk.Label(label=_("Title"))
        self.label_title.set_halign(Gtk.Align.START)
        self.entry_title = Gtk.Entry()
        self.entry_title.connect("changed", on_entry_changed)
        if interface_mode in ("Covers", "Carrousel") or self.steamgriddb_enabled:
            title_focus_controller = Gtk.EventControllerFocus()
            title_focus_controller.connect("leave", lambda c: self.on_entry_focus_out())
            self.entry_title.add_controller(title_focus_controller)
        self.entry_title.set_has_tooltip(True)
        self.entry_title.connect("query-tooltip", on_entry_query_tooltip)

        self._steamgriddb_suggestion_id = None
        self._steamgriddb_steam_appid = None
        self._artwork_title = None
        self._suggestion_source = None
        self._suggestion_programmatic = False
        self._virtual_keyboard_active_for_title = False

        if self.steamgriddb_enabled:
            self.popover_suggestion = create_suggestion_popover(self.entry_title, self.parent_window if isinstance(self, Gtk.Box) else self, self.on_title_suggestion_picked)
            self.entry_title.connect("changed", self.on_title_changed_for_suggestions)

        self.label_path = Gtk.Label(label=_("Executable or launch target"))
        self.label_path.set_halign(Gtk.Align.START)
        self.entry_path = Gtk.Entry()
        self.entry_path.connect("changed", on_entry_changed)
        self.entry_path.set_tooltip_text(_("Path to the game executable"))
        self.entry_path.set_has_tooltip(True)
        self.entry_path.connect("query-tooltip", on_entry_query_tooltip)
        path_action_group = Gio.SimpleActionGroup()

        action_path_executable = Gio.SimpleAction.new("executable", None)
        weak_self = weakref.ref(self)
        action_path_executable.connect("activate", lambda action, param: weak_self().on_button_search_clicked(None))
        path_action_group.add_action(action_path_executable)

        action_path_installer = Gio.SimpleAction.new("installer", None)
        action_path_installer.connect("activate", lambda action, param: weak_self().on_button_installer_clicked(None))
        path_action_group.add_action(action_path_installer)

        self.insert_action_group("pathaction", path_action_group)

        path_action_menu = Gio.Menu()
        path_action_menu.append(_("Select an executable"), "pathaction.executable")
        path_action_menu.append(_("Run an installer"), "pathaction.installer")

        self.button_path_action = Gtk.MenuButton()
        self.button_path_action.set_icon_name("document-open-symbolic")
        self.button_path_action.set_size_request(50, -1)
        self.button_path_action.set_menu_model(path_action_menu)

        self.button_search = Gtk.Button()
        self.button_search.set_child(Gtk.Image.new_from_icon_name("document-open-symbolic"))
        self.button_search.connect("clicked", self.on_button_search_clicked)
        self.button_search.set_size_request(50, -1)
        self.button_search.set_visible(False)

        self.box_path_action = Gtk.Box()
        self.box_path_action.append(self.button_path_action)
        self.box_path_action.append(self.button_search)

        self.label_runtime = Gtk.Label(label=_("Runtime"))
        self.label_runtime.set_halign(Gtk.Align.START)
        self.label_runtime.set_visible(False)
        self.combobox_runtime = IdComboBox()
        self.combobox_runtime.set_visible(False)

        self.label_prefix = Gtk.Label(label=_("Prefix"))
        self.label_prefix.set_halign(Gtk.Align.START)
        self.entry_prefix = Gtk.Entry()
        self.entry_prefix.connect("changed", on_entry_changed)
        self.entry_prefix.set_tooltip_text(_("Path to the prefix"))
        self.entry_prefix.set_has_tooltip(True)
        self.entry_prefix.connect("query-tooltip", on_entry_query_tooltip)
        self.button_search_prefix = Gtk.Button()
        self.button_search_prefix.set_child(Gtk.Image.new_from_icon_name("folder-open-symbolic"))
        self.button_search_prefix.connect("clicked", self.on_button_search_prefix_clicked)
        self.button_search_prefix.set_size_request(50, -1)

        self.checkbox_custom_runner = Gtk.CheckButton(label=_("Override default runner"))
        self.checkbox_custom_runner.connect("toggled", self.on_checkbox_custom_runner_toggled)
        self.combobox_runner = IdComboBox()

        self.label_gpu = Gtk.Label(label=_("GPU"))
        self.label_gpu.set_halign(Gtk.Align.START)
        self.combobox_gpu = IdComboBox()
        self.combobox_gpu.append("", _("Default"))
        for gpu in get_gpus():
            self.combobox_gpu.append(gpu["slot"], gpu["name"])

        self.label_game_arguments = Gtk.Label(label=_("Game Arguments"))
        self.label_game_arguments.set_halign(Gtk.Align.START)
        self.entry_game_arguments = Gtk.Entry()
        self.entry_game_arguments.set_tooltip_text("-d3d11 -fullscreen")

        create_mangohud_gamemode_checkboxes(self)
        self.checkbox_sdl = Gtk.CheckButton(label="SDL")
        self.checkbox_sdl.set_tooltip_text(_("May fix gamepad issues with some games"))
        self.checkbox_no_sleep = Gtk.CheckButton(label=_("No Sleep"))
        self.checkbox_no_sleep.set_tooltip_text(_("Prevents the system from suspending while gaming"))
        self.checkbox_discord_rpc = Gtk.CheckButton(label="Discord RPC")
        self.checkbox_discord_rpc.set_tooltip_text(_("Shows the running game as your Discord activity"))
        self.checkbox_wayland = Gtk.CheckButton(label=_("Wayland driver"))
        self.checkbox_wayland.set_tooltip_text(_("Runs games using the Wine Wayland driver"))
        self.checkbox_wow64 = Gtk.CheckButton(label="WOW64")
        self.checkbox_wow64.set_tooltip_text(_("Runs 32-bit games using the 64-bit driver"))

        self.button_winecfg = Gtk.Button(label="Winecfg")
        self.button_winecfg.set_size_request(120, -1)
        self.button_winecfg.connect("clicked", self.on_button_winecfg_clicked)

        self.button_winetricks = Gtk.Button(label="Winetricks")
        self.button_winetricks.set_size_request(120, -1)
        self.button_winetricks.connect("clicked", self.on_button_winetricks_clicked)

        self.button_run = Gtk.Button(label=_("Run"))
        self.button_run.set_size_request(120, -1)
        self.button_run.connect("clicked", self.on_button_run_clicked)
        self.button_run.set_tooltip_text(_("Run a file in the prefix"))

        self.label_shortcut = Gtk.Label(label=_("Shortcut"))
        self.label_shortcut.set_margin_start(10)
        self.label_shortcut.set_margin_end(10)
        self.label_shortcut.set_margin_top(10)
        self.label_shortcut.set_halign(Gtk.Align.START)
        self.checkbox_shortcut_desktop = Gtk.CheckButton(label=_("Desktop"))
        self.checkbox_shortcut_appmenu = Gtk.CheckButton(label=_("App Menu"))
        self.checkbox_shortcut_steam = Gtk.CheckButton(label=_("Steam"))

        self.steam_shortcut_users = steam_users
        self.combobox_steam_shortcut_user = build_steam_user_combobox(steam_users)
        self.combobox_steam_shortcut_user.connect("changed", self.on_combobox_steam_shortcut_user_changed)

        self.button_shortcut_icon = Gtk.Button()
        self.button_shortcut_icon.set_size_request(120, -1)
        self.button_shortcut_icon.connect(
            "clicked",
            lambda w: self.on_button_shortcut_icon_clicked(w)
            if not self.steamgriddb_enabled
            else show_steamgriddb_picker(self, "icon")
        )
        self.button_shortcut_icon_overlay, self.spinner_icon = wrap_with_spinner(self.button_shortcut_icon, dim_shape="icon")

        icon_click_secondary = Gtk.GestureClick()
        icon_click_secondary.set_button(Gdk.BUTTON_SECONDARY)
        if self.steamgriddb_enabled:
            icon_click_secondary.connect("released", lambda g, n, x, y: self.on_image_clicked(g, n, x, y, "icon"))
        else:
            icon_click_secondary.connect("released", lambda g, n, x, y: self.on_button_shortcut_icon_clicked(self.button_shortcut_icon))
        self.button_shortcut_icon.add_controller(icon_click_secondary)

        self.button_cancel = Gtk.Button(label=_("Cancel"))
        self.button_cancel.connect("clicked", lambda widget: self.parent_window.defer_settings_navigation(lambda: None) if isinstance(self, Gtk.Box) else self.response(Gtk.ResponseType.CANCEL))
        self.button_cancel.set_hexpand(True)

        self.button_ok = Gtk.Button(label=_("Ok"))
        self.button_ok.connect("clicked", lambda widget: self.response(Gtk.ResponseType.OK))
        self.button_ok.set_hexpand(True)

        self.load_config()

        self.update_prefix_entry_handler_id = self.entry_title.connect("changed", self.update_prefix_entry)

        self.view_stack = Gtk.Stack()

        self.tab_switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.tab_switcher.add_css_class("linked")
        self.tab_switcher.set_homogeneous(False)
        self.tab_switcher.set_hexpand(False)
        self.tab_switcher.set_halign(Gtk.Align.START)
        self.tab_switcher.set_margin_top(10)
        self.tab_switcher.set_margin_start(10)
        self.tab_switcher.set_margin_end(10)

        tab_buttons = [
            ("page1", _("Game details")),
            ("page2", _("Launch options")),
        ]
        first_button = None
        tab_button_widgets = []
        for name, label in tab_buttons:
            button = Gtk.ToggleButton(label=label)
            button.set_focusable(True)
            if first_button is None:
                first_button = button
                button.set_active(True)
            else:
                button.set_group(first_button)
            button.connect("toggled", lambda btn, n=name: self.view_stack.set_visible_child_name(n) if btn.get_active() else None)
            self.tab_switcher.append(button)
            tab_button_widgets.append(button)

        self.tab_names = [n for n, _ in tab_buttons]
        self.tab_button_widgets = tab_button_widgets

        box_tabs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_tabs.append(self.tab_switcher)
        box_tabs.append(self.view_stack)

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.set_margin_top(12)
        frame.set_margin_start(14)
        frame.set_margin_end(14)
        frame.append(box_tabs)

        frame_scroll = Gtk.ScrolledWindow()
        frame_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        frame_scroll.set_propagate_natural_height(True)
        frame_scroll.set_max_content_height(480)
        frame_scroll.set_vexpand(True)
        frame_scroll.set_child(LeadingClamp(frame, maximum=800) if isinstance(self, Gtk.Box) else frame)

        self.box.append(frame_scroll)

        def on_cover_primary_click(button):
            if self.interface_mode in ("Covers", "Carrousel") and self.steamgriddb_enabled:
                show_steamgriddb_picker(self, "cover")
            else:
                self._menu_category = "cover"
                self.on_load_file(button)

        def build_cover_button():
            picture = new_picture()
            picture.set_can_shrink(True)
            picture.set_content_fit(Gtk.ContentFit.COVER)
            picture.set_hexpand(True)
            picture.set_vexpand(True)
            picture.set_halign(Gtk.Align.FILL)
            picture.set_valign(Gtk.Align.FILL)
            content, spinner = wrap_with_spinner(picture, dim_shape="cover")
            button = Gtk.Button()
            button.set_size_request(180, 270)
            button.set_hexpand(False)
            button.set_vexpand(False)
            button.set_halign(Gtk.Align.FILL)
            button.set_valign(Gtk.Align.FILL)
            button.set_overflow(Gtk.Overflow.HIDDEN)
            placeholder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            placeholder.set_halign(Gtk.Align.CENTER)
            placeholder.set_valign(Gtk.Align.CENTER)
            icon = Gtk.Image.new_from_icon_name("list-add-symbolic")
            icon.set_pixel_size(28)
            placeholder.append(icon)
            placeholder.append(Gtk.Label(label=_("Choose cover art")))
            hint = Gtk.Label(label=_("Optional · 2:3 portrait"))
            hint.add_css_class("preferences-description")
            placeholder.append(hint)
            placeholder.set_can_target(False)
            cover_overlay = Gtk.Overlay()
            cover_overlay.set_child(content)
            cover_overlay.add_overlay(placeholder)
            button.cover_placeholder = placeholder
            button.set_child(cover_overlay)
            button.set_tooltip_text(_("Choose cover artwork. Right-click for more artwork options."))
            button.add_css_class("add-game-media-button")
            button.add_css_class("cover-empty")
            button.connect("clicked", on_cover_primary_click)
            click_secondary = Gtk.GestureClick()
            click_secondary.set_button(Gdk.BUTTON_SECONDARY)
            click_secondary.connect("released", self.on_image_clicked)
            button.add_controller(click_secondary)
            frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            frame.set_size_request(180, 270)
            frame.set_hexpand(False)
            frame.set_margin_top(10)
            frame.set_margin_bottom(10)
            frame.set_margin_start(5)
            frame.set_margin_end(10)
            frame.set_valign(Gtk.Align.START)
            frame.set_halign(Gtk.Align.START)
            frame.append(button)
            keep_banner_ratio(frame, frame, COVER_RATIO, 180)
            return picture, button, spinner, frame

        self.image_cover, self.button_cover, self.spinner_cover1, self.frame_cover = build_cover_button()
        self.image_cover2, self.button_cover2, self.spinner_cover2, self.frame_cover2 = build_cover_button()

        self.picture_banner1 = new_picture()
        self.picture_banner1.set_can_shrink(True)
        self.picture_banner1.set_content_fit(Gtk.ContentFit.COVER)
        self.picture_banner1.set_hexpand(True)
        self.picture_banner1.set_vexpand(True)
        self.picture_banner1.set_halign(Gtk.Align.FILL)
        self.picture_banner1.set_valign(Gtk.Align.FILL)
        self.button_banner1 = Gtk.Button()
        self.button_banner1.set_hexpand(True)
        self.button_banner1.set_vexpand(True)
        self.button_banner1.set_overflow(Gtk.Overflow.HIDDEN)
        self.button_banner1.set_child(self.picture_banner1)
        self.button_banner1.add_css_class("add-game-media-button")
        self.button_banner1.add_css_class("add-game-banner-button")
        self.button_banner1.add_css_class("banner-placeholder")

        self.banner_preview1 = Gtk.AspectFrame.new(0.5, 0.5, BANNER_RATIO, False)
        self.banner_preview1.set_child(self.button_banner1)
        self.banner_preview1.set_hexpand(True)

        self.button_banner1.connect("clicked", lambda w: show_steamgriddb_picker(self, "banner"))

        banner_click_secondary1 = Gtk.GestureClick()
        banner_click_secondary1.set_button(Gdk.BUTTON_SECONDARY)
        banner_click_secondary1.connect("released", lambda g, n, x, y: self.on_image_clicked(g, n, x, y, "banner"))
        self.button_banner1.add_controller(banner_click_secondary1)

        self.banner_preview1_overlay, self.spinner_banner1 = wrap_with_spinner(self.banner_preview1)

        self.menu = Gtk.Popover()
        self.menu.connect("closed", lambda popover: popover.unparent())
        self.menu.set_has_arrow(False)
        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu_box.set_margin_start(6)
        menu_box.set_margin_end(6)
        menu_box.set_margin_top(6)
        menu_box.set_margin_bottom(6)
        self.menu.set_child(menu_box)

        def menu_button(label):
            btn = Gtk.Button(label=label)
            btn.set_has_frame(False)
            btn.get_child().set_halign(Gtk.Align.START)
            menu_box.append(btn)
            return btn

        refresh_item = menu_button(_("Refresh"))
        refresh_item.connect("clicked", self.on_refresh)

        load_item = menu_button(_("Load from file"))
        load_item.connect("clicked", self.on_load_file)

        load_url = menu_button(_("Load from URL"))
        load_url.connect("clicked", self.on_load_url)

        remove_item = menu_button(_("Remove"))
        remove_item.connect("clicked", self.on_remove_image)

        page1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        self.grid_page1.attach(page1, 0, 1, 1, 1)
        if interface_mode in ("Covers", "Carrousel"):
            self.grid_page1.attach(self.frame_cover, 1, 1, 1, 1)
        page1.set_hexpand(True)
        page1.set_size_request(320, -1)

        self.view_stack.add_titled(self.grid_page1, "page1", _("General"))

        page2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        self.grid_page2.attach(page2, 0, 1, 1, 1)
        if interface_mode in ("Covers", "Carrousel"):
            self.frame_cover2.set_visible(False)
        page2.set_hexpand(True)
        page2.set_size_request(320, -1)

        self.view_stack.add_titled(self.grid_page2, "page2", _("Settings"))

        if isinstance(self, Gtk.Box):
            launcher_label = Gtk.Label(label=_("Game type"), xalign=0)
            self.grid_launcher.attach(launcher_label, 1, 0, 1, 1)
            self.grid_launcher.attach(self.combobox_launcher, 1, 1, 1, 1)
        else:
            self.grid_launcher.attach(self.combobox_launcher, 1, 0, 1, 1)
        self.combobox_launcher.set_hexpand(True)
        self.combobox_launcher.set_valign(Gtk.Align.CENTER)

        self.grid_steam_user.attach(self.label_steam_user, 0, 0, 4, 1)
        self.grid_steam_user.attach(self.combobox_steam_user, 0, 1, 4, 1)
        self.combobox_steam_user.set_hexpand(True)

        self.grid_steam_title.attach(self.label_steam_title, 0, 0, 4, 1)
        self.grid_steam_title.attach(self.combobox_steam_title, 0, 1, 4, 1)
        self.combobox_steam_title.set_hexpand(True)

        self.grid_title.attach(self.label_title, 0, 0, 4, 1)
        self.grid_title.attach(self.entry_title, 0, 1, 4, 1)
        self.entry_title.set_hexpand(True)

        self.grid_path.attach(self.label_path, 0, 0, 1, 1)
        self.grid_path.attach(self.entry_path, 0, 1, 3, 1)
        self.entry_path.set_hexpand(True)
        self.grid_path.attach(self.box_path_action, 3, 1, 1, 1)

        self.grid_runtime.attach(self.label_runtime, 0, 0, 1, 1)
        self.grid_runtime.attach(self.combobox_runtime, 0, 1, 1, 1)
        self.combobox_runtime.set_hexpand(True)

        self.grid_prefix.attach(self.label_prefix, 0, 0, 1, 1)
        self.grid_prefix.attach(self.entry_prefix, 0, 1, 3, 1)
        self.entry_prefix.set_hexpand(True)
        self.grid_prefix.attach(self.button_search_prefix, 3, 1, 1, 1)

        self.grid_runner.attach(self.checkbox_custom_runner, 0, 0, 1, 1)
        self.grid_runner.attach(self.combobox_runner, 0, 1, 1, 1)
        self.combobox_runner.set_hexpand(True)

        self.label_shortcut.set_hexpand(True)
        self.grid_shortcut.attach(self.checkbox_shortcut_desktop, 0, 0, 1, 1)
        self.checkbox_shortcut_desktop.set_hexpand(True)
        self.grid_shortcut.attach(self.checkbox_shortcut_appmenu, 0, 1, 1, 1)
        self.checkbox_shortcut_appmenu.set_hexpand(True)
        self.grid_shortcut.attach(self.checkbox_shortcut_steam, 0, 2, 1, 1)
        self.checkbox_shortcut_steam.set_hexpand(True)
        self.grid_shortcut.attach(self.combobox_steam_shortcut_user, 1, 2, 1, 1)
        self.combobox_steam_shortcut_user.set_hexpand(True)
        self.grid_shortcut_icon.append(self.button_shortcut_icon_overlay)
        self.grid_shortcut.attach(self.grid_shortcut_icon, 1, 0, 1, 2)

        page1.append(self.grid_launcher)
        page1.append(self.grid_steam_user)
        page1.append(self.grid_steam_title)
        page1.append(self.grid_title)
        page1.append(self.grid_path)
        page1.append(self.grid_runtime)
        page1.append(self.grid_prefix)
        if isinstance(self, Gtk.Box):
            extra = Gtk.Expander(label=_("Compatibility and shortcuts"))
            extra.set_margin_top(12)
            extra_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            extra_content.append(self.grid_runner)
            extra_content.append(self.label_shortcut)
            extra_content.append(self.grid_shortcut)
            extra.set_child(extra_content)
            page1.append(extra)
        else:
            page1.append(self.grid_runner)
            page1.append(self.label_shortcut)
            page1.append(self.grid_shortcut)

        if interface_mode in ("Covers", "Carrousel") and self.steamgriddb_enabled:
            box_tabs.insert_child_after(self.banner_preview1_overlay, None)

            keep_banner_ratio(self.banner_preview1_overlay, self.banner_preview1_overlay)

        self.grid_gpu.attach(self.label_gpu, 0, 0, 4, 1)
        self.grid_gpu.attach(self.combobox_gpu, 0, 1, 4, 1)
        self.combobox_gpu.set_hexpand(True)

        self.grid_game_arguments.attach(self.label_game_arguments, 0, 0, 4, 1)
        self.grid_game_arguments.attach(self.entry_game_arguments, 0, 1, 4, 1)
        self.entry_game_arguments.set_hexpand(True)

        self.grid_tools.attach(self.checkbox_mangohud, 0, 0, 1, 1)
        self.checkbox_mangohud.set_hexpand(True)
        self.grid_tools.attach(self.checkbox_gamemode, 0, 1, 1, 1)
        self.checkbox_gamemode.set_hexpand(True)
        self.grid_tools.attach(self.checkbox_discord_rpc, 0, 2, 1, 1)
        self.checkbox_discord_rpc.set_hexpand(True)
        self.grid_tools.attach(self.checkbox_no_sleep, 0, 3, 1, 1)
        self.checkbox_no_sleep.set_hexpand(True)
        self.grid_tools.attach(self.checkbox_sdl, 0, 4, 1, 1)
        self.checkbox_sdl.set_hexpand(True)
        self.grid_tools.attach(self.checkbox_wayland, 2, 0, 1, 1)
        self.grid_tools.attach(self.checkbox_wow64, 2, 1, 1, 1)
        self.grid_tools.attach(self.button_winetricks, 2, 2, 1, 1)
        self.grid_tools.attach(self.button_winecfg, 2, 3, 1, 1)
        self.grid_tools.attach(self.button_run, 2, 4, 1, 1)

        settings_stack = Gtk.Stack()

        box_tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box_tools.append(self.grid_gpu)
        box_tools.append(self.grid_game_arguments)
        box_tools.append(self.grid_pre_launch)
        box_tools.append(self.grid_post_launch)
        box_tools.append(self.grid_tools)
        settings_stack.add_named(box_tools, "tools")
        settings_stack.add_named(self.addapp_panel.widget, "addapp")
        settings_stack.add_named(self.lossless_panel.widget, "lossless")

        settings_stack.add_named(self.launch_arguments_editor.widget, "launch_arguments")

        self.combobox_settings = IdComboBox()
        self.populate_combobox_settings(True)
        self.combobox_settings.connect("changed", lambda combobox: combobox.get_active_id() and settings_stack.set_visible_child_name(combobox.get_active_id()))

        grid_settings_section = build_grid(margin_bottom=False)
        grid_settings_section.attach(self.combobox_settings, 0, 0, 1, 1)
        self.combobox_settings.set_hexpand(True)

        page2.append(grid_settings_section)
        page2.append(settings_stack)

        for widget in () if interface_mode not in ("Covers", "Carrousel") else (
            *widget_children(page1),
            grid_settings_section,
            self.grid_tools,
            self.addapp_panel.widget,
            self.lossless_panel.widget,
            self.launch_arguments_editor.widget,
            self.grid_gpu,
            self.grid_game_arguments,
            self.grid_pre_launch,
            self.grid_post_launch,
        ):
            widget.set_margin_end(5)

        self.button_ok.set_label(_("Save game"))
        self.button_ok.add_css_class("suggested-action")
        self.button_ok.set_hexpand(False)
        self.button_cancel.set_hexpand(False)
        self.validation_message = Gtk.Label(xalign=0, wrap=True)
        self.validation_message.add_css_class("error")
        self.validation_message.set_margin_start(24)
        self.validation_message.set_margin_end(24)
        self.validation_message.set_visible(False)
        self.box.append(self.validation_message)
        bottom_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bottom_box.add_css_class("dialog-footer")
        bottom_box.append(Gtk.Box(hexpand=True))
        bottom_box.append(self.button_cancel)
        bottom_box.append(self.button_ok)

        self.box.append(bottom_box)

        self.populate_combobox_with_launchers()
        self.combobox_launcher.set_active_id("windows")
        self.combobox_launcher.connect("changed", self.on_combobox_changed)

        self.populate_combobox_with_runners()
        self.populate_combobox_with_runtimes()
        self.combobox_runtime.set_active_id("umu-steamrt4")

        self.on_checkbox_custom_runner_toggled(self.checkbox_custom_runner)

        self.checkbox_mangohud.set_active(self.default_mangohud)
        self.checkbox_gamemode.set_active(self.default_gamemode)
        self.checkbox_no_sleep.set_active(self.default_no_sleep)
        self.checkbox_discord_rpc.set_active(self.default_discord_rpc)
        self.checkbox_sdl.set_active(self.default_sdl_enabled)
        self.checkbox_wayland.set_active(self.default_wayland)
        self.checkbox_wow64.set_active(self.default_wow64)
        if not self.combobox_gpu.set_active_id(self.default_gpu):
            self.combobox_gpu.set_active(0)

        disable_mangohud_gamemode_if_missing(self)

        if not self.steam_shortcut_users:
            self.checkbox_shortcut_steam.set_sensitive(False)
            self.checkbox_shortcut_steam.set_tooltip_text(_("No Steam users found"))
            self.combobox_steam_shortcut_user.set_sensitive(False)
            self.combobox_steam_shortcut_user.set_tooltip_text(_("No Steam users found"))

        if not os.path.exists(LSFGVK_PATH):
            self.lossless_panel.widget.set_sensitive(False)
            self.lossless_panel.widget.set_tooltip_text(_("Vulkan Layer not found"))

        self.button_shortcut_icon.set_child(self.set_image_shortcut_icon())

        self.grid_steam_title.set_visible(False)
        self.grid_steam_user.set_visible(False)
        self.update_image_cover()
        if interface_mode not in ("Covers", "Carrousel"):
            self.button_cover.set_visible(False)
            self.button_cover2.set_visible(False)


        self.present()

    def on_combobox_steam_changed(self, combobox):
        self.combobox_steam_title.remove_css_class("combobox")

        title = self.combobox_steam_title.get_active_text()
        steamid = self.combobox_steam_title.get_active_id()

        if not title or not steamid:
            return

        self.set_title_silently(title)
        self._steamgriddb_suggestion_id = None
        self._steamgriddb_steam_appid = steamid
        if getattr(self, 'popover_suggestion', None) is not None:
            self.popover_suggestion.popdown()

        self.entry_path.set_text(steamid)

        icon_path = get_steam_icon_path(steamid)
        if not icon_path:
            icon_path = FAUGUS_PNG

        self.get_artwork()

        shutil.copyfile(icon_path, os.path.expanduser(self.icon_temp))
        self.refresh_icon_preview()

    def populate_combobox_settings(self, show_addapp):
        active_id = self.combobox_settings.get_active_id()
        self.combobox_settings.remove_all()
        self.combobox_settings.append("tools", _("Tools"))
        self.combobox_settings.append("launch_arguments", _("Launch Arguments"))
        if show_addapp:
            self.combobox_settings.append("addapp", _("Additional Application"))
        self.combobox_settings.append("lossless", _("Lossless Scaling Frame Generation"))
        if not self.combobox_settings.set_active_id(active_id):
            self.combobox_settings.set_active_id("tools")

    def validate_lossless(self):
        if self.lossless_panel.validate():
            return True
        self.tab_button_widgets[self.tab_names.index("page2")].set_active(True)
        self.combobox_settings.set_active_id("lossless")
        self.validation_message.set_text(_("Choose a valid Lossless Scaling location before saving."))
        self.validation_message.set_visible(True)
        self.lossless_panel.entry_location.grab_focus()
        return False

    def on_image_clicked(self, gesture, n_press, x, y, category="cover"):
        self._menu_category = category
        image = gesture.get_widget()
        if self.menu.get_parent():
            self.menu.unparent()
        self.menu.set_parent(image)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        self.menu.set_pointing_to(rect)
        self.menu.popup()

    def artwork_target(self, category):
        if category == "banner":
            return self.banner_path_temp, self.refresh_banner_preview
        if category == "icon":
            return self.icon_temp, self.refresh_icon_preview
        return self.cover_path_temp, self.update_image_cover

    def on_refresh(self, widget):
        self.menu.popdown()
        category = self._menu_category
        dest_path, refresh = self.artwork_target(category)

        if self.entry_title.get_text() == "":
            if os.path.isfile(dest_path):
                os.remove(dest_path)
            refresh()
            return

        if self.steamgriddb_enabled:
            self.refresh_single_artwork(category)
        else:
            self.get_artwork()

    def refresh_single_artwork(self, category):
        import requests

        game_name = self.entry_title.get_text().strip()
        if not game_name:
            return

        cfg = ConfigManager()
        api_key = cfg.config.get('steamgriddb-api-key', '').strip('"')
        if not api_key:
            return

        suggestion_id = self._steamgriddb_suggestion_id
        steam_appid = self._steamgriddb_steam_appid
        closed_event = self.closed_event

        loading_setter = {
            "icon": self.set_icon_loading,
            "cover": self.set_cover_loading,
            "banner": self.set_banner_loading,
        }[category]
        key = {"icon": "icons", "cover": "grids", "banner": "heroes"}[category]

        loading_setter(True)

        def worker():
            try:
                candidates = fetch_steamgriddb_candidates(
                    api_key, game_name, limit=1, game_id=suggestion_id, steam_appid=steam_appid
                )
                url = candidates[key][0]["url"] if candidates[key] else None
                if not url:
                    print(f"SteamGridDB: no {category} found for '{game_name}'")
                    return
                session = get_steamgriddb_session()
                content = verified_content(session.get(url, timeout=15))
                idle_add_while_open(closed_event, self.apply_downloaded_artwork, category, content)
            except requests.RequestException as e:
                print(f"Error refreshing SteamGridDB {category}: {e}")
            finally:
                idle_add_while_open(closed_event, loading_setter, False)

        run_in_background(worker)

    def on_load_file(self, widget):
        self.menu.popdown()
        category = self._menu_category
        dest_path, refresh = self.artwork_target(category)

        titles = {
            "cover": _("Select an image for the cover"),
            "banner": _("Select an image for the banner"),
            "icon": _("Select an image for the icon"),
        }

        filechooser = new_file_chooser(
            self,
            titles.get(category, titles["cover"]),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, f"artwork_{category}")

        add_image_file_filters(filechooser, include_ico=False)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                file_path = dialog_fc.get_file().get_path()
                if not file_path or not is_valid_image(file_path):
                    show_invalid_image_dialog()
                else:
                    shutil.copyfile(file_path, dest_path)
                    refresh()

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def on_load_url(self, widget):
        self.menu.popdown()
        category = self._menu_category
        dest_path, refresh = self.artwork_target(category)
        dialog = Gtk.Dialog(title=_("Enter the image URL"), transient_for=self.parent_window if isinstance(self, Gtk.Box) else self)
        apply_titlebar_preference(dialog)
        hide_dialog_action_area(dialog)
        dialog.set_modal(True)
        dialog.set_resizable(False)

        entry = Gtk.Entry()

        button_ok = Gtk.Button(label=_("Ok"))
        button_ok.set_hexpand(True)
        button_ok.connect("clicked", lambda x: dialog.response(Gtk.ResponseType.OK))

        button_cancel = Gtk.Button(label=_("Cancel"))
        button_cancel.set_hexpand(True)
        button_cancel.connect("clicked", lambda x: dialog.response(Gtk.ResponseType.CANCEL))

        box_top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box_top.set_size_request(320, -1)
        box_top.set_margin_start(10)
        box_top.set_margin_end(10)
        box_top.set_margin_top(10)
        box_top.set_margin_bottom(10)

        box_bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box_bottom.set_homogeneous(True)
        box_bottom.set_margin_start(10)
        box_bottom.set_margin_end(10)
        box_bottom.set_margin_bottom(10)

        box_top.append(entry)

        box_bottom.append(button_cancel)
        box_bottom.append(button_ok)

        dialog.get_content_area().append(box_top)
        dialog.get_content_area().append(box_bottom)

        def on_response(dialog, response_id):
            if response_id != Gtk.ResponseType.OK:
                destroy_and_release(dialog)
                return

            url = entry.get_text().strip().replace(" ", "%20")
            valid_exts = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".svg")

            if not url.lower().endswith(valid_exts):
                show_invalid_image_dialog()
                return

            dialog.set_sensitive(False)

            def finish(loaded):
                if loaded:
                    refresh()
                    destroy_and_release(dialog)
                else:
                    dialog.set_sensitive(True)
                    show_invalid_image_dialog()

            def fetch():
                try:
                    import urllib.request
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=15) as r:
                        content = r.read()
                    with open(dest_path, "wb") as f:
                        f.write(content)
                    loaded = True
                except Exception:
                    loaded = False
                idle_add_while_open(self.closed_event, finish, loaded)

            run_in_background(fetch)

        dialog.connect("response", on_response)
        dialog.present()

    def on_remove_image(self, widget):
        self.menu.popdown()
        category = self._menu_category
        dest_path, refresh = self.artwork_target(category)
        if os.path.isfile(dest_path):
            os.remove(dest_path)
            refresh()

    def set_cover_loading(self, loading):
        set_spinner_loading((self.spinner_cover1, self.spinner_cover2), loading)
        return False

    def set_banner_loading(self, loading):
        set_spinner_loading((self.spinner_banner1,), loading)
        return False

    def set_icon_loading(self, loading):
        set_spinner_loading((self.spinner_icon,), loading)
        return False

    def refresh_icon_preview(self):
        if not os.path.isfile(self.icon_temp):
            self.button_shortcut_icon.set_child(self.set_image_shortcut_icon())
            return
        surface =self.new_texture_from_image(self.icon_temp, 50, 50)
        self.button_shortcut_icon.set_child(new_icon(surface))

    def refresh_banner_preview(self):
        self.update_banner_preview(self.banner_path_temp)

    def on_scale_factor_changed(self, widget, pspec):
        self.update_image_cover()

    def apply_downloaded_artwork(self, category, content):
        if category == "icon":
            content = resize_icon_bytes(normalize_icon_bytes(content), 256)
        if not is_valid_image_bytes(content):
            print(f"Downloaded {category} artwork is corrupted or incomplete, ignoring.")
            return
        dest_path, refresh = self.artwork_target(category)
        with open(dest_path, "wb") as f:
            f.write(content)
        refresh()

    def update_banner_preview(self, banner_path):
        self._banner_preview_request = getattr(self, "_banner_preview_request", 0) + 1
        request = self._banner_preview_request
        closed_event = self.closed_event

        def show(texture):
            if request != self._banner_preview_request:
                return
            self.picture_banner1.set_paintable(HiDpiPaintable(texture, 480, 155))
            self.button_banner1.remove_css_class("banner-placeholder")

        def load():
            texture = load_full_texture(banner_path)
            idle_add_while_open(closed_event, show, texture)

        if banner_path and os.path.isfile(banner_path):
            run_in_background(load)
        else:
            self.picture_banner1.set_paintable(None)
            self.button_banner1.add_css_class("banner-placeholder")

    def get_artwork(self):
        import requests

        closed_event = self.closed_event
        cover_path_temp = self.cover_path_temp
        banner_path_temp = self.banner_path_temp
        steamgriddb_enabled = self.steamgriddb_enabled

        # Automatic title searches are allowed only after the user enables
        # SteamGridDB. Do not fall back to an unrelated third-party service.
        if not steamgriddb_enabled:
            return

        game_name = self.entry_title.get_text().strip()
        if not game_name:
            return

        suggestion_id = self._steamgriddb_suggestion_id
        steam_appid = self._steamgriddb_steam_appid

        cfg = ConfigManager()
        api_key = cfg.config.get('steamgriddb-api-key', '').strip('"')

        fetch_icon = steamgriddb_enabled
        fetch_cover = self.interface_mode in ("Covers", "Carrousel")
        fetch_banner_art = fetch_cover and steamgriddb_enabled

        if fetch_icon:
            self.set_icon_loading(True)
        if fetch_cover:
            self.set_cover_loading(True)
        if fetch_banner_art:
            self.set_banner_loading(True)

        def fetch_artwork():
            try:
                icon_url = cover_url = banner_url = None
                if steamgriddb_enabled:
                    session = get_steamgriddb_session()
                    candidates = fetch_steamgriddb_candidates(
                        api_key, game_name, limit=1, game_id=suggestion_id, steam_appid=steam_appid
                    )

                    if fetch_icon:
                        icon_url = candidates["icons"][0]["url"] if candidates["icons"] else None
                        if not icon_url:
                            print(f"SteamGridDB: no icon found for '{game_name}'")

                    if fetch_banner_art:
                        cover_url = candidates["grids"][0]["url"] if candidates["grids"] else None
                        banner_url = candidates["heroes"][0]["url"] if candidates["heroes"] else None
                        if not cover_url:
                            print(f"SteamGridDB: no cover found for '{game_name}'")
                        if not banner_url:
                            print(f"SteamGridDB: no banner found for '{game_name}'")

                    downloads = {
                        category: url
                        for category, url in (("icon", icon_url), ("cover", cover_url), ("banner", banner_url))
                        if url
                    }

                    def download_one(category):
                        try:
                            content = verified_content(session.get(downloads[category], timeout=15))
                            idle_add_while_open(closed_event, self.apply_downloaded_artwork, category, content)
                        except requests.RequestException as e:
                            print(f"Error fetching SteamGridDB {category}: {e}")

                    if downloads:
                        with ThreadPoolExecutor(max_workers=len(downloads)) as pool:
                            list(pool.map(download_one, downloads.keys()))

                if fetch_banner_art:
                    if not cover_url and os.path.isfile(cover_path_temp):
                        os.remove(cover_path_temp)
                        idle_add_while_open(closed_event, self.update_image_cover)
                    if not banner_url and os.path.isfile(banner_path_temp):
                        os.remove(banner_path_temp)
                        idle_add_while_open(closed_event, self.refresh_banner_preview)
                    return

            finally:
                if fetch_icon:
                    idle_add_while_open(closed_event, self.set_icon_loading, False)
                if fetch_cover:
                    idle_add_while_open(closed_event, self.set_cover_loading, False)
                if fetch_banner_art:
                    idle_add_while_open(closed_event, self.set_banner_loading, False)

        run_in_background(fetch_artwork)

    def update_image_cover(self):
        self._cover_request = getattr(self, "_cover_request", 0) + 1
        request = self._cover_request
        closed_event = self.closed_event
        cover_path = self.cover_path_temp

        def show(texture):
            if request != self._cover_request:
                return
            surface = HiDpiPaintable(texture, 300, 450)
            self.image_cover.set_paintable(surface)
            self.image_cover2.set_paintable(surface)
            self.button_cover.cover_placeholder.set_visible(False)
            self.button_cover2.cover_placeholder.set_visible(False)
            self.button_cover.remove_css_class("cover-empty")
            self.button_cover2.remove_css_class("cover-empty")

        scale = self.device_scale()

        def load():
            texture = Gdk.Texture.new_for_pixbuf(load_fitted_pixbuf(cover_path, 300 * scale, 450 * scale))
            release_unused_memory()
            idle_add_while_open(closed_event, show, texture)

        if os.path.isfile(cover_path):
            run_in_background(load)
        else:
            self.image_cover.set_paintable(None)
            self.image_cover2.set_paintable(None)
            self.button_cover.cover_placeholder.set_visible(True)
            self.button_cover2.cover_placeholder.set_visible(True)
            self.button_cover.add_css_class("cover-empty")
            self.button_cover2.add_css_class("cover-empty")

    def on_entry_focus_out(self):
        if self._steamgriddb_suggestion_id is not None:
            return
        title = self.entry_title.get_text()
        if title == self._artwork_title:
            return
        self._artwork_title = title
        if title != "":
            self.get_artwork()
        else:
            if os.path.isfile(self.cover_path_temp):
                os.remove(self.cover_path_temp)
            self.update_image_cover()

    def on_title_changed_for_suggestions(self, entry):
        if self._suggestion_programmatic or self._virtual_keyboard_active_for_title:
            return

        self._steamgriddb_suggestion_id = None
        self._steamgriddb_steam_appid = None

        if self._suggestion_source:
            GLib.source_remove(self._suggestion_source)
            self._suggestion_source = None

        text = entry.get_text().strip()
        if not text:
            self.popover_suggestion.popdown()
            return

        cfg = ConfigManager()
        api_key = cfg.config.get('steamgriddb-api-key', '').strip('"')
        if not api_key:
            return

        closed_event = self.closed_event

        def fire():
            self._suggestion_source = None
            if closed_event.is_set():
                return False
            self.fetch_title_suggestions(text, api_key)
            return False

        self._suggestion_source = GLib.timeout_add(350, fire)

    def fetch_title_suggestions(self, term, api_key):
        closed_event = self.closed_event

        def worker():
            suggestions = fetch_steamgriddb_autocomplete(api_key, term, limit=10)
            idle_add_while_open(closed_event, self.populate_suggestions, term, suggestions)

        run_in_background(worker)

    def populate_suggestions(self, term, suggestions):
        if self.entry_title.get_text().strip() != term:
            return

        self.popover_suggestion.populate(suggestions)

    def set_title_silently(self, text):
        self._suggestion_programmatic = True
        self.entry_title.set_text(text)
        self._suggestion_programmatic = False

    def apply_title_suggestion(self, name, game_id):
        self.set_title_silently(re.sub(r'\s*\(\d{4}\)\s*$', '', name).strip())
        self._steamgriddb_suggestion_id = game_id

    def on_title_suggestion_picked(self, item):
        self.apply_title_suggestion(item["name"], item["id"])
        self.popover_suggestion.popdown()
        self.entry_title.grab_focus_without_selecting()
        self.get_artwork()

    def fetch_title_suggestions_for_keyboard(self, term):
        cfg = ConfigManager()
        api_key = cfg.config.get('steamgriddb-api-key', '').strip('"')
        if not api_key:
            return []
        suggestions = fetch_steamgriddb_autocomplete(api_key, term, limit=10)
        return [{"label": s["name"], "value": s} for s in suggestions]

    def on_keyboard_suggestion_selected(self, item):
        self.apply_title_suggestion(item["name"], item["id"])
        self.get_artwork()

    def cleanup_fields(self):
        self.entry_title.set_text("")
        self.launch_arguments = ""
        self.pre_launch = ""
        self.post_launch = ""
        self.entry_path.set_text("")
        self.entry_prefix.set_text("")
        self.checkbox_shortcut_desktop.set_active(False)
        self.checkbox_shortcut_appmenu.set_active(False)
        self.checkbox_shortcut_steam.set_active(False)
        self.entry_game_arguments.set_text("")
        self.checkbox_mangohud.set_active(self.default_mangohud)
        self.checkbox_gamemode.set_active(self.default_gamemode)
        self.checkbox_sdl.set_active(self.default_sdl_enabled)
        self.checkbox_no_sleep.set_active(self.default_no_sleep)
        self.checkbox_discord_rpc.set_active(self.default_discord_rpc)
        self.checkbox_wayland.set_active(self.default_wayland)
        self.checkbox_wow64.set_active(self.default_wow64)
        if not self.combobox_gpu.set_active_id(self.default_gpu):
            self.combobox_gpu.set_active(0)
        self.button_shortcut_icon.set_child(self.set_image_shortcut_icon())
        if os.path.isfile(self.cover_path_temp):
            os.remove(self.cover_path_temp)
        if os.path.isfile(self.banner_path_temp):
            os.remove(self.banner_path_temp)
        self.update_image_cover()
        self.update_banner_preview(self.banner_path_temp)

        self.combobox_steam_title.set_active(0)

        for w in (self.combobox_steam_title, self.entry_title,
                  self.entry_prefix, self.entry_path):
            w.remove_css_class("entry")

    def on_combobox_changed(self, combobox, skip_cleanup=False):
        active_id = combobox.get_active_id()

        if not skip_cleanup:
            self.cleanup_fields()

        self.grid_title.set_visible(False)
        self.grid_steam_title.set_visible(False)
        self.grid_steam_user.set_visible(False)
        self.grid_path.set_visible(False)
        self.button_path_action.set_visible(False)
        self.button_search.set_visible(True)
        self.grid_runner.set_visible(False)
        self.grid_runtime.set_visible(False)
        self.grid_prefix.set_visible(False)
        self.button_winetricks.set_visible(False)
        self.button_winecfg.set_visible(False)
        self.button_run.set_visible(False)
        self.checkbox_wayland.set_visible(False)
        self.checkbox_wow64.set_visible(False)
        self.populate_combobox_settings(False)
        self.checkbox_sdl.set_visible(False)
        self.checkbox_no_sleep.set_visible(True)
        self.checkbox_shortcut_steam.set_visible(True)
        self.combobox_steam_shortcut_user.set_visible(True)
        self.combobox_runtime.set_visible(False)
        self.grid_page2.set_visible(True)
        self.tab_button_widgets[self.tab_names.index("page2")].set_visible(True)
        self.tab_switcher.set_visible(True)
        self.button_shortcut_icon.set_visible(True)

        if active_id == "windows":
            self.grid_title.set_visible(True)
            self.grid_path.set_visible(True)
            self.button_path_action.set_visible(True)
            self.button_search.set_visible(False)
            self.grid_runner.set_visible(True)
            self.grid_prefix.set_visible(True)
            self.button_winetricks.set_visible(True)
            self.button_winecfg.set_visible(True)
            self.button_run.set_visible(True)
            self.checkbox_wayland.set_visible(True)
            self.checkbox_wow64.set_visible(True)
            self.populate_combobox_settings(True)
            self.checkbox_sdl.set_visible(True)

        elif active_id == "linux":
            self.grid_title.set_visible(True)
            self.grid_path.set_visible(True)
            self.grid_runtime.set_visible(True)
            self.label_runtime.set_visible(True)
            self.combobox_runtime.set_visible(True)

        elif active_id == "steam":
            self.grid_steam_title.set_visible(True)
            self.grid_steam_user.set_visible(True)
            self.checkbox_shortcut_steam.set_visible(False)
            self.combobox_steam_shortcut_user.set_visible(False)
            self.grid_page2.set_visible(False)
            self.tab_button_widgets[self.tab_names.index("page2")].set_visible(False)
            self.tab_switcher.set_visible(False)

        else:
            self.grid_runner.set_visible(True)
            self.grid_prefix.set_visible(True)
            self.button_winetricks.set_visible(True)
            self.button_winecfg.set_visible(True)
            self.button_run.set_visible(True)
            self.checkbox_wayland.set_visible(True)
            self.checkbox_wow64.set_visible(True)
            self.checkbox_sdl.set_visible(True)
            self.button_shortcut_icon.set_visible(self.steamgriddb_enabled)

            self.set_title_silently(self.combobox_launcher.get_active_text())
            self._steamgriddb_suggestion_id = None
            self._steamgriddb_steam_appid = None
            if getattr(self, 'popover_suggestion', None) is not None:
                self.popover_suggestion.popdown()

            if active_id in ("amazon", "ea", "epic", "rockstar", "ubisoft"):
                self.launch_arguments = "PROTON_ENABLE_WAYLAND=0"
            elif active_id == "battle":
                self.launch_arguments = "WINE_SIMULATE_WRITECOPY=1\nPROTON_ENABLE_WAYLAND=0"

            path = LAUNCHER_EXE_PATHS.get(active_id, "")
            if path:
                self.entry_path.set_text(f"{self.entry_prefix.get_text()}/{path}")

        if (self.interface_mode in ("Covers", "Carrousel") or self.steamgriddb_enabled) and self.entry_title.get_text():
            self.get_artwork()

    def populate_combobox_with_launchers(self):
        self.combobox_launcher.append("windows", _("Windows Game"))
        self.combobox_launcher.append("linux", _("Linux Game"))
        self.combobox_launcher.append("steam", _("Steam Game"))
        self.combobox_launcher.append("amazon", "Amazon Games")
        self.combobox_launcher.append("battle", "Battle.net")
        self.combobox_launcher.append("ea", "EA App")
        self.combobox_launcher.append("epic", "Epic Games")
        self.combobox_launcher.append("gog", "GOG Galaxy")
        self.combobox_launcher.append("rockstar", "Rockstar Launcher")
        self.combobox_launcher.append("ubisoft", "Ubisoft Connect")
        self.combobox_launcher.append("wargaming", "Wargaming Game Center")

    def populate_combobox_with_runtimes(self):
        self.combobox_runtime.append("umu-steamrt4", "SteamRT4 ({})".format(_("Default")), "SteamRT4")
        self.combobox_runtime.append("umu-sniper", "Sniper")
        self.combobox_runtime.append("umu-soldier", "Soldier")
        self.combobox_runtime.append("umu-scout", "Scout")
        self.combobox_runtime.append("disable-runtime", _("Disabled"))

    def populate_combobox_with_runners(self):
        populate_combobox_with_runners(self.combobox_runner)

    def on_checkbox_custom_runner_toggled(self, checkbox):
        custom = checkbox.get_active()
        self.combobox_runner.set_sensitive(custom)
        if not custom and not self.combobox_runner.set_active_id(self.default_runner):
            self.combobox_runner.set_active(0)

    def selected_runner(self):
        return self.combobox_runner.get_active_id() if self.checkbox_custom_runner.get_active() else "Default"

    def load_config(self):
        cfg = ConfigManager()

        self.default_runner = cfg.config.get('default-runner', '')
        self.default_prefix = cfg.config.get('default-prefix', '')
        self.default_mangohud = cfg.config.get('mangohud') == 'True'
        self.default_gamemode = cfg.config.get('gamemode') == 'True'
        self.default_sdl_enabled = cfg.config.get('sdl-enabled') == 'True'
        self.default_no_sleep = cfg.config.get('no-sleep-enabled') == 'True'
        self.default_discord_rpc = cfg.config.get('discord-rpc-enabled') == 'True'
        self.default_wayland = cfg.config.get('wayland') == 'True'
        self.default_wow64 = cfg.config.get('wow64') == 'True'
        self.default_gpu = cfg.config.get('gpu', '').strip('"')

    def record_created_prefix(self, prefix):
        if prefix and os.path.isdir(prefix) and prefix not in self.created_prefixes:
            self.created_prefixes.append(prefix)

    def on_button_run_clicked(self, widget):
        if not self.validate_fields(entry="prefix"):
            return

        filechooser = new_file_chooser(
            self,
            _("Select a file to run in the prefix"),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, "run_in_prefix")

        add_windows_file_filters(filechooser)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                file_run = dialog_fc.get_file().get_path()
                title = self.entry_title.get_text()
                prefix = expand_path(self.entry_prefix.get_text())
                title_formatted = format_title(title)
                runner = self.combobox_runner.get_active_id()
                game_directory = os.path.dirname(file_run)
                cwd = game_directory if game_directory and os.path.isdir(game_directory) else None
                escaped_file_run = file_run.replace("'", "'\\''")
                command_parts = []

                if title_formatted:
                    command_parts.append(f"LOG_DIR={title_formatted}")
                if prefix:
                    command_parts.append(f"WINEPREFIX='{prefix}'")
                if runner:
                    command_parts.append(f"PROTONPATH='{resolve_protonpath(runner)}'")
                if escaped_file_run.endswith(".reg"):
                    command_parts.append(f"'{UMU_RUN}' regedit '{escaped_file_run}'")
                else:
                    command_parts.append(f"'{UMU_RUN}' '{escaped_file_run}'")

                command = ' '.join(command_parts)
                cmd = (sys.executable, "-m", "faugus.runner", command)

                def run_command():
                    was_present = os.path.lexists(prefix)
                    process = subprocess.Popen(cmd, cwd=cwd, env=subprocess_env())
                    process.wait()
                    if not was_present:
                        GLib.idle_add(self.record_created_prefix, prefix)

                run_in_background(run_command)

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def on_button_installer_clicked(self, widget):
        if not self.validate_fields(entry="prefix"):
            return

        filechooser = new_file_chooser(
            self,
            _("Select the game installer"),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, "run_in_prefix")

        add_windows_file_filters(filechooser)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                file_run = dialog_fc.get_file().get_path()
                title = self.entry_title.get_text()
                prefix = expand_path(self.entry_prefix.get_text())
                title_formatted = format_title(title)
                runner = self.combobox_runner.get_active_id()
                game_directory = os.path.dirname(file_run)
                cwd = game_directory if game_directory and os.path.isdir(game_directory) else None
                escaped_file_run = file_run.replace("'", "'\\''")
                command_parts = []

                if title_formatted:
                    command_parts.append(f"LOG_DIR={title_formatted}")
                if prefix:
                    command_parts.append(f"WINEPREFIX='{prefix}'")
                if runner:
                    command_parts.append(f"PROTONPATH='{resolve_protonpath(runner)}'")
                command_parts.append(f"'{UMU_RUN}' '{escaped_file_run}'")

                command = ' '.join(command_parts)
                cmd = (sys.executable, "-m", "faugus.runner", command)

                existing_shortcuts = list_prefix_shortcuts(prefix)

                def run_command():
                    was_present = os.path.lexists(prefix)
                    process = subprocess.Popen(cmd, cwd=cwd, env=subprocess_env())
                    process.wait()
                    if not was_present:
                        GLib.idle_add(self.record_created_prefix, prefix)

                    detected_path = None
                    for attempt in range(10):
                        detected_path = detect_installed_executable(prefix, existing_shortcuts)
                        if detected_path or attempt == 9:
                            break
                        threading.Event().wait(2)

                    if detected_path:
                        GLib.idle_add(self.entry_path.set_text, detected_path)

                        if not self.steamgriddb_enabled:
                            status = self.extract_shortcut_icon(detected_path)
                            GLib.idle_add(self.apply_shortcut_icon_status, status)

                run_in_background(run_command)

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def set_image_shortcut_icon(self):
        shutil.copyfile(FAUGUS_PNG_RASTER, self.icon_temp)

        surface = self.new_texture_from_image(self.icon_temp, 50, 50)
        image = new_icon(surface)

        return image

    def fill_from_executable(self, path):
        def set_title(title):
            if not self.entry_title.get_text().strip():
                self.set_title_silently(title)
                self._artwork_title = title
                self.get_artwork()

        def extract():
            title = extract_exe_title(path) or os.path.splitext(os.path.basename(path))[0]
            if title:
                idle_add_while_open(self.closed_event, set_title, title)
            if not self.steamgriddb_enabled:
                status = self.extract_shortcut_icon(path)
                idle_add_while_open(self.closed_event, self.apply_shortcut_icon_status, status)

        run_in_background(extract)

    def extract_shortcut_icon(self, path):
        os.makedirs(self.icon_directory, exist_ok=True)
        return extract_ico(path, self.icon_temp)

    def apply_shortcut_icon_status(self, status):
        if status == "ok":
            self.refresh_icon_preview()
        elif status == "no_icons":
            self.button_shortcut_icon.set_child(self.set_image_shortcut_icon())

    def on_combobox_steam_shortcut_user_changed(self, combobox):
        title = self.entry_title.get_text().strip()
        if not title:
            return
        steam_user = combobox.get_active_id()
        if hasattr(self.parent_window, 'check_steam_shortcut'):
            has_shortcut = self.parent_window.check_steam_shortcut(title, steam_user)
            self.checkbox_shortcut_steam.set_active(has_shortcut)

    def populate_steam_title_combobox(self, steam_user):
        new_combobox = IdComboBox()
        new_combobox.append(None, "")
        for appid, name in read_installed_games(steam_user):
            lname = name.lower()
            if any(keyword.lower() in lname for keyword in self.steam_title_filter_keywords):
                continue
            new_combobox.append(appid, name)
        new_combobox.disable_first_item_selection()
        new_combobox.set_hexpand(True)
        new_combobox.set_sensitive(bool(self.steam_users))
        new_combobox.connect("changed", self.on_combobox_steam_changed)

        old_combobox = self.combobox_steam_title
        if old_combobox is not None:
            parent = old_combobox.get_parent()
            if parent is not None:
                parent.remove(old_combobox)
                parent.attach(new_combobox, 0, 1, 4, 1)
            old_combobox.release()

        self.combobox_steam_title = new_combobox

    def on_combobox_steam_user_changed(self, combobox):
        steam_user = combobox.get_active_id()
        self.cleanup_fields()
        GLib.timeout_add(200, self._populate_steam_title_combobox_once, steam_user)

    def _populate_steam_title_combobox_once(self, steam_user):
        self.populate_steam_title_combobox(steam_user)
        return False

    def on_button_shortcut_icon_clicked(self, widget):
        if not self.validate_fields(entry="path"):
            return

        path = expand_path(self.entry_path.get_text())

        if os.path.isfile(path):
            os.makedirs(self.icon_directory, exist_ok=True)
            status = extract_ico(path, self.icon_converted)
            if status == "no_icons":
                self.button_shortcut_icon.set_child(self.set_image_shortcut_icon())

        choose_shortcut_icon(self)

    def check_existing_shortcut(self, gameid=None):
        title = self.entry_title.get_text().strip()
        if not gameid and not title:
            return

        title_formatted = gameid or format_title(title)
        desktop_file_path = f"{DESKTOP_DIR}/{title_formatted}.desktop"
        applications_shortcut_path = appmenu_shortcut_path(title_formatted)

        self.checkbox_shortcut_desktop.set_active(os.path.exists(desktop_file_path))
        self.checkbox_shortcut_appmenu.set_active(os.path.exists(applications_shortcut_path))

    def update_prefix_entry(self, entry):
        title_formatted = format_title(entry.get_text())
        prefix = f"{self.default_prefix}/{title_formatted}"
        self.entry_prefix.set_text(prefix)

    def on_button_winecfg_clicked(self, widget):
        self.set_sensitive(False)

        if not self.validate_fields(entry="prefix"):
            self.set_sensitive(True)
            return

        title = self.entry_title.get_text()
        prefix = expand_path(self.entry_prefix.get_text())
        title_formatted = format_title(title)
        runner = self.combobox_runner.get_active_id()

        command_parts = []

        if title_formatted:
            command_parts.append(f"LOG_DIR='{title_formatted}'")
        if prefix:
            command_parts.append(f"WINEPREFIX='{prefix}'")
        if runner:
            command_parts.append(f"PROTONPATH='{resolve_protonpath(runner)}'")

        command_parts.append(f"'{UMU_RUN}'")
        command_parts.append("'winecfg'")

        command = ' '.join(command_parts)

        print(command)

        def run_command():
            was_present = os.path.lexists(prefix)
            process = subprocess.Popen([sys.executable, "-m", "faugus.runner", command], env=subprocess_env())
            process.wait()
            if not was_present:
                GLib.idle_add(self.record_created_prefix, prefix)
            GLib.idle_add(self.set_sensitive, True)

        run_in_background(run_command)

    def on_button_winetricks_clicked(self, widget):
        self.set_sensitive(False)

        if not self.validate_fields(entry="prefix"):
            self.set_sensitive(True)
            return

        title = self.entry_title.get_text()
        prefix = expand_path(self.entry_prefix.get_text())
        title_formatted = format_title(title)
        runner = self.combobox_runner.get_active_id()

        command_parts = []

        if title_formatted:
            command_parts.append(f"LOG_DIR={title_formatted}")
        if prefix:
            command_parts.append(f"WINEPREFIX='{prefix}'")
        command_parts.append("GAMEID=winetricks-gui")
        command_parts.append("STORE=none")
        if runner:
            command_parts.append(f"PROTONPATH='{resolve_protonpath(runner)}'")

        command_parts.append(f"'{UMU_RUN}'")
        command_parts.append("''")

        command = ' '.join(command_parts)

        print(command)

        def run_command():
            was_present = os.path.lexists(prefix)
            process = subprocess.Popen([sys.executable, "-m", "faugus.runner", command, "winetricks"], env=subprocess_env())
            process.wait()
            if not was_present:
                GLib.idle_add(self.record_created_prefix, prefix)
            GLib.idle_add(self.set_sensitive, True)

        run_in_background(run_command)

    def on_button_search_clicked(self, widget):
        entry_value = self.entry_path.get_text()
        preferred_path = os.path.dirname(entry_value) if entry_value else None

        filechooser = new_file_chooser(
            self,
            _("Select the game executable"),
            Gtk.FileChooserAction.OPEN,
        )
        set_file_chooser_start_folder(filechooser, "game_exe", preferred_path)

        if self.combobox_launcher.get_active_id() != "linux":
            add_windows_file_filters(filechooser)

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                path = dialog_fc.get_file().get_path()

                self.fill_from_executable(path)
                self.entry_path.set_text(path)

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def on_button_search_prefix_clicked(self, widget):
        filechooser = new_file_chooser(
            self,
            _("Select a prefix location"),
            Gtk.FileChooserAction.SELECT_FOLDER,
        )

        filechooser.set_current_folder(Gio.File.new_for_path(expand_path(self.entry_prefix.get_text() or self.default_prefix)))

        def on_response(dialog_fc, response):
            if response == Gtk.ResponseType.ACCEPT:
                new_prefix = dialog_fc.get_file().get_path()
                self.default_prefix = new_prefix
                self.entry_prefix.set_text(self.default_prefix)

            destroy_and_release(dialog_fc)

        filechooser.connect("response", on_response)
        filechooser.present()

    def validate_fields(self, entry):
        title = self.entry_title.get_text()
        prefix = self.entry_prefix.get_text()
        path = self.entry_path.get_text()

        self.combobox_steam_title.remove_css_class("combobox")
        self.entry_title.remove_css_class("entry")
        self.entry_prefix.remove_css_class("entry")
        self.entry_path.remove_css_class("entry")

        self.validation_message.set_visible(False)
        missing_steam_title = (self.grid_steam_title.get_visible()
                               and self.combobox_steam_title.get_sensitive()
                               and not self.combobox_steam_title.get_active_text())
        if missing_steam_title:
            mark_invalid_widget(self.combobox_steam_title, "combobox")

        required = {
            "prefix": [(self.entry_title, title), (self.entry_prefix, prefix)],
            "path": [(self.entry_title, title), (self.entry_path, path)],
            "path+prefix": [(self.entry_title, title), (self.entry_path, path), (self.entry_prefix, prefix), (self.entry_title, format_title(title))],
        }.get(entry, [])
        invalid = [widget for widget, value in required if not value]
        for widget in invalid:
            mark_invalid_widget(widget)
        if invalid or missing_steam_title:
            self.tab_button_widgets[self.tab_names.index("page1")].set_active(True)
            self.validation_message.set_text(_("Complete the highlighted game details before saving."))
            self.validation_message.set_visible(True)
            (invalid[0] if invalid else self.combobox_steam_title).grab_focus()
            return False
        return True


class GameEditorPage(GameEditorContent, Gtk.Box):
    __gsignals__ = {"response": (GObject.SignalFlags.RUN_LAST, None, (int,))}

    def __init__(self, parent, interface_mode):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.build_game_editor(parent, interface_mode)

    def get_content_area(self):
        return self

    def present(self):
        pass

    def set_title(self, title):
        pass

    def response(self, response_id):
        self.emit("response", response_id)

    def _snapshot(self):
        result = []
        def visit(widget):
            if isinstance(widget, Gtk.SpinButton):
                result.append(("spin", widget.get_value()))
            elif isinstance(widget, Gtk.Range):
                result.append(("range", widget.get_value()))
            elif isinstance(widget, Gtk.DropDown):
                if widget is not self.combobox_settings:
                    result.append(("dropdown", widget.get_selected()))
            elif isinstance(widget, Gtk.Switch):
                result.append(("switch", widget.get_active()))
            elif isinstance(widget, Gtk.TextView):
                buffer = widget.get_buffer()
                result.append(("text", buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)))
            elif isinstance(widget, Gtk.Entry):
                result.append(("entry", widget.get_text()))
            elif isinstance(widget, (Gtk.CheckButton, Gtk.ToggleButton)):
                if widget not in self.tab_button_widgets:
                    result.append(("toggle", widget.get_active()))
            elif isinstance(widget, Gtk.ComboBox):
                result.append(("combo", widget.get_active_id()))
            child = widget.get_first_child()
            while child is not None:
                visit(child)
                child = child.get_next_sibling()
        visit(self)
        for name in ("addapp_enabled", "addapp", "addapp_delay", "addapp_first", "lossless_enabled", "lossless_multiplier", "lossless_flow", "lossless_performance", "lossless_hdr", "lossless_present", "launch_arguments", "pre_launch", "post_launch"):
            result.append((name, repr(getattr(self, name, None))))
        result.append(("presets", tuple(row[0] for row in self.launch_arguments_editor.store_presets)))
        for path in (self.cover_path_temp, self.banner_path_temp, self.icon_temp):
            try:
                stat = os.stat(path)
                result.append((path, stat.st_size, stat.st_mtime_ns))
            except OSError:
                result.append((path, None))
        return result

    def remember_initial_state(self):
        self.initial_state = self._snapshot()

    def has_unsaved_changes(self):
        return bool(self.created_prefixes) or self._snapshot() != self.initial_state


class AddGame(GameEditorContent, Gtk.Dialog):
    """Existing standalone game editor host."""
    def __init__(self, parent, interface_mode):
        super().__init__(title=_("New Game/App"), transient_for=parent)
        apply_titlebar_preference(self)
        self.add_css_class("launcher-dialog")
        self.add_css_class("add-game-window")
        hide_dialog_action_area(self)
        self.set_modal(True)
        self.set_resizable(True)
        self.build_game_editor(parent, interface_mode)


def build_desktop_file_content(title, exec_args, icon_path, working_directory, wm_class=None):
    if IS_FLATPAK:
        exec_line = f'Exec=flatpak run --command={LAUNCHER_PATH} io.github.faugus.faugus-launcher {LAUNCHER_MODULE_ARGS}{exec_args}\n'
    else:
        exec_line = f'Exec={LAUNCHER_PATH} {LAUNCHER_MODULE_ARGS}{exec_args}\n'

    return (
        f'[Desktop Entry]\n'
        f'Name={title}\n'
        f'{exec_line}'
        f'Icon={icon_path}\n'
        f'Type=Application\n'
        f'Categories=Game;\n'
        f'Path={working_directory}\n'
        + (f'StartupWMClass={wm_class}\n' if wm_class else '')
    )


def create_shortcuts_from_installer(prefix, existing_shortcuts):
    new_shortcuts = list_prefix_shortcuts(prefix) - existing_shortcuts
    resolved = resolve_new_shortcuts(prefix, new_shortcuts)
    best = pick_best_shortcut(resolved)
    if not best:
        return

    unix_path = best["target"]
    title = best["name"]
    on_desktop = any(r["on_desktop"] for r in resolved if r["target"] == unix_path)
    on_appmenu = any(r["on_appmenu"] for r in resolved if r["target"] == unix_path)
    if not (on_desktop or on_appmenu):
        return

    title_formatted = format_title(title)
    applications_shortcut_path = appmenu_shortcut_path(title_formatted)
    desktop_shortcut_path = f"{DESKTOP_DIR}/{title_formatted}.desktop"

    needs_appmenu = on_appmenu and not os.path.isfile(applications_shortcut_path)
    needs_desktop = on_desktop and not os.path.isfile(desktop_shortcut_path)
    if not (needs_appmenu or needs_desktop):
        return

    os.makedirs(SHORTCUT_ICONS_DIR, exist_ok=True)
    os.makedirs(APP_DIR, exist_ok=True)
    os.makedirs(DESKTOP_DIR, exist_ok=True)

    icon_final = os.path.join(SHORTCUT_ICONS_DIR, f"{title_formatted}.png")
    status = extract_ico(unix_path, icon_final)
    icon_path = icon_final if status == "ok" else FAUGUS_PNG

    game_directory = os.path.dirname(unix_path)

    desktop_file_content = build_desktop_file_content(
        title, f'"{unix_path}"', icon_path, game_directory
    )

    for needed, shortcut_path in ((needs_appmenu, applications_shortcut_path), (needs_desktop, desktop_shortcut_path)):
        if needed:
            with open(shortcut_path, 'w') as f:
                f.write(desktop_file_content)
            os.chmod(shortcut_path, 0o755)


def run_file(file_path):
    cfg = ConfigManager()

    default_prefix = cfg.config.get('default-prefix', '').strip('"')
    mangohud = cfg.config.get('mangohud', 'False') == 'True'
    gamemode = cfg.config.get('gamemode', 'False') == 'True'
    sdl_enabled = cfg.config.get('sdl-enabled', 'False') == 'True'
    no_sleep = cfg.config.get('no-sleep-enabled', 'False') == 'True'
    wayland = cfg.config.get('wayland', 'False') == 'True'
    wow64 = cfg.config.get('wow64', 'False') == 'True'
    gpu = cfg.config.get('gpu', '').strip('"')
    default_runner = cfg.config.get('default-runner', '').strip('"')
    auto_create_shortcuts = cfg.config.get('auto-create-shortcuts', 'False') == 'True'

    if file_path.endswith(".reg"):
        mangohud = False
        gamemode = False
        sdl_enabled = False
        no_sleep = False

    file_dir = os.path.dirname(os.path.abspath(file_path))
    prefix = f"{expand_path(default_prefix)}/default"
    command_parts = []

    if sdl_enabled:
        command_parts.append("PROTON_PREFER_SDL=1")
    if no_sleep:
        command_parts.append("NO_SLEEP=1")
    if wayland:
        command_parts.append("PROTON_ENABLE_WAYLAND=1")
    if wow64:
        command_parts.append("PROTON_USE_WOW64=1")
    if gpu:
        command_parts.append(f'FAUGUS_GPU="{gpu}"')
    command_parts.append(f'WINEPREFIX="{prefix}"')
    if default_runner:
        command_parts.append(f'PROTONPATH="{resolve_protonpath(default_runner)}"')
    if gamemode:
        command_parts.append("gamemoderun")
    if mangohud:
        command_parts.append("mangohud")
    command_parts.append(f'"{UMU_RUN}"')
    if file_path.endswith(".reg"):
        command_parts.append(f'regedit "{file_path}"')
    else:
        command_parts.append(f'"{file_path}"')

    command = ' '.join(command_parts)

    if auto_create_shortcuts and not file_path.endswith(".reg"):
        existing_shortcuts = list_prefix_shortcuts(prefix)
        process = subprocess.Popen([sys.executable, "-m", "faugus.runner", command], cwd=file_dir, env=subprocess_env())
        process.wait()

        for attempt in range(10):
            if list_prefix_shortcuts(prefix) - existing_shortcuts or attempt == 9:
                break
            threading.Event().wait(2)

        create_shortcuts_from_installer(prefix, existing_shortcuts)
    else:
        subprocess.Popen([sys.executable, "-m", "faugus.runner", command], cwd=file_dir, env=subprocess_env())


def main():
    suppress_adwaita_theme_warning()

    start_hidden = "--hide" in sys.argv
    console_mode = "--console" in sys.argv
    sys.argv = [arg for arg in sys.argv if arg not in ("--hide", "--console", "--ui-child")]

    if len(sys.argv) == 2:
        run_file(sys.argv[1])
        sys.exit(0)

    app = FaugusApp(start_hidden, console_mode)
    app.run(sys.argv)


def prefixes_count(prefix):
    games = load_json_file(GAMES_JSON)
    return sum(1 for x in games if x.get("prefix") == prefix) - 1


if __name__ == "__main__":
    main()
