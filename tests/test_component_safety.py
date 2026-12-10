import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from faugus import components


class ComponentSafetyTests(unittest.TestCase):
    def test_failed_component_update_preserves_installed_directories(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            installed = root / "components"
            (installed / "be").mkdir(parents=True)
            (installed / "be" / "keep").write_text("working")
            def download(url, staging):
                if url.endswith("be.tar.gz"):
                    (Path(staging) / "be").mkdir()
                    return True
                return False
            with patch.object(components, "DOWNLOAD_DIR", str(installed)), \
                 patch.object(components, "get_latest_version", return_value="new"), \
                 patch.object(components, "get_installed_version", return_value="old"), \
                 patch.object(components, "download_and_extract", side_effect=download):
                with self.assertRaises(OSError):
                    components.check_for_updates()
            self.assertEqual((installed / "be" / "keep").read_text(), "working")

    def test_interrupted_umu_download_keeps_existing_binary(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "umu-run"
            binary.write_bytes(b"working")
            def fail_download(_url, path, _timeout):
                Path(path).write_bytes(b"partial")
                raise OSError("interrupted")
            with patch.object(components, "FAUGUS_LAUNCHER_SHARE_DIR", str(root)), \
                 patch.object(components, "UMU_RUN", str(binary)), \
                 patch.object(components, "UMU_VERSION_FILE", str(root / "version.txt")), \
                 patch.object(components, "download_file", side_effect=fail_download):
                components.download_umu_run("test")
            self.assertEqual(binary.read_bytes(), b"working")

    def test_component_archive_rejects_path_escape(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "malicious.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                member = tarfile.TarInfo("../outside")
                member.size = 1
                tar.addfile(member, io.BytesIO(b"x"))
            destination = root / "staging"
            destination.mkdir()
            def fake_download(_url, path, _timeout):
                Path(path).write_bytes(archive.read_bytes())
                return True
            with patch.object(components, "download_file", side_effect=fake_download):
                self.assertFalse(components.download_and_extract("https://example.invalid/be.tar.gz", str(destination)))
            self.assertFalse((root / "outside").exists())


if __name__ == "__main__":
    unittest.main()
