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

    # A neutral graphite canvas with warm amber actions.  Keeping the shared
    # palette independent from the desktop accent avoids the launcher drifting
    # into a purple/pink look on systems whose theme uses those defaults.
    ink: str = "#f3eee3"
    ink_muted: str = "#b8b4aa"
    ink_subtle: str = "#8f918e"
    canvas: str = "#101315"
    canvas_raised: str = "#181c1f"
    surface: str = "#20262a"
    surface_hover: str = "#293137"
    surface_active: str = "#344048"
    outline: str = "#3b464d"
    outline_strong: str = "#56616a"
    accent: str = "#e0a24b"
    accent_strong: str = "#f5c66d"
    accent_ink: str = "#19140c"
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
