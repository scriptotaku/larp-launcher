"""Small editor for user-owned library metadata."""

from __future__ import annotations

import gettext

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from faugus.launch_targets import format_launch_targets, normalize_launch_targets
from faugus.window_utils import utility_header

_ = gettext.gettext


def normalize_tags(text):
    """Return unique, trimmed tags while preserving their display spelling."""

    result = []
    seen = set()
    for raw in str(text or "").split(","):
        tag = " ".join(raw.split())
        key = tag.casefold()
        if tag and key not in seen:
            seen.add(key)
            result.append(tag)
    return result


def normalize_save_paths(text):
    """Return unique, trimmed comma-separated save paths."""

    result = []
    seen = set()
    for raw in str(text or "").split(","):
        path = raw.strip()
        key = path.casefold()
        if path and key not in seen:
            seen.add(key)
            result.append(path)
    return result


class GameMetadataContent:
    def build_content(self, parent, game, on_save, profile_names=()):
        self.game = game
        self.on_save = on_save

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(28)
        root.set_margin_end(28)
        root.add_css_class("metadata-window")
        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(root)
        shell.append(scroll)
        self.mount_content(shell)

        heading = Gtk.Label(label=parent.catalog.title(game) if hasattr(parent, "catalog") else game.title)
        heading.add_css_class("title-2")
        heading.set_halign(Gtk.Align.START)
        heading.set_wrap(True)
        root.append(heading)

        def section_heading(text):
            label = Gtk.Label(label=text, xalign=0)
            label.add_css_class("metadata-section-heading")
            root.append(label)

        section_heading(_("Presentation"))

        favorite_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        favorite_label = Gtk.Label(label=_("Favorite"))
        favorite_label.set_halign(Gtk.Align.START)
        favorite_label.set_hexpand(True)
        self.favorite_switch = Gtk.Switch(active=bool(getattr(game, "favorite", False)))
        self.favorite_switch.update_property([Gtk.AccessibleProperty.LABEL], [_("Favorite")])
        self.favorite_switch.set_valign(Gtk.Align.CENTER)
        favorite_row.append(favorite_label)
        favorite_row.append(self.favorite_switch)
        root.append(favorite_row)

        rating_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        rating_label = Gtk.Label(label=_("Compatibility rating (0–5)"))
        rating_label.set_halign(Gtk.Align.START)
        rating_label.set_hexpand(True)
        self.rating_spin = Gtk.SpinButton.new_with_range(0, 5, 1)
        self.rating_spin.update_property([Gtk.AccessibleProperty.LABEL], [_("Compatibility rating (0–5)")])
        self.rating_spin.set_numeric(True)
        self.rating_spin.set_value(float(getattr(game, "rating", 0) or 0))
        rating_row.append(rating_label)
        rating_row.append(self.rating_spin)
        root.append(rating_row)

        tags_label = Gtk.Label(label=_("Tags (comma separated)"))
        tags_label.set_halign(Gtk.Align.START)
        root.append(tags_label)
        self.tags_entry = Gtk.Entry()
        self.tags_entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Tags")])
        self.tags_entry.set_text(", ".join(getattr(game, "tags", []) or []))
        self.tags_entry.set_placeholder_text(_("co-op, backlog, controller"))
        root.append(self.tags_entry)

        section_heading(_("Launch context"))

        profile_label = Gtk.Label(label=_("Launch profile (optional)"))
        profile_label.set_halign(Gtk.Align.START)
        root.append(profile_label)
        self.profile_entry = Gtk.Entry()
        self.profile_entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Launch profile")])
        self.profile_entry.set_text(str(getattr(game, "launch_profile", "") or ""))
        self.profile_entry.set_placeholder_text(_("Example: Gamescope"))
        profile_hint = ", ".join(str(name) for name in profile_names if name)
        if profile_hint:
            self.profile_entry.set_tooltip_text(_("Available profiles: ") + profile_hint)
        else:
            self.profile_entry.set_tooltip_text(_("Profiles are stored in launch-profiles.json"))
        root.append(self.profile_entry)

        targets = Gtk.Expander(label=_("Alternate launch targets"))
        targets.set_expanded(bool(getattr(game, "launch_targets", [])))
        target_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        target_content.set_margin_top(8)
        target_hint = Gtk.Label(label=_("One per line: name | path | arguments. Paths are relative to the main executable folder."), xalign=0, wrap=True)
        target_hint.add_css_class("preferences-description")
        target_content.append(target_hint)
        self.targets_view = Gtk.TextView()
        self.targets_view.update_property([Gtk.AccessibleProperty.LABEL], [_("Alternate launch targets")])
        self.targets_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.targets_view.set_monospace(True)
        self.targets_view.set_vexpand(False)
        self.targets_view.set_size_request(-1, 66)
        self.targets_view.get_buffer().set_text(format_launch_targets(getattr(game, "launch_targets", [])))
        target_content.append(self.targets_view)
        targets.set_child(target_content)
        root.append(targets)

        section_heading(_("Save data"))

        saves_label = Gtk.Label(label=_("Save paths (comma separated, optional)"))
        saves_label.set_halign(Gtk.Align.START)
        root.append(saves_label)
        self.save_paths_entry = Gtk.Entry()
        self.save_paths_entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Save paths")])
        self.save_paths_entry.set_text(", ".join(getattr(game, "save_paths", []) or []))
        self.save_paths_entry.set_placeholder_text(_("drive_c/users/steamuser/Documents/My Games/Game"))
        self.save_paths_entry.set_tooltip_text(_("Relative paths are resolved inside the Wine prefix"))
        root.append(self.save_paths_entry)

        section_heading(_("Notes"))

        notes_scroll = Gtk.ScrolledWindow()
        notes_scroll.set_hexpand(True)
        notes_scroll.set_vexpand(False)
        notes_scroll.set_min_content_height(100)
        self.notes_view = Gtk.TextView()
        self.notes_view.update_property([Gtk.AccessibleProperty.LABEL], [_("Notes")])
        self.notes_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.notes_view.get_buffer().set_text(str(getattr(game, "notes", "") or ""))
        notes_scroll.set_child(self.notes_view)
        root.append(notes_scroll)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.footer = buttons
        buttons.set_halign(Gtk.Align.END)
        self.save_error = Gtk.Label(label=_("Could not save game details. Check that the library is accessible and try again."), wrap=True, xalign=0, hexpand=True)
        self.save_error.add_css_class("error")
        self.save_error.set_visible(False)
        buttons.append(self.save_error)
        cancel = Gtk.Button(label=_("Cancel"))
        cancel.connect("clicked", lambda *_: self.close())
        save = Gtk.Button(label=_("Save"))
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save)
        buttons.append(cancel)
        buttons.append(save)
        buttons.add_css_class("dialog-footer")
        shell.append(buttons)
        self._initial_state = self.form_state()

    def form_state(self):
        def text(view):
            buffer_ = view.get_buffer()
            return buffer_.get_text(buffer_.get_start_iter(), buffer_.get_end_iter(), True)
        return (self.favorite_switch.get_active(), self.rating_spin.get_value(),
                self.tags_entry.get_text(), self.profile_entry.get_text(),
                self.save_paths_entry.get_text(), text(self.targets_view), text(self.notes_view))

    def has_unsaved_changes(self):
        return self.form_state() != self._initial_state

    def _save(self, _button):
        buffer_ = self.notes_view.get_buffer()
        notes = buffer_.get_text(buffer_.get_start_iter(), buffer_.get_end_iter(), True).strip()
        save_paths = normalize_save_paths(self.save_paths_entry.get_text())
        targets_buffer = self.targets_view.get_buffer()
        targets_text = targets_buffer.get_text(
            targets_buffer.get_start_iter(), targets_buffer.get_end_iter(), True
        )
        try:
            saved = self.on_save(
                bool(self.favorite_switch.get_active()),
                normalize_tags(self.tags_entry.get_text()),
                notes,
                int(self.rating_spin.get_value()),
                self.profile_entry.get_text().strip(),
                save_paths,
                normalize_launch_targets(targets_text),
            )
        except OSError:
            saved = False
        if saved is False:
            self.save_error.set_visible(True)
            return False
        self.close()
        return True


