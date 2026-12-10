import io
import hashlib
import multiprocessing
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from faugus.runner_install import install_runner_stream, remove_runner


def archive(contents=b"new", extra=None):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name, value in (("release/proton", contents), ("release/files/wine", b"wine")):
            entry = tarfile.TarInfo(name)
            entry.size = len(value)
            tar.addfile(entry, io.BytesIO(value))
        if extra:
            tar.addfile(extra)
    data.seek(0)
    return data


def crash_during_promotion(destination):
    original = os.replace
    def interrupted(source, target):
        if Path(source).name == "release":
            os._exit(41)
        return original(source, target)
    with patch("faugus.runner_install.os.replace", side_effect=interrupted):
        install_runner_stream(destination, archive(), "r|")


def install_in_process(destination, value):
    import time
    class SlowStream(io.BytesIO):
        def read(self, size=-1):
            time.sleep(0.03)
            return super().read(min(size, 1024))
    install_runner_stream(destination, SlowStream(archive(value).getvalue()), "r|")


class RunnerInstallTests(unittest.TestCase):
    def test_removal_rejects_outside_and_symbolic_link_targets(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            allowed = root / "runners"
            allowed.mkdir()
            victim = root / "victim"
            victim.mkdir()
            (victim / "keep").write_text("safe")
            link = allowed / "link"
            link.symlink_to(victim, target_is_directory=True)
            for target in (victim, link, allowed / ".."):
                with self.assertRaises(ValueError):
                    remove_runner(target, [allowed])
            self.assertTrue((victim / "keep").exists())

    def test_concurrent_process_installs_are_serialized(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "runner"
            workers = [multiprocessing.get_context("fork").Process(target=install_in_process, args=(target, value))
                       for value in (b"first", b"second")]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(15)
                self.assertEqual(worker.exitcode, 0)
            self.assertIn((target / "proton").read_bytes(), (b"first", b"second"))
            self.assertFalse(list(Path(directory).glob(".larp-previous-*")))

    def test_release_digest_must_match_before_replacement(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "runner"
            target.mkdir()
            (target / "old").write_text("working")
            payload = archive().getvalue()
            with self.assertRaisesRegex(ValueError, "checksum"):
                install_runner_stream(target, io.BytesIO(payload), "r|", expected_digest="sha256:" + "0" * 64)
            self.assertEqual((target / "old").read_text(), "working")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                install_runner_stream(target, io.BytesIO(payload), "r|", expected_size=len(payload) + 1)
            self.assertEqual((target / "old").read_text(), "working")
            install_runner_stream(target, io.BytesIO(payload), "r|", expected_digest="sha256:" + hashlib.sha256(payload).hexdigest())
            self.assertEqual((target / "proton").read_bytes(), b"new")

    def test_interrupted_replacement_recovers_previous_runner(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "runner"
            target.mkdir()
            (target / "old").write_text("working")
            process = multiprocessing.get_context("fork").Process(target=crash_during_promotion, args=(target,))
            process.start()
            process.join(10)
            self.assertEqual(process.exitcode, 41)
            self.assertFalse(target.exists())
            with self.assertRaises(InterruptedError):
                install_runner_stream(target, archive(), "r|", cancelled=lambda: True)
            self.assertEqual((target / "old").read_text(), "working")

    def test_traversal_link_and_invalid_archive_preserve_existing_runner(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "runner"
            target.mkdir()
            (target / "old").write_text("working")
            traversal = tarfile.TarInfo("../escape")
            link = tarfile.TarInfo("release/link")
            link.type, link.linkname = tarfile.SYMTYPE, "../../escape"
            truncated = io.BytesIO(archive().getvalue()[:700])
            for stream in (archive(extra=traversal), archive(extra=link), io.BytesIO(b"broken"), truncated):
                with self.assertRaises((ValueError, tarfile.TarError, OSError)):
                    install_runner_stream(target, stream, "r|")
                self.assertEqual((target / "old").read_text(), "working")
                self.assertFalse((root / "escape").exists())

    def test_cancel_and_failed_replacement_restore_existing_runner(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "runner"
            target.mkdir()
            (target / "old").write_text("working")
            with self.assertRaises(InterruptedError):
                install_runner_stream(target, archive(), "r|", cancelled=lambda: True)
            self.assertTrue((target / "old").exists())
            original = os.replace
            def fail_promotion(source, destination):
                if Path(source).name == "release":
                    raise OSError("injected replacement failure")
                return original(source, destination)
            with patch("faugus.runner_install.os.replace", side_effect=fail_promotion):
                with self.assertRaises(OSError):
                    install_runner_stream(target, archive(), "r|")
            self.assertEqual((target / "old").read_text(), "working")

    def test_simultaneous_installations_use_separate_staging(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "runner"
            errors = []
            def install(value):
                try:
                    install_runner_stream(target, archive(value), "r|")
                except Exception as error:
                    errors.append(error)
            workers = [threading.Thread(target=install, args=(value,)) for value in (b"one", b"two")]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            self.assertFalse(errors)
            self.assertIn((target / "proton").read_bytes(), (b"one", b"two"))
            self.assertFalse(list(Path(directory).glob(".larp-install-*/content")))


if __name__ == "__main__":
    unittest.main()
