"""Lazy, read-only storage overview within the launcher shell."""
import os
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk, Pango

from faugus.game_catalog import format_game_title
from faugus.premium_views import label
from faugus.storage import StorageScanCancelled, collect_storage_report, format_bytes, _safe_directory


class StoragePage(Gtk.Box):
    def __init__(self, owner, backup_root, logs_root):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner, self.backup_root, self.logs_root = owner, backup_root, logs_root
        self.scanning = False
        self.started = False
        self.has_report = False
        self.add_css_class("storage-page")
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(scroll)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        body.add_css_class("storage-body")
        scroll.set_child(body)
        heading = Gtk.Box(spacing=12)
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        identity.append(label("Storage", "brand-title"))
        identity.append(label("Review the paths tracked by your launcher.", "brand-subtitle", True))
        heading.append(identity)
        self.refresh_button = Gtk.Button(label="Recalculate")
        self.refresh_button.connect("clicked", self._scan_action)
        self.refresh_button.set_valign(Gtk.Align.START)
        heading.append(self.refresh_button)
        body.append(heading)
        self.status = label("", "brand-subtitle", True)
        body.append(self.status)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        body.append(self.content)
        self.connect("map", self._mapped)

    def _mapped(self, *_):
        if not self.started:
            self.refresh()

    def refresh(self):
        if self.scanning:
            return
        self.started = self.scanning = True
        self.cancel_event = threading.Event()
        self.refresh_button.set_label("Cancel scan")
        self.status.set_text("Calculating tracked storage…")
        games = [dict(vars(game)) for game in self.owner.games]
        def worker():
            last_update = 0.0
            folders = 0
            def progress(_path):
                nonlocal last_update, folders
                folders += 1
                now = time.monotonic()
                if now - last_update >= 0.25:
                    last_update = now
                    GLib.idle_add(self._scan_progress, folders)
            try:
                report = collect_storage_report(games, self.backup_root, self.logs_root,
                                                cancel_event=self.cancel_event, on_progress=progress)
            except StorageScanCancelled:
                GLib.idle_add(self._cancelled)
            except Exception:
                GLib.idle_add(self._finished, None)
            else:
                if self.cancel_event.is_set():
                    GLib.idle_add(self._cancelled)
                    return
                GLib.idle_add(self._finished, report)
        threading.Thread(target=worker, daemon=True, name="larp-storage").start()

    def _scan_action(self, *_):
        if self.scanning:
            self.cancel_event.set()
            self.refresh_button.set_sensitive(False)
            self.status.set_text("Stopping scan…")
        else:
            self.refresh()

    def _scan_progress(self, folders):
        if self.scanning and not self.cancel_event.is_set():
            unit = "folder" if folders == 1 else "folders"
            self.status.set_text(f"Calculating tracked storage… {folders:,} {unit} checked")
        return False

    def _cancelled(self):
        self.scanning = False
        self.refresh_button.set_sensitive(True)
        self.refresh_button.set_label("Recalculate")
        self.status.set_text("Scan cancelled. Previous results are still shown." if self.has_report
                             else "Scan cancelled. Select Recalculate to try again.")
        return False

    def _open_folder(self, _button, path):
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
        except GLib.Error:
            self.status.set_text("Could not open the folder.")

    def _choose_installation(self, _button, gameid):
        chooser = Gtk.FileChooserNative(title="Choose installation folder", transient_for=self.get_root(),
                                        modal=True, action=Gtk.FileChooserAction.SELECT_FOLDER,
                                        accept_label="Select folder", cancel_label="Cancel")
        def response(dialog, result):
            try:
                if result != Gtk.ResponseType.ACCEPT:
                    return
                file = dialog.get_file()
                path = file.get_path() if file else None
                if not path or not _safe_directory(path):
                    self.status.set_text("Choose a specific game folder, not your home folder or a drive root.")
                    return
                if self.owner.set_game_install_directory(gameid, path):
                    self.refresh()
                else:
                    self.status.set_text("The folder could not be saved. Your library was not changed.")
            finally:
                dialog.destroy()
        chooser.connect("response", response)
        chooser.show()

    def _finished(self, report):
        if self.cancel_event.is_set():
            return self._cancelled()
        self.scanning = False
        self.refresh_button.set_sensitive(True)
        self.refresh_button.set_label("Recalculate")
        if report is None:
            self.status.set_text("Storage could not be calculated. Previous results are still shown." if self.has_report
                                 else "Storage could not be calculated. Try again.")
            return False
        while self.content.get_first_child():
            self.content.remove(self.content.get_first_child())
        self.has_report = True
        self.status.set_text("Sizes cover accessible files in known installations and tracked launcher data. Unknown installations are excluded.")
        summary = Gtk.Box(spacing=18)
        summary.add_css_class("storage-summary")
        incomplete = any(not item.complete for item in report.items)
        total_text = ("At least " if incomplete else "") + format_bytes(report.total_bytes)
        for caption, value in (("Measured data", total_text),
                               ("Installations without a known folder", str(len(report.unknown_games)))):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
            column.append(label(caption, "brand-subtitle"))
            column.append(label(value, "detail-section-title"))
            summary.append(column)
        self.content.append(summary)
        if incomplete:
            self.content.append(label("Some files or mounted folders could not be measured; shown sizes are minimums.", "brand-subtitle", True))
        if report.drives:
            self.content.append(label("Drives", "detail-section-title"))
            for mount, total, used, free, tracked in report.drives:
                drive = Gtk.Box(spacing=14)
                drive.add_css_class("storage-row")
                details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
                details.append(label(mount, "session-title", True))
                details.append(label(f"{format_bytes(used)} used of {format_bytes(total)} · {format_bytes(tracked)} measured by Larp", "brand-subtitle", True))
                drive.append(details)
                drive.append(label(f"{format_bytes(free)} free", "session-title"))
                self.content.append(drive)
        if report.unknown_games:
            self.content.append(label("Unknown installation size", "detail-section-title"))
            for game in report.unknown_games:
                row = Gtk.Box(spacing=14)
                row.add_css_class("storage-row")
                title = label(format_game_title(game.title), "session-title", True)
                title.set_hexpand(True)
                row.append(title)
                choose = Gtk.Button(label="Choose folder")
                choose.set_sensitive(bool(game.gameid))
                choose.set_tooltip_text("Select the installation folder for this game")
                choose.connect("clicked", self._choose_installation, game.gameid)
                row.append(choose)
                self.content.append(row)
        self.content.append(label("Measured paths", "detail-section-title"))
        if not report.items:
            self.content.append(label("No measurable installation, prefix, backup, or log folders were found.", "brand-subtitle", True))
            return False
        for item in report.items:
            row = Gtk.Box(spacing=14)
            row.add_css_class("storage-row")
            copy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
            copy.append(label(f"{item.category} · {format_game_title(item.name)}", "session-title", True))
            path = label(os.path.expanduser(item.path), "brand-subtitle")
            path.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            path.set_max_width_chars(45)
            path.set_tooltip_text(item.path)
            copy.append(path)
            row.append(copy)
            row.append(label(("≥ " if not item.complete else "") + format_bytes(item.bytes), "session-title"))
            if item.category == "Installation" and item.gameid:
                change = Gtk.Button.new_from_icon_name("document-edit-symbolic")
                change.set_tooltip_text("Change installation folder")
                change.update_property([Gtk.AccessibleProperty.LABEL], ["Change installation folder"])
                change.connect("clicked", self._choose_installation, item.gameid)
                row.append(change)
            open_folder = Gtk.Button.new_from_icon_name("folder-open-symbolic")
            open_folder.set_tooltip_text("Open folder")
            open_folder.update_property([Gtk.AccessibleProperty.LABEL], ["Open folder"])
            open_folder.connect("clicked", self._open_folder, item.path)
            row.append(open_folder)
            self.content.append(row)
        return False
