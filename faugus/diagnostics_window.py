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


class DiagnosticsContent:
    ICONS = {"ok": "✓", "info": "ℹ", "warning": "⚠", "error": "✕"}

    def build_content(self, title, diagnostics, launch_command="", bundle_game=None,
                      logs_root=None, relink_candidates=(), on_relink=None):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(18)
        root.set_margin_end(18)
        root.add_css_class("diagnostics-window")
        body_scroll = Gtk.ScrolledWindow(vexpand=True)
        body_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body_scroll.set_child(root)
        self.set_child(body_scroll)
        self.bundle_game = bundle_game
        self.logs_root = logs_root
        self.diagnostics = list(diagnostics)
        self.launch_command = launch_command
        self.on_relink = on_relink

        if bundle_game is not None:
            cockpit = Gtk.Expander(label=_("Compatibility Cockpit"), expanded=False)
            cockpit_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            cockpit_box.add_css_class("diagnostic-cockpit")
            cockpit_game = dict(bundle_game)
            cockpit_game["title"] = title
            for section in build_cockpit(cockpit_game, diagnostics, launch_command):
                heading = Gtk.Label(label=section.title, xalign=0)
                heading.add_css_class("heading")
                heading.add_css_class("metadata-section-heading")
                cockpit_box.append(heading)
                values = Gtk.Grid(column_spacing=18, row_spacing=6, hexpand=True)
                cockpit_box.append(values)
                shown_values = [(key, value) for key, value in section.values
                                if key != "Resolved command" or not launch_command]
                for row_index, (key, value) in enumerate(shown_values):
                    key_label = Gtk.Label(label=key, xalign=0, valign=Gtk.Align.START)
                    key_label.add_css_class("preferences-description")
                    key_label.set_size_request(115, -1)
                    values.attach(key_label, 0, row_index, 1, 1)
                    value_label = Gtk.Label(label=value, xalign=0, hexpand=True)
                    value_label.set_selectable(True)
                    value_label.set_wrap(True)
                    value_label.set_max_width_chars(64)
                    values.attach(value_label, 1, row_index, 1, 1)
            cockpit.set_child(cockpit_box)
            self.cockpit = cockpit

        heading = Gtk.Label(label=_("Health checks") if isinstance(self, DiagnosticsPage) else title)
        heading.add_css_class("title-2")
        heading.set_halign(Gtk.Align.START)
        heading.set_wrap(True)
        root.append(heading)
        if bundle_game is not None:
            root.append(self.cockpit)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(False)
        scroll.set_propagate_natural_height(True)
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
            icon = Gtk.Image.new_from_icon_name({"ok": "emblem-ok-symbolic", "info": "dialog-information-symbolic", "warning": "dialog-warning-symbolic", "error": "dialog-error-symbolic"}.get(diagnostic.severity, "dialog-information-symbolic"))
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
            export_actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            export_actions.append(bundle_button)
            report_button = Gtk.Button(label=_("Export Markdown report"))
            report_button.set_halign(Gtk.Align.END)
            report_button.connect("clicked", self._export_report)
            export_actions.append(report_button)
            root.append(export_actions)
            self.bundle_status = Gtk.Label(label="", xalign=0)
            self.bundle_status.set_wrap(True)
            root.append(self.bundle_status)

    def _export_bundle(self, _button):
        chooser = Gtk.FileChooserNative(
            title=_("Export diagnostic bundle"),
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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
            transient_for=self if isinstance(self, Gtk.Window) else self.get_root(),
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


class DiagnosticsWindow(DiagnosticsContent, Gtk.Window):
    """Standalone diagnostic viewer for existing callers."""
    def __init__(self, parent, title, diagnostics, launch_command="", bundle_game=None,
                 logs_root=None, relink_candidates=(), on_relink=None):
        super().__init__(title=_("Launch diagnostics"), transient_for=parent, modal=True)
        self.set_default_size(720, 520)
        utility_header(self, _("Launch diagnostics"))
        self.build_content(title, diagnostics, launch_command, bundle_game,
                           logs_root, relink_candidates, on_relink)


class DiagnosticsPage(DiagnosticsContent, Gtk.Box):
    """Game-specific diagnostics within the launcher shell."""
    def __init__(self, owner, game_title):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner = owner
        self.add_css_class("diagnostics-page")
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header.add_css_class("diagnostics-page-heading")
        back = Gtk.Button(label=_("Back"), halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: owner.return_from_diagnostics())
        header.append(back)
        header.append(Gtk.Label(label=_("Launch diagnostics"), xalign=0, css_classes=["brand-title"]))
        header.append(Gtk.Label(label=game_title, xalign=0, wrap=True, css_classes=["brand-subtitle"]))
        self.append(header)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.append(self.content)
        loading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        loading.add_css_class("diagnostics-loading")
        loading.append(Gtk.Spinner(spinning=True))
        loading.append(Gtk.Label(label=_("Checking the game and its launch configuration…"), xalign=0, wrap=True))
        self.content.append(loading)

    def set_child(self, child):
        while self.content.get_first_child():
            self.content.remove(self.content.get_first_child())
        self.content.append(child)

    def show_error(self):
        message = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        message.add_css_class("diagnostics-loading")
        message.append(Gtk.Label(label=_("Diagnostics could not be completed."), xalign=0, wrap=True))
        retry = Gtk.Button(label=_("Try again"), halign=Gtk.Align.START)
        retry.connect("clicked", lambda *_: self.owner.open_game_diagnostics(self.game))
        message.append(retry)
        self.set_child(message)
