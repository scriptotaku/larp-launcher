"""GTK presentation for read-only launch diagnostics."""

from __future__ import annotations

import gettext

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk

from faugus.diagnostic_bundle import create_diagnostic_bundle, create_diagnostic_report
from faugus.compatibility_cockpit import build_cockpit
from faugus.window_utils import utility_header

_ = gettext.gettext


class DiagnosticsWindow(Gtk.Window):
    ICONS = {"ok": "✓", "info": "ℹ", "warning": "⚠", "error": "✕"}

    def __init__(self, parent, title, diagnostics, launch_command="", bundle_game=None,
                 logs_root=None, relink_candidates=(), on_relink=None):
        super().__init__(title=_("Launch diagnostics"), transient_for=parent, modal=True)
        self.set_default_size(600, 480)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(18)
        root.set_margin_end(18)
        root.add_css_class("diagnostics-window")
        self.set_child(root)
        self.bundle_game = bundle_game
        self.logs_root = logs_root
        self.diagnostics = list(diagnostics)
        self.launch_command = launch_command
        self.on_relink = on_relink
        utility_header(self, _("Launch diagnostics"))

        if bundle_game is not None:
            cockpit = Gtk.Expander(label=_("Compatibility Cockpit"), expanded=True)
            cockpit_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            for section in build_cockpit(bundle_game, diagnostics, launch_command):
                heading = Gtk.Label(label=section.title, xalign=0)
                heading.add_css_class("heading")
                heading.add_css_class("metadata-section-heading")
                cockpit_box.append(heading)
                for key, value in section.values:
                    row = Gtk.Box(spacing=10)
                    row.append(Gtk.Label(label=f"{key}:", xalign=0))
                    value_label = Gtk.Label(label=value, xalign=0, hexpand=True)
                    value_label.set_selectable(True)
                    value_label.set_wrap(True)
                    row.append(value_label)
                    cockpit_box.append(row)
            cockpit.set_child(cockpit_box)
            root.append(cockpit)

        heading = Gtk.Label(label=title)
        heading.add_css_class("title-2")
        heading.set_halign(Gtk.Align.START)
        root.append(heading)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for diagnostic in diagnostics:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("card")
            row.add_css_class("diagnostic-row")
            row.add_css_class(str(diagnostic.severity or "info"))
            row.set_margin_top(4)
            row.set_margin_bottom(4)
            row.set_margin_start(4)
            row.set_margin_end(4)
            icon = Gtk.Label(label=self.ICONS.get(diagnostic.severity, "•"))
            icon.set_valign(Gtk.Align.START)
            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            label = Gtk.Label(label=diagnostic.title)
            label.set_halign(Gtk.Align.START)
            label.set_wrap(True)
            text_box.append(label)
            if diagnostic.detail:
                detail = Gtk.Label(label=diagnostic.detail)
                detail.set_halign(Gtk.Align.START)
                detail.set_wrap(True)
                detail.add_css_class("dim-label")
                text_box.append(detail)
            row.append(icon)
            row.append(text_box)
            rows.append(row)
        scroll.set_child(rows)
        root.append(scroll)

        if relink_candidates and on_relink is not None:
            relink_label = Gtk.Label(label=_("Possible moved executables"), xalign=0)
            relink_label.add_css_class("title-3")
            root.append(relink_label)
            for candidate in relink_candidates:
                row = Gtk.Box(spacing=8)
                label = Gtk.Label(label=candidate.path, xalign=0, hexpand=True)
                label.set_ellipsize(3)
                label.set_tooltip_text(candidate.reason)
                row.append(label)
                use_button = Gtk.Button(label=_("Use"))
                use_button.connect("clicked", self._on_relink, candidate.path)
                row.append(use_button)
                root.append(row)

        if launch_command:
            command_label = Gtk.Label(label=_("Resolved launch command"))
            command_label.set_halign(Gtk.Align.START)
            root.append(command_label)
            command = Gtk.Entry()
            command.set_text(launch_command)
            command.set_editable(False)
            command.set_hexpand(True)
            root.append(command)
            copy = Gtk.Button(label=_("Copy command"))
            copy.set_halign(Gtk.Align.END)
            copy.connect("clicked", lambda *_: Gdk.Display.get_default().get_clipboard().set(launch_command))
            root.append(copy)

        if bundle_game is not None:
            bundle_button = Gtk.Button(label=_("Export diagnostic bundle"))
            bundle_button.set_halign(Gtk.Align.END)
            bundle_button.connect("clicked", self._export_bundle)
            root.append(bundle_button)
            report_button = Gtk.Button(label=_("Export Markdown report"))
            report_button.set_halign(Gtk.Align.END)
            report_button.connect("clicked", self._export_report)
            root.append(report_button)
            self.bundle_status = Gtk.Label(label="", xalign=0)
            self.bundle_status.set_wrap(True)
            root.append(self.bundle_status)

    def _export_bundle(self, _button):
        chooser = Gtk.FileChooserNative(
            title=_("Export diagnostic bundle"),
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label=_("Export"),
            cancel_label=_("Cancel"),
        )
        chooser.set_current_name("faugus-diagnostic-bundle.zip")

        def response(dialog, response_id):
            try:
                if response_id == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path:
                        create_diagnostic_bundle(
                            path,
                            self.bundle_game,
                            self.diagnostics,
                            self.launch_command,
                            self.logs_root,
                        )
                        self.bundle_status.set_text(_("Diagnostic bundle exported."))
            except OSError as error:
                self.bundle_status.set_text(_("Export failed: {}" ).format(error))
            finally:
                dialog.destroy()

        chooser.connect("response", response)
        chooser.show()

    def _on_relink(self, _button, path):
        try:
            self.on_relink(path)
        except (OSError, ValueError) as error:
            if hasattr(self, "bundle_status"):
                self.bundle_status.set_text(_("Relink failed: {}" ).format(error))

    def _export_report(self, _button):
        chooser = Gtk.FileChooserNative(
            title=_("Export Markdown report"),
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label=_("Export"),
            cancel_label=_("Cancel"),
        )
        chooser.set_current_name("larp-compatibility-report.md")

        def response(dialog, response_id):
            try:
                if response_id == Gtk.ResponseType.ACCEPT:
                    selected = dialog.get_file()
                    path = selected.get_path() if selected is not None else None
                    if path:
                        create_diagnostic_report(
                            path, self.bundle_game, self.diagnostics, self.launch_command
                        )
                        self.bundle_status.set_text(_("Markdown report exported."))
            except OSError as error:
                self.bundle_status.set_text(_("Export failed: {}" ).format(error))
            finally:
                dialog.destroy()

        chooser.connect("response", response)
        chooser.show()
