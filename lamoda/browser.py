"""The trusted browser profile: one folder with the Lamoda session, used by every request."""
import functools
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from playwright.sync_api import Error, Page, sync_playwright

from .errors import AccountError, LamodaError

HOME_URL = "https://www.lamoda.ru/"
ORIGIN_URL = "https://www.lamoda.ru/favicon.ico"
BLOCKED_MESSAGE = "Lamoda's security check is needed: call login, pass the check in the window that opens, then close the window"
# The page title when Lamoda has rejected the session (normally "favicon.ico (48×48)").
_REJECTED_TITLE = "Запрос отклонен"
LOGIN_WINDOW_MAX_AGE_SEC = 30 * 60
SIGNIN_COOKIES = ("authType",)  # a session cookie: Chromium would drop it when the browser exits
TRUST_COOKIES = ("spsc", "spjs")
SESSION_COOKIE_DAYS = 30
_CHROMIUM_EPOCH = 11644473600  # seconds from 1601-01-01 (Chromium's zero) to 1970-01-01
_lock = threading.Lock()
_user_agent: str | None = None  # remembered so later launches pass it straight away


def state_dir() -> Path:
    """The app-data folder of lamoda-mcp."""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "lamoda-mcp"


PROFILE_DIR = state_dir() / "browser-profile"
LOGIN_WINDOW = state_dir() / "login-window.pid"


def off_loop(work: Callable) -> Any:
    """Runs browser work on a fresh thread: Playwright's sync API refuses to run on a thread with an asyncio loop,
    and the MCP server keeps one on its own thread."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(work).result()


def in_browser(work: Callable) -> Callable:
    """Marks an account action: its browser work runs on a fresh thread, off the MCP server's asyncio loop."""
    @functools.wraps(work)
    def run(*args, **kwargs):
        return off_loop(partial(work, *args, **kwargs))
    return run


@functools.cache
def chromium_path() -> str:
    """Path of Playwright's bundled Chromium, the only browser this project uses."""
    with sync_playwright() as playwright:
        return playwright.chromium.executable_path


def login_window_open() -> bool:
    try:
        age = time.time() - float(LOGIN_WINDOW.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return age < LOGIN_WINDOW_MAX_AGE_SEC


def cookie_store() -> Path:
    """The profile's cookie store: the modern path, or the old layout when only that exists."""
    modern = PROFILE_DIR / "Default" / "Network" / "Cookies"
    return modern if modern.exists() else PROFILE_DIR / "Default" / "Cookies"


def cookie_digests() -> dict[str, str]:
    """Name -> sha256 of encrypted_value for lamoda.ru rows, read from a temp copy so a running browser is never touched.
    A store that disappears mid-read answers {}."""
    store = cookie_store()
    if not store.exists():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / store.name
        try:
            shutil.copy2(store, copy)
            for suffix in ("-journal", "-wal", "-shm"):
                side = store.with_name(store.name + suffix)
                if side.exists():
                    shutil.copy2(side, copy.with_name(copy.name + suffix))
            connection = sqlite3.connect(copy)
            try:
                rows = connection.execute(
                    "SELECT name, encrypted_value FROM cookies WHERE host_key LIKE '%lamoda.ru'").fetchall()
            finally:
                connection.close()
        except (OSError, sqlite3.Error):
            return {}  # the browser is rewriting the store: nothing to read this poll
    return {name: hashlib.sha256(value or b"").hexdigest() for name, value in rows}


def keep_session_cookies(names=SIGNIN_COOKIES) -> int:
    """Turns Lamoda's session cookies into persistent ones (30 days), or the next browser exit loses the sign-in.
    Only ever called when no browser runs on the profile."""
    store = cookie_store()
    if not store.exists():
        return 0
    expiry = int((time.time() + SESSION_COOKIE_DAYS * 86400) * 1_000_000) + _CHROMIUM_EPOCH * 1_000_000
    connection = sqlite3.connect(store)
    try:
        cursor = connection.execute(
            "UPDATE cookies SET is_persistent = 1, expires_utc = ?"
            f" WHERE host_key LIKE '%lamoda.ru' AND is_persistent = 0 AND name IN ({', '.join(['?'] * len(names))})",
            (expiry, *names))
        changed = cursor.rowcount
        connection.commit()
        return changed
    finally:
        connection.close()


def start_login() -> dict:
    """Opens the check window from a separate process, so the caller is not kept waiting for the user."""
    if login_window_open():
        return {"opened": True, "message": "The Lamoda window is already open: the user passes the check there. It closes by itself once the user signs in; on a Mac, closing its window does not quit the browser."}
    LOGIN_WINDOW.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_WINDOW.unlink(missing_ok=True)
    try:
        subprocess.Popen(
            [sys.executable, "-m", "lamoda.login"], cwd=str(Path(__file__).resolve().parent.parent),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise AccountError("could not open the sign-in window: %s" % error) from error
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if login_window_open():
            return {"opened": True, "message": "A Lamoda sign-in window is open: the user passes the check there or signs in. It closes by itself once the user signs in; on a Mac, closing the window does not quit the browser."}
        time.sleep(0.5)
    raise AccountError("the sign-in window did not open; start it by hand: venv/bin/python -m lamoda.login")


@contextmanager
def session() -> Iterator[Page]:
    """The browser on the shared profile, opened on the favicon page. One at a time: a profile allows a single browser."""
    if login_window_open():
        raise AccountError("the Lamoda window is open: pass the check there or close it first")
    # A fresh profile only: never touch the user's existing one beyond reading it.
    if not PROFILE_DIR.exists():
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        PROFILE_DIR.chmod(0o700)
    with _lock, sync_playwright() as playwright:
        try:
            context = _launch(playwright)
        except Error as error:
            raise AccountError("could not start the browser with the Lamoda profile: %s" % str(error).splitlines()[0][:200]) from error
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(ORIGIN_URL, wait_until="load", timeout=60_000)
            if _REJECTED_TITLE in page.title():
                raise LamodaError(BLOCKED_MESSAGE)
            yield page
        finally:
            context.close()


def _launch(playwright):
    global _user_agent
    options = {"channel": "chromium", "headless": True}
    if _user_agent:
        options["user_agent"] = _user_agent
    context = playwright.chromium.launch_persistent_context(str(PROFILE_DIR), **options)
    ua = (context.pages[0] if context.pages else context.new_page()).evaluate("navigator.userAgent")
    # Headless Chromium names itself "HeadlessChrome"; the same binary headed reports "Chrome", which Lamoda accepts.
    while "HeadlessChrome" in ua:
        context.close()
        _user_agent = ua = ua.replace("HeadlessChrome", "Chrome")
        context = playwright.chromium.launch_persistent_context(str(PROFILE_DIR), **{**options, "user_agent": ua})
        ua = (context.pages[0] if context.pages else context.new_page()).evaluate("navigator.userAgent")
    return context
