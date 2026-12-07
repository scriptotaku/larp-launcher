"""First-run setup wizard with a small, testable configuration surface."""

from __future__ import annotations

import os
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from faugus.config_manager import ConfigManager
from faugus.window_utils import utility_header


SETUP_COMPLETE = "setup-complete"


def setup_needed(config=None):
    config = config if config is not None else ConfigManager().config
    return str(config.get(SETUP_COMPLETE, "False")).lower() not in ("true", "1", "yes")


def apply_setup(config, *, import_folder="", prefix_root="", runner=""):
    """Return a normalized config mapping after applying wizard choices."""
    config = dict(config or {})
    folder = os.path.abspath(os.path.expanduser(import_folder.strip())) if import_folder.strip() else ""
    prefix = os.path.abspath(os.path.expanduser(prefix_root.strip())) if prefix_root.strip() else ""
    if folder:
        roots = list(config.get("import-folders", []) or [])
        if folder not in roots:
            roots.append(folder)
        config["import-folders"] = roots
    if prefix:
        config["default-prefix"] = prefix
    if runner.strip():
        config["default-runner"] = runner.strip()
    config[SETUP_COMPLETE] = "True"
    return config


class SetupWizard(Gtk.Window):
    """A compact, non-destructive first-run setup window."""

    def __init__(self, parent, on_complete):
        super().__init__(title="Larp Launcher setup", transient_for=parent, modal=True)
        utility_header(self, "Larp Launcher setup")
        self.set_default_size(560, 320)
        self.on_complete = on_complete
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20); box.set_margin_bottom(20)
        box.set_margin_start(20); box.set_margin_end(20)
        box.append(Gtk.Label(label="Set up your library defaults", xalign=0))
        box.append(Gtk.Label(label="These choices can be changed later in Settings.", xalign=0))
        self.import_folder = Gtk.Entry(placeholder_text="Optional watched game folder")
        self.prefix_root = Gtk.Entry(placeholder_text="Prefix root (optional)")
        self.runner = Gtk.Entry(placeholder_text="Default runner, e.g. Proton-GE Latest")
        for label, entry in (("Library folder", self.import_folder),
                             ("Prefix root", self.prefix_root),
                             ("Default runner", self.runner)):
            box.append(Gtk.Label(label=label, xalign=0)); box.append(entry)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        skip = Gtk.Button(label="Skip for now")
        finish = Gtk.Button(label="Finish setup")
        finish.add_css_class("suggested-action")
        skip.connect("clicked", lambda *_: self._finish())
        finish.connect("clicked", lambda *_: self._finish())
        actions.append(skip); actions.append(finish); box.append(actions)
        self.set_child(box)

    def _finish(self):
        manager = ConfigManager()
        manager.config = apply_setup(manager.config,
                                     import_folder=self.import_folder.get_text(),
                                     prefix_root=self.prefix_root.get_text(),
                                     runner=self.runner.get_text())
        manager.save_config()
        self.on_complete()
        self.close()
