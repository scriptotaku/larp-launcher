"""Integrated collection browsing and editing using the existing saved-query store."""
from __future__ import annotations

import json
from pathlib import Path
import shlex

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from faugus.collections import Collection, collection_games, load_collections, update_collections
from faugus.premium_views import button, label


class CollectionsPage(Gtk.Box):
    FILTERS = (("All games", ""), ("Favorites", "is:favorite"),
               ("Never played", "is:never-played"), ("Played", "is:played"),
               ("Imported", "is:imported"), ("Missing installation", "is:missing"))

    def __init__(self, owner, path):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner, self.path = owner, Path(path)
        self.add_css_class("collections-page")
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(self.scroll)
        self.current = None
        self.show_index()

    def _body(self):
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        body.add_css_class("collections-body")
        self.scroll.set_child(body)
        return body

    def _read(self):
        # Do not replace a damaged collection file with an empty list.
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if set(raw) != {"collections"} or not isinstance(raw["collections"], list):
                    raise ValueError("The saved collections file has an unexpected format.")
                raw = raw["collections"]
            if not isinstance(raw, list):
                raise ValueError("The saved collections file has an unexpected format.")
            names = set()
            for item in raw:
                if not isinstance(item, dict) or set(item) - {"name", "query"} or not isinstance(item.get("name"), str) or not isinstance(item.get("query", ""), str):
                    raise ValueError("A saved collection has an unsupported format.")
                key = item["name"].strip().casefold()
                if not key or key in names:
                    raise ValueError("Saved collection names must be unique.")
                names.add(key)
        return load_collections(self.path)

    def show_index(self, message=""):
        self.current = None
        body = self._body()
        head = Gtk.Box(spacing=16)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        heading.append(label("Collections", "brand-title"))
        heading.append(label("Organize games with collections that update as your library changes.", "brand-subtitle", True))
        head.append(heading)
        create = button("Create collection", lambda *_: self.show_editor(), "list-add-symbolic", True)
        create.set_valign(Gtk.Align.START)
        head.append(create)
        body.append(head)
        if message:
            body.append(label(message, "brand-subtitle", True))
        try:
            collections = self._read()
        except (OSError, ValueError, json.JSONDecodeError):
            body.append(label("Collections could not be read. Your saved file has not been changed.", "collection-error", True))
            return
        if not collections:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            empty.add_css_class("session-empty")
            icon = Gtk.Image.new_from_icon_name("folder-symbolic")
            icon.set_pixel_size(28)
            empty.append(icon)
            empty.append(Gtk.Label(label="Create your first collection", css_classes=["detail-section-title"]))
            empty.append(Gtk.Label(label="Group favorites, unplayed games, or titles with a shared tag.", wrap=True, css_classes=["brand-subtitle"]))
            body.append(empty)
            return
        body.append(label(f"{len(collections)} collection" + ("" if len(collections) == 1 else "s"), "brand-subtitle"))
        for collection in collections:
            row = Gtk.Box(spacing=16)
            row.add_css_class("collection-row")
            icon = Gtk.Image.new_from_icon_name("folder-symbolic")
            icon.set_pixel_size(24)
            row.append(icon)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
            title = button(collection.name, lambda _, c=collection: self.show_collection(c))
            title.add_css_class("collection-title")
            title.set_halign(Gtk.Align.START)
            content.append(title)
            count = len(collection_games(collection, self.owner.games))
            content.append(label(f"{count} game" + ("" if count == 1 else "s"), "brand-subtitle"))
            row.append(content)
            row.append(button("Edit", lambda _, c=collection: self.show_editor(c)))
            row.append(button("Open", lambda _, c=collection: self.show_collection(c), "go-next-symbolic"))
            body.append(row)

    def show_collection(self, collection):
        self.current = collection
        body = self._body()
        toolbar = Gtk.Box(spacing=12)
        toolbar.append(button("Collections", lambda *_: self.show_index(), "go-previous-symbolic"))
        title = label(collection.name, "detail-trail")
        title.set_hexpand(True)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        toolbar.append(title)
        toolbar.append(button("Edit collection", lambda *_: self.show_editor(collection), "document-edit-symbolic"))
        body.append(toolbar)
        body.append(label(collection.name, "brand-title", True))
        games = collection_games(collection, self.owner.games)
        body.append(label(f"{len(games)} game" + ("" if len(games) == 1 else "s"), "brand-subtitle"))
        if not games:
            body.append(label("No games match this collection yet. Edit its filters or add games to your library.", "brand-subtitle", True))
            return
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=20, row_spacing=20,
                           min_children_per_line=1, max_children_per_line=20, homogeneous=True)
        grid.set_halign(Gtk.Align.START)
        grid.set_hexpand(False)
        grid.set_valign(Gtk.Align.START)
        self.game_play_buttons = {}
        self.game_art_buttons = {}
        for game in games:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.set_size_request(184, -1)
            art = Gtk.Button()
            art.add_css_class("collection-art-button")
            art.set_tooltip_text(f"View {self.owner.catalog.title(game)}")
            image = Gtk.Picture.new_for_filename(game.cover) if Path(game.cover).is_file() else Gtk.Picture()
            image.set_can_shrink(True)
            image.set_content_fit(Gtk.ContentFit.COVER)
            image.set_hexpand(True)
            image.set_vexpand(True)
            image.add_css_class("cover-art")
            frame = Gtk.Overlay()
            frame.set_size_request(184, 276)
            frame.set_child(Gtk.Box())
            frame.add_overlay(image)
            frame.set_measure_overlay(image, False)
            if not Path(game.cover).is_file():
                fallback = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.FILL, valign=Gtk.Align.FILL)
                fallback.add_css_class("missing-cover")
                monogram = Gtk.Label(label="".join(word[0] for word in game.title.split()[:2]).upper(), valign=Gtk.Align.CENTER, vexpand=True)
                monogram.add_css_class("cover-monogram")
                fallback.append(monogram)
                frame.add_overlay(fallback)
            frame.set_overflow(Gtk.Overflow.HIDDEN)
            art.set_child(frame)
            art.connect("clicked", lambda _, g=game: self.owner.show_game_details(g))
            card.append(art)
            self.game_art_buttons[game.gameid] = art
            title = label(self.owner.catalog.title(game), "session-title")
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(18)
            title.set_tooltip_text(self.owner.catalog.title(game))
            card.append(title)
            play = button("Stop" if game.gameid in self.owner.running else "Play", lambda _, g=game: self.owner.on_button_play_clicked(game=g),
                          "media-playback-stop-symbolic" if game.gameid in self.owner.running else "media-playback-start-symbolic")
            card.append(play)
            self.game_play_buttons[game.gameid] = play
            grid.append(card)
        body.append(grid)

    def refresh_game_states(self):
        for game_id, control in getattr(self, "game_play_buttons", {}).items():
            running = game_id in self.owner.running
            launching = game_id in self.owner.launching_games
            content = control.get_child()
            content.get_first_child().set_from_icon_name("media-playback-stop-symbolic" if running and not launching else "media-playback-start-symbolic")
            content.get_last_child().set_text("Launching…" if launching else ("Stop" if running else "Play"))
            control.set_sensitive(not launching)

    def show_editor(self, collection=None):
        body = self._body()
        back = button("Back to collections", lambda *_: self.show_collection(collection) if collection else self.show_index(), "go-previous-symbolic")
        back.set_halign(Gtk.Align.START)
        body.append(back)
        body.append(label("Edit collection" if collection else "Create collection", "brand-title"))
        body.append(label("Choose which games appear. Collections update automatically as your library changes.", "brand-subtitle", True))
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        form.add_css_class("collection-form")
        form.append(label("Collection name", "detail-section-title"))
        name = Gtk.Entry(placeholder_text="For example, Ready to play", hexpand=True)
        name.set_text(collection.name if collection else "")
        self.name_entry = name
        form.append(name)
        form.append(label("Games to include", "detail-section-title"))
        choices = Gtk.DropDown.new_from_strings([item[0] for item in self.FILTERS])
        form.append(choices)
        self.filter_choice = choices
        form.append(label("Tag contains (optional)", "brand-subtitle"))
        tag = Gtk.Entry(placeholder_text="For example, co-op", hexpand=True)
        form.append(tag)
        self.tag_entry = tag
        advanced = Gtk.Expander(label="Advanced search query")
        query = Gtk.Entry(placeholder_text="Optional advanced library query", hexpand=True)
        advanced.set_child(query)
        self.query_entry = query
        form.append(advanced)
        if collection:
            # Existing arbitrary queries must be shown and preserved verbatim.
            advanced.set_expanded(True)
            query.set_text(collection.query)
        status = label("", "collection-error", True)
        form.append(status)
        self.status = status
        actions = Gtk.Box(spacing=8)
        actions.set_halign(Gtk.Align.END)
        if collection:
            remove = button("Remove collection", lambda *_: self.confirm_remove(collection))
            remove.add_css_class("destructive-action")
            actions.append(remove)
        actions.append(button("Cancel", lambda *_: self.show_collection(collection) if collection else self.show_index()))
        def save(*_):
            raw_name = name.get_text().strip()
            if not raw_name:
                status.set_text("Enter a collection name.")
                return
            parts = [self.FILTERS[choices.get_selected()][1]]
            if tag.get_text().strip():
                parts.append("tag:" + shlex.quote(tag.get_text().strip()))
            if query.get_text().strip():
                parts.append(query.get_text().strip())
            try:
                result = Collection(raw_name, " ".join(part for part in parts if part))
                def change(existing):
                    if any(c.name.casefold() == raw_name.casefold() and (not collection or c.name.casefold() != collection.name.casefold()) for c in existing):
                        raise ValueError("A collection with this name already exists.")
                    if collection:
                        existing = [c for c in existing if c.name.casefold() != collection.name.casefold()]
                    return [*existing, result]
                update_collections(self.path, change)
            except (OSError, ValueError, json.JSONDecodeError) as error:
                status.set_text(str(error) if isinstance(error, ValueError) else "Could not save the collection. Check that the saved file is accessible.")
                return
            self.show_index("Collection saved.")
        self.save_button = button("Save collection", save, primary=True)
        actions.append(self.save_button)
        form.append(actions)
        body.append(form)

    def confirm_remove(self, collection):
        dialog = Gtk.MessageDialog(transient_for=self.owner, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text="Remove this collection?")
        dialog.set_secondary_text("Your games and their files will remain in your library.")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Remove collection", Gtk.ResponseType.ACCEPT)
        def response(d, result):
            d.destroy()
            if result != Gtk.ResponseType.ACCEPT:
                return
            try:
                update_collections(self.path, lambda collections: [c for c in collections if c.name.casefold() != collection.name.casefold()])
            except (OSError, ValueError, json.JSONDecodeError):
                self.show_index("The collection could not be removed.")
                return
            self.show_index("Collection removed.")
        dialog.connect("response", response)
        dialog.present()
