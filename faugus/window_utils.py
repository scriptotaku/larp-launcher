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
    button.update_property([Gtk.AccessibleProperty.LABEL], ["Close"])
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

    display = window.get_display()
    if not getattr(utility_header, "_styled", False):
        from faugus.ui_design import build_workspace_css
        provider = Gtk.CssProvider()
        provider.load_from_string(build_workspace_css("rgb(145,145,247)"))
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        utility_header._styled = True
    window.add_css_class("launcher-dialog")
    header = Gtk.HeaderBar()
    header.set_show_title_buttons(False)
    header.set_title_widget(Gtk.Label(label=title))
    add_close_button(window, header)
    window.set_titlebar(header)
    return header


class LeadingLayout(Gtk.LayoutManager):
    """Allocate one child at the leading edge, with a bounded width."""

    def __init__(self, maximum):
        super().__init__()
        self.maximum = maximum

    def do_measure(self, widget, orientation, for_size):
        child = widget.get_first_child()
        if child is None:
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum, _natural, minimum_baseline, natural_baseline = child.measure(orientation, for_size)
            return minimum, max(minimum, self.maximum), minimum_baseline, natural_baseline
        width = min(for_size, self.maximum) if for_size >= 0 else for_size
        return child.measure(orientation, width)

    def do_allocate(self, widget, width, height, baseline):
        child = widget.get_first_child()
        if child is not None:
            child.allocate(min(width, self.maximum), height, baseline, None)


class LeadingClamp(Gtk.Box):
    """Reading column that grows up to a maximum and remains left-aligned."""

    def __init__(self, child, maximum=940):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.set_layout_manager(LeadingLayout(maximum))
        self.append(child)
