"""GTK storage report window."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.storage import collect_storage_report, format_bytes


class StorageWindow(Gtk.Window):
    def __init__(self, parent, games, backup_root, logs_root):
        super().__init__(title="Storage usage", transient_for=parent, modal=True)
        self.set_default_size(620, 520)
        self.games = list(games or [])
        self.backup_root = backup_root
        self.logs_root = logs_root

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(18)
        root.set_margin_end(18)
        self.set_child(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Storage usage")
        title.add_css_class("title-2")
        title.set_halign(Gtk.Align.START)
        title.set_hexpand(True)
        header.append(title)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text("Recalculate storage")
        refresh.connect("clicked", lambda *_: self.refresh())
        header.append(refresh)
        root.append(header)

        self.summary = Gtk.Label(label="Calculating…", xalign=0)
        self.summary.set_wrap(True)
        root.append(self.summary)
        self.warning = Gtk.Label(label="", xalign=0)
        self.warning.add_css_class("warning")
        self.warning.set_wrap(True)
        root.append(self.warning)

        self.spinner = Gtk.Spinner()
        root.append(self.spinner)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroll.set_child(self.rows)
        root.append(scroll)
        self.refresh()

    def refresh(self):
        self.spinner.start()
        self.summary.set_text("Calculating…")
        self.warning.set_text("")
        child = self.rows.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.rows.remove(child)
            child = following

        def worker():
            report = collect_storage_report(self.games, self.backup_root, self.logs_root)
            GLib.idle_add(self._populate, report)

        threading.Thread(target=worker, daemon=True, name="storage-report").start()

    def _populate(self, report):
        self.spinner.stop()
        self.summary.set_text(
            f"Tracked data: {format_bytes(report.total_bytes)} · "
            f"Free on the first tracked drive: {format_bytes(report.free_bytes or 0)}"
        )
        if report.low_space:
            self.warning.set_text("Warning: the tracked drive has less than 2 GiB free.")
        if not report.items:
            self.rows.append(Gtk.Label(label="No existing game, prefix, backup, or log paths found."))
            return GLib.SOURCE_REMOVE
        for item in report.items:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.set_margin_top(5)
            row.set_margin_bottom(5)
            label = Gtk.Label(label=f"{item.category} · {item.name}", xalign=0)
            label.set_hexpand(True)
            label.set_tooltip_text(item.path)
            row.append(label)
            row.append(Gtk.Label(label=format_bytes(item.bytes)))
            self.rows.append(row)
        return GLib.SOURCE_REMOVE
