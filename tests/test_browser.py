import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lamoda import browser
from lamoda.errors import AccountError
from tests.helpers import add_cookie, chromium_now, cookie_rows, cookie_store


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


class CookieStoreTests(unittest.TestCase):
    """Reading Lamoda's cookie rows from a copy, and promoting session rows when no browser runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self.tmp.name) / "profile"
        self.patcher = mock.patch.object(browser, "PROFILE_DIR", self.profile)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_cookie_store_prefers_the_modern_path_and_falls_back(self):
        self.assertEqual(browser.cookie_store(), self.profile / "Default" / "Cookies")
        store = cookie_store(self.profile)
        self.assertEqual(browser.cookie_store(), store)

    def test_cookie_digests_reads_only_lamoda_rows(self):
        store = cookie_store(self.profile)
        add_cookie(store, "www.lamoda.ru", "authType", "token-a")
        add_cookie(store, "google.com", "authType", "token-g")
        add_cookie(store, ".lamoda.ru", "spsc", "token-s")
        self.assertEqual(browser.cookie_digests(), {
            "authType": hashlib.sha256(b"token-a").hexdigest(),
            "spsc": hashlib.sha256(b"token-s").hexdigest(),
        })

    def test_cookie_digests_of_a_missing_or_broken_store(self):
        self.assertEqual(browser.cookie_digests(), {})
        store = self.profile / "Default" / "Network" / "Cookies"
        store.parent.mkdir(parents=True)
        store.write_bytes(b"not a database")
        self.assertEqual(browser.cookie_digests(), {})

    def test_a_sidecar_vanishing_mid_read_answers_nothing(self):
        store = cookie_store(self.profile)
        add_cookie(store, "www.lamoda.ru", "authType", "token")
        store.with_name(store.name + "-wal").mkdir()  # not a file: the copy raises, as a sidecar removed mid-read does
        self.assertEqual(browser.cookie_digests(), {})

    def test_keep_session_cookies_promotes_only_named_lamoda_rows(self):
        store = cookie_store(self.profile)
        add_cookie(store, "www.lamoda.ru", "authType", "t1")
        add_cookie(store, "www.lamoda.ru", "spsc", "t2")
        add_cookie(store, "www.lamoda.ru", "cart", "t3")
        add_cookie(store, "google.com", "authType", "t4")
        add_cookie(store, "www.lamoda.ru", "old", "t5", persistent=1, expires=12345)
        self.assertEqual(browser.keep_session_cookies(), 1)
        rows = {(host, name): (persistent, expires) for host, name, persistent, expires in cookie_rows(store)}
        promoted = rows[("www.lamoda.ru", "authType")]
        self.assertEqual(promoted[0], 1)
        self.assertGreater(promoted[1], chromium_now())
        self.assertLess(promoted[1], chromium_now() + 31 * 86400 * 1_000_000)
        self.assertEqual(rows[("www.lamoda.ru", "spsc")], (0, 0))
        self.assertEqual(rows[("www.lamoda.ru", "cart")], (0, 0))
        self.assertEqual(rows[("google.com", "authType")], (0, 0))
        self.assertEqual(rows[("www.lamoda.ru", "old")], (1, 12345))
        self.assertEqual(browser.keep_session_cookies(("spsc",)), 1)
        self.assertEqual(browser.keep_session_cookies(), 0)
