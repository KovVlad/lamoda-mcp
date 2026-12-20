"""Opens a visible browser window for passing Lamoda's security check and signing in: venv/bin/python -m lamoda.login"""
import subprocess
import time

from . import browser

POLL_SECONDS = 2
GRACE_SECONDS = 90
RELAY_SECONDS = 3  # within this time a launch on a profile another browser holds hands it over and exits
RELAY_PAUSE_SECONDS = 2
MAX_LAUNCHES = 3


def _stop(proc: subprocess.Popen) -> None:
    """Ends the browser: a graceful stop first, a hard kill if it ignores that for 15 s."""
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _changed(names, now: dict, before: dict) -> bool:
    """True when one of the cookies appeared or changed since the window opened."""
    return any(now.get(name) != before.get(name) for name in names)


def _watch(proc: subprocess.Popen, before: dict, wait_seconds: int) -> dict:
    """Polls the profile's cookie store: a sign-in ends the window at once, a passed check earns a grace period for signing in."""
    deadline = time.monotonic() + wait_seconds
    grace_until = None
    while True:
        now = browser.cookie_digests()
        if _changed(browser.SIGNIN_COOKIES, now, before):
            time.sleep(3)  # the site stores the session right after the redirect back
            return {"closed_by_user": False, "signed_in": True}
        if proc.poll() is not None:
            return {"closed_by_user": True, "signed_in": False}
        if grace_until is None and _changed(browser.TRUST_COOKIES, now, before):
            grace_until = time.monotonic() + GRACE_SECONDS
        stop_at = deadline if grace_until is None else min(deadline, grace_until)
        if time.monotonic() >= stop_at:
            return {"closed_by_user": False, "signed_in": False}
        time.sleep(POLL_SECONDS)


def _launch() -> tuple[dict, subprocess.Popen]:
    """Starts the window browser and returns the cookie digests to watch against. A launch on a
    profile another browser already holds hands the profile over and exits at once — that is not
    the user closing the window, so such a launch is repeated, up to MAX_LAUNCHES starts in all."""
    for _ in range(MAX_LAUNCHES):
        before = browser.cookie_digests()
        # No debugging port or pipe: nothing can attach to the page while the user passes the check.
        # The two storage flags are what Playwright gives the tool sessions: they pick the key both
        # browsers encrypt the profile's cookies with — without them neither could read the other's cookies.
        proc = subprocess.Popen([browser.chromium_path(), f"--user-data-dir={browser.PROFILE_DIR}",
                                 "--no-first-run", "--no-default-browser-check",
                                 "--use-mock-keychain", "--password-store=basic", browser.HOME_URL])
        if _stayed(proc):
            return before, proc
        time.sleep(RELAY_PAUSE_SECONDS)  # let the browser holding the profile settle before the next start
    return before, proc


def _stayed(proc: subprocess.Popen) -> bool:
    """True unless the process exits within RELAY_SECONDS of the start, which is a profile hand-off, not a closed window."""
    deadline = time.monotonic() + RELAY_SECONDS
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.2)
    return proc.poll() is None


def open_window(wait_seconds: int = 600) -> dict:
    """Watches the profile's cookie store while the user passes Lamoda's check or signs in, then closes the browser and keeps the sign-in."""
    if not browser.PROFILE_DIR.exists():
        browser.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        browser.PROFILE_DIR.chmod(0o700)
    browser.LOGIN_WINDOW.parent.mkdir(parents=True, exist_ok=True)
    browser.LOGIN_WINDOW.write_text(str(time.time()), encoding="utf-8")
    try:
        before, proc = _launch()
        try:
            result = _watch(proc, before, wait_seconds)
        finally:
            _stop(proc)  # every ending leaves no browser running, even a window the user just closed
        browser.keep_session_cookies()  # the store keeps session rows after an exit: make the sign-in permanent
        return result
    finally:
        browser.LOGIN_WINDOW.unlink(missing_ok=True)


if __name__ == "__main__":
    outcome = open_window()
    print("Signed in, the session is saved." if outcome["signed_in"]
          else "Closed." if outcome["closed_by_user"] else "Time is up: the window was closed.")
