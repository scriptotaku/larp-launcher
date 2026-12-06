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
- Inspect storage, relink moved games, and monitor imported library folders.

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
