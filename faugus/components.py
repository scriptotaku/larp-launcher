#!/usr/bin/python3

import os
import sys
import requests
import tarfile
import shutil
import tempfile

from faugus.proton_downloader import ProgressPrinter
from faugus.path_manager import FAUGUS_LAUNCHER_SHARE_DIR, DOWNLOAD_DIR, UMU_RUN, VOICES_DIR
from faugus.core import github_api_headers, lock_data_files, atomic_write

UMU_URL_TEMPLATE = "https://github.com/Faugus/umu-launcher/releases/download/{}/umu-run"
UMU_VERSION_API = "https://api.github.com/repos/Faugus/umu-launcher/releases"
UMU_VERSION_FILE = os.path.join(FAUGUS_LAUNCHER_SHARE_DIR, "version.txt")


def get_latest_umu_version():
    try:
        r = requests.get(UMU_VERSION_API, headers=github_api_headers(UMU_VERSION_API), timeout=5)
        if r.status_code == 200:
            releases = r.json()
            if releases:
                return releases[0]["tag_name"]
    except Exception:
        return None


def get_installed_umu_version():
    if os.path.exists(UMU_VERSION_FILE):
        with open(UMU_VERSION_FILE) as f:
            return f.read().strip()
    return None


def download_file(url, path, timeout):
    response = requests.get(url, stream=True, timeout=timeout)
    if response.status_code != 200:
        response.close()
        return False

    total = int(response.headers.get("Content-Length", 0))
    progress = ProgressPrinter()
    downloaded = 0

    try:
        with open(path, "wb") as f:
            for chunk in response.iter_content(chunk_size=65536):
                f.write(chunk)
                downloaded += len(chunk)
                if total:
                    progress(downloaded / total)
    finally:
        response.close()
    if not downloaded or (total and downloaded != total):
        raise IOError("Incomplete component download")
    return True


def download_umu_run(version):
    try:
        os.makedirs(FAUGUS_LAUNCHER_SHARE_DIR, exist_ok=True)
        url = UMU_URL_TEMPLATE.format(version)

        action = "Updating" if os.path.exists(UMU_RUN) else "Downloading"
        print(f"{action} UMU-Launcher...", version, flush=True)
        with lock_data_files([UMU_RUN]):
            fd, temporary = tempfile.mkstemp(prefix=".umu-", dir=FAUGUS_LAUNCHER_SHARE_DIR)
            os.close(fd)
            try:
                if not download_file(url, temporary, 10):
                    return
                os.chmod(temporary, 0o755)
                os.replace(temporary, UMU_RUN)
                atomic_write(UMU_VERSION_FILE, lambda f: f.write(version))
            finally:
                if os.path.exists(temporary):
                    os.remove(temporary)
    except Exception:
        return


def update_umu():
    latest = get_latest_umu_version()
    current = get_installed_umu_version()

    if latest is None:
        return

    if latest != current or not os.path.exists(UMU_RUN):
        download_umu_run(latest)
    else:
        print("UMU-Launcher is up to date.", flush=True)


BE_URL = "https://github.com/Faugus/components/releases/download/{}/be.tar.gz"
EAC_URL = "https://github.com/Faugus/components/releases/download/{}/eac.tar.gz"
REPO_URL = "https://api.github.com/repos/Faugus/components/releases/latest"
VERSION_FILE = f"{DOWNLOAD_DIR}/version.txt"


def get_latest_version():
    try:
        response = requests.get(REPO_URL, headers=github_api_headers(REPO_URL), timeout=5)
        if response.status_code == 200:
            release_info = response.json()
            return release_info['tag_name']
    except Exception:
        return None


def get_installed_version():
    if os.path.exists(VERSION_FILE):
        with open(VERSION_FILE, "r") as f:
            return f.read().strip()
    return None


def download_and_extract(url, download_dir):
    try:
        file_name = url.split('/')[-1]
        download_path = os.path.join(download_dir, file_name)

        if not download_file(url, download_path, 15):
            return False

        with tarfile.open(download_path, "r:gz") as tar:
            tar.extractall(path=download_dir, filter="data")

        os.remove(download_path)
        return True
    except Exception:
        return False


def check_for_updates():
    latest_version = get_latest_version()
    installed_version = get_installed_version()

    if latest_version:
        if latest_version != installed_version:
            be_url = BE_URL.format(latest_version)
            eac_url = EAC_URL.format(latest_version)
            action = "Updating" if installed_version else "Downloading"

            parent = os.path.dirname(DOWNLOAD_DIR)
            os.makedirs(parent, exist_ok=True)
            with lock_data_files([DOWNLOAD_DIR]):
                previous = DOWNLOAD_DIR + ".previous"
                if os.path.exists(previous):
                    if os.path.exists(DOWNLOAD_DIR):
                        raise RuntimeError(f"Component recovery requires review: {previous}")
                    os.replace(previous, DOWNLOAD_DIR)
                stage = tempfile.mkdtemp(prefix=".components-", dir=parent)
                try:
                    print(f"{action} BattlEye...", flush=True)
                    be_ok = download_and_extract(be_url, stage)
                    print(f"{action} Easy Anti-Cheat...", flush=True)
                    eac_ok = download_and_extract(eac_url, stage)
                    if not be_ok or not eac_ok or not all(os.path.isdir(os.path.join(stage, name)) for name in ("be", "eac")):
                        raise IOError("Component download or validation failed")
                    with open(os.path.join(stage, "version.txt"), "w") as f:
                        f.write(latest_version)
                    if os.path.exists(DOWNLOAD_DIR):
                        os.replace(DOWNLOAD_DIR, previous)
                    try:
                        os.replace(stage, DOWNLOAD_DIR)
                    except BaseException:
                        if os.path.exists(previous):
                            os.replace(previous, DOWNLOAD_DIR)
                        raise
                    if os.path.exists(previous):
                        shutil.rmtree(previous)
                finally:
                    shutil.rmtree(stage, ignore_errors=True)
        else:
            print("BattlEye and Easy Anti-Cheat are up to date.", flush=True)


VOICES_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/7d1912925c997866f80a3948d2122926c87a6058/en/en_US/libritts_r/medium/{}"
VOICE_FILES = ("en_US-libritts_r-medium.onnx", "en_US-libritts_r-medium.onnx.json")


def download_voices():
    missing = [f for f in VOICE_FILES if not os.path.exists(os.path.join(VOICES_DIR, f))]
    if not missing:
        return

    os.makedirs(VOICES_DIR, exist_ok=True)
    print("Downloading Proton Voice Files...", flush=True)
    for name in missing:
        path = os.path.join(VOICES_DIR, name)
        try:
            if download_file(VOICES_URL.format(name), path + ".part", 15):
                os.replace(path + ".part", path)
        except Exception:
            pass
        if os.path.exists(path + ".part"):
            os.remove(path + ".part")


UPDATERS = {
    "umu": update_umu,
    "anticheat": check_for_updates,
    "voices": download_voices,
}


def main():
    for name in sys.argv[1:]:
        UPDATERS[name]()


if __name__ == "__main__":
    main()
