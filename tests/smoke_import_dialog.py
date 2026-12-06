"""Manual/CI display smoke test for the library import window."""

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.import_dialog import LibraryImportWindow


def main():
    app = Gtk.Application(application_id="io.github.Faugus.ImportSmokeTest")

    def activate(application):
        parent = Gtk.ApplicationWindow(application=application)
        parent.set_default_size(320, 200)
        parent.present()
        dialog = LibraryImportWindow(parent, [], None, lambda _library: None)
        dialog.present()
        GLib.timeout_add(3000, application.quit)

    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
