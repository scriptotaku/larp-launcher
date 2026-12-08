"""Read-only, game-specific log viewer within the launcher shell."""
from __future__ import annotations

from pathlib import Path
import gettext
import threading

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from faugus.log_filter import filter_log_text

_ = gettext.gettext


class GameLogsPage(Gtk.Box):
    def __init__(self, owner, game, logs_root):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner, self.game = owner, game
        self.directory = Path(logs_root) / str(game.gameid)
        self.paths = {"proton": self.directory / "proton.log", "umu": self.directory / "umu.log"}
        self.texts = {}
        self.generation = 0
        self.render_generation = 0
        self.add_css_class("logs-page")
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header.add_css_class("logs-heading")
        back = Gtk.Button(label=_("Back"), halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: owner.return_from_logs())
        header.append(back)
        header.append(Gtk.Label(label=_("Game logs"), xalign=0, css_classes=["brand-title"]))
        header.append(Gtk.Label(label=owner.catalog.title(game), xalign=0, wrap=True, css_classes=["brand-subtitle"]))
        self.append(header)
        toolbar = Gtk.Box(spacing=8)
        toolbar.add_css_class("logs-toolbar")
        self.proton_button = Gtk.ToggleButton(label=_("Proton"))
        self.umu_button = Gtk.ToggleButton(label=_("UMU-Launcher"))
        self.umu_button.set_group(self.proton_button)
        self.proton_button.set_active(True)
        self.proton_button.connect("toggled", lambda b: self._switch("proton") if b.get_active() else None)
        self.umu_button.connect("toggled", lambda b: self._switch("umu") if b.get_active() else None)
        toolbar.append(self.proton_button)
        toolbar.append(self.umu_button)
        self.search = Gtk.SearchEntry(placeholder_text=_("Filter log lines…"), hexpand=True)
        self.search.connect("search-changed", lambda *_: self._render())
        toolbar.append(self.search)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text(_("Reload log files"))
        refresh.connect("clicked", lambda *_: self.refresh())
        toolbar.append(refresh)
        self.append(toolbar)
        self.count = Gtk.Label(xalign=0, css_classes=["brand-subtitle"])
        self.count.add_css_class("logs-count")
        self.append(self.count)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(Gtk.Label(label=_("Loading logs…"), css_classes=["brand-subtitle"]), "loading")
        def state(title, detail):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7,
                          halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            box.append(Gtk.Label(label=title, wrap=True, css_classes=["title-3"]))
            box.append(Gtk.Label(label=detail, wrap=True, css_classes=["brand-subtitle"]))
            return box
        self.stack.add_named(state(_("No log for this channel"), _("Logs appear after a supported launch with logging enabled.")), "empty")
        self.stack.add_named(state(_("No matching lines"), _("Try a different search.")), "no-results")
        self.stack.add_named(state(_("Could not read this log"), _("Check the file and try reloading.")), "error")
        self.text_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.NONE)
        self.text_view.add_css_class("logs-text")
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroll.add_css_class("logs-scroller")
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(self.text_view)
        self.stack.add_named(scroll, "text")
        self.append(self.stack)
        footer = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        footer.add_css_class("logs-footer")
        self.copy_button = Gtk.Button(label=_("Copy visible text"))
        self.copy_button.connect("clicked", self._copy)
        footer.append(self.copy_button)
        self.folder_button = Gtk.Button(label=_("Open log folder"))
        self.folder_button.connect("clicked", self._open_folder)
        footer.append(self.folder_button)
        self.append(footer)
        self.channel = "proton"
        self.refresh()

    def _switch(self, channel):
        self.channel = channel
        self._render()

    def refresh(self):
        self.generation += 1
        self.render_generation += 1
        generation = self.generation
        self.texts = {}
        self.stack.set_visible_child_name("loading")
        self.count.set_text("")
        self.copy_button.set_sensitive(False)
        self.folder_button.set_sensitive(self.directory.is_dir())
        def worker():
            result = {}
            for channel, path in self.paths.items():
                try:
                    result[channel] = path.read_text(encoding="utf-8", errors="replace")
                except FileNotFoundError:
                    result[channel] = None
                except OSError:
                    result[channel] = False
            GLib.idle_add(self._loaded, generation, result)
        threading.Thread(target=worker, daemon=True, name="larp-game-logs").start()

    def _loaded(self, generation, result):
        if generation == self.generation:
            self.texts = result
            self._render()
        return False

    def _render(self):
        self.render_generation += 1
        generation = self.render_generation
        if self.channel not in self.texts:
            return
        source = self.texts[self.channel]
        self.copy_button.set_sensitive(False)
        if source is False:
            self.count.set_text("")
            self.stack.set_visible_child_name("error")
        elif source is None or not source:
            self.count.set_text("")
            self.stack.set_visible_child_name("empty")
        else:
            query = self.search.get_text()
            def compute():
                filtered = filter_log_text(source, query)
                count = len(filtered.splitlines())
                GLib.idle_add(self._display_filtered, generation, filtered, count, bool(query))
            if len(source) > 256_000:
                self.stack.set_visible_child_name("loading")
                self.count.set_text("")
                threading.Thread(target=compute, daemon=True, name="larp-log-filter").start()
            else:
                compute()

    def _display_filtered(self, generation, filtered, count, has_query):
        if generation != self.render_generation:
            return False
        self.count.set_text((gettext.ngettext("{count} matching line", "{count} matching lines", count)
                             if has_query else gettext.ngettext("{count} line", "{count} lines", count)).format(count=count))
        if not filtered and has_query:
            self.stack.set_visible_child_name("no-results")
            return False
        self.stack.set_visible_child_name("text")
        buffer = self.text_view.get_buffer()
        buffer.set_text("")
        position = 0
        def append_chunk():
            nonlocal position
            if generation != self.render_generation:
                return GLib.SOURCE_REMOVE
            chunk = filtered[position:position + 65536]
            if chunk:
                buffer.insert(buffer.get_end_iter(), chunk)
                position += len(chunk)
            if position < len(filtered):
                return GLib.SOURCE_CONTINUE
            self.copy_button.set_sensitive(bool(filtered))
            return GLib.SOURCE_REMOVE
        GLib.idle_add(append_chunk)
        return False

    def _copy(self, *_):
        buffer = self.text_view.get_buffer()
        self.owner.get_clipboard().set(buffer.get_text(*buffer.get_bounds(), False))

    def _open_folder(self, *_):
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(str(self.directory)).get_uri(), None)
        except GLib.Error:
            self.count.set_text(_("Could not open the log folder."))
