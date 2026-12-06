import tempfile
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.storage_window import StorageWindow


def activate(app):
    temp = tempfile.TemporaryDirectory()
    parent = Gtk.ApplicationWindow(application=app)
    window = StorageWindow(
        parent,
        [{"title": "Smoke Game", "path": temp.name, "prefix": ""}],
        temp.name,
        temp.name,
    )
    window.present()

    def finish():
        window.close()
        parent.close()
        temp.cleanup()
        app.quit()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(500, finish)


app = Gtk.Application(application_id="com.faugus.Launcher.StorageSmoke")
app.connect("activate", activate)
raise SystemExit(app.run([]))
