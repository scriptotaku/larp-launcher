"""Small, consistent window affordances for GTK utility windows."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk


def add_close_button(window: Gtk.Window, header: Gtk.Widget) -> Gtk.Button:
    """Add an obvious close action and make Escape close the window.

    Utility windows are intentionally separate windows on Wayland, so they
    cannot rely on clicking an overlay outside the surface.  A labelled
    close affordance plus Escape gives mouse, keyboard, and compositor users
    the same predictable exit path.
    """

    button = Gtk.Button.new_from_icon_name("window-close-symbolic")
    button.set_tooltip_text("Close")
    button.set_accessible_name("Close")
    button.connect("clicked", lambda *_: window.close())
    if hasattr(header, "pack_end"):
        header.pack_end(button)

    key_controller = Gtk.EventControllerKey()

    def on_key(_controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            window.close()
            return True
        return False

    key_controller.connect("key-pressed", on_key)
    window.add_controller(key_controller)
    return button


def utility_header(window: Gtk.Window, title: str) -> Gtk.HeaderBar:
    """Create a standard titlebar with a close button for utility windows."""

    header = Gtk.HeaderBar()
    header.set_title_widget(Gtk.Label(label=title))
    add_close_button(window, header)
    window.set_titlebar(header)
    return header
