import os
import re
import shutil
import tempfile
import vdf

from faugus.path_manager import *
from faugus.steam_setup import get_all_shortcut_paths, normalize_shortcuts, is_launcher_shortcut, save_steam_shortcuts
from faugus.core import load_json_file, update_json_file, expand_path
from faugus.deletion_safety import owned_desktop_shortcut, validate_game_file_id


def update_desktop_path(shortcut_path, new_dir_path, gameid):
    try:
        if not owned_desktop_shortcut(shortcut_path, gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
            return
        with open(shortcut_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()

        fd, temporary = tempfile.mkstemp(prefix=".larp-shortcut-", dir=os.path.dirname(shortcut_path))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                os.fchmod(f.fileno(), os.stat(shortcut_path).st_mode & 0o777)
                for line in lines:
                    f.write(f"Path={new_dir_path}\n" if line.startswith("Path=") else line)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, shortcut_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        print(f"Shortcut successfully updated: {shortcut_path}")
    except Exception as e:
        print(f"Error updating shortcut {shortcut_path}: {e}")


def update_steam_shortcut(gameid, new_start_dir):
    for shortcut_path in get_all_shortcut_paths():
        if not os.path.exists(shortcut_path):
            continue

        try:
            with open(shortcut_path, 'rb') as f:
                shortcuts = normalize_shortcuts(vdf.binary_load(f))
        except SyntaxError:
            continue

        changed = False
        if "shortcuts" in shortcuts:
            for game_info in shortcuts["shortcuts"].values():
                if is_launcher_shortcut(game_info, gameid, LAUNCHER_PATH, LAUNCHER_MODULE_ARGS):
                    game_info["StartDir"] = new_start_dir
                    changed = True

        if changed:
            save_steam_shortcuts(shortcuts, shortcut_path)
            print(f"Steam shortcut updated for: {gameid}")


def update_ea_path(prefix):
    prefix = expand_path(prefix)
    ea_base_dir = f"{prefix}/drive_c/Program Files/Electronic Arts/EA Desktop"
    target_ea_desktop = f"{ea_base_dir}/EA Desktop"
    new_path = f"{target_ea_desktop}/EALauncher.exe"

    if os.path.exists(ea_base_dir):
        try:
            folders = [f for f in os.listdir(ea_base_dir) if os.path.isdir(os.path.join(ea_base_dir, f))]

            versions = []
            for folder in folders:
                if folder == "EA Desktop":
                    continue

                numbers = [int(n) for n in re.findall(r'\d+', folder)]
                if numbers and folder[0].isdigit():
                    versions.append((numbers, folder))

            if versions:
                versions.sort(key=lambda x: x[0], reverse=True)
                folder_version = versions[0][1]
                print(f"Latest version found: {folder_version}")

                highest_version_path = os.path.join(ea_base_dir, folder_version)
                inner_ea_desktop = os.path.join(highest_version_path, "EA Desktop")

                if os.path.exists(inner_ea_desktop):
                    print(f"Copying files to base EA Desktop directory: {target_ea_desktop}")
                    shutil.copytree(inner_ea_desktop, target_ea_desktop, dirs_exist_ok=True)

        except Exception as e:
            print(f"Error processing EA directories: {e}")
            return new_path

    if not os.path.isfile(new_path):
        return new_path

    def update(games):
        changed = []
        for game in games:
            game_prefix = game.get("prefix")
            if (game.get("gameid") == "ea-app" and isinstance(game_prefix, str)
                    and os.path.realpath(expand_path(game_prefix)) == os.path.realpath(prefix)
                    and "EALauncher.exe" in game.get("path", "")):
                game["path"] = new_path
                changed.append((game.get("gameid") or game.get("id"), game.get("title") or game.get("name") or "EA App"))
        return changed if changed else False

    for gameid, game_title in update_json_file(GAMES_JSON, list, update) or []:
        if gameid:
            validate_game_file_id(gameid)
            applications_shortcut_path = appmenu_shortcut_path(gameid)
            desktop_shortcut_path = f"{DESKTOP_DIR}/{gameid}.desktop"
            if os.path.exists(applications_shortcut_path):
                update_desktop_path(applications_shortcut_path, target_ea_desktop, gameid)
            if os.path.exists(desktop_shortcut_path):
                update_desktop_path(desktop_shortcut_path, target_ea_desktop, gameid)
        if gameid:
            update_steam_shortcut(gameid, target_ea_desktop)

    return new_path
