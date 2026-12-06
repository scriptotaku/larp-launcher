# Launcher fork roadmap

This repository is a downstream fork of Faugus Launcher 2.6.1. The working
product name is now **Larp Launcher**. The existing Faugus application ID and
data paths are retained for upgrade compatibility.

The project keeps the upstream launcher's proven UMU/Proton runner, prefix tools, backups,
controller support, artwork handling, and Steam-shortcut support. New work is
isolated behind provider and library-service boundaries so upstream fixes can
still be merged.

## Product principles

- Local-first: no account or cloud service is required for the core launcher.
- Compose existing tools instead of reimplementing Steam, Heroic, Bottles,
  Lutris, UMU, ProtonPlus, Protontricks, GameMode, MangoHud, or Gamescope.
- Never modify or delete an imported library entry without an explicit action.
- Keep imported source identifiers so a library can be refreshed safely.
- Put prefixes, caches, and backups on a user-selected drive rather than
  assuming the home partition has enough space.
- Keep the normal launch path fast; diagnostics and metadata work run only
  when requested or in the background.

## Phase 0: foundation (started)

- [x] Fork the MIT-licensed Faugus 2.6.1 release.
- [x] Preserve the upstream repository and create a downstream work branch.
- [x] Index and inspect the code architecture.
- [x] Identify the centralized game-loading, saving, Steam-discovery, and UMU
  runner seams.
- [x] Add an import-provider contract independent of GTK and the runner.
- [x] Add provider contract tests and a fixture library.
- [x] Add a non-destructive import preview model.
- [ ] Decide the permanent product name and application ID before rebranding.

## Phase 1: useful, low-risk features

These are the first implementation target because they add a lot of value
without changing Faugus's launch engine.

### Unified library import

- [x] Steam installed-game importer, including secondary library folders.
- [x] Heroic importer for installed and sideloaded games.
- [x] Bottles program importer.
- [x] Lutris importer.
- [x] Desktop-entry and native Linux game importer.
- [x] User-selected folder scanner for standalone Windows and Linux games.
- [x] Import preview with selectable entries; importing is never automatic.
- [x] Source badges and filters for Steam, Heroic, Bottles, Lutris, native, and
  direct UMU games.
- [x] Refresh an imported source without duplicating games.
- [x] Duplicate detection using source IDs, executable paths, launch URIs, and
  normalized titles.
- [x] Missing-source and missing-executable indicators without deleting entries.

### Library quality-of-life

- [x] Favorites, hidden games, and custom collections.
- [x] Recently played, never played, and most played views.
- [x] Search by title, source, runner, category, and tags.
- [x] Per-game notes, favorites, and compatibility rating.
- [x] Bulk edit categories, tags, runner, prefix root, and performance preset.
- [x] Open game and prefix folders from the game menu; open log, backup, and
  storage locations from their dedicated panels.
- [x] Copy the resolved launch command and environment for troubleshooting.
- [x] Export and import launcher definitions without copying game files.
- [x] Detect moved executables and offer ranked, explicit relink actions in diagnostics.
- [x] Disk-usage display for game directories, prefixes, backups, and logs.
- [x] Prefix-location warning when the selected drive is low on space.
- [x] Data backup before migrations and a clear restore action.

### Statistics and activity

- [x] A dedicated Statistics panel with lifetime playtime, playtime over the last
  7 and 30 days, and comparison with the previous 30 days.
- [x] Session count, average session, longest session, active days, and current
  and longest play streaks.
- [x] Most-played games using both lifetime totals and locally recorded sessions.
- [x] A 30-day activity chart plus weekday and time-of-day breakdowns.
- [x] Time grouped by game, runner, and imported source.
- [x] Library counts for played and never-played games, with filters that open the
  matching games directly.
- [x] Per-game activity details with first/last recorded session and recent history.
- [x] Session Center panel with active games, elapsed time, PID, and runner state.
- [x] Local-only storage with export and explicit clear-history controls.
- Imported cumulative playtime is included in lifetime totals but never
  fabricated into dated sessions; detailed charts begin when this fork starts
  recording sessions.

### Launch and Proton quality-of-life

- [x] Named performance presets: Compatibility, Balanced, Performance, and
  Low-Latency.
- [x] Preset toggles for GameMode, MangoHud, Wayland, WOW64, and common Proton
  environment variables (Gamescope remains an explicit future integration).
