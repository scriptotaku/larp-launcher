"""GTK import preview for external game libraries."""

from __future__ import annotations

import threading
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.config_manager import ConfigManager
from faugus.providers import (
    ImportStatus,
    ProviderDiscovery,
    FolderProvider,
    build_import_preview,
    default_providers,
    merge_selected_imports,
)
from faugus.library_exchange import merge_game_definition, parse_game_definition
from faugus.capsules import read_capsule
from faugus.library_watch import diff_snapshots, snapshot_roots
from faugus.window_utils import utility_header


_STATUS_LABELS = {
    ImportStatus.NEW: "New",
    ImportStatus.IMPORTED: "Already imported",
    ImportStatus.UPDATE_AVAILABLE: "Update available",
    ImportStatus.POSSIBLE_DUPLICATE: "Possible duplicate",
    ImportStatus.UNAVAILABLE: "Not currently installed",
}


class LibraryImportWindow(Gtk.Window):
    def __init__(self, parent, existing_library, prefix_root, on_apply,
                 on_import_definition=None, folder_snapshot=None):
        super().__init__(title="Import game libraries", transient_for=parent, modal=True)
        utility_header(self, "Import game libraries")
        self.set_default_size(820, 620)
        self.existing_library = list(existing_library)
        self.prefix_root = prefix_root
        self.on_apply = on_apply
        self.on_import_definition = on_import_definition
        self.candidates = []
        configured_roots = ConfigManager().config.get("import-folders", [])
        if not isinstance(configured_roots, list):
            configured_roots = []
        self.folder_roots = [
            str(Path(path).expanduser())
            for path in configured_roots
            if path and Path(path).expanduser().is_dir()
        ]
        self._folder_snapshot = folder_snapshot

        header = Gtk.HeaderBar()
        title = Gtk.Label(label="Import game libraries")
        title.add_css_class("title")
        header.set_title_widget(title)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(12)
        root.set_margin_bottom(12)
        root.set_margin_start(12)
        root.set_margin_end(12)
        self.set_child(root)

        intro = Gtk.Label(
            label=(
                "Nothing is imported automatically. Review the detected games, "
                "then choose the entries to add or refresh."
            ),
            xalign=0,
            wrap=True,
        )
        root.append(intro)

        controls = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry(placeholder_text="Filter detected games")
        self.search.set_hexpand(True)
        self.search.connect("search-changed", lambda *_: self.listbox.invalidate_filter())
        controls.append(self.search)
        select_new = Gtk.Button(label="Select new")
        select_new.connect("clicked", lambda *_: self._select_status(ImportStatus.NEW))
        controls.append(select_new)
        clear = Gtk.Button(label="Clear")
        clear.connect("clicked", lambda *_: self._clear_selection())
        controls.append(clear)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text("Scan libraries again")
        refresh.connect("clicked", lambda *_: self.refresh())
        controls.append(refresh)
        add_folder = Gtk.Button(label="Add folder")
        add_folder.set_tooltip_text("Scan a folder for standalone games")
        add_folder.connect("clicked", self._choose_folder)
        controls.append(add_folder)
        import_definition = Gtk.Button(label="Import definition")
        import_definition.set_tooltip_text("Load a .faugus-game.json profile")
        import_definition.connect("clicked", self._choose_definition)
        controls.append(import_definition)
        import_capsule = Gtk.Button(label="Import capsule")
        import_capsule.set_tooltip_text("Load a portable .faugus-capsule.zip profile")
        import_capsule.connect("clicked", self._choose_capsule)
        controls.append(import_capsule)
        root.append(controls)

        self.status = Gtk.Label(label="Scanning installed launchers…", xalign=0)
        root.append(self.status)

        self.spinner = Gtk.Spinner(spinning=True)
        self.spinner.set_valign(Gtk.Align.CENTER)
        root.append(self.spinner)

        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.set_filter_func(self._filter_row)
        scrolled.set_child(self.listbox)
        root.append(scrolled)

        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        actions.append(cancel)
        self.import_button = Gtk.Button(label="Import selected", sensitive=False)
        self.import_button.add_css_class("suggested-action")
        self.import_button.connect("clicked", self._apply)
        actions.append(self.import_button)
        root.append(actions)

        self.refresh()

    def refresh(self):
        self.spinner.start()
        self.spinner.set_visible(True)
        self.status.set_text("Scanning installed launchers…")
        self.import_button.set_sensitive(False)
        self._clear_rows()

        def worker():
            providers = list(default_providers())
            if self.folder_roots:
                providers.append(FolderProvider(tuple(self.folder_roots)))
            result = ProviderDiscovery(tuple(providers)).discover()
            candidates = build_import_preview(result.games, self.existing_library)
            current_snapshot = snapshot_roots(self.folder_roots)
            changes = diff_snapshots(self._folder_snapshot, current_snapshot) if self._folder_snapshot is not None else []
            GLib.idle_add(self._populate, result, candidates, current_snapshot, changes)

        threading.Thread(target=worker, daemon=True, name="library-import-scan").start()

    def _choose_folder(self, _button):
        chooser = Gtk.FileChooserNative(
            title="Choose a game folder",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            accept_label="Add folder",
            cancel_label="Cancel",
        )

        def on_response(dialog, response):
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path and Path(path).is_dir() and path not in self.folder_roots:
                        self.folder_roots.append(path)
                        config = ConfigManager()
                        config.config["import-folders"] = list(self.folder_roots)
                        config.save_config()
                        self.refresh()
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def _choose_definition(self, _button):
        chooser = Gtk.FileChooserNative(
            title="Import game definition",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.OPEN,
            accept_label="Import",
            cancel_label="Cancel",
        )

        def on_response(dialog, response):
            try:
                if response != Gtk.ResponseType.ACCEPT:
                    return
                selected = dialog.get_file()
                path = selected.get_path() if selected is not None else None
                if not path:
                    return
                try:
                    imported = parse_game_definition(Path(path).read_text(encoding="utf-8"))
                    merged, _added = merge_game_definition(self.existing_library, imported)
                    if self.on_import_definition is not None:
                        self.on_import_definition(merged)
                    self.existing_library = merged
                    self.status.set_text("Game definition imported.")
                except (OSError, ValueError) as error:
                    self.status.set_text(f"Import failed: {error}")
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def _choose_capsule(self, _button):
        chooser = Gtk.FileChooserNative(
            title="Import game capsule",
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.OPEN,
            accept_label="Import",
            cancel_label="Cancel",
        )

        def on_response(dialog, response):
            try:
                if response != Gtk.ResponseType.ACCEPT:
                    return
                selected = dialog.get_file()
                path = selected.get_path() if selected is not None else None
                if not path:
                    return
                result = read_capsule(path)
                merged, _added = merge_game_definition(self.existing_library, result["game"])
                if self.on_import_definition is not None:
                    self.on_import_definition(merged)
                self.existing_library = merged
                self.status.set_text("Game capsule imported.")
            except (OSError, ValueError) as error:
                self.status.set_text(f"Import failed: {error}")
            finally:
                dialog.destroy()

        chooser.connect("response", on_response)
        chooser.show()

    def _clear_rows(self):
        child = self.listbox.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.listbox.remove(child)
            child = following

    def _populate(self, result, candidates, current_snapshot=None, changes=()):
        if current_snapshot is not None:
            self._folder_snapshot = current_snapshot
        self.candidates = candidates
        for candidate in candidates:
            row = Gtk.ListBoxRow()
            row.search_text = (
                f"{candidate.game.title} {candidate.game.source} "
                f"{_STATUS_LABELS[candidate.status]}"
            ).casefold()
            box = Gtk.Box(spacing=12)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(10)
            box.set_margin_end(10)

            toggle = Gtk.CheckButton(active=candidate.selected)
            toggle.set_sensitive(candidate.status not in (
                ImportStatus.IMPORTED, ImportStatus.UNAVAILABLE
            ))
            toggle.connect("toggled", self._on_toggled, candidate)
            box.append(toggle)

            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            title = Gtk.Label(label=candidate.game.title, xalign=0, ellipsize=3)
            title.add_css_class("heading")
            labels.append(title)
            detail = Gtk.Label(
                label=f"{candidate.game.source.title()} · {_STATUS_LABELS[candidate.status]}",
                xalign=0,
                ellipsize=3,
            )
            detail.add_css_class("dim-label")
            labels.append(detail)
            box.append(labels)

            if candidate.matching_game_ids:
                warning = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
                warning.set_tooltip_text(
                    "Matches: " + ", ".join(candidate.matching_game_ids)
                )
                box.append(warning)
            row.set_child(box)
            self.listbox.append(row)

        notes = []
        if result.unavailable_providers:
            notes.append("not installed: " + ", ".join(result.unavailable_providers))
        if result.errors:
            notes.append("scan errors: " + ", ".join(sorted(result.errors)))
        if changes:
            added = sum(change.kind == "added" for change in changes)
            removed = sum(change.kind == "removed" for change in changes)
            changed = sum(change.kind == "changed" for change in changes)
            notes.append(f"folder changes: +{added} ~{changed} -{removed}")
        suffix = f" ({'; '.join(notes)})" if notes else ""
        if candidates:
            self.status.set_text(f"Detected {len(candidates)} games{suffix}")
        else:
            self.status.set_text(
                "No games detected yet. Add a folder or install a supported launcher."
                + (f" ({'; '.join(notes)})" if notes else "")
            )
        self.spinner.stop()
        self.spinner.set_visible(False)
        self._update_import_button()
        return False

    def _filter_row(self, row):
        query = self.search.get_text().strip().casefold()
        return not query or query in getattr(row, "search_text", "")

    def _on_toggled(self, toggle, candidate):
        candidate.selected = toggle.get_active()
        self._update_import_button()

    def _select_status(self, status):
        for row, candidate in zip(self._rows(), self.candidates):
            toggle = row.get_child().get_first_child()
            if toggle.get_sensitive():
                toggle.set_active(candidate.status is status)

    def _clear_selection(self):
        for row in self._rows():
            toggle = row.get_child().get_first_child()
            if toggle.get_sensitive():
                toggle.set_active(False)

    def _rows(self):
        rows = []
        child = self.listbox.get_first_child()
        while child is not None:
            rows.append(child)
            child = child.get_next_sibling()
        return rows

    def _update_import_button(self):
        count = sum(candidate.selected for candidate in self.candidates)
        self.import_button.set_label(
            f"Import selected ({count})" if count else "Import selected"
        )
        self.import_button.set_sensitive(count > 0)

    def _apply(self, _button):
        merged = merge_selected_imports(
            self.existing_library,
            self.candidates,
            prefix_root=self.prefix_root,
        )
        self.on_apply(merged)
        self.close()
