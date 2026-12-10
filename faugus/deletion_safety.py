"""Conservative checks for optional removal of launcher-managed prefixes."""
import os
import shutil
import tempfile
from pathlib import Path


def validate_game_file_id(gameid):
    if (not isinstance(gameid, str) or not gameid or gameid in (".", "..")
            or "/" in gameid or "\\" in gameid or "\x00" in gameid):
        raise ValueError("Game ID cannot be used as a file name")
    return gameid


def safe_log_directory(root, name):
    validate_game_file_id(name)
    root = Path(root).resolve(strict=False)
    target = root / name
    if target.is_symlink() or target.resolve(strict=False).parent != root:
        raise ValueError("Log directory is outside the managed log directory")
    return target


def open_game_log(root, name):
    directory = safe_log_directory(root, name)
    directory.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    return os.fdopen(os.open(directory / "umu.log", flags, 0o600), "a", encoding="utf-8")


def owned_desktop_shortcut(path, gameid, launcher_path, module_args):
    """Only touch regular shortcut files whose Exec identifies this game."""
    from faugus.steam_setup import is_launcher_shortcut
    candidate = Path(path)
    if candidate.is_symlink() or not candidate.is_file():
        return False
    try:
        lines = candidate.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    commands = [line[5:] for line in lines if line.startswith("Exec=")]
    return len(commands) == 1 and is_launcher_shortcut(
        {"Exe": commands[0], "LaunchOptions": ""}, gameid, launcher_path, module_args)


class StagedPrefixRemoval:
    """Keep a prefix recoverable until its library entry is saved."""

    def __init__(self):
        self.directory = None
        self.target = None

    def stage(self, target):
        self.target = Path(target)
        self.directory = Path(tempfile.mkdtemp(prefix=".larp-delete-", dir=self.target.parent))
        try:
            os.replace(self.target, self.directory / "prefix")
        except BaseException:
            self.directory.rmdir()
            self.directory = None
            raise

    def rollback(self):
        if self.directory is not None:
            os.replace(self.directory / "prefix", self.target)
            self.directory.rmdir()
            self.directory = None

    def commit(self):
        if self.directory is not None:
            shutil.rmtree(self.directory)
            self.directory = None


def validate_prefix_removal(path, managed_root, other_prefixes):
    if not path or not managed_root:
        raise ValueError("Prefix or managed prefix directory is not configured")
    original = Path(os.path.expandvars(os.path.expanduser(path)))
    if original.is_symlink():
        raise ValueError("A symbolic-link prefix cannot be removed automatically")
    target = original.resolve(strict=True)
    root = Path(os.path.expandvars(os.path.expanduser(managed_root))).resolve(strict=True)
    if not target.is_dir() or target == root or not target.is_relative_to(root):
        raise ValueError("The prefix must be a directory inside the configured prefix directory")
    if root == Path.home().resolve() or root == Path(root.anchor):
        raise ValueError("The configured prefix directory is too broad for automatic removal")
    for other in other_prefixes:
        if not other:
            continue
        other_path = Path(os.path.expandvars(os.path.expanduser(other))).resolve(strict=False)
        if target == other_path or target.is_relative_to(other_path) or other_path.is_relative_to(target):
            raise ValueError("Another library entry uses this prefix or an overlapping directory")
    return target


def validate_restore_target(category, path, item_id, prefix_root, games, runner_roots):
    if not path or not item_id or item_id in (".", "..") or "/" in item_id or "\\" in item_id:
        raise ValueError("Invalid restore item or destination")
    original = Path(os.path.expandvars(os.path.expanduser(path)))
    if not original.is_absolute() or original.is_symlink():
        raise ValueError("Restore destination must be an absolute, non-symlink path")
    target = original.resolve(strict=False)
    if category == "protons":
        allowed = {Path(root).expanduser().resolve(strict=False) for root in runner_roots}
        if target.parent not in allowed or target.name != item_id:
            raise ValueError("Runner restore destination is outside a compatibility-tools directory")
    elif category == "prefixes":
        if not prefix_root:
            raise ValueError("No managed prefix directory is configured")
        root = Path(os.path.expandvars(os.path.expanduser(prefix_root))).resolve(strict=False)
        if root in (Path(root.anchor), Path.home().resolve()) or target == root or not target.is_relative_to(root):
            raise ValueError("Prefix restore destination is outside the managed prefix directory")
        matching = [game for game in games if isinstance(game, dict) and game.get("prefix")
                    and Path(os.path.expandvars(os.path.expanduser(game["prefix"]))).resolve(strict=False) == target]
        if target.exists():
            if item_id == "default":
                if target != root / "default" or matching:
                    raise ValueError("The default prefix is shared or has an unexpected path")
            elif len(matching) != 1 or matching[0].get("gameid") != item_id:
                raise ValueError("Existing prefix is not exclusively owned by this game")
        for game in games:
            prefix = game.get("prefix") if isinstance(game, dict) else None
            if not prefix or game.get("gameid") == item_id:
                continue
            other = Path(os.path.expandvars(os.path.expanduser(prefix))).resolve(strict=False)
            if target == other or target.is_relative_to(other) or other.is_relative_to(target):
                raise ValueError("Another game uses an overlapping prefix")
    else:
        raise ValueError("Unknown restore item type")
    return target


def validate_shortcut_restore(path, gameid, allowed_roots, launcher_path):
    original = Path(path)
    if not original.is_absolute() or original.is_symlink() or original.suffix != ".desktop":
        raise ValueError("Invalid shortcut restore destination")
    target = original.resolve(strict=False)
    if target.parent not in {Path(root).expanduser().resolve(strict=False) for root in allowed_roots}:
        raise ValueError("Shortcut destination is outside launcher shortcut directories")
    if gameid != "default" and target.stem != gameid:
        raise ValueError("Shortcut name does not match its game")
    if target.exists():
        if not target.is_file() or not launcher_path or launcher_path not in target.read_text(encoding="utf-8", errors="replace"):
            raise ValueError("Existing shortcut does not belong to the launcher")
    return target
