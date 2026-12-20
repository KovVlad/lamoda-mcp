import concurrent.futures
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lamoda import browser, login


def fake_browser(tmp: Path, seconds: int) -> Path:
    """A stand-in for the browser: a script that just sleeps."""
    script = tmp / "fake-chromium"
    script.write_text(f"#!/bin/sh\nsleep {seconds}\n", encoding="utf-8")
    script.chmod(0o755)
    return script


class OpenWindowTests(unittest.TestCase):
    def run_window(self, seconds: int, wait_seconds: int) -> tuple[dict, Path]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            script = fake_browser(tmp, seconds)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", tmp / "login-window.pid"), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"):
                result = login.open_window(wait_seconds=wait_seconds)
            return result, script

    def test_marker_exists_while_the_window_is_open_and_is_removed_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            marker, script = tmp / "login-window.pid", fake_browser(tmp, 2)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", marker), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"):
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    running = pool.submit(login.open_window, 30)
                    for _ in range(40):
                        if marker.exists():
                            break
                        time.sleep(0.05)
                    self.assertTrue(marker.exists())
                    self.assertEqual(running.result(), {"closed_by_user": True})
            self.assertFalse(marker.exists())

    def test_window_closed_by_user(self):
        result, _ = self.run_window(seconds=2, wait_seconds=30)
        self.assertEqual(result, {"closed_by_user": True})

    def test_timeout_terminates_the_window(self):
        started = time.monotonic()
        result, script = self.run_window(seconds=60, wait_seconds=1)
        self.assertEqual(result, {"closed_by_user": False})
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(subprocess.run(["pgrep", "-f", str(script)]).returncode, 1)
