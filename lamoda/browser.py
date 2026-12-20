"""The trusted browser profile: one folder with the Lamoda session, used by every request."""
import functools
import os
import subprocess
import sys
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


def start_login() -> dict:
    """Opens the check window from a separate process, so the caller is not kept waiting for the user."""
    if login_window_open():
        return {"opened": True, "message": "The Lamoda window is already open: the user passes the check there."}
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
            return {"opened": True, "message": "A Lamoda sign-in window is open: the user passes the check there, then closes the window."}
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