- Per-game runner inheritance with an explicit override only when needed.
- [x] Runner health checks for missing or partially installed Proton builds.
- Prefix actions: create, repair, Winecfg, Winetricks, Protontricks, kill, and
  open in file manager.
- [x] Launch-log viewer with filtering and a one-click diagnostic bundle.
- [x] Pre-launch validation for executable, prefix, runner, permissions, Vulkan,
  disk space, and mounted drives.
- Multi-executable roles: game, launcher, configuration tool, updater, and mod
  manager.
- Optional pre-launch and post-exit commands with visible safety warnings.

### Interface and desktop integration

- [x] First-run setup for library folders, prefix root, and default runner.
- Compact, grid, cover, and controller-friendly views inherited from Faugus.
- [x] Improved empty states, error explanations, and import progress.
- System accent and light/dark theme support.
- Desktop entries and Steam shortcuts.
- Optional Ryoku QS Bar plugin showing the running game, elapsed time, and stop
  action.
- Integrate with Ryoku's existing game-memory-mode plugin instead of copying
  its behavior.

## Phase 2: distinctive larger features

These are feasible but will be implemented after the import foundation is
stable.

### Compatibility Cockpit

A single per-game diagnostics panel now explains the launch stack: source,
executable, runner, prefix, launch URI, performance toggles, resolved command,
and detected problems. It offers reversible recommendations rather than
silently changing a working setup; deeper DirectX/env/log probes remain future
extensions.

### Prefix snapshots and rollback

Create named, compressed snapshots before installing dependencies or changing
a runner. Show snapshot size and contents, restore atomically, and keep a
configurable retention limit. The current milestone provides explicit,
non-destructive snapshot creation and validated extraction to a new location.

### Smart prefix placement and migration

Recommend a drive using free space and mount availability, move a prefix with
verification, update the game definition, and retain a rollback record. This
directly addresses systems where the home partition is smaller than game
drives.

### Game Capsules

- [x] Export/import a portable bundle containing a game definition, artwork,
  compatibility settings, notes, and checksums. Game binaries and prefixes are
  not included; prefix snapshots remain a future opt-in extension.

### Session Center

The first milestone is implemented: a user-triggered panel reads the active
running-game registry, shows elapsed time when the launcher knows the start
time (including a live-process fallback after launcher restart), displays PID
and runner metadata, and offers an explicit Stop action.
Performance/log probes and the optional Ryoku bar widget remain follow-up work.

### Save-aware backups

Allow explicit save locations outside a prefix, scheduled backup policies,
per-game retention, integrity checks, and restore previews. Existing Faugus
prefix backups remain supported.

### Artwork Studio

Provide cover/banner/icon cropping, focal-point selection, palette extraction,
and local asset variants. Original branding assets will be produced as SVG,
PNG, and optional Blender scenes; online AI generation will not be required at
runtime.

### Watched libraries

The import panel snapshots selected folders and previews added, changed, and
removed paths on refresh. The launcher now polls configured roots in the
background and marks Import for review when changes are detected; launcher
manifest-specific watchers remain follow-up work.

## Explicit non-goals for the first release

- Reimplementing storefront authentication, purchases, or downloads.
- Bypassing anti-cheat, DRM, or platform restrictions.
- Replacing Steam Input, Proton, UMU, Heroic, Bottles, or Lutris internals.
- Downloading or redistributing game files.
- Silent prefix deletion, destructive cleanup, or automatic compatibility
  changes without a restore path.

## Branding and artwork deliverables

After the permanent name and art direction are selected:

- Master vector logo and monochrome mark in SVG.
- Desktop icons from 16 px through 512 px plus a scalable SVG.
- Splash artwork, library empty state, banner, and default game-card art.
- Pixel-art or cartoon/stylized-3D direction rather than hyperrealism.
- Optional Blender scene and short loading-loop render.
- Source files plus exported assets; no generated asset is the only editable
  copy.

## Delivery order

1. Provider contract and tests.
2. Steam importer and import preview.
3. Heroic, Bottles, Lutris, desktop-entry, and folder providers.
4. Deduplication, source refresh, filters, and bulk library tools.
5. Diagnostics, presets, prefix tools, and disk-space safeguards.
6. Compatibility Cockpit and prefix migration/snapshots.
7. Branding, artwork, packaging, and optional Ryoku integration.
