"""GTK editor for local query-backed library collections."""

from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from faugus.collections import Collection, load_collections, save_collections, upsert_collection
from faugus.window_utils import utility_header


class CollectionsWindow(Gtk.Window):
    def __init__(self, parent, path, on_changed=None):
        super().__init__(title="Custom collections", transient_for=parent, modal=True)
        self.set_default_size(620, 480)
        self.path = path
        self.on_changed = on_changed
        self.collections = load_collections(path)
        utility_header(self, "Custom collections")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.set_child(root)

        intro = Gtk.Label(
            label="Collections are saved searches. Use the same filters as the library search, such as is:favorite or tag:coop.",
            xalign=0,
            wrap=True,
        )
        intro.add_css_class("dim-label")
        root.append(intro)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        scrolled = Gtk.ScrolledWindow(vexpand=True)
        list_overlay = Gtk.Overlay()
        list_overlay.set_child(self.listbox)
        self.empty = Gtk.Label(label="No collections yet\nSave a search below to organize your library.", wrap=True, justify=Gtk.Justification.CENTER)
        self.empty.add_css_class("preferences-description")
        self.empty.set_can_target(False)
        list_overlay.add_overlay(self.empty)
        scrolled.set_child(list_overlay)
        root.append(scrolled)

        form = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.name_entry = Gtk.Entry(placeholder_text="Collection name")
        self.name_entry.set_hexpand(True)
        self.query_entry = Gtk.Entry(placeholder_text="Search query, e.g. is:favorite tag:coop")
        self.query_entry.set_hexpand(True)
        form.attach(Gtk.Label(label="Collection name", xalign=0), 0, 0, 1, 1)
        form.attach(self.name_entry, 0, 1, 2, 1)
        form.attach(Gtk.Label(label="Search query", xalign=0), 0, 2, 1, 1)
        form.attach(self.query_entry, 0, 3, 2, 1)
        add = Gtk.Button(label="Save collection")
        add.add_css_class("suggested-action")
        add.connect("clicked", self._save_collection)
        form.attach(add, 1, 4, 1, 1)
        add.set_halign(Gtk.Align.END)
        root.append(form)
        self.status = Gtk.Label(xalign=0)
        root.append(self.status)
        self._reload()

    def _reload(self):
        self.empty.set_visible(not self.collections)
        child = self.listbox.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.listbox.remove(child)
            child = following
        for collection in self.collections:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=8)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(10)
            box.set_margin_end(10)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            labels.append(Gtk.Label(label=collection.name, xalign=0))
            labels.append(Gtk.Label(label=collection.query or "All games", xalign=0, css_classes=["dim-label"]))
            box.append(labels)
            remove = Gtk.Button(label="Remove")
            remove.connect("clicked", self._remove_collection, collection.name)
            box.append(remove)
            row.set_child(box)
            self.listbox.append(row)

    def _save_collection(self, _button):
        name = self.name_entry.get_text().strip()
        query = self.query_entry.get_text().strip()
        try:
            self.collections = upsert_collection(self.collections, name, query)
            self.collections = save_collections(self.path, self.collections)
        except (OSError, ValueError) as error:
            self.status.set_text(f"Could not save collection: {error}")
            return
        self.name_entry.set_text("")
        self.query_entry.set_text("")
        self.status.set_text("Collection saved.")
        self._reload()
        if self.on_changed:
            self.on_changed(self.collections)
    def _remove_collection(self, _button, name):
        self.collections = [item for item in self.collections if item.name.casefold() != name.casefold()]
        try:
            self.collections = save_collections(self.path, self.collections)
        except OSError as error:
            self.status.set_text(f"Could not remove collection: {error}")
            return
        self.status.set_text("Collection removed.")
        self._reload()
        if self.on_changed:
            self.on_changed(self.collections)
