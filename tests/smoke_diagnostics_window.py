import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from faugus.diagnostics import Diagnostic
from faugus.diagnostics_window import DiagnosticsWindow


def activate(app):
    parent = Gtk.ApplicationWindow(application=app)
    window = DiagnosticsWindow(
        parent,
        "Smoke Test Game",
        [
            Diagnostic("ok", "Executable found"),
            Diagnostic("warning", "Optional tool unavailable", "This is a smoke-test detail."),
        ],
        "GAMEID=smoke umu-run /games/example.exe",
    )
    window.present()

    def finish():
        window.close()
        parent.close()
        app.quit()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(300, finish)


app = Gtk.Application(application_id="com.faugus.Launcher.DiagnosticsSmoke")
app.connect("activate", activate)
raise SystemExit(app.run([]))
