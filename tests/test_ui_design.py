import unittest

from faugus.ui_design import (
    CONTROL_HELP,
    DEFAULT_VIEWS,
    TOKENS,
    apply_control_help,
    build_theme_css,
    build_light_workspace_css,
    get_control_help,
    normalize_action_id,
    tooltip_for,
    workspace_prefers_light,
)


class _Widget:
    def __init__(self):
        self.tooltip_text = None
        self.accessible_label = None

    def set_tooltip_text(self, value):
        self.tooltip_text = value

    def set_accessible_label(self, value):
        self.accessible_label = value


class UiDesignTests(unittest.TestCase):
    def test_design_tokens_expose_a_consistent_spacing_scale(self):
        self.assertEqual(TOKENS.spacing, (4, 8, 12, 16, 20, 24, 32))
        self.assertEqual(TOKENS.color("accent"), "#9191f7")
        with self.assertRaises(KeyError):
            TOKENS.color("not-a-color")

    def test_action_ids_normalize_labels_and_underscores(self):
        self.assertEqual(normalize_action_id("  Import_Library "), "import-library")
        self.assertEqual(normalize_action_id("Ctrl K"), "ctrl-k")
        with self.assertRaises(ValueError):
            normalize_action_id("   ")
        with self.assertRaises(TypeError):
            normalize_action_id(None)

    def test_tooltips_explain_icon_actions_and_shortcuts(self):
        self.assertIn("Search games", tooltip_for("search"))
        self.assertIn("Ctrl+K", tooltip_for("search"))
        self.assertNotIn("Ctrl+K", tooltip_for("search", include_shortcut=False))
        self.assertEqual(get_control_help("IMPORT_LIBRARY").category, "Library")
        with self.assertRaises(KeyError):
            get_control_help("unknown-action")

    def test_apply_control_help_sets_tooltip_and_accessible_name(self):
        widget = _Widget()
        result = apply_control_help(widget, "play", accessible_label="Launch selected game")
        self.assertIs(result, widget)
        self.assertEqual(widget.accessible_label, "Launch selected game")
        self.assertIn("Play", widget.tooltip_text)
        self.assertIn("Enter", widget.tooltip_text)

    def test_theme_css_contains_scoped_tokens_and_states(self):
        css = build_theme_css()
        self.assertIn(".launcher-surface", css)
        self.assertIn(".launcher-card:hover", css)
        self.assertIn(TOKENS.accent, css)
        self.assertIn("min-height: 40px", css)

    def test_workspace_theme_follows_the_active_engine(self):
        self.assertTrue(workspace_prefers_light("adwaita", "light", True, True))
        self.assertFalse(workspace_prefers_light("adwaita", "dark", False, False))
        self.assertTrue(workspace_prefers_light("adwaita", "system", False, True))
        self.assertFalse(workspace_prefers_light("adwaita", "system", True, False))
        self.assertTrue(workspace_prefers_light("system", "dark", True, False))
        self.assertFalse(workspace_prefers_light("system", "light", False, None))
        self.assertFalse(workspace_prefers_light("custom", "light", False, False))
        self.assertIn("window.main-window .content-shell", build_light_workspace_css())

    def test_default_views_have_unique_actions_and_explanations(self):
        actions = [view.action for view in DEFAULT_VIEWS]
        self.assertEqual(len(actions), len(set(actions)))
        for view in DEFAULT_VIEWS:
            self.assertTrue(view.icon_name.endswith("-symbolic"))
            self.assertIn(view.title, view.help_text())

    def test_control_catalog_has_core_launcher_actions(self):
        for action in ("add-game", "play", "search", "settings", "fullscreen", "statistics"):
            self.assertIn(action, CONTROL_HELP)


if __name__ == "__main__":
    unittest.main()
