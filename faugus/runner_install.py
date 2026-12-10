"""Safely stage and replace a Proton installation in a private directory."""
import fcntl
import hashlib
import os
import re
from pathlib import Path
import shutil
import tarfile
import tempfile
from contextlib import contextmanager


@contextmanager
def runner_destination_lock(destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock_name = hashlib.sha256(destination.name.encode()).hexdigest()
    with (destination.parent / (".larp-install-" + lock_name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield lock_name


def remove_runner(destination, allowed_roots):
    destination = Path(destination)
    if (destination.name in ("", ".", "..") or destination.is_symlink()
            or destination.parent.resolve() not in {Path(root).resolve() for root in allowed_roots}
            or destination.resolve(strict=False).parent != destination.parent.resolve()):
        raise ValueError("Runner is outside an allowed compatibility-tools directory")
    with runner_destination_lock(destination) as lock_name:
        if destination.is_symlink():
            raise ValueError("Runner destination is a symbolic link")
        if (destination.parent / (".larp-previous-" + lock_name)).exists():
            raise ValueError("Runner has a pending recovery copy")
        shutil.rmtree(destination)


def install_runner_stream(destination, stream, mode, prepare=None, cancelled=None, expected_digest=None, expected_size=None):
    destination = Path(destination)
    if destination.name in ("", ".", "..") or destination.is_symlink():
        raise ValueError("Invalid runner destination")
    parent = destination.parent
    parent.mkdir(parents=True, exist_ok=True)
    with runner_destination_lock(destination) as lock_name:
        backup = parent / (".larp-previous-" + lock_name)
        if backup.is_symlink():
            raise ValueError("Runner recovery path is a symbolic link")
        if backup.exists():
            if destination.exists() or destination.is_symlink():
                raise RuntimeError(f"A previous runner replacement needs review; backup retained at {backup}")
            os.replace(backup, destination)
        stage = Path(tempfile.mkdtemp(prefix=".larp-install-", dir=parent))
        try:
            if expected_digest is not None and not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", expected_digest):
                raise ValueError("Unsupported release digest")
            digest = hashlib.sha256()
            archive_path = stage / "download"
            downloaded = 0
            with archive_path.open("wb") as output:
                while True:
                    if cancelled and cancelled():
                        raise InterruptedError("Runner installation cancelled")
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > 12 * 1024**3:
                        raise ValueError("Runner archive exceeds download size limit")
                    digest.update(chunk)
                    output.write(chunk)
            if expected_size is not None and downloaded != expected_size:
                raise ValueError("Runner archive download is incomplete")
            if expected_digest is not None and digest.hexdigest() != expected_digest[7:].lower():
                raise ValueError("Runner archive checksum does not match the release metadata")
            content = stage / "content"
            content.mkdir()
            unpacked = 0
            with archive_path.open("rb") as source, tarfile.open(fileobj=source, mode=mode) as archive:
                for count, member in enumerate(archive, 1):
                    if cancelled and cancelled():
                        raise InterruptedError("Runner installation cancelled")
                    unpacked += member.size
                    if count > 500000 or unpacked > 40 * 1024**3:
                        raise ValueError("Runner archive exceeds extraction limits")
                    archive.extract(member, content, filter="data")
            entries = list(content.iterdir())
            if len(entries) != 1 or entries[0].is_symlink() or not entries[0].is_dir():
                raise ValueError("Runner archive must contain exactly one root directory")
            runner = entries[0]
            if not (runner / "proton").is_file() or not (runner / "files").is_dir():
                raise ValueError("Runner archive is missing its Proton executable or files directory")
            if prepare:
                prepare(runner)
            if cancelled and cancelled():
                raise InterruptedError("Runner installation cancelled")
            if destination.is_symlink():
                raise ValueError("Runner destination is a symbolic link")
            if destination.exists():
                os.replace(destination, backup)
            try:
                os.replace(runner, destination)
            except BaseException:
                if backup.exists():
                    os.replace(backup, destination)
                raise
            if backup.exists():
                shutil.rmtree(backup)
        finally:
            # Recovery copies are outside the staging directory and survive cleanup.
            shutil.rmtree(stage, ignore_errors=True)
