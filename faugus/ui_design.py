"""Shared visual and interaction language for Larp Launcher.

The launcher has a deliberately small, dependency-free design layer.  Keeping
tokens and control help here means new screens can look and behave consistently
without importing the large GTK launcher module.  GTK integration is provided
through small duck-typed helpers so this module remains usable by unit tests,
scripts, and future front ends.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class DesignTokens:
    """Palette, sizing, and rhythm values used by the launcher UI.

    Values intentionally use CSS-friendly strings where GTK expects a color,
    while dimensions remain integers for use with ``set_margin_*`` and
    ``set_spacing``.  A single immutable object makes theme changes explicit
    and prevents one view from mutating another view's visual language.
    """

    # Neutral graphite and periwinkle keep artwork in focus. Desktop and
    # custom accents remain opt-in choices.
    ink: str = "#f1f2f6"
    ink_muted: str = "#a6aab7"
    ink_subtle: str = "#838897"
    canvas: str = "#101315"
    canvas_raised: str = "#181c1f"
    surface: str = "#20262a"
    surface_hover: str = "#293137"
    surface_active: str = "#344048"
    outline: str = "#3b464d"
    outline_strong: str = "#56616a"
    accent: str = "#9191f7"
    accent_strong: str = "#acacff"
    accent_ink: str = "#141423"
    success: str = "#88c39a"
    warning: str = "#e4b85d"
    danger: str = "#e98478"
    space_1: int = 4
    space_2: int = 8
    space_3: int = 12
    space_4: int = 16
    space_5: int = 20
    space_6: int = 24
    space_7: int = 32
    radius_sm: int = 8
    radius_md: int = 12
    radius_lg: int = 18
    control_height: int = 40
    touch_target: int = 44
    content_max_width: int = 1440

    @property
    def spacing(self) -> tuple[int, ...]:
        """Return the spacing scale in ascending order."""

        return (
            self.space_1,
            self.space_2,
            self.space_3,
            self.space_4,
            self.space_5,
            self.space_6,
            self.space_7,
        )

    def color(self, name: str) -> str:
        """Look up a palette color by name with a useful error message."""

        try:
            value = getattr(self, name)
        except AttributeError as error:
            raise KeyError(f"Unknown design color: {name}") from error
        if not isinstance(value, str) or not value.startswith("#"):
            raise KeyError(f"{name!r} is not a palette color")
        return value


TOKENS = DesignTokens()


@dataclass(frozen=True)
class ControlHelp:
    """Human-facing and assistive text for an icon or compact control."""

    label: str
    description: str
    shortcut: str | None = None
    category: str = "Navigation"

    def tooltip(self, *, include_shortcut: bool = True) -> str:
        """Build a concise tooltip that explains an icon's action."""

        text = f"{self.label}: {self.description}"
        if include_shortcut and self.shortcut:
            text += f" ({self.shortcut})"
        return text


# Keep action IDs stable: they are also useful as analytics/event names and
# make it possible for future themes or plugins to replace the visible copy.
CONTROL_HELP: Mapping[str, ControlHelp] = {
    "add-game": ControlHelp("Add game", "Create a game entry manually", "Ctrl+N", "Library"),
    "import-library": ControlHelp("Import library", "Scan a folder or launcher for installed games", "Ctrl+I", "Library"),
    "play": ControlHelp("Play", "Launch the selected game", "Enter", "Library"),
    "search": ControlHelp("Search games", "Find games by title, tag, or executable", "Ctrl+K", "Library"),
    "filters": ControlHelp("Filters", "Show favorites, recently played, or missing games", "Ctrl+F", "Library"),
    "collections": ControlHelp("Collections", "Organize games into custom groups", None, "Library"),
    "favorites": ControlHelp("Favorites", "Show games marked as favorites", None, "Library"),
    "statistics": ControlHelp("Statistics", "Review playtime and library activity", None, "Insights"),
    "session-history": ControlHelp("Session history", "See recent launches and session durations", None, "Insights"),
    "storage": ControlHelp("Storage usage", "Inspect game, prefix, cache, and backup disk usage", None, "Insights"),
    "proton-manager": ControlHelp("Proton manager", "Install and manage compatibility runners", None, "Tools"),
    "downloads": ControlHelp("Downloads", "View active and completed downloads", None, "Tools"),
    "settings": ControlHelp("Settings", "Configure appearance, behavior, and launch options", "Ctrl+,", "Tools"),
    "refresh": ControlHelp("Refresh library", "Rescan game sources and update metadata", "Ctrl+R", "Library"),
    "surprise": ControlHelp("Surprise me", "Choose a playable game at random", None, "Library"),
    "fullscreen": ControlHelp("Fullscreen", "Toggle fullscreen mode", "Alt+Enter", "Window"),
    "view-grid": ControlHelp("Grid view", "Show games as cover art cards", "G", "View"),
    "view-list": ControlHelp("List view", "Show games in a compact list", "L", "View"),
    "sort": ControlHelp("Sort games", "Choose how games are ordered", None, "View"),
    "backup": ControlHelp("Backups", "Create or restore launcher data backups", None, "Tools"),
    "diagnostics": ControlHelp("Diagnostics", "Check runners, prefixes, and library health", None, "Tools"),
    "close": ControlHelp("Close", "Close this window", "Esc", "Window"),
}


def get_control_help(action: str) -> ControlHelp:
    """Return help metadata for ``action`` or raise a clear error."""

    action_id = normalize_action_id(action)
    try:
        return CONTROL_HELP[action_id]
    except KeyError as error:
        raise KeyError(f"Unknown control action: {action_id}") from error


