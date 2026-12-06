# Larp Launcher

Larp Launcher is a Linux game library and Proton manager. It brings games from
Steam, Heroic, Bottles, Lutris, desktop files, and local folders into one
library, then helps you launch, organize, troubleshoot, and back up them.

This project is in private development. Installation packages and public release
instructions will be added when the first release is ready.

## What it can do

- Import games from common Linux launchers and local folders.
- Launch Windows games with UMU/Proton and manage Proton runners.
- Organize a library with favorites, collections, categories, tags, notes, and
  search.
- Track playtime, sessions, streaks, recent activity, and launcher statistics.
- Use performance presets, launch diagnostics, compatibility checks, and log
  filtering.
- Create game capsules and prefix snapshots for safer sharing and recovery.
- Reuse named launch profiles for runner, prefix, arguments, toggles, and
  environment variables.
- Keep alternate executables such as editors, dedicated servers, and benchmark
  tools under one game entry, each with its own arguments.
- Check a Wine prefix from its context menu, open a terminal with `WINEPREFIX`
  set, and create timestamped save-file backups.
- Copy resolved commands or export a Markdown compatibility report for support.
- Inspect storage, relink moved games, and monitor imported library folders.

## Launch profiles and save backups

Profiles are optional and keep the normal game settings unchanged. Create
`launch-profiles.json` in Larp Launcher's user data directory with either this
shape:

```json
{
  "profiles": {
    "Gamescope": {
      "runner": "GE-Proton",
      "launch_arguments": "--fullscreen",
      "environment": {"MANGOHUD": "1"}
    }
  }
}
```

Set a game's `launch_profile` to `Gamescope` in its saved game definition. Only
known launch fields and valid environment-variable names are accepted. From a
game's context menu, **Back up save files** checks declared `save_paths` first,
then looks for folders named after the game in common Wine save locations. The
archive is written below the launcher's private `save-backups` data directory
and includes a small manifest.

Alternate launch targets can be entered in the game metadata editor, one per
line as `Name|relative/or/absolute/path|optional arguments`. They appear in the
game context menu and launch through the same Proton/native runner pipeline.

## Build from source

Install the system dependencies for your distribution first:

```text
meson ninja pygobject requests pillow vdf psutil icoextract gtk4 libadwaita libmanette
```

Then build and install:

```bash
meson setup builddir --prefix=/usr
meson compile -C builddir
sudo meson install -C builddir
```

For a per-user install that appears in Ryoku's application search without
administrator access, use a user-local prefix:

```bash
meson setup build-user . --prefix="$HOME/.local"
meson compile -C build-user
meson install -C build-user
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
```

After that, search for **Larp Launcher** in the application manager. The entry
uses the installed `faugus-launcher` wrapper, so it does not depend on the
terminal's current directory. If the icon does not appear immediately, restart
the application search once so it refreshes the user desktop database.

To run directly from the checkout:

```bash
python -m faugus.launcher
```

The internal Python package and application ID retain their upstream-compatible
names so existing launcher data can migrate safely. The user-facing product is
Larp Launcher.

## GitHub API access

The Proton Manager and runner entries labeled “Latest” read release metadata
from GitHub. GitHub allows about 60 unauthenticated requests per hour. If you
use those features often, you can optionally provide a fine-grained GitHub
token with no repository permissions:

```bash
export GITHUB_TOKEN='github_pat_...'
python -m faugus.launcher
```

Set the variable only in the environment that starts Larp Launcher. Do not put
tokens in this repository, in the README, or in a global shell configuration.
An authenticated token raises the limit to roughly 5,000 requests per hour.

## Data and backups

Game definitions, playtime history, logs, capsules, and prefix snapshots are
stored locally. The launcher includes diagnostics, storage inspection, and
backup tools so you can review what will be copied before making a backup.

## Development

Run the test suite from the repository root:

```bash
python -m unittest discover -s tests -p 'test_*.py'
python -m compileall -q faugus tests
```

Issues, packaging notes, and release documentation will be opened when the
project is ready for public development.
