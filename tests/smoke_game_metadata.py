from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.game_metadata import GameMetadataWindow


def activate(app):
    parent = Gtk.ApplicationWindow(application=app)
    game = SimpleNamespace(
        title="Smoke Test Game",
        favorite=True,
        tags=["co-op", "test"],
        notes="A local-only note.",
    )
    window = GameMetadataWindow(parent, game, lambda *_: None)
    window.present()

    def finish():
        window.close()
        parent.close()
        app.quit()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(300, finish)


app = Gtk.Application(application_id="com.faugus.Launcher.MetadataSmoke")
app.connect("activate", activate)
raise SystemExit(app.run([]))
