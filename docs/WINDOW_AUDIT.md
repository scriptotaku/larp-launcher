# Navigation and window audit

Working inventory for the single-window migration. This records implemented destinations and remaining work; the full interactive audit is not complete.

## Current shell

`Main.setup_interface` creates a persistent sidebar and `workspace_stack`. The library, optional Home, and game details already use this stack. Library navigation filters reuse the library page. Sessions, Collections, Import, Storage, Statistics, and Settings are integrated destinations with sidebar selection. Game details, creation and configuration, game activity, diagnostics, logs, runner management, and backup/restore are integrated secondary pages. Details returns to the originating Home, Sessions, Collections, or Library page. Library details (tags, notes, rating and launch context) is also an integrated secondary page with unsaved-change protection. Bulk editing is integrated with unsaved-change protection and damaged-library checks. Some contextual tools still open separate windows.

## Required page migrations

| Current surface | Target | Notes |
| --- | --- | --- |
| `CollectionsWindow` | Primary Collections page and collection subpage | Initial migration implemented with saved searches, create/edit/remove, basic filters, advanced queries, counts and artwork browsing. Broader journey audit remains. |
| `LibraryImportWindow` | Primary Import page | Initial migration implemented with scan generation checks, explicit selection, definition/capsule import, native choosers, and a scan-error state. Source scans can include tools; the page warns users to review entries. Verify full import journeys and large-library behavior. |
| `SessionCenterWindow` | Primary Sessions page | Initial migration implemented; preserves stop and periodic updates and shows recent history. Verify populated and narrow states. |
| `StatisticsWindow`, `GameActivityWindow` | Primary Statistics page and activity subpage | Initial migration implemented, including export, confirmed history clearing, refresh on return, and integrated per-game activity. Further populated, large-library, and error-state verification remains. |
| `StorageWindow` | Primary Storage page | Integrated read-only scans use known installation folders and report capacity for each detected mount. Unknown or inaccessible installations are identified explicitly. |
| `Settings` | Primary Settings page | Integrated, with categories, live previews, validation and unsaved-change protection. More complete keyboard and controller verification remains. |
| `AddGame` | Game configuration/creation subpage | Integrated with a constrained basic form, advanced options, unsaved-change protection and return to the prior page. The standalone wrapper remains for compatibility. Disposable-data checks cover add, edit, navigation, artwork dialog ownership, prefix preservation and synthetic controller routing; real provider and physical controller workflows need further verification. |
| `BulkEditWindow` | Bulk editing subpage | Integrated with draft protection and a check that refuses to overwrite an unreadable library; standalone wrapper retained for compatibility. |
| `GameMetadataWindow` | Game library-details subpage | Integrated with retained fields, unsaved-change prompts and save-failure feedback; standalone wrapper retained for compatibility. |
| `ProtonDownloader` | Runner management subpage | Integrated with offline/error states, refresh and confirmed removal. Verify real downloads and cancellation without altering user runners. |
| `BackupWindow`, `RestoreWindow` | Recovery management pages and progress | Integrated with native chooser, retained drafts, background size scans and destructive confirmation. Selection and cancellation verified with isolated fixture archives; an actual restore has not been performed. |
| `DiagnosticsWindow`, `on_show_logs_clicked`, `FaugusLogWindow` | Diagnostics and logs subpages | Game diagnostics and logs integrated, with background loading, filtering and back navigation. Standalone process-specific log uses still need audit. |
| `SetupWizard` | Onboarding flow inside shell where feasible | Review first-run lifecycle before migration. |
| category management dialog and SteamGridDB picker | Management/artwork subpage or contextual panel | Retain categorization and user-selected external artwork behavior. |

## Legitimate temporary or independent surfaces to reassess

- Native file/folder choosers and export choosers: temporary dialogs.
- `DeleteDialog`, `DuplicateDialog`, short URL entry, migration destination prompt, and focused message/confirmation dialogs: assess each for a short temporary interaction; preserve data-protection decisions.
- `FaugusMessage`, `FaugusSplash`, `FaugusDonate`, `CreateShortcut`, and `VirtualKeyboard`: may run outside the main launcher or serve a separate process/controller workflow. Preserve their standalone entry points until lifecycle and user benefit have been verified; do not automatically remove them.
- Library filter, sort, cover size, game actions, category selection, queue, command palette, suggestions, gamepad combo selection, and artwork menus: contextual popovers where the interaction remains compact. Audit anchoring, focus and dismissal.

## Architecture and sequencing

Introduce a central GTK-native navigation coordinator around the existing `workspace_stack`; give destinations stable identifiers, lazy page creation, active sidebar state, page lifecycle hooks, and a history/back policy. Keep the approved library widget and its filter, selection, and scroll state alive. Extract reusable content and operations from window classes rather than embedding a `Gtk.Window` inside another window or duplicating backend logic. First migrate primary destinations, then secondary workflows. Account for unsaved settings, worker cancellation, running-session updates, and standalone runner processes.

## Outstanding verification

Primary navigation, settings, runner management, recovery selection, game diagnostics and logs have automated GTK journey coverage and selected screenshots reviewed on a private virtual display. The screenshot review does not cover every state. Inspect the remaining anonymous dialogs and process-specific entry points, game configuration and controller journeys. Test large libraries, focus and scroll restoration, and error/progress states. Storage resolves Steam and Heroic installation roots from local manifests, accepts an explicitly chosen folder, skips symlinks and overlapping paths, and reports available mount capacity. Scans run in the background, show folder progress, and can be cancelled without replacing the previous report. Inaccessible files may make a measured directory incomplete; persistent caching, per-drive installation totals, and richer storage sorting still need work. Backup archives are staged in separate temporary folders after path and link validation; Wine-prefix symlinks are preserved without being followed during extraction. Disposable fixtures cover archive rejection, cancellation, and restoring settings and prefixes. Verify real runner downloads and additional backup formats with disposable data.
