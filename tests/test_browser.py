import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lamoda import browser
from lamoda.errors import AccountError


class WindowMarkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.marker = Path(self.tmp.name) / "login-window.pid"
        self.patcher = mock.patch.object(browser, "LOGIN_WINDOW", self.marker)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_missing_marker(self):
        self.assertFalse(browser.login_window_open())

    def test_fresh_marker(self):
        self.marker.write_text(str(time.time()), encoding="utf-8")
        self.assertTrue(browser.login_window_open())

    def test_stale_or_broken_marker(self):
        self.marker.write_text(str(time.time() - browser.LOGIN_WINDOW_MAX_AGE_SEC - 1), encoding="utf-8")
        self.assertFalse(browser.login_window_open())
        self.marker.write_text("not a timestamp", encoding="utf-8")
        self.assertFalse(browser.login_window_open())


class SessionTests(unittest.TestCase):
    def test_session_refuses_while_the_window_is_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "login-window.pid"
            marker.write_text(str(time.time()), encoding="utf-8")
            with mock.patch.object(browser, "LOGIN_WINDOW", marker), \
                    mock.patch("lamoda.browser.sync_playwright") as playwright:
                with self.assertRaisesRegex(AccountError, "window is open"):
                    with browser.session():
                        pass
                playwright.assert_not_called()


class ChromiumPathTests(unittest.TestCase):
    def test_bundled_chromium_exists(self):
        path = Path(browser.chromium_path())
        self.assertTrue(path.is_file())
        self.assertIn("Chrom", path.name)