def normalize_action_id(action: str) -> str:
    """Normalize action names from labels, IDs, or plugin-provided strings."""

    if not isinstance(action, str):
        raise TypeError("Control action must be a string")
    action_id = "-".join(action.strip().lower().replace("_", "-").split())
    if not action_id:
        raise ValueError("Control action cannot be empty")
    return action_id


def tooltip_for(action: str, *, include_shortcut: bool = True) -> str:
    """Return tooltip copy for a known action."""

    return get_control_help(action).tooltip(include_shortcut=include_shortcut)


def apply_control_help(
    widget: Any,
    action: str,
    *,
    include_shortcut: bool = True,
    accessible_label: str | None = None,
) -> Any:
    """Apply tooltip and accessible naming to a GTK-like widget.

    ``Gtk.Widget`` has changed its accessibility API between GTK versions.  We
    therefore prefer the stable tooltip setter and then try the available
    accessible-label mechanisms.  The widget is returned to support fluent
    construction (``apply_control_help(Gtk.Button(), "play")``).
    """

    if widget is None:
        raise TypeError("Cannot apply control help to None")
    help_text = get_control_help(action)
    tooltip = help_text.tooltip(include_shortcut=include_shortcut)
    label = accessible_label or help_text.label

    set_tooltip = getattr(widget, "set_tooltip_text", None)
    if callable(set_tooltip):
        set_tooltip(tooltip)
    else:
        # Useful for lightweight test doubles and custom widgets.
        try:
            setattr(widget, "tooltip_text", tooltip)
        except Exception:
            pass

    set_label = getattr(widget, "set_accessible_label", None)
    if callable(set_label):
        set_label(label)
    else:
        # Gtk 4 exposes accessible properties through update_property.  Import
        # lazily so this pure module still imports on headless CI machines.
        update_property = getattr(widget, "update_property", None)
        if callable(update_property):
            try:
                from gi.repository import Gtk  # type: ignore

                update_property([Gtk.AccessibleProperty.LABEL], [label])
            except Exception:
                pass
        else:
            try:
                setattr(widget, "accessible_label", label)
            except Exception:
                pass
    return widget


def build_theme_css(tokens: DesignTokens = TOKENS) -> str:
    """Return GTK CSS for the shared launcher surfaces and controls.

    This is intentionally scoped to classes rather than global widgets.  A
    caller can load it once and compose surfaces using ``launcher-*`` classes
    without unexpectedly restyling dialogs owned by the desktop environment.
    """

    return f"""
.launcher-surface {{
  background: {tokens.canvas};
  color: {tokens.ink};
}}
.launcher-surface.raised {{
  background: {tokens.canvas_raised};
}}
.launcher-card {{
  background: {tokens.surface};
  border: 1px solid {tokens.outline};
  border-radius: {tokens.radius_md}px;
  padding: {tokens.space_4}px;
}}
.launcher-card:hover {{
  background: {tokens.surface_hover};
  border-color: {tokens.outline_strong};
}}
.launcher-card:selected,
.launcher-card.active {{
  background: {tokens.surface_active};
  border-color: {tokens.accent};
}}
.launcher-button {{
  min-height: {tokens.control_height}px;
  min-width: {tokens.touch_target}px;
  padding: 0 {tokens.space_3}px;
  border-radius: {tokens.radius_sm}px;
  color: {tokens.ink};
}}
.launcher-button.suggested-action {{
  background: {tokens.accent};
  color: {tokens.accent_ink};
}}
.launcher-button.suggested-action:hover {{
  background: {tokens.accent_strong};
}}
.launcher-caption {{
  color: {tokens.ink_muted};
  font-size: 0.9em;
}}
.launcher-eyebrow {{
  color: {tokens.accent_strong};
  font-size: 0.78em;
  font-weight: 700;
  letter-spacing: 0.12em;
}}
.launcher-badge.success {{ color: {tokens.success}; }}
.launcher-badge.warning {{ color: {tokens.warning}; }}
.launcher-badge.danger {{ color: {tokens.danger}; }}
""".strip()


@dataclass(frozen=True)
class ViewSpec:
    """Small descriptor for a navigation destination or launcher surface."""

    action: str
    title: str
    description: str
    icon_name: str
    category: str = "Navigation"
    badge: str | None = None
    metadata: Mapping[str, str] = field(default_factory=dict)

    def help_text(self) -> str:
        """Expose a description suitable for a navigation item tooltip."""

        return f"{self.title}: {self.description}"


DEFAULT_VIEWS: tuple[ViewSpec, ...] = (
    ViewSpec("library", "Library", "Browse and launch your games", "library-symbolic", "Navigation"),
    ViewSpec("favorites", "Favorites", "Jump back to games you love", "starred-symbolic", "Navigation"),
    ViewSpec("statistics", "Statistics", "Understand your play habits", "chart-bar-symbolic", "Insights"),
    ViewSpec("proton-manager", "Proton manager", "Manage compatibility runners", "applications-system-symbolic", "Tools"),
    ViewSpec("settings", "Settings", "Customize Larp Launcher", "settings-symbolic", "Tools"),
)


__all__ = [
    "CONTROL_HELP",
    "DEFAULT_VIEWS",
    "TOKENS",
    "ControlHelp",
    "DesignTokens",
    "ViewSpec",
    "apply_control_help",
    "build_theme_css",
    "get_control_help",
    "normalize_action_id",
    "tooltip_for",
]


