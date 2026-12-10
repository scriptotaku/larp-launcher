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
from faugus.game_catalog import format_game_title
from faugus.providers.classification import classify_import
from faugus.library_watch import diff_snapshots, snapshot_roots
from faugus.window_utils import utility_header


_STATUS_LABELS = {
    ImportStatus.NEW: "New",
    ImportStatus.IMPORTED: "Already imported",
    ImportStatus.UPDATE_AVAILABLE: "Update available",
    ImportStatus.POSSIBLE_DUPLICATE: "Possible duplicate",
    ImportStatus.UNAVAILABLE: "Not currently installed",
}


class LibraryImportContent:
    def build_content(self, existing_library, prefix_root, on_apply,
                      on_import_definition=None, folder_snapshot=None):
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
        self._scan_generation = 0

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(22)
        root.set_margin_bottom(22)
        root.set_margin_start(24)
        root.set_margin_end(24)
        self.set_child(root)
        if isinstance(self, Gtk.Box):
            heading = Gtk.Label(label="Import games", xalign=0, css_classes=["brand-title"])
            root.append(heading)

        intro = Gtk.Label(
            label=(
                "Review detected entries before importing. Some sources may also include tools and runtimes."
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
        self.kind_filter = Gtk.DropDown.new_from_strings(["Games & review", "All entries", "Games", "Tools & runtimes", "Other / uncertain"])
        self.kind_filter.set_tooltip_text("Filter detected entries by type")
        self.kind_filter.update_property([Gtk.AccessibleProperty.LABEL], ["Entry type"])
        self.kind_filter.connect("notify::selected", lambda *_: self.listbox.invalidate_filter())
        controls.append(self.kind_filter)
        selection_controls = Gtk.Box(spacing=8)
        select_new = Gtk.Button(label="Select verified games")
        select_new.set_tooltip_text("Select visible, new games with a verified type. Review unknown entries individually.")
        select_new.connect("clicked", lambda *_: self._select_status(ImportStatus.NEW))
        selection_controls.append(select_new)
        clear = Gtk.Button(label="Clear selection")
        clear.connect("clicked", lambda *_: self._clear_selection())
        selection_controls.append(clear)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text("Scan libraries again")
        refresh.connect("clicked", lambda *_: self.refresh())
        selection_controls.append(refresh)
        add_folder = Gtk.Button(label="Add folder")
        add_folder.set_tooltip_text("Scan a folder for standalone games")
        add_folder.connect("clicked", self._choose_folder)
        sources = Gtk.Box(spacing=8)
        self.source_filter = Gtk.DropDown.new_from_strings(["All sources"])
        self.source_filter.set_tooltip_text("Filter detected entries by source")
        self.source_filter.update_property([Gtk.AccessibleProperty.LABEL], ["Source"])
        self.source_filter.connect("notify::selected", lambda *_: self.listbox.invalidate_filter())
        sources.append(self.source_filter)
        sources.append(add_folder)
        import_definition = Gtk.Button(label="Import definition")
        import_definition.set_tooltip_text("Load a .faugus-game.json profile")
        import_definition.connect("clicked", self._choose_definition)
        sources.append(import_definition)
        import_capsule = Gtk.Button(label="Import capsule")
        import_capsule.set_tooltip_text("Load a portable .faugus-capsule.zip profile")
        import_capsule.connect("clicked", self._choose_capsule)
        sources.append(import_capsule)
        root.append(controls)
        root.append(selection_controls)
        root.append(sources)

        self.status = Gtk.Label(label="Scanning installed launchers…", xalign=0)
        root.append(self.status)

        self.spinner = Gtk.Spinner(spinning=True)
        self.spinner.set_valign(Gtk.Align.CENTER)
        root.append(self.spinner)

        scrolled = Gtk.ScrolledWindow(vexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.set_valign(Gtk.Align.START)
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
        self._scan_generation += 1
        generation = self._scan_generation
        self.spinner.start()
        self.spinner.set_visible(True)
        self.status.set_text("Scanning installed launchers…")
        self.import_button.set_sensitive(False)
        self._clear_rows()

        def worker():
            providers = list(default_providers())
            if self.folder_roots:
                providers.append(FolderProvider(tuple(self.folder_roots)))
            try:
                result = ProviderDiscovery(tuple(providers)).discover()
                candidates = build_import_preview(result.games, list(self.existing_library))
                current_snapshot = snapshot_roots(self.folder_roots)
                changes = diff_snapshots(self._folder_snapshot, current_snapshot) if self._folder_snapshot is not None else []
            except Exception:
                GLib.idle_add(self._scan_failed, generation)
                return
            GLib.idle_add(self._populate_if_current, generation, result, candidates, current_snapshot, changes)

        threading.Thread(target=worker, daemon=True, name="library-import-scan").start()

    def _populate_if_current(self, generation, result, candidates, current_snapshot, changes):
        if generation == self._scan_generation:
            self._populate(result, candidates, current_snapshot, changes)
        return False

    def _scan_failed(self, generation):
        if generation == self._scan_generation:
            self.spinner.stop()
            self.spinner.set_visible(False)
            self.status.set_text("Could not scan your libraries. Try scanning again.")
        return False

    def _choose_folder(self, _button):
        chooser = Gtk.FileChooserNative(
            title="Choose a game folder",
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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
        selected_source = self.source_filter.get_selected_item()
        selected_source = selected_source.get_string() if selected_source else "All sources"
        sources = ["All sources", *sorted({candidate.game.source.title() for candidate in candidates if candidate.game.source}, key=str.casefold)]
        self.source_filter.set_model(Gtk.StringList.new(sources))
        self.source_filter.set_selected(sources.index(selected_source) if selected_source in sources else 0)
        if isinstance(self, LibraryImportPage):
            for candidate in candidates:
                candidate.selected = False
        for candidate in candidates:
            row = Gtk.ListBoxRow()
            row.kind, row.kind_is_verified = classify_import(candidate.game)
            row.source = candidate.game.source.casefold()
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
            title = Gtk.Label(label=format_game_title(candidate.game.title), xalign=0, ellipsize=3)
            title.add_css_class("heading")
            labels.append(title)
            kind_label = {"game": "Game", "tool": "Tool", "runtime": "Runtime", "dependency": "Dependency", "application": "Application", "unknown": "Type unknown"}[row.kind]
            if not row.kind_is_verified and row.kind != "unknown":
                kind_label = "Likely " + kind_label.lower()
            detail = Gtk.Label(
                label=f"{candidate.game.source.title()} · {kind_label} · {_STATUS_LABELS[candidate.status]}",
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
            self.status.set_text(f"Detected {len(candidates)} entries{suffix}")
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
        kind = getattr(row, "kind", "unknown")
        selected = self.kind_filter.get_selected()
        selected_source = self.source_filter.get_selected_item()
        source = selected_source.get_string().casefold() if selected_source and self.source_filter.get_selected() else ""
        allowed = (kind in ("game", "unknown") if selected == 0 else
                   True if selected == 1 else kind == "game" if selected == 2 else
                   kind in ("tool", "runtime", "dependency") if selected == 3 else
                   kind in ("application", "unknown"))
        return allowed and (not source or source == getattr(row, "source", "")) and (not query or query in getattr(row, "search_text", ""))

    def _on_toggled(self, toggle, candidate):
        candidate.selected = toggle.get_active()
        self._update_import_button()

    def _select_status(self, status):
        for row, candidate in zip(self._rows(), self.candidates):
            toggle = row.get_child().get_first_child()
            # Unknown entries and filtered-out rows require individual review.
            if (toggle.get_sensitive() and candidate.status is status and
                    row.kind == "game" and self._filter_row(row)):
                toggle.set_active(True)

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
        try:
            self.on_apply(merged)
        except (OSError, ValueError, TypeError) as error:
            self.status.set_text(f"Could not import games: {error}")
            return
        self.close()


class LibraryImportWindow(LibraryImportContent, Gtk.Window):
    """Standalone compatibility entry point."""
    def __init__(self, parent, existing_library, prefix_root, on_apply,
                 on_import_definition=None, folder_snapshot=None):
        super().__init__(title="Import game libraries", transient_for=parent, modal=True)
        utility_header(self, "Import game libraries")
        self.set_default_size(900, 680)
        self.build_content(existing_library, prefix_root, on_apply, on_import_definition, folder_snapshot)


class LibraryImportPage(LibraryImportContent, Gtk.Box):
    """Library discovery and review within the main launcher."""
    def __init__(self, owner, existing_library, prefix_root, on_apply,
                 on_import_definition=None, folder_snapshot=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner = owner
        self.build_content(existing_library, prefix_root, on_apply, on_import_definition, folder_snapshot)

    def set_child(self, child):
        self.append(child)

    def close(self):
        self.owner.show_library()
