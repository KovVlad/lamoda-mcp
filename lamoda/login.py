"""Opens a visible browser window for passing Lamoda's security check and signing in: venv/bin/python -m lamoda.login"""
import subprocess
import time

from . import browser


def _stop(proc: subprocess.Popen) -> None:
    """Ends the browser: a graceful stop first, a hard kill if it ignores that for 15 s."""
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def open_window(wait_seconds: int = 600) -> dict:
    """Keeps the window until the user closes it (the session stays in the profile) or the wait runs out."""
    if not browser.PROFILE_DIR.exists():
        browser.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        browser.PROFILE_DIR.chmod(0o700)
    browser.LOGIN_WINDOW.parent.mkdir(parents=True, exist_ok=True)
    browser.LOGIN_WINDOW.write_text(str(time.time()), encoding="utf-8")
    try:
        # No debugging port or pipe: nothing can attach to the page while the user passes the check.
        proc = subprocess.Popen([browser.chromium_path(), f"--user-data-dir={browser.PROFILE_DIR}",
                                 "--no-first-run", "--no-default-browser-check", browser.HOME_URL])
        try:
            proc.wait(timeout=wait_seconds)
        except subprocess.TimeoutExpired:
            _stop(proc)
            return {"closed_by_user": False}
        return {"closed_by_user": True}
    finally:
        browser.LOGIN_WINDOW.unlink(missing_ok=True)


if __name__ == "__main__":
    print("Closed." if open_window()["closed_by_user"] else "Time is up: the window was closed.")
