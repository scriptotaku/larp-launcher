"""Editor for applying common fields to multiple games."""

from __future__ import annotations

import gettext
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from faugus.performance_presets import PRESETS
from faugus.window_utils import utility_header

_ = gettext.gettext
ngettext = gettext.ngettext


class BulkEditContent:
    def build_content(self, on_apply, game_titles=()):
        self.on_apply = on_apply
        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for edge in ("top", "bottom", "start", "end"):
            getattr(box, "set_margin_" + edge)(28)
        scroll.set_child(box)
        shell.append(scroll)
        hint = Gtk.Label(label=_("Leave a field blank to keep its current value."), xalign=0, wrap=True)
        hint.add_css_class("preferences-description")
        box.append(hint)

        if game_titles:
            # Build the list only when requested, so large selections stay responsive.
            titles = tuple(title.replace("\n", " ") for title in game_titles)
            self.selected_games_expander = Gtk.Expander(label=_("Review selected games"))
            selected_scroll = Gtk.ScrolledWindow()
            selected_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            selected_scroll.set_min_content_height(60)
            selected_scroll.set_max_content_height(150)
            selected_scroll.set_propagate_natural_height(True)
            self.selected_games_expander.set_child(selected_scroll)

            def show_selected_games(expander, _property):
                if expander.get_expanded() and selected_scroll.get_child() is None:
                    self.selected_games_label = Gtk.Label(label="\n".join(titles), xalign=0, wrap=True, selectable=True)
                    self.selected_games_label.set_margin_top(8)
                    selected_scroll.set_child(self.selected_games_label)

            self.selected_games_expander.connect("notify::expanded", show_selected_games)
            box.append(self.selected_games_expander)

        def entry(label, placeholder):
            caption = Gtk.Label(label=label, xalign=0)
            box.append(caption)
            field = Gtk.Entry(placeholder_text=placeholder)
            field.update_property([Gtk.AccessibleProperty.LABEL], [label])
            box.append(field)
            return field

        self.category = entry(_("Category"), _("Leave unchanged"))
        self.tags = entry(_("Tags"), _("Comma separated; leave blank to keep existing tags"))
        self.replace_tags = Gtk.CheckButton(label=_("Replace tags instead of merging"))
        box.append(self.replace_tags)
        self.runner = entry(_("Runner"), _("Leave unchanged"))
        self.prefix = entry(_("Prefix"), _("Leave unchanged"))
        box.append(Gtk.Label(label=_("Performance preset"), xalign=0))
        self.preset = Gtk.DropDown.new_from_strings([_("Leave unchanged"), *PRESETS.keys()])
        self.preset.update_property([Gtk.AccessibleProperty.LABEL], [_("Performance preset")])
        box.append(self.preset)

        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        footer.set_margin_start(28)
        footer.set_margin_top(8)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        actions.set_margin_top(8)
        actions.set_margin_bottom(16)
        actions.set_margin_end(28)
        self.error = Gtk.Label(label=_("Could not update the library. Your changes are still here."), xalign=0, wrap=True)
        self.error.add_css_class("error")
        self.error.set_visible(False)
        footer.append(self.error)
        for field in (self.category, self.tags, self.runner, self.prefix):
            field.connect("changed", lambda *_: self.error.set_visible(False))
        self.preset.connect("notify::selected", lambda *_: self.error.set_visible(False))
        self.replace_tags.connect("toggled", lambda *_: self.error.set_visible(False))
        cancel = Gtk.Button(label=_("Cancel"))
        apply = Gtk.Button(label=_("Apply changes"))
        apply.add_css_class("suggested-action")
        cancel.connect("clicked", lambda *_: self.close())
        apply.connect("clicked", self._apply)
        actions.append(cancel)
        actions.append(apply)
        footer.append(actions)
        shell.append(footer)
        self.mount_content(shell)
        self._initial_state = self.form_state()

    def form_state(self):
        return (self.category.get_text(), self.tags.get_text(), self.runner.get_text(),
                self.prefix.get_text(), self.preset.get_selected(), self.replace_tags.get_active())

    def has_unsaved_changes(self):
        return self.form_state() != self._initial_state

    def _apply(self, *_args):
        selected = self.preset.get_selected_item()
        preset = selected.get_string() if selected else ""
        fields = {
            "category": self.category.get_text() or None,
            "tags": self.tags.get_text() or None,
            "runner": self.runner.get_text() or None,
            "prefix": self.prefix.get_text() or None,
            "performance_preset": None if self.preset.get_selected() == 0 else preset,
            "replace_tags": self.replace_tags.get_active(),
        }
        if fields["tags"] and not any(tag.strip() for tag in fields["tags"].split(",")):
            self.error.set_label(_("Enter at least one tag, or leave tags blank to keep them unchanged."))
            self.error.set_visible(True)
            return False
        if not any(fields[key] for key in ("category", "tags", "runner", "prefix", "performance_preset")):
            self.error.set_label(_("Enter at least one change before applying."))
            self.error.set_visible(True)
            return False
        try:
            saved = self.on_apply(fields)
        except OSError:
            saved = False
        if saved is False:
            self.error.set_label(_("Could not update the library. Your changes are still here."))
            self.error.set_visible(True)
            return False
        self.close()
        return True


class BulkEditWindow(BulkEditContent, Gtk.Window):
    """Standalone compatibility entry point."""
    def __init__(self, parent, count, on_apply):
        title = ngettext("Bulk edit (%d game)", "Bulk edit (%d games)", count) % count
        super().__init__(title=title, transient_for=parent, modal=True)
        utility_header(self, title)
        self.set_default_size(500, 500)
        self.build_content(on_apply)

    def mount_content(self, shell):
        self.set_child(shell)


class BulkEditPage(BulkEditContent, Gtk.Box):
    def __init__(self, owner, count, on_apply, game_titles=()):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.owner = owner
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header.add_css_class("backup-page-heading")
        back = Gtk.Button(label=_("Back to library"), halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: owner.return_from_bulk_edit())
        header.append(back)
        title = Gtk.Label(label=_("Edit selected games"), xalign=0)
        title.add_css_class("brand-title")
        header.append(title)
        description = ngettext("Changes will apply to %d selected game.", "Changes will apply to %d selected games.", count) % count
        subtitle = Gtk.Label(label=description, xalign=0, wrap=True)
        subtitle.add_css_class("brand-subtitle")
        header.append(subtitle)
        self.append(header)
        self.build_content(on_apply, game_titles)

    def mount_content(self, shell):
        self.append(shell)

    def close(self):
        self.owner.close_bulk_edit_page(self)
