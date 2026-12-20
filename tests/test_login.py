import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lamoda import browser, login
from tests.helpers import add_cookie, chromium_now, cookie_rows, cookie_store


def fake_browser(tmp: Path, store: Path, seconds: int, cookie: tuple[str, str, str] | None = None,
                 exits_first: int = 0) -> Path:
    """A stand-in for the browser: a Python script that records its arguments, plants a cookie row, then just sleeps.
    With `exits_first`, the first that many launches leave at once, as a launch on a profile another browser holds does."""
    python = tmp / "python"  # a space-free link to sys.executable: a shebang cannot carry spaces
    if not python.exists():
        python.symlink_to(sys.executable)
    lines = [f"#!{python}",
             "import json, os, sys",
             "if os.environ.get('ARGV_FILE'):",
             "    open(os.environ['ARGV_FILE'], 'w').write(json.dumps(sys.argv[1:]))"]
    if exits_first:
        log = tmp / "launches"
        lines += [f"log = {str(log)!r}",
                  "seen = len(open(log).read()) if os.path.exists(log) else 0",
                  "open(log, 'a').write('1')",
                  f"sys.exit(0) if seen < {exits_first} else None"]
    if cookie:
        lines += ["import sqlite3",
                  f"connection = sqlite3.connect({str(store)!r})",
                  f"row = {cookie!r}",
                  "connection.execute('INSERT INTO cookies VALUES (?, ?, ?, 0, 0)', (row[0], row[1], row[2].encode()))",
                  "connection.commit()"]
    lines += ["import time", f"time.sleep({seconds})"]
    script = tmp / "fake-chromium"
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(0o755)
    return script


class OpenWindowTests(unittest.TestCase):
    def run_window(self, seconds: int, wait_seconds: int, cookie: tuple | None = None,
                   poll: float | None = None, grace: float | None = None) -> tuple[dict, Path, list[tuple]]:
        """Runs the window on a throwaway profile; returns the outcome, the script and the store's rows."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = cookie_store(tmp / "profile")
            script = fake_browser(tmp, store, seconds, cookie)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", tmp / "login-window.pid"), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"), \
                    mock.patch.object(login, "POLL_SECONDS", poll or login.POLL_SECONDS), \
                    mock.patch.object(login, "GRACE_SECONDS", grace or login.GRACE_SECONDS), \
                    mock.patch.object(login, "RELAY_SECONDS", 0.5), \
                    mock.patch.object(login, "RELAY_PAUSE_SECONDS", 0.2):
                result = login.open_window(wait_seconds=wait_seconds)
            return result, script, cookie_rows(store)

    def test_marker_exists_while_the_window_is_open_and_is_removed_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cookie_store(tmp / "profile")
            marker = tmp / "login-window.pid"
            script = fake_browser(tmp, tmp / "profile" / "Default" / "Network" / "Cookies", 2)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", marker), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"), \
                    mock.patch.object(login, "RELAY_SECONDS", 0.5), \
                    mock.patch.object(login, "RELAY_PAUSE_SECONDS", 0.2):
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    running = pool.submit(login.open_window, 30)
                    for _ in range(40):
                        if marker.exists():
                            break
                        time.sleep(0.05)
                    self.assertTrue(marker.exists())
                    self.assertEqual(running.result(), {"closed_by_user": True, "signed_in": False})
            self.assertFalse(marker.exists())

    def test_user_quits_the_browser(self):
        result, _, _ = self.run_window(seconds=1, wait_seconds=30)
        self.assertEqual(result, {"closed_by_user": True, "signed_in": False})

    def test_a_window_handed_to_a_running_browser_is_relaunched(self):
        """A launch on a profile another browser holds exits at once: that is not the user closing the
        window, so it is started again until one stays, and then watched as usual."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = cookie_store(tmp / "profile")
            script = fake_browser(tmp, store, 60, exits_first=2)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", tmp / "login-window.pid"), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"), \
                    mock.patch.object(login, "POLL_SECONDS", 0.2), \
                    mock.patch.object(login, "RELAY_SECONDS", 0.5), \
                    mock.patch.object(login, "RELAY_PAUSE_SECONDS", 0.2):
                result = login.open_window(wait_seconds=1)
            self.assertEqual(len((tmp / "launches").read_text(encoding="utf-8")), 3)
        self.assertEqual(result, {"closed_by_user": False, "signed_in": False})
        self.assertEqual(subprocess.run(["pgrep", "-f", str(script)]).returncode, 1)

    def test_launch_arguments_match_the_tool_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            argv_file, store = tmp / "argv.json", cookie_store(tmp / "profile")
            script = fake_browser(tmp, store, 2)
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", tmp / "login-window.pid"), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"), \
                    mock.patch.object(login, "POLL_SECONDS", 0.2), \
                    mock.patch.object(login, "RELAY_SECONDS", 0.5), \
                    mock.patch.object(login, "RELAY_PAUSE_SECONDS", 0.2), \
                    mock.patch.dict(os.environ, {"ARGV_FILE": str(argv_file)}):
                login.open_window(wait_seconds=30)
            args = json.loads(argv_file.read_text(encoding="utf-8"))
        self.assertEqual(args, [f"--user-data-dir={tmp / 'profile'}", "--no-first-run",
                                "--no-default-browser-check", "--use-mock-keychain",
                                "--password-store=basic", browser.HOME_URL])
        self.assertFalse(any(arg.startswith("--remote-debugging") for arg in args))

    def test_sign_in_ends_the_window_and_is_kept(self):
        started = time.monotonic()
        result, script, rows = self.run_window(seconds=60, wait_seconds=30,
                                               cookie=("www.lamoda.ru", "authType", "token"))
        self.assertEqual(result, {"closed_by_user": False, "signed_in": True})
        self.assertLess(time.monotonic() - started, 20)  # well before the 30 s timeout
        self.assertEqual(subprocess.run(["pgrep", "-f", str(script)]).returncode, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0][0], rows[0][1], rows[0][2]), ("www.lamoda.ru", "authType", 1))
        self.assertGreater(rows[0][3], chromium_now())

    def test_a_passed_check_starts_a_grace_period(self):
        started = time.monotonic()
        result, script, rows = self.run_window(seconds=60, wait_seconds=30,
                                               cookie=("www.lamoda.ru", "spsc", "trust"), poll=0.2, grace=1)
        self.assertEqual(result, {"closed_by_user": False, "signed_in": False})
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(subprocess.run(["pgrep", "-f", str(script)]).returncode, 1)
        self.assertEqual(rows, [("www.lamoda.ru", "spsc", 0, 0)])  # no sign-in row to promote

    def test_timeout_promotes_the_sign_in_row_that_was_already_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = cookie_store(tmp / "profile")
            add_cookie(store, "www.lamoda.ru", "authType", "saved")
            script = fake_browser(tmp, store, 60)
            started = time.monotonic()
            with mock.patch.object(browser, "chromium_path", return_value=str(script)), \
                    mock.patch.object(browser, "LOGIN_WINDOW", tmp / "login-window.pid"), \
                    mock.patch.object(browser, "PROFILE_DIR", tmp / "profile"), \
                    mock.patch.object(login, "POLL_SECONDS", 0.2):
                result = login.open_window(wait_seconds=1)
            rows = cookie_rows(store)
        self.assertEqual(result, {"closed_by_user": False, "signed_in": False})
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual((rows[0][0], rows[0][1], rows[0][2]), ("www.lamoda.ru", "authType", 1))
        self.assertGreater(rows[0][3], chromium_now())
