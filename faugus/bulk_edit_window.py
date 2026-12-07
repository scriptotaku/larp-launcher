"""GTK form for applying a few common fields to multiple games."""

from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from faugus.performance_presets import PRESETS
from faugus.window_utils import utility_header


class BulkEditWindow(Gtk.Window):
    def __init__(self, parent, count, on_apply):
        super().__init__(title=f"Bulk edit ({count} games)", transient_for=parent, modal=True)
        utility_header(self, f"Bulk edit ({count} games)")
        self.on_apply = on_apply
        self.set_default_size(500, 360)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(18); box.set_margin_bottom(18)
        box.set_margin_start(18); box.set_margin_end(18)
        box.append(Gtk.Label(label="Blank fields are left unchanged.", xalign=0))
        self.category = Gtk.Entry(placeholder_text="Category")
        self.tags = Gtk.Entry(placeholder_text="Tags (comma separated)")
        self.runner = Gtk.Entry(placeholder_text="Runner")
        self.prefix = Gtk.Entry(placeholder_text="Prefix")
        for entry in (self.category, self.tags, self.runner, self.prefix):
            box.append(entry)
        self.preset = Gtk.DropDown.new_from_strings(["Leave unchanged", *PRESETS.keys()])
        box.append(self.preset)
        self.replace_tags = Gtk.CheckButton(label="Replace tags instead of merging")
        box.append(self.replace_tags)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cancel = Gtk.Button(label="Cancel")
        apply = Gtk.Button(label="Apply changes")
        apply.add_css_class("suggested-action")
        cancel.connect("clicked", lambda *_: self.close())
        apply.connect("clicked", self._apply)
        actions.append(cancel); actions.append(apply); box.append(actions)
        self.set_child(box)

    def _apply(self, *_):
        selected = self.preset.get_selected_item()
        preset = selected.get_string() if selected else "Leave unchanged"
        self.on_apply({
            "category": self.category.get_text() or None,
            "tags": self.tags.get_text() or None,
            "runner": self.runner.get_text() or None,
            "prefix": self.prefix.get_text() or None,
            "performance_preset": None if preset == "Leave unchanged" else preset,
            "replace_tags": self.replace_tags.get_active(),
        })
        self.close()
