"""Focused details and optional Home surfaces, outside the approved library grid."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango

from faugus.game_catalog import CatalogError
from faugus.path_manager import BANNERS_DIR, LOGS_DIR
from PIL import Image


def label(text, css=None, wrap=False):
    widget = Gtk.Label(label=str(text or ""), xalign=0, wrap=wrap)
    if css:
        widget.add_css_class(css)
    return widget


def button(text, callback, icon=None, primary=False):
    widget = Gtk.Button()
    box = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    if icon:
        box.append(Gtk.Image.new_from_icon_name(icon))
    if text:
        box.append(Gtk.Label(label=text))
    widget.set_child(box)
    widget.connect("clicked", callback)
    if primary:
        widget.add_css_class("suggested-action")
    return widget


def landscape(owner, game):
    # A portrait cover is never stretched into a landscape hero.
    local = Path(BANNERS_DIR) / (str(game.gameid) + ".png")
    if local.is_file():
        try:
            with Image.open(local) as image:
                if image.width > image.height:
                    return str(local)
        except (OSError, ValueError):
            pass
    path = owner.catalog.get(game).get("artwork", "")
    return path if path and Path(path).is_file() else ""


def picture(path, width=1, height=260):
    image = Gtk.Picture.new_for_filename(path)
    image.set_can_shrink(True)
    image.set_content_fit(Gtk.ContentFit.COVER)
    image.set_size_request(width, height)
    image.set_hexpand(True)
    image.set_halign(Gtk.Align.FILL)
    image.set_overflow(Gtk.Overflow.HIDDEN)
    image.add_css_class("landscape-art")
    return image


def last_played(game):
    value = getattr(game, "last_played", "")
    if not value:
        return "Not played yet"
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y")
    except (ValueError, TypeError):
        return "Not recorded"


class GameDetails(Gtk.Box):
    def __init__(self, owner, game):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.owner, self.game = owner, game
        self.add_css_class("game-details")
        self.set_hexpand(True)
        toolbar = Gtk.Box(spacing=12)
        toolbar.add_css_class("details-toolbar")
        previous = getattr(owner, "_details_return_page", "library")
        back_label = {"home": "Back to home", "sessions": "Back to sessions",
                      "collections": "Back to collections", "storage": "Back to storage"}.get(previous, "Back to library")
        toolbar.append(button(back_label, lambda *_: owner.return_from_details(), "go-previous-symbolic"))
        self.trail = label(owner.catalog.title(game), "detail-trail")
        self.trail.set_ellipsize(Pango.EllipsizeMode.END)
        self.trail.set_hexpand(True)
        toolbar.append(self.trail)
        toolbar.append(button("Game settings", lambda *_: owner.on_button_edit_clicked(game), "preferences-system-symbolic"))
        self.append(toolbar)
        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(self.scroll)
        self.render()
        self.add_tick_callback(self.adapt_width)

    def adapt_width(self, *_):
        compact = self.get_width() < 850
        self.columns.set_orientation(Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL)
        self.source_row.set_orientation(Gtk.Orientation.VERTICAL if compact else Gtk.Orientation.HORIZONTAL)
        return True

    def render(self):
        owner, game = self.owner, self.game
        adjustment = self.scroll.get_vadjustment()
        old_position = adjustment.get_value()
        self._render_generation = getattr(self, "_render_generation", 0) + 1
        generation = self._render_generation
        self.trail.set_text(owner.catalog.title(game))
        data = owner.catalog.get(game)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        body.add_css_class("details-body")
        self.scroll.set_child(body)
        if old_position:
            def restore_position(*_args):
                if generation == self._render_generation:
                    adjustment.set_value(old_position)
                return False
            self.add_tick_callback(restore_position)
        art = landscape(owner, game)
        if art:
            hero = picture(art, height=270)
            hero.update_property([Gtk.AccessibleProperty.LABEL], [f"Landscape artwork for {owner.catalog.title(game)}"])
            body.append(hero)
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        eyebrow = " · ".join([*data.get("genres", [])[:2], data.get("release_date", "")])
        identity.append(label(eyebrow or "YOUR LIBRARY", "detail-eyebrow"))
        title = label(owner.catalog.title(game), "detail-title", True)
        title.set_selectable(True)
        identity.append(title)
        body.append(identity)
        actions = Gtk.Box(spacing=10)
        self.play = button("Play", lambda *_: owner.on_button_play_clicked(game=game), "media-playback-start-symbolic", True)
        self.play.set_size_request(140, 42)
        actions.append(self.play)
        self.favorite = button("Favorite", lambda *_: owner.toggle_game_favorite(game), "starred-symbolic")
        actions.append(self.favorite)
        actions.append(button("Tags & notes", lambda *_: owner.edit_library_metadata(game), "document-edit-symbolic"))
        menu = button("", lambda b: owner.open_game_actions(game, b), "view-more-symbolic")
        menu.set_tooltip_text("More game actions")
        menu.update_property([Gtk.AccessibleProperty.LABEL], ["More game actions"])
        actions.append(menu)
        self.status = label("", "detail-status")
        self.status.set_hexpand(True)
        self.status.set_halign(Gtk.Align.START)
        body.append(actions)
        body.append(self.status)
        facts = Gtk.Box(spacing=28)
        facts.add_css_class("detail-facts")
        for name, value in (("PLAYTIME", owner.format_playtime_display(game.playtime) or "Not played yet"),
                            ("LAST PLAYED", last_played(game)),
                            ("RUNNER", game.runner or "Default runner")):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
            column.append(label(name, "detail-fact-label"))
            column.append(label(value, "detail-fact-value", True))
            facts.append(column)
        body.append(facts)
        columns = Gtk.Box(spacing=28)
        self.columns = columns
        overview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True)
        overview.append(label("About this game", "detail-section-title"))
        about = data.get("description") or "Game information hasn’t been retrieved yet. Match this game to the catalog to add its overview and landscape artwork."
        description = label(about, "detail-description", True)
        description.set_max_width_chars(80)
        description.set_selectable(True)
        overview.append(description)
        if game.notes:
            overview.append(label("Your notes", "detail-section-title"))
            overview.append(label(game.notes, "detail-description", True))
        if game.tags:
            tags = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6)
            tags.set_min_children_per_line(1)
            tags.set_max_children_per_line(8)
            for tag in game.tags:
                tags.append(label(tag, "detail-tag"))
            overview.append(tags)
        shortcuts = Gtk.Box(spacing=8)
        shortcuts.append(button("Launch diagnostics", lambda *_: owner.open_game_diagnostics(game), "dialog-information-symbolic"))
        if any((Path(LOGS_DIR) / str(game.gameid) / name).is_file() for name in ("proton.log", "umu.log")):
            shortcuts.append(button("Game logs", lambda *_: owner.show_game_logs(game), "text-x-generic-symbolic"))
        shortcuts.append(button("Session history", lambda *_: owner.on_button_session_center_clicked(None), "document-open-recent-symbolic"))
        overview.append(shortcuts)
        columns.append(overview)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        info.add_css_class("detail-info")
        info.set_size_request(210, -1)
        info.set_valign(Gtk.Align.START)
        for name, value in (("Developer", ", ".join(data.get("developers", []))),
                            ("Publisher", ", ".join(data.get("publishers", []))),
                            ("Source", game.source or "Local game"),
                            ("Compatibility", f"Your rating · {game.rating}/5" if game.rating else "Not rated")):
            if value:
                fact = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                fact.append(label(name, "detail-fact-label"))
                value_label = label(value, "detail-description", True)
                value_label.set_max_width_chars(24)
                fact.append(value_label)
                info.append(fact)
        columns.append(info)
        body.append(columns)
        metadata = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        metadata.add_css_class("metadata-source")
        source_row = Gtk.Box(spacing=10)
        self.source_row = source_row
        self.fetch_button = button("Refresh game information" if data else "Find game information", lambda *_: self.fetch(), "view-refresh-symbolic")
        source_row.append(self.fetch_button)
        self.fetch_status = label(("Game information saved. Artwork unavailable; refresh to retry." if data.get("artwork_error") else "Information and artwork from Steam") if data else "Search sends this game's title to Steam.", "preferences-description", True)
        self.fetch_status.set_hexpand(True)
        source_row.append(self.fetch_status)
        if data.get("source_url"):
            source_row.append(Gtk.LinkButton.new_with_label(data["source_url"], "View source"))
        metadata.append(source_row)
        match = Gtk.Expander(label="Identify with a Steam app ID")
        match_row = Gtk.Box(spacing=8)
        self.app_id = Gtk.Entry(placeholder_text="Steam app ID, for example 1091500", hexpand=True)
        self.app_id.set_input_purpose(Gtk.InputPurpose.DIGITS)
        match_row.append(self.app_id)
        self.match_button = button("Match game", lambda *_: self.fetch(self.app_id.get_text().strip()))
        match_row.append(self.match_button)
        match.set_child(match_row)
        metadata.append(match)
        body.append(metadata)
        fetching = getattr(self, "fetching", False)
        self.fetch_button.set_sensitive(not fetching)
        self.match_button.set_sensitive(not fetching)
        self.app_id.set_sensitive(not fetching)
        if fetching:
            self.fetch_status.set_text("Retrieving game information and landscape artwork…")
        self.refresh_state()

    def refresh_state(self):
        game, owner = self.game, self.owner
        running = game.gameid in owner.running
        launching = game.gameid in getattr(owner, "launching_games", set())
        box = self.play.get_child()
        box.get_first_child().set_from_icon_name("media-playback-stop-symbolic" if running and not launching else "media-playback-start-symbolic")
        box.get_last_child().set_text("Launching…" if launching else ("Stop" if running else "Play"))
        self.play.set_sensitive(not launching)
        self.status.set_visible(running or launching)
        self.favorite.get_child().get_last_child().set_text("Favorited" if game.favorite else "Favorite")
        if game.favorite:
            self.favorite.add_css_class("is-favorite")
        else:
            self.favorite.remove_css_class("is-favorite")
        self.status.set_text("Starting your game…" if launching else ("Running · session in progress" if running else ""))

    def fetch(self, app_id=None):
        if getattr(self, "fetching", False):
            return
        self.fetching = True
        self.match_button.set_sensitive(False)
        self.app_id.set_sensitive(False)
        self.fetch_button.set_sensitive(False)
        self.fetch_status.set_text("Retrieving game information and landscape artwork…")
        generation = object()
        self.fetch_generation = generation
        def worker():
            try:
                self.owner.catalog.fetch(self.game, app_id or None)
                error = ""
            except (CatalogError, OSError, ValueError) as exception:
                error = str(exception)
            GLib.idle_add(finish, error)
        def finish(error):
            if generation is not getattr(self, "fetch_generation", None):
                return False
            self.fetching = False
            if error:
                self.fetch_button.set_sensitive(True)
                self.match_button.set_sensitive(True)
                self.app_id.set_sensitive(True)
                self.fetch_status.set_text(error)
            else:
                self.render()
                self.owner.refresh_catalog_titles()
            return False
        threading.Thread(target=worker, daemon=True, name="larp-catalog").start()


class HomePage(Gtk.Box):
    def __init__(self, owner):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.owner = owner
        toolbar = Gtk.Box(spacing=10)
        toolbar.add_css_class("details-toolbar")
        name = label("LARP / HOME", "detail-eyebrow")
        name.set_hexpand(True)
        toolbar.append(name)
        toolbar.append(button("Open library", lambda *_: owner.show_library(), "view-grid-symbolic"))
        self.append(toolbar)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        self.body.add_css_class("home-body")
        scroll.set_child(self.body)
        self.append(scroll)
        self.refresh()

    def refresh(self):
        child = self.body.get_first_child()
        while child:
            self.body.remove(child)
            child = self.body.get_first_child()
        owner = self.owner
        self.body.append(label("Your next session", "detail-title"))
        self.body.append(label("A quiet place to pick up a game and get playing.", "detail-description"))
        games = list(owner.games)
        by_id = {str(game.gameid): game for game in games}
        running = [g for g in games if g.gameid in owner.running]
        recent = sorted((g for g in games if g.last_played or g.playtime), key=lambda g: g.last_played or "", reverse=True)
        queued = [by_id[str(gid)] for gid in owner.launch_queue if str(gid) in by_id]
        used = set()
        for heading, candidates in (("Running now", running), ("Continue playing", recent[:3]),
                                    ("Queued for later", queued[:3]),
                                    ("Up next", sorted(games, key=lambda g: (not g.favorite, g.playtime > 0, owner.catalog.title(g))))):
            selected = [g for g in candidates if g.gameid not in used][:3]
            if not selected:
                continue
            self.body.append(label(heading, "detail-section-title"))
            for game in selected:
                used.add(game.gameid)
                row = Gtk.Box(spacing=18)
                row.add_css_class("home-game-row")
                art = landscape(owner, game)
                if art:
                    image = picture(art, 160, 90)
                else:
                    image = Gtk.Picture.new_for_filename(game.cover) if Path(game.cover).is_file() else Gtk.Image.new_from_icon_name("applications-games-symbolic")
                    if isinstance(image, Gtk.Picture):
                        image.set_can_shrink(True)
                        image.set_content_fit(Gtk.ContentFit.COVER)
                    image.set_size_request(110, 90)
                image.set_hexpand(False)
                art_frame = Gtk.Overlay(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
                art_frame.set_size_request(160, 90)
                art_frame.set_child(Gtk.Box())
                art_frame.add_overlay(image)
                art_frame.set_measure_overlay(image, False)
                art_frame.set_overflow(Gtk.Overflow.HIDDEN)
                row.append(art_frame)
                copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, valign=Gtk.Align.CENTER, hexpand=True)
                name = button(owner.catalog.title(game), lambda _, g=game: owner.show_game_details(g))
                name.get_child().get_last_child().set_ellipsize(Pango.EllipsizeMode.END)
                name.get_child().get_last_child().set_max_width_chars(28)
                name.add_css_class("home-game-title")
                name.set_halign(Gtk.Align.START)
                copy.append(name)
                copy.append(label("Running now" if game.gameid in owner.running else (f"Last played {last_played(game)}" if game.last_played else "Ready for a first session"), "detail-description"))
                row.append(copy)
                launching = game.gameid in owner.launching_games
                play = button("Launching…" if launching else ("Stop" if game.gameid in owner.running else "Play"), lambda _, g=game: owner.on_button_play_clicked(game=g), "media-playback-stop-symbolic" if game.gameid in owner.running and not launching else "media-playback-start-symbolic")
                play.set_sensitive(not launching)
                play.set_valign(Gtk.Align.CENTER)
                row.append(play)
                self.body.append(row)
        if not games:
            self.body.append(label("Your library starts here", "detail-section-title"))
            self.body.append(button("Import games", lambda *_: owner.on_button_import_clicked(None), "document-open-symbolic", True))
