# LARP Launcher product design guidelines

These principles govern new features and changes to existing flows. They describe the target experience; existing screens may still need migration.

## Application shell and navigation

- Keep one persistent shell with the compact sidebar and a main viewport. Major sidebar destinations are pages, not commands that open windows. Give each page its own heading and relevant actions.
- Use internal subpages or contextual panels for game configuration, runners, logs, diagnostics, and other substantial workflows. Provide a visible Back action and preserve the previous selection, filters, search, and scroll position where practical.
- Keep navigation selection, heading, focus, and toolbar in sync. Initialize expensive pages lazily, cancel or reuse background work, and avoid accumulating windows or repeated scans.
- Preserve the approved library proportions: a roughly 220 px sidebar, a top-left responsive artwork grid, readable typography, and content-first spacing. Home remains optional.

## Interaction patterns

- Put game actions beside their game. Use tabs only for closely related views, and popovers for compact choices anchored to their control.
- Use transient dialogs for brief, focused interruptions such as native file selection, destructive confirmations, permissions, and critical decisions. Routine management, long lists, configuration, and primary navigation belong in the shell.
- Show nonblocking progress, success, and recoverable errors where the operation happens. Label destructive actions and offer recovery or cancellation when possible. Avoid redundant controls and confirmation chains.
- Make primary interactions discoverable by pointer and keyboard; shortcuts supplement visible controls. Support useful tooltips, accessible names, logical focus order, visible focus, and predictable Escape and Back behavior. Retain controller support.

## Visual language

- Use the established neutral dark surfaces, restrained periwinkle accent, approved typography, and consistent symbolic icons. The light appearance uses the same hierarchy with coordinated light surfaces and readable foregrounds. Keep content margins and section rhythm aligned with the library.
- Follow the selected light, dark, or system color scheme consistently across the shell, controls, and launcher dialogs. Preview appearance changes immediately and restore the original palette when a draft is discarded. Custom GTK engines without a reliable color-scheme preference retain the dark workspace until they can be assessed safely.
- Design each page for its purpose. Avoid decorative cards, oversized artwork, excessive gradients, dense borders, and filler metrics. Never invent activity or metadata.
- Provide intentional empty, loading, partial, error, and disabled states. Handle long titles and narrow windows; use accessible full labels where visible text is truncated.

## Data and engineering

- Preserve user data, launch settings, artwork, and meaningful functionality. Do not silently scan, delete, or transmit private data. Keep business logic separate from page presentation and reuse established services.
- Build pages on GTK-native navigation containers. Centralize navigation and lifecycle so the safe, consistent path is the easiest one for future work.

## Verification before completion

- Exercise complete user journeys on the running application with disposable fixtures when appropriate. Check sidebar selection, focus, back navigation, page-specific controls, state preservation, and owned window count.
- Inspect actual screenshots at normal and compact widths and with realistic empty, populated, loading, and error states. Critique and correct visible defects; a successful build or test suite is not visual verification.
- Run appropriate regression checks, including large libraries and repeated navigation, and report unverified functionality and material limitations explicitly.

## Avoid

Do not spawn a utility window for a sidebar destination, stack unnecessary dialogs, retain unrelated toolbar actions, require hidden shortcuts or raw query syntax for ordinary tasks, fabricate data, or remove features merely to simplify the interface.

## Layout and data truthfulness

- Constrain preferences and other reading-oriented forms to a comfortable column (normally no wider than about 940 logical pixels); let browsing grids and data tables use space when more columns or data improve the task. Allocate switches at intrinsic size, use compact dropdowns and action buttons, and allow long paths and editors to expand. Never use a homogeneous row of viewport-wide tabs or stretch a short choice across the entire window: both obscure hierarchy without improving usability.
- Present persistent preferences as labeled rows with concise, accurate descriptions and controls aligned consistently. Group related rows by purpose. Integrated settings retain explicit Save and Discard semantics: previewable options may update temporarily, a dirty draft enables Save, and navigation protects the draft. Do not silently persist dangerous changes or claim a restart is required without evidence.
- Apply the neutral canvas to every workspace destination, not only the library; scope surfaces so explicit user-selected desktop appearance and library backgrounds remain meaningful. Review colors in all supported modes, including dialogs and popovers.
- Give an empty state a cause-specific message and action. An empty library, an empty collection, and a filter with no matches are different situations. Avoid a large bordered panel for a sentence of copy.
- Show measured values only when the measurement answers the label. An executable's byte count is not an installation size. Storage must identify its roots and unknowns, avoid broad or unexpected recursive scans, and prevent double-counting shared directories. A missing or inaccessible path must not be described as a complete installation.
- Classify imported entries using source metadata when available, and present uncertain entries for explicit review. Do not bulk-select unknown tools or use source names alone as proof that an item is a game. Explain what a bulk action selects.
- Review actual screenshots and interactions, including narrow and wide allocations, populated and empty states, loading and failure, focus, back navigation, and the effect on real data. Correct the underlying allocation or state behavior rather than applying isolated cosmetic margins.
