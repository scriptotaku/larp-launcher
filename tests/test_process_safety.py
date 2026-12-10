import os
import signal
import subprocess
import sys
import unittest
import uuid

from faugus.core import kill_by_faugusid, force_terminate_pidfds, stop_request_path


class ProcessSafetyTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"), "requires Linux pidfds")
    def test_forced_stop_uses_only_original_pid_handles(self):
        marker = "test-" + uuid.uuid4().hex
        env = dict(os.environ, FAUGUSID=marker)
        command = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print('ready',flush=True); time.sleep(30)"
        process = subprocess.Popen([sys.executable, "-c", command], env=env, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "ready")
            handles = kill_by_faugusid(marker, retain_pidfds=True)
            self.assertTrue(handles)
            self.assertIsNone(process.poll())
            force_terminate_pidfds(handles)
            self.assertEqual(process.wait(timeout=5), -signal.SIGKILL)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()

    def test_stop_request_rejects_path_components(self):
        for gameid in ("../other", "game/../../other", "x\\y", "", "\x00"):
            with self.subTest(gameid=gameid), self.assertRaises(ValueError):
                stop_request_path(gameid)

    def test_only_exact_launcher_marker_is_signalled(self):
        marker = "test-" + uuid.uuid4().hex
        def child(value):
            env = dict(os.environ, FAUGUSID=value)
            return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], env=env)
        owned = child(marker)
        unrelated = child(marker + "-other")
        try:
            kill_by_faugusid(marker)
            self.assertEqual(owned.wait(timeout=5), -signal.SIGTERM)
            self.assertIsNone(unrelated.poll())
        finally:
            for process in (owned, unrelated):
                if process.poll() is None:
                    process.kill()
                process.wait()


if __name__ == "__main__":
    unittest.main()