def build_workspace_css(accent: str = "#9191f7") -> str:
    """Final workspace rules, kept together so visual decisions cannot drift."""
    return "@define-color larp_accent " + accent + ";\n" + """
window.main-window { background: #101115; color: #f1f2f6; font-family: Inter, Cantarell, sans-serif; font-size: 14px; }
window.main-window > headerbar { background: #14161b; color: #f1f2f6; box-shadow: none; border-bottom: 1px solid #252830; }
window.main-window > headerbar label, window.main-window > headerbar button { color: #f1f2f6; }
window.main-window .content-shell, window.main-window .workspace-page { background-color: #101216; }
window.main-window .launcher-sidebar {
    min-width: 192px; padding: 18px 13px 14px; background: #181a20;
    border-right: 1px solid #292c35;
}
window.main-window .sidebar-brand { padding: 4px 8px 26px; }
window.main-window .sidebar-brand-mark { min-width: 34px; min-height: 34px; padding: 0; background: @larp_accent; border-radius: 9px; color: #ffffff; font-size: 27px; font-weight: 700; }
window.main-window .sidebar-brand-name { font-size: 18px; font-weight: 800; letter-spacing: 1.2px; }
window.main-window .sidebar-brand-caption { font-size: 9px; letter-spacing: 1.1px; color: #9298a8; }
window.main-window .sidebar-section-label { margin: 16px 10px 7px; font-size: 10px; font-weight: 700; letter-spacing: 1px; color: #818797; }
window.main-window button.sidebar-item { min-height: 40px; padding: 0 10px; margin: 1px 0; border: 1px solid transparent; border-radius: 7px; background: transparent; color: #a9aebc; font-size: 14px; font-weight: 500; }
window.main-window button.sidebar-item image { -gtk-icon-size: 18px; }
window.main-window button.sidebar-item:hover { background: #242731; color: #f1f2f6; }
window.main-window button.sidebar-item.selected { background: alpha(@larp_accent, 0.14); border-color: alpha(@larp_accent, 0.12); color: #eeedff; }
window.main-window button.sidebar-item.selected image { color: @larp_accent; }
window.main-window .global-toolbar { padding: 16px 28px; border-bottom: 1px solid #242730; }
window.main-window .main-control { min-height: 34px; padding: 0 12px; border: 1px solid #323641; border-radius: 7px; background: #1c1f27; color: #e5e7ee; font-size: 13px; font-weight: 500; box-shadow: none; }
window.main-window .main-control:hover { background: #282c36; border-color: #484d5c; }
window.main-window .main-control:focus-visible { outline: 2px solid @larp_accent; outline-offset: 2px; box-shadow: none; }
window.main-window .global-toolbar entry { background: #1c1f27; border-color: #2a2e38; font-weight: 400; }
window.main-window .global-toolbar entry image { color: #9197a7; margin-right: 6px; }
window.main-window .global-toolbar button.suggested-action { background: @larp_accent; color: #121321; border-color: transparent; font-weight: 700; padding: 0 17px; }
window.main-window .global-toolbar button.suggested-action:hover { background: lighter(@larp_accent); }
window.main-window .library-header { margin: 27px 28px 22px; padding: 0; background: none; border: none; box-shadow: none; }
window.main-window .brand-title { font-size: 28px; font-weight: 750; letter-spacing: -0.5px; }
window.main-window .brand-subtitle { font-size: 12px; color: #969cab; font-weight: 400; }
window.main-window menubutton.main-control { border: none; padding: 0; background: transparent; min-height: 0; }
window.main-window .library-controls { margin: 0 28px 8px; }
window.main-window .library-controls button, window.main-window .library-controls menubutton > button { min-height: 34px; padding: 0 10px; border: 1px solid #2d313b; border-radius: 6px; background: #1c1f27; color: #aeb4c3; box-shadow: none; font-size: 13px; }
window.main-window .library-controls button:hover { background: #2b2e3a; color: #f1f2f6; }
window.main-window .library-controls menubutton.active-filter > button { color: @larp_accent; border-color: alpha(@larp_accent, 0.5); }
window.main-window .view-switcher { border: 1px solid #2d313b; border-radius: 6px; padding: 2px; background: #1c1f27; }
window.main-window .view-switcher button { min-height: 28px; min-width: 28px; padding: 0; border: none; background: transparent; border-radius: 4px; }
window.main-window .view-switcher button.selected { background: #3b3e50; color: #e0dfff; }
window.main-window flowbox { background: transparent; padding: 0; }
window.main-window entry.flowbox-entry { padding: 0; border: none; border-radius: 8px; outline: none; background: transparent; box-shadow: none; transform: none; }
window.main-window entry.flowbox-entry.cover-container .game,
window.main-window entry.flowbox-entry.cover-container:selected .game,
window.main-window entry.flowbox-entry.cover-container:selected:focus .game,
window.main-window entry.flowbox-entry.cover-container:hover .game { border: none; background: transparent; box-shadow: none; }
window.main-window .cover-art { border-radius: 8px; box-shadow: 0 4px 12px alpha(black, 0.25); outline: 1px solid alpha(white, 0.08); outline-offset: -1px; }
window.main-window entry.flowbox-entry:hover .cover-art { outline: 1px solid alpha(white, 0.28); }
window.main-window entry.flowbox-entry:selected .cover-art { outline: 2px solid @larp_accent; outline-offset: -2px; }
window.main-window entry.flowbox-entry:focus-visible .cover-art { outline: 3px solid @larp_accent; outline-offset: -3px; }
window.main-window .game-label { color: #e6e8ef; font-size: 14px; font-weight: 650; }
window.main-window .game-meta { color: #9299aa; font-size: 12px; font-weight: 400; }
window.main-window .card-actions { margin-top: 8px; }
window.main-window .card-actions button { min-height: 30px; padding: 0 8px; border: 1px solid #2e323e; border-radius: 5px; background: #22252e; color: #d6dae5; box-shadow: none; font-size: 12px; font-weight: 600; }
window.main-window .card-actions button:hover { background: #323647; border-color: #5c6178; color: #fff; }
window.main-window .card-actions button:focus-visible { outline: 2px solid @larp_accent; outline-offset: 2px; }
window.main-window entry.flowbox-entry:selected .card-play { background: alpha(@larp_accent, 0.17); border-color: alpha(@larp_accent, 0.25); color: #dedcff; }
window.main-window .card-actions image { -gtk-icon-size: 14px; }
window.main-window .card-overflow { min-width: 18px; }
window.main-window entry.flowbox-entry.running .game-meta { color: #8dc8a2; }
window.main-window entry.flowbox-entry.favorite .cover-art { box-shadow: 0 4px 12px alpha(black, 0.25); }
window.main-window entry.flowbox-entry:not(.cover-container) .card-actions { margin-top: 0; }
window.main-window entry.flowbox-entry:not(.cover-container) .game { background: #191c23; border: 1px solid #292e39; border-radius: 8px; }
window.main-window entry.flowbox-entry:not(.cover-container):selected .game,
window.main-window entry.flowbox-entry:not(.cover-container):selected:focus .game { background: alpha(@larp_accent, 0.1); border-color: alpha(@larp_accent, 0.5); }
window.main-window entry.flowbox-entry:not(.cover-container):selected .game-label { color: #eeedff; }
window.main-window entry.flowbox-entry:not(.cover-container) .game-meta { color: #a0a7b8; }
window.main-window .empty-state-card { padding: 24px; background: transparent; border: none; box-shadow: none; }
window.main-window .empty-state { margin: 0; padding: 8px; font-size: 16px; }
window.main-window popover contents { background: #20232c; color: #e5e7ee; border: 1px solid #3b4050; border-radius: 10px; }
window.launcher-dialog { background: #13151b; color: #e7e9f1; font-family: Inter, Cantarell, sans-serif; font-size: 14px; }
window.launcher-dialog .dialog-title { font-size: 25px; font-weight: 750; letter-spacing: -0.4px; }
window.launcher-dialog .preferences-header { padding: 24px 28px 20px; border-bottom: 1px solid #2b2f3a; }
window.launcher-dialog .preferences-description { font-size: 12px; color: #9da5b7; }
window.launcher-dialog .preferences-navigation { padding: 20px 12px; background: #191c24; border-right: 1px solid #2b2f3a; }
window.launcher-dialog button.preferences-nav-item { min-height: 40px; padding: 0 10px; background: transparent; border: 1px solid transparent; border-radius: 7px; color: #aab1c2; font-size: 13px; font-weight: 500; box-shadow: none; }
window.launcher-dialog button.preferences-nav-item:checked { color: #e8e6ff; background: alpha(@larp_accent, 0.14); border-color: alpha(@larp_accent, 0.12); }
window.launcher-dialog button.preferences-nav-item:checked image { color: @larp_accent; }
window.launcher-dialog .preferences-page { padding: 22px 24px; }
window.launcher-dialog .preferences-section { padding: 18px; background: #1c1f28; border: 1px solid #303542; border-radius: 10px; }
window.launcher-dialog .preferences-section-title { font-size: 16px; font-weight: 700; }
window.launcher-dialog entry, window.launcher-dialog dropdown > button { min-height: 34px; padding: 0 10px; background: #14171e; border: 1px solid #343a49; border-radius: 6px; color: #e1e5ef; box-shadow: none; }
window.launcher-dialog button { min-height: 34px; padding: 0 12px; background: #2a2f3c; border: 1px solid #3a4152; border-radius: 6px; color: #dce1ee; box-shadow: none; font-size: 13px; }
window.launcher-dialog button:hover { background: #363d4d; }
window.launcher-dialog button.suggested-action { background: @larp_accent; color: #151624; border-color: transparent; font-weight: 700; }
window.launcher-dialog checkbutton { min-height: 29px; }
window.launcher-dialog checkbutton:disabled { opacity: 0.45; }
window.launcher-dialog .dialog-footer { padding: 16px 24px; border-top: 1px solid #2b2f3a; }
window.launcher-dialog .dialog-footer button { min-width: 85px; }
window.launcher-dialog .cover-empty { background: #222634; border: 1px dashed #51596e; }
window.launcher-dialog .linked button:checked { background: #383b53; color: #e9e6ff; }
window.main-window .carousel-actions { margin: 12px 28px 24px; }
window.main-window .carousel-actions button { min-width: 100px; background: @larp_accent; color: #151624; }
window.main-window .missing-cover { background: linear-gradient(140deg, #252b3b, #181c27); border: 1px solid #343c50; border-radius: 8px; }
window.main-window .cover-monogram { font-size: 40px; font-weight: 300; color: #7d89a7; }
window.main-window entry.flowbox-entry:selected .missing-cover { border: 2px solid @larp_accent; }
window.launcher-dialog entry.entry, window.launcher-dialog .combobox { border: 1px solid #e98478; box-shadow: 0 0 0 1px alpha(#e98478, 0.2); }

window.main-window .game-title-button { min-height: 22px; padding: 0; border: 0; border-radius: 3px; background: transparent; box-shadow: none; }
window.main-window .game-title-button:hover .game-label { color: @larp_accent; }
window.main-window .card-favorite { margin: 9px; min-width: 28px; min-height: 28px; padding: 2px; border-radius: 7px; background: alpha(#12151b, 0.88); border: 1px solid alpha(white, 0.22); color: #d7dbea; opacity: 0; transition: opacity 130ms ease, background-color 130ms ease; }
window.main-window entry.flowbox-entry:hover .card-favorite, window.main-window .card-favorite:focus-visible, window.main-window .card-favorite:checked { opacity: 1; }
window.main-window .card-favorite:checked { color: #d7ceff; background: #333148; }
window.main-window .details-toolbar { padding: 20px 28px; border-bottom: 1px solid #292d38; }
window.main-window .details-toolbar button, window.main-window .game-details button, window.main-window .home-body button { min-height: 34px; padding: 0 12px; background: #242833; color: #e1e4ed; border: 1px solid #373d4d; border-radius: 6px; box-shadow: none; font-size: 13px; }
window.main-window .game-details button:hover, window.main-window .home-body button:hover { background: #343a4b; }
window.main-window .game-details button.suggested-action { background: @larp_accent; color: #151624; border-color: transparent; font-weight: 700; }
window.main-window .details-body, window.main-window .home-body { padding: 24px 28px 32px; }
window.main-window .landscape-art { border-radius: 10px; }
window.main-window .detail-eyebrow { color: #9da6bd; font-size: 11px; font-weight: 650; letter-spacing: 1px; }
window.main-window .detail-title { color: #edf0f7; font-size: 30px; font-weight: 750; letter-spacing: -0.6px; }
window.main-window .detail-trail { color: #a5adbf; font-size: 13px; }
window.main-window .detail-description { color: #b4bdce; font-size: 14px; line-height: 1.5; }
window.main-window .detail-status { color: #94c9a6; font-size: 12px; }
window.main-window .detail-facts { padding: 18px 0; border-top: 1px solid #2c303c; border-bottom: 1px solid #2c303c; }
window.main-window .detail-fact-label { color: #8893aa; font-size: 11px; font-weight: 600; letter-spacing: 0.5px; }
window.main-window .detail-fact-value { color: #e0e5f0; font-size: 14px; }
window.main-window .detail-section-title { color: #e3e8f2; font-size: 17px; font-weight: 650; }
window.main-window .detail-info { border-left: 1px solid #303542; padding-left: 24px; }
window.main-window .metadata-source { border-top: 1px solid #2c303c; padding-top: 20px; }
window.main-window .metadata-source entry { background: #1c2029; color: #dee4ef; border: 1px solid #3b4253; min-height: 34px; border-radius: 6px; }
window.main-window .metadata-source .preferences-description { color: #929eb6; font-size: 12px; }
window.main-window .is-favorite { color: #c5baff; border-color: #655c8c; }
window.main-window .detail-tag { background: #242938; border: 1px solid #353c50; border-radius: 5px; padding: 4px 9px; color: #aebbd3; font-size: 12px; }
window.main-window .home-game-row { padding: 14px; background: #1b1f28; border: 1px solid #2e3543; border-radius: 10px; }
window.main-window .home-body .home-game-title { background: transparent; border: 0; padding: 0; font-size: 18px; font-weight: 650; }
window.launcher-dialog .metadata-section-heading { color: #bbc5da; font-size: 13px; font-weight: 650; margin-top: 8px; }
window.launcher-dialog textview text { background: #191d26; color: #d8dfed; }
window.launcher-dialog textview { padding: 10px; border: 1px solid #343b4a; border-radius: 6px; }
window.launcher-dialog .diagnostic-row { padding: 12px; background: #202530; border: 1px solid #333b4b; border-radius: 8px; }
window.launcher-dialog .diagnostic-row.error { border-left: 3px solid #db8d84; }
window.launcher-dialog .diagnostic-row.warning { border-left: 3px solid #c4ad78; }
window.launcher-dialog .diagnostic-row.ok { border-left: 3px solid #86b99a; }
window.launcher-dialog .runner-inventory { padding: 18px; background: #202530; border: 1px solid #353d4c; border-radius: 9px; }
window.launcher-dialog .runner-inventory .eyebrow { color: #a9a4e4; font-size: 11px; letter-spacing: 1px; }
window.launcher-dialog .runner-inventory .caption { color: #a5afc2; }
window.launcher-dialog .runner-inventory .warning { color: #d3be8e; }
window.launcher-dialog frame { border-color: #303744; border-radius: 8px; }
window.launcher-dialog .recovery-heading { font-size: 24px; font-weight: 700; margin-bottom: 8px; }
window.launcher-dialog .recovery-column-header label { color: #cbd2df; font-size: 13px; font-weight: 600; opacity: 1; }
window.launcher-dialog .recovery-column-header label:backdrop { color: #bfc7d5; opacity: 1; }

window.launcher-dialog .utility-empty { padding: 24px; border: 1px solid #343b49; border-radius: 9px; background: #1c212c; }
window.launcher-dialog .dashboard-card { padding: 14px; border: 1px solid #343b49; border-radius: 9px; background: #1c212c; }
window.launcher-dialog treeview { background: #1a1e27; color: #d9dfeb; }
window.launcher-dialog treeview.view header button { background: #252b37; color: #b8c2d6; border-radius: 0; padding: 6px 8px; min-height: 24px; font-size: 11px; }
window.launcher-dialog .diagnostic-cockpit { padding: 14px; background: #1b202a; border: 1px solid #343b49; border-radius: 8px; }
window.launcher-dialog headerbar { background: #1c202a; color: #dce3ef; border-bottom: 1px solid #303745; box-shadow: none; }
window.launcher-dialog .boxed-list { background: #1c212b; color: #dce3ef; border: 1px solid #343b49; border-radius: 8px; }
window.launcher-dialog .boxed-list row { padding: 4px; border-bottom: 1px solid #303642; }
window.main-window .settings-page .dialog-title { font-size: 28px; font-weight: 750; letter-spacing: -0.4px; }
window.main-window .game-editor-page .preferences-description { color: #9da5b7; }
window.main-window .game-editor-page .cover-empty { background: #222634; border: 1px dashed #51596e; }
window.main-window .game-editor-page .dialog-footer { padding: 14px 28px; border-top: 1px solid #2b2f3a; }
window.main-window .settings-page .preferences-header { padding: 28px 28px 14px; }
window.main-window .settings-page .preferences-description { font-size: 13px; color: #9da5b7; }
window.main-window .settings-page .preferences-navigation { padding: 0 24px 12px; border-bottom: 1px solid #2b2f3a; }
window.main-window .settings-page .preferences-navigation { background: #101216; }
window.main-window .settings-page button.preferences-nav-item { min-height: 38px; padding: 0 12px; background: transparent; border: 1px solid transparent; border-radius: 7px; color: #aab1c2; font-weight: 500; box-shadow: none; }
window.main-window .settings-page button.preferences-nav-item:hover { background: #242834; }
window.main-window .settings-page button.preferences-nav-item:checked { color: #d9d8ff; background: transparent; border-radius: 0; border-bottom: 2px solid @larp_accent; }
window.main-window .settings-page button.preferences-nav-item:checked image { color: @larp_accent; }
window.main-window .settings-page .preferences-page { padding: 22px 28px; }
window.main-window .settings-page .preferences-section { padding: 0; background: transparent; border: none; }
window.main-window .settings-page .preference-row { padding: 12px 0; border-bottom: 1px solid #292c34; }
window.main-window .settings-page .preferences-section-title { font-size: 16px; font-weight: 700; }
window.main-window .settings-page .dialog-footer { padding: 14px 28px; border-top: 1px solid #2b2f3a; }
window.main-window .settings-page .dialog-footer button { min-width: 95px; }
window.main-window .runner-page-heading { padding: 28px 28px 8px; }
window.main-window .runner-page .runner-inventory { padding: 16px; background: #1c1f28; border: 1px solid #303542; border-radius: 9px; }
window.main-window .runner-page .runner-inventory .launcher-eyebrow { color: #b4b1ed; font-weight: 700; }
window.main-window .runner-page .runner-inventory .launcher-caption { color: #a5afc2; }
window.main-window .runner-page .runner-inventory .launcher-badge.warning { color: #d3be8e; }
window.main-window .runner-page .runner-inventory .launcher-badge.success { color: #a7cdb2; }
window.main-window .diagnostics-page-heading { padding: 28px 28px 0; }
window.main-window .diagnostics-page .diagnostics-loading { padding: 28px; }
window.main-window .diagnostics-page .diagnostics-window { padding: 0 10px; }
window.main-window .diagnostics-page .diagnostic-row { padding: 12px; background: #202530; border: 1px solid #333b4b; border-radius: 8px; }
window.main-window .diagnostics-page .diagnostic-row.error { border-left: 3px solid #db8d84; }
window.main-window .diagnostics-page .diagnostic-row.warning { border-left: 3px solid #c4ad78; }
window.main-window .diagnostics-page .diagnostic-row.ok { border-left: 3px solid #86b99a; }
window.main-window .diagnostics-page .diagnostic-cockpit { padding: 14px; background: #1b202a; border: 1px solid #343b49; border-radius: 8px; }
window.main-window .diagnostics-page .metadata-section-heading { color: #bbc5da; font-weight: 650; margin-top: 8px; }
window.main-window .diagnostics-page .preferences-description { color: #a0a8b9; font-size: 13px; }
window.main-window .logs-heading { padding: 28px 28px 14px; }
window.main-window .logs-toolbar { padding: 0 28px 8px; }
window.main-window .logs-count { padding: 0 28px 8px; }
window.main-window .logs-scroller { margin: 0 28px; border: 1px solid #343b49; border-radius: 8px; background: #191d26; }
window.main-window .logs-text { padding: 12px; background: #191d26; color: #d8dfed; }
window.main-window .logs-text text { background: #191d26; color: #d8dfed; }
window.main-window .logs-footer { padding: 14px 28px; }
window.main-window .backup-page-heading { padding: 28px 28px 0; }
window.main-window .restore-page .recovery-heading, window.main-window .backup-page .recovery-heading { font-size: 19px; font-weight: 700; margin-bottom: 4px; }
window.main-window .restore-page .recovery-column-header label, window.main-window .backup-page .recovery-column-header label { color: #cbd2df; font-size: 13px; font-weight: 600; opacity: 1; }
window.main-window .backup-page .backup-controls flowboxchild { padding: 0; }
window.main-window .restore-page .dialog-footer, window.main-window .backup-page .dialog-footer { padding: 14px 24px; border-top: 1px solid #2b2f3a; }
window.main-window .sessions-body { padding: 28px; }
window.main-window .session-empty { padding: 12px 0; background: transparent; border: none; }
window.main-window .session-empty image { color: #9da8be; }
window.main-window .session-row { padding: 16px; background: #1c212c; border: 1px solid #343b49; border-radius: 8px; }
window.main-window .session-history-row { padding: 12px 0; border-bottom: 1px solid #292f3b; }
window.main-window .session-title { color: #e6eaf2; font-size: 15px; font-weight: 650; }
window.main-window .sessions-page button { min-height: 34px; padding: 0 14px; background: #272d3a; border: 1px solid #3a4251; border-radius: 6px; color: #e0e5ef; }
window.main-window .sessions-page button:hover { background: #343c4b; }
window.main-window .collections-body { padding: 28px; }
window.main-window .collection-row, window.main-window .collection-form { padding: 18px; background: #1c212b; border: 1px solid #343b49; border-radius: 8px; }
window.main-window .collections-page button { min-height: 34px; padding: 0 12px; background: #272d3a; border: 1px solid #3a4251; border-radius: 6px; color: #e0e5ef; }
window.main-window .collections-page button:hover { background: #343c4b; }
window.main-window .collections-page button.suggested-action { background: @larp_accent; color: #151624; font-weight: 700; }
window.main-window .collections-page button.collection-title { background: transparent; border: 0; padding: 0; font-size: 16px; font-weight: 650; }
window.main-window .collections-page button.collection-art-button { background: transparent; border: 0; padding: 0; }
window.main-window .collections-page entry { min-height: 34px; padding: 0 10px; background: #14171e; border: 1px solid #343a49; color: #e1e5ef; border-radius: 6px; }
window.main-window .collection-error { color: #eda49e; }
window.main-window .storage-body { padding: 28px; }
window.main-window .statistics-heading { padding: 28px 28px 0; }
window.main-window .statistics-dashboard { padding: 0 10px; }
window.main-window .statistics-activity { padding: 28px; }
window.main-window .statistics-dashboard flowboxchild { padding: 0; background: transparent; }
window.main-window .dashboard-card { border: 1px solid #343b49; border-radius: 9px; background: #1c212c; }
window.main-window .storage-summary { padding: 20px; background: #1c212b; border: 1px solid #343b49; border-radius: 8px; }
window.main-window .storage-row { padding: 12px 0; border-bottom: 1px solid #292f3b; }
window.main-window .storage-page button { min-height: 34px; padding: 0 12px; background: #272d3a; border: 1px solid #3a4251; border-radius: 6px; color: #e0e5ef; }
window.main-window .card-details { margin: 9px; min-height: 28px; padding: 0 10px; border: 1px solid alpha(white, 0.22); border-radius: 6px; background: alpha(#12151b, 0.9); color: #f0f1f7; font-size: 12px; font-weight: 650; opacity: 0; transition: opacity 130ms ease; }
window.main-window entry.flowbox-entry:hover .card-details, window.main-window .card-details:focus-visible { opacity: 1; }
window.main-window .card-details:hover { background: #353b4d; }
"""