class GameMetadataWindow(GameMetadataContent, Gtk.Window):
    """Standalone compatibility entry point for the metadata editor."""
    def __init__(self, parent, game, on_save, profile_names=()):
        super().__init__(title=_("Library details"), transient_for=parent, modal=True)
        self.set_default_size(600, 720)
        utility_header(self, _("Library details"))
        self.build_content(parent, game, on_save, profile_names)

    def mount_content(self, shell):
        self.set_child(shell)


class GameMetadataPage(GameMetadataContent, Gtk.Box):
    """Editable game metadata within the main application shell."""
    def __init__(self, owner, game, on_save, profile_names=()):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner = owner
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header.add_css_class("backup-page-heading")
        previous = getattr(owner, "_metadata_return_page", "library")
        back_labels = {"details": _("Back to game"), "home": _("Back to home"),
                       "sessions": _("Back to sessions"), "collections": _("Back to collections")}
        back = Gtk.Button(label=back_labels.get(previous, _("Back to library")), halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: owner.return_from_metadata())
        header.append(back)
        title = Gtk.Label(label=_("Library details"), xalign=0)
        title.add_css_class("brand-title")
        header.append(title)
        subtitle = Gtk.Label(label=_("Organize your game and its launch context."), xalign=0, wrap=True)
        subtitle.add_css_class("brand-subtitle")
        header.append(subtitle)
        self.append(header)
        self.build_content(owner, game, on_save, profile_names)
        self.footer.set_margin_end(28)
        self.footer.set_margin_bottom(16)
        self.footer.set_margin_top(8)

    def mount_content(self, shell):
        shell.set_vexpand(True)
        self.append(shell)

    def close(self):
        self.owner.close_metadata_page(self)