def build_light_workspace_css():
    """Light surfaces matching the workspace hierarchy and contrast."""
    return """
window.main-window { background: #f5f6f9; color: #20232d; }
window.main-window > headerbar { background: #f9fafc; color: #20232d; border-color: #dfe2e9; }
window.main-window > headerbar label, window.main-window > headerbar button { color: #20232d; }
window.main-window .content-shell, window.main-window .workspace-page { background-color: #f5f6f9; color: #20232d; }
window.main-window .launcher-sidebar { background: #eceef3; border-color: #dce0e8; }
window.main-window .sidebar-brand-name, window.main-window .brand-title { color: #20232d; }
window.main-window .sidebar-brand-caption, window.main-window .sidebar-section-label, window.main-window .brand-subtitle { color: #626a7a; }
window.main-window button.sidebar-item { color: #515969; }
window.main-window button.sidebar-item:hover { background: #dfe2eb; color: #252938; }
window.main-window button.sidebar-item.selected { background: alpha(@larp_accent, 0.19); border-color: alpha(@larp_accent, 0.22); color: #34305d; }
window.main-window .global-toolbar, window.main-window .details-toolbar { border-color: #dce0e8; }
window.main-window .main-control, window.main-window .global-toolbar entry, window.main-window .library-controls button, window.main-window .library-controls menubutton > button { background: #fff; border-color: #d8dce5; color: #343a49; }
window.main-window .main-control:hover, window.main-window .library-controls button:hover { background: #e9ebf2; color: #20232d; }
window.main-window .view-switcher { background: #e7e9ef; border-color: #d5d9e2; }
window.main-window .view-switcher button { background: transparent; color: #545b69; }
window.main-window .view-switcher button.selected { background: #fff; color: #484278; }
window.main-window .game-label, window.main-window .session-title, window.main-window .detail-section-title, window.main-window .detail-title, window.main-window .detail-fact-value { color: #252936; }
window.main-window .game-meta, window.main-window .detail-description, window.main-window .detail-trail, window.main-window .detail-eyebrow, window.main-window .detail-fact-label { color: #626a7a; }
window.main-window .card-actions button { background: #e9ebf1; border-color: #d6dae4; color: #333a49; }
window.main-window .card-actions button:hover { background: #dfe2eb; color: #252936; }
window.main-window entry.flowbox-entry:selected .card-play { color: #3f3b6e; }
window.main-window entry.flowbox-entry:not(.cover-container) .game { background: #fff; border-color: #dce0e8; }
window.main-window entry.flowbox-entry:not(.cover-container):selected .game-label { color: #34305d; }
window.main-window entry.flowbox-entry:not(.cover-container) .game-meta { color: #626a7a; }
window.main-window .missing-cover { background: #e2e5ed; border-color: #ced3de; }
window.main-window .cover-monogram { color: #70798c; }
window.main-window popover contents { background: #fff; color: #252936; border-color: #cfd4df; }
window.main-window .settings-page .preferences-navigation { background: #f5f6f9; border-color: #dce0e8; }
window.main-window .settings-page button.preferences-nav-item { color: #596171; }
window.main-window .settings-page button.preferences-nav-item:hover { background: #e8eaf0; }
window.main-window .settings-page button.preferences-nav-item:checked { color: #39345f; }
window.main-window .settings-page .preferences-description, window.main-window .game-editor-page .preferences-description { color: #626a7a; }
window.main-window .settings-page .preference-row, window.main-window .settings-page .dialog-footer, window.main-window .game-editor-page .dialog-footer { border-color: #dde1e8; }
window.main-window .game-editor-page .cover-empty { background: #e8eaf2; border-color: #adb4c4; color: #343a49; }
window.main-window .session-row, window.main-window .collection-row, window.main-window .collection-form, window.main-window .dashboard-card, window.main-window .storage-summary, window.main-window .home-game-row, window.main-window .runner-page .runner-inventory, window.main-window .diagnostics-page .diagnostic-row, window.main-window .diagnostics-page .diagnostic-cockpit { background: #fff; border-color: #dce0e8; color: #252936; }
window.main-window .session-history-row, window.main-window .storage-row, window.main-window .detail-facts, window.main-window .detail-info, window.main-window .metadata-source { border-color: #dce0e8; }
window.main-window .sessions-page button, window.main-window .collections-page button, window.main-window .storage-page button, window.main-window .game-details button, window.main-window .home-body button, window.main-window .details-toolbar button { background: #fff; border-color: #d6dae4; color: #343a49; }
window.main-window .sessions-page button:hover, window.main-window .collections-page button:hover, window.main-window .storage-page button:hover, window.main-window .game-details button:hover { background: #e9ebf2; }
window.main-window .collections-page button.collection-title, window.main-window .collections-page button.collection-art-button, window.main-window .home-body button.home-game-title { background: transparent; border: 0; }
window.main-window .collections-page entry, window.main-window .metadata-source entry { background: #fff; color: #252936; border-color: #ccd2de; }
window.main-window .detail-tag { background: #ebeaf4; border-color: #d9d7e9; color: #544f78; }
window.main-window .game-details button.suggested-action, window.main-window .collections-page button.suggested-action, window.main-window .global-toolbar button.suggested-action { background: @larp_accent; color: #17162a; }
window.main-window .diagnostics-page .preferences-description, window.main-window .diagnostics-page .metadata-section-heading, window.main-window .runner-page .runner-inventory .launcher-caption { color: #606979; }
window.main-window .runner-page .runner-inventory .launcher-eyebrow { color: #625ca7; }
window.main-window .runner-page .runner-inventory .launcher-badge.success { color: #33734a; }
window.main-window .runner-page .runner-inventory .launcher-badge.warning { color: #805d17; }
window.main-window .detail-status { color: #33734a; }
window.main-window entry.flowbox-entry.running .game-meta { color: #33734a; }
window.main-window .logs-scroller, window.main-window .logs-text, window.main-window .logs-text text { background: #fff; color: #303644; border-color: #d6dae4; }
window.main-window .restore-page .recovery-column-header label, window.main-window .backup-page .recovery-column-header label { color: #343a49; }
window.launcher-dialog { background: #f8f9fb; color: #252936; }
window.launcher-dialog headerbar { background: #f0f2f6; color: #252936; border-color: #dce0e8; }
window.launcher-dialog .preferences-description { color: #626a7a; }
window.launcher-dialog entry, window.launcher-dialog dropdown > button { background: #fff; border-color: #ccd2de; color: #252936; }
window.launcher-dialog button { background: #e9ebf1; border-color: #d2d7e1; color: #303644; }
window.launcher-dialog button:hover { background: #dfe2ea; }
window.launcher-dialog button.suggested-action { background: @larp_accent; color: #17162a; }
window.launcher-dialog .dialog-footer { border-color: #dce0e8; }
window.launcher-dialog .preferences-section, window.launcher-dialog .utility-empty, window.launcher-dialog .dashboard-card, window.launcher-dialog .diagnostic-row, window.launcher-dialog .runner-inventory, window.launcher-dialog .boxed-list { background: #fff; color: #252936; border-color: #dce0e8; }
window.launcher-dialog textview text, window.launcher-dialog treeview { background: #fff; color: #303644; }
"""


def workspace_prefers_light(theme_engine, interface_theme, adwaita_dark, system_dark):
    """Resolve the workspace palette using the active theme engine."""
    if theme_engine == "adwaita":
        if interface_theme == "light":
            return True
        if interface_theme == "dark":
            return False
        return adwaita_dark is False
    if theme_engine == "system":
        return system_dark is False
    return False
