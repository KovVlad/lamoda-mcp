# lamoda-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP server that lets an agent search Lamoda, read product cards and reviews, compare
products, and manage the user's cart and wishlist through a trusted browser profile.

**Architecture:** Every tool call opens Playwright's bundled Chromium headless on a persistent
profile that already carries Lamoda's anti-bot trust, puts a tab on a script-free same-origin URL,
and sends JSON requests with `fetch()` from there. A separate visible window process lets the user
pass Lamoda's captcha and sign in; automation never touches that window.

**Tech Stack:** Python 3.15, `mcp` (FastMCP) 1.x, `playwright` 1.66 with bundled Chromium,
`unittest` for tests. No `requests`.

**Spec:** `docs/superpowers/specs/2026-12-20-lamoda-mcp-design.md`

## Global Constraints

- Project root: `/Users/shi_c/Documents/Claude Projects/lamoda-mcp`. Virtual environment in `venv/`
  (Python 3.15). `requirements.txt`: `mcp>=1.2.0,<2` and `playwright==1.66.0`.
- Only Playwright's bundled Chromium is used (`channel="chromium"`). Never Google Chrome.
- Tool sessions are `launch_persistent_context(PROFILE_DIR, channel="chromium", headless=True)`
  with the User-Agent's `HeadlessChrome` replaced by `Chrome`; the first page is navigated to
  `https://www.lamoda.ru/favicon.ico`; requests are `fetch(url, {credentials: "include"})`.
- Never, in the automated browser: load a Lamoda HTML page, read or export cookies, or contact the
  unlock window over DevTools. Never delete or recreate
  `~/Library/Application Support/lamoda-mcp/browser-profile` (the user passed a captcha in it).
- Only these endpoints are called:
  `GET https://www.lamoda.ru/catalogsearch/result/?q=&submit=y&page=&json=1`;
  `GET /api/v1/product/get?sku=&size_id=0&is_hybrid_supported=true`;
  `GET /api/v1/product/reviews_info?sku=&with_related=true`;
  `POST /api/v1/product/reviews_v2`; `GET /api/v1/customer/get`;
  `GET /api/v1/cart/get?show_loyalty_error=false&item_selection_enabled=true`;
  `POST /api/v1/cart/add`; `POST /api/v1/cart/remove`;
  `GET /api/v1/wishes/list`; `GET /api/v1/wishes/products?limit=60&offset=0`;
  `POST /api/v1/wishes/add`; `POST /api/v1/wishes/delete`. Orders are never placed.
- Twelve tools, named exactly as in `wildberries-mcp`: `search_products`, `get_product`,
  `get_reviews`, `compare_products`, `login`, `get_account_status`, `add_to_cart`, `get_cart`,
  `remove_from_cart`, `add_to_favorites`, `get_favorites`, `remove_from_favorites`.
- Error classes: `LamodaError(RuntimeError)`, `AccountError(RuntimeError)`.
- Blocked-message copy: `Lamoda's security check is needed: call login, pass the check in the window
  that opens, then close the window`.
- Code, comments and README in English, in the style of
  `/Users/shi_c/Documents/Claude Projects/wildberries-mcp/wildberries-mcp/` (compact code, short
  docstrings written for the agent, comments only where the reason is not obvious).
- Tests: `venv/bin/python -m unittest discover -s tests -v`, all green after every task.
- Commits: the folder is not a git repository yet. The user decides at hand-off whether to run
  `git init` and commit after each task; if not, skip every "Commit" step.

## Review Focus

1. **Lamoda's trust lapses while the server is in use.** The API answers 403, or 200 with an HTML
   challenge page instead of JSON. Expected: every tool raises `LamodaError` with the blocked
   message; no JSON decode crash. Pinned in Task 4.
2. **A tool is called while the unlock window is open** (another browser holds the profile).
   Expected: `AccountError` saying the window is open, not a Playwright crash. Pinned in Task 2.
3. **`sku` arrives lowercase or padded, `size` with different case or spaces** (`" mp002xw0c362 "`,
   `" 38 "`). Expected: same product, same size. Pinned in Tasks 6 and 7.
4. **A size that is unknown or out of stock, or a multi-size product with no size given.** Expected:
   `AccountError` listing the sizes in stock. Pinned in Task 7.
5. **A query with no results, `limit` above one page, or `limit <= 0`.** Expected: `[]`; results
   continue on later pages up to three; `[]` with no request. Pinned in Task 5.

---

### Task 1: Project skeleton and fixtures

**Files:**
- Create: `requirements.txt`, `.gitignore`, `tests/__init__.py`, `tests/helpers.py`,
  `tests/fixtures/*.json`, `tests/test_fixtures.py`, `venv/` (not committed)

The recordings this task copies live only in `/tmp/lm-fixtures/` (with `blocked_403.html` as raw
HTML). If that folder is gone, stop and ask the user before re-recording: re-recording needs the
trusted profile and the helper scripts in `/tmp/lm-scripts.yXpsTK/`.

- [ ] **Step 1: Create the environment**

Create `requirements.txt` with `mcp>=1.2.0,<2` and `playwright==1.66.0`, and `.gitignore` with
`__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.idea/`, `*.iml`, `.env`. Create empty
`tests/__init__.py`.

Run: `python3 -m venv venv && venv/bin/pip install -r requirements.txt && venv/bin/python -m playwright install chromium`
Expected: a 1.x `mcp` (1.30.0 at the time of writing) and `playwright 1.66.0`;
`playwright install` reports the browser is already installed (cache `chromium-1259`), no download.

- [ ] **Step 2: Write `tests/helpers.py`**

```python
import json
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict:
    """A recorded response: {"status": int, "body": str}."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def payload(name: str) -> Any:
    """The JSON body of a recorded response."""
    return json.loads(fixture(name)["body"])
```

Add `from typing import Any`.

- [ ] **Step 3: Copy and trim the recordings into `tests/fixtures/`**

Do this with a throwaway script; do not commit the script. Every file is JSON `{"status", "body"}`,
UTF-8.

| File | Rule |
|---|---|
| `search_page1.json` | status 200; body = JSON of `{"payload": {"products": [first 6 entries with type "product", in order, then `{"type": "ads_row_banner", "ads_row_banner": {}}`], "pagination": <recorded pagination>}}` |
| `search_page2.json` | same rule from the recorded page 2 |
| `search_empty.json` | status 200; body = JSON of `{"payload": {"products": [], "pagination": <recorded>}}` |
| `product_get.json`, `product_get_discounted.json` | as recorded, with keys `reviews`, `questions`, `photoreviews` removed from the body |
| `reviews_v2.json` | as recorded, `reviews` cut to the first 3; in each, `username` and `snippet.header.author` replaced by `Покупатель 1/2/3`; `text` and `snippet.text` cut to their first sentence |
| `blocked_403.json` | `{"status": 403, "body": <blocked_403.html>}` with the request IP replaced by `203.0.113.7` |
| `challenge_200.json` | as recorded; the `spid=` cookie value and the values of `kncdipiytd`, `iamehkqlib`, `ojqqomaznz` replaced by placeholders |
| `product_get_missing.json`, `customer_get_guest.json`, `cart_get_empty.json`, `cart_get_one_item.json`, `reviews_info.json`, `wishes_add.json`, `wishes_list.json`, `wishes_products.json`, `wishes_delete.json`, `wishes_add_bad_sku.json` | as recorded |

Not copied: `cart_add.json`, `cart_remove.json` (identical to the get fixtures),
`product_get_lowercase.json`, `wishes_list_after_delete.json`, `search_page*.html`.

- [ ] **Step 4: Write the failing test `tests/test_fixtures.py`**

```python
import unittest

from tests.helpers import fixture, payload


class FixtureTests(unittest.TestCase):
    def test_search_pages_are_trimmed_and_keep_order(self):
        page1, page2 = payload("search_page1")["payload"], payload("search_page2")["payload"]
        self.assertEqual(len(page1["products"]), 7)
        self.assertEqual([e["type"] for e in page1["products"]][:6], ["product"] * 6)
        self.assertEqual(page1["products"][0]["product"]["sku"], "MP002XW0C362")
        self.assertEqual(page1["pagination"]["limit"], 60)
        self.assertEqual(page2["products"][0]["product"]["sku"], "RTLAFU162701")

    def test_empty_search(self):
        self.assertEqual(payload("search_empty")["payload"]["products"], [])
        self.assertEqual(payload("search_empty")["payload"]["pagination"]["found"], 0)

    def test_cards_carry_no_reviews(self):
        for name in ("product_get", "product_get_discounted"):
            body = payload(name)
            self.assertNotIn("reviews", body)
            self.assertNotIn("questions", body)
        self.assertEqual(payload("product_get")["sku"], "MP002XW0C362")
        self.assertEqual(payload("product_get_discounted")["old_price"], 12999)

    def test_reviews_are_anonymised(self):
        body = fixture("reviews_v2")["body"]
        reviews = payload("reviews_v2")["reviews"]
        self.assertEqual(len(reviews), 3)
        self.assertNotIn("Оксана", body)
        self.assertEqual([r["username"] for r in reviews], ["Покупатель 1", "Покупатель 2", "Покупатель 3"])

    def test_blocked_pages_are_sanitised(self):
        self.assertEqual(fixture("blocked_403")["status"], 403)
        self.assertIn("Запрос отклонен", fixture("blocked_403")["body"])
        self.assertNotIn("135.106.", fixture("blocked_403")["body"])
        self.assertIn("servicepipe.tech/loaders", fixture("challenge_200")["body"])
        self.assertNotIn("1797751235055", fixture("challenge_200")["body"])
```

- [ ] **Step 5: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: 5 tests PASS.

- [ ] **Step 6: Commit** — `chore: project skeleton and recorded fixtures`

---

### Task 2: `lamoda/errors.py` and `lamoda/browser.py`

**Files:**
- Create: `lamoda/__init__.py`, `lamoda/errors.py`, `lamoda/browser.py`, `tests/test_browser.py`

**Interfaces:**
- Produces:
  - `errors.LamodaError(RuntimeError)`, `errors.AccountError(RuntimeError)`
  - `lamoda/__init__.py`: `from lamoda.client import LamodaClient` and
    `from lamoda.errors import AccountError, LamodaError`; `__all__` lists the three. (The
    `client` import is added in Task 4; until then the file holds only the errors import.)
  - `browser.HOME_URL = "https://www.lamoda.ru/"`,
    `browser.ORIGIN_URL = "https://www.lamoda.ru/favicon.ico"`,
    `browser.PROFILE_DIR: Path`, `browser.LOGIN_WINDOW: Path`,
    `browser.LOGIN_WINDOW_MAX_AGE_SEC = 30 * 60`
  - `browser.state_dir() -> Path` — app-data folder `lamoda-mcp` (same platform logic as
    Wildberries' `antibot._state_path`)
  - `browser.off_loop(work: Callable) -> Any` — runs `work()` on a fresh thread and returns its result
  - `browser.in_browser(work)` — decorator applying `off_loop`
  - `browser.chromium_path() -> str` — path of Playwright's bundled Chromium (`chromium.executable_path`),
    computed once and remembered
  - `browser.login_window_open() -> bool` — marker file younger than `LOGIN_WINDOW_MAX_AGE_SEC`
  - `browser.start_login() -> dict` — `{"opened": True, "message": str}`; spawns
    `[sys.executable, "-m", "lamoda.login"]` from the project root and returns once the marker
    appears (15 s), or raises `AccountError("the sign-in window did not open; start it by hand:
    venv/bin/python -m lamoda.login")`
  - `@contextmanager browser.session() -> Iterator[Page]` — one browser at a time under a module
    lock; yields the first page already on `ORIGIN_URL`

- [ ] **Step 1: Write the failing tests `tests/test_browser.py`**

```python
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
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_browser -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'lamoda'` (or `lamoda.errors`).

- [ ] **Step 3: Implement `lamoda/errors.py`, `lamoda/__init__.py`, `lamoda/browser.py`**

`errors.py` holds the two exception classes, each with a one-line docstring.

`browser.py` follows Wildberries' `antibot.py` + `browser.py`:
- `state_dir()`, `PROFILE_DIR = state_dir() / "browser-profile"`,
  `LOGIN_WINDOW = state_dir() / "login-window.pid"`.
- `session()`: raise `AccountError("the Lamoda window is open: pass the check there or close it first")`
  when `login_window_open()`; `PROFILE_DIR.mkdir(parents=True, exist_ok=True)` and
  `chmod(0o700)` — only if it does not exist; never touch an existing profile beyond that.
- `_launch(playwright)`: `launch_persistent_context(str(PROFILE_DIR), channel="chromium",
  headless=True)`. Read `navigator.userAgent` from the first page; while it contains
  `HeadlessChrome`, close the context and relaunch with
  `user_agent=ua.replace("HeadlessChrome", "Chrome")`, and remember that User-Agent in a module
  variable so later launches pass it straight away.
- After launching: `page = context.pages[0] if context.pages else context.new_page()`,
  `page.goto(ORIGIN_URL, wait_until="load", timeout=60_000)`. If `page.title()` contains
  `Запрос отклонен`, close the context and raise `LamodaError(BLOCKED_MESSAGE)`; define
  `BLOCKED_MESSAGE` here with the Global Constraints copy and reuse it from `client.py`.
- A Playwright launch error becomes `AccountError("could not start the browser with the Lamoda
  profile: <first line of the error>")`.
- `start_login()` as in Wildberries: already open → `{"opened": True, "message": "The Lamoda
  window is already open: the user passes the check there."}`.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: First live checkpoint on the real profile**

A helper browser from the recon still holds the profile. Stop it and wait:

```bash
touch /tmp/lm-spike.stop
until ! pgrep -f 'remote-debugging-port=9380' >/dev/null; do sleep 1; done
rm -rf /tmp/lm-profile-copy
```

Then run one real headless session on the profile itself:

```bash
venv/bin/python - <<'EOF'
from lamoda import browser
with browser.session() as page:
    print(page.evaluate("""async () => {
        const r = await fetch("https://www.lamoda.ru/api/v1/product/get?sku=MP002XW0C362&size_id=0&is_hybrid_supported=true", {credentials: "include"});
        return {status: r.status, length: (await r.text()).length}; }"""))
EOF
```

Expected: `{'status': 200, 'length': 28603}` (the length may differ by a few characters; 200 is
what matters). If it prints 403 or raises `LamodaError`, stop: the trust lapsed and the user must
pass the check again through the window from Task 3.

- [ ] **Step 6: Commit** — `feat: trusted browser profile sessions`

---

### Task 3: `lamoda/login.py` — the unlock window

**Files:**
- Create: `lamoda/login.py`, `tests/test_login.py`

**Interfaces:**
- Consumes: `browser.HOME_URL`, `browser.PROFILE_DIR`, `browser.LOGIN_WINDOW`,
  `browser.chromium_path()`
- Produces: `login.open_window(wait_seconds: int = 600) -> dict` — `{"closed_by_user": bool}`;
  running `venv/bin/python -m lamoda.login` calls it with the default and prints
  `Closed.` or `Time is up: the window was closed.`

The window is a plain process with no debugging port or pipe, so nothing can attach to the page
while the user passes Lamoda's check.

- [ ] **Step 1: Write the failing tests `tests/test_login.py`**

```python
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
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_login -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'lamoda.login'`.

- [ ] **Step 3: Implement `lamoda/login.py`**

Modelled on Wildberries' `wb/login.py`. `open_window`:
- `PROFILE_DIR.mkdir(parents=True, exist_ok=True)`; `chmod(0o700)` only when it was just created.
- Write the marker (timestamp) before starting the browser; remove it in `finally`.
- `subprocess.Popen([browser.chromium_path(), f"--user-data-dir={browser.PROFILE_DIR}",
  "--no-first-run", "--no-default-browser-check", browser.HOME_URL])` — no other flags.
- `proc.wait(timeout=wait_seconds)`; on `subprocess.TimeoutExpired`, `proc.terminate()`, wait up
  to 15 s, then `kill()`; return `{"closed_by_user": False}`. Otherwise `{"closed_by_user": True}`.
- `if __name__ == "__main__":` prints the outcome line.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: visible window for Lamoda's security check`

---

### Task 4: `lamoda/client.py` — transport

**Files:**
- Create: `lamoda/client.py`, `tests/test_client.py`; modify `lamoda/__init__.py` (add the
  `LamodaClient` export)

**Interfaces:**
- Consumes: `browser.session()`, `browser.BLOCKED_MESSAGE`, `errors.LamodaError`
- Produces:
  - `client.API_URL = "https://www.lamoda.ru/api/v1/"`
  - `class LamodaClient:`
    - `__init__(self, opener: Callable[[], ContextManager[Page]] | None = None)` — `opener` defaults
      to `browser.session`; tests pass one that yields a fake page
    - `session(self) -> ContextManager` — re-entrant inside one thread: the first entry opens the
      browser tab (and sets `self.geo` from the profile's `gd_aoid`, `gd_aoid_reg` cookies, default
      `{"geoAoID": "", "geoAoIDReg": ""}`), nested entries reuse it
    - `get(self, path: str, params: dict | None = None) -> Any`
    - `post(self, path: str, body: dict | None = None) -> Any`
    - both accept a path under `API_URL` or an absolute `https://www.lamoda.ru/...` URL; called
      outside a session they open a short one

- [ ] **Step 1: Write the failing tests `tests/test_client.py`**

```python
import contextlib
import unittest
from types import SimpleNamespace

from lamoda.client import API_URL, LamodaClient
from lamoda.errors import LamodaError
from tests.helpers import fixture


class FakePage:
    """Stands in for the origin tab: each evaluate() takes the next recorded answer."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []
        self.context = SimpleNamespace(cookies=lambda urls=None: [])

    def evaluate(self, script, arg):
        self.calls.append(arg)
        return self.answers.pop(0)


def client_with(*answers):
    """A client whose session yields a FakePage with the given answers. Returns (client, page, opener-call count list)."""
    page = FakePage(answers)
    opened = []
    def opener():
        opened.append(1)
        return contextlib.nullcontext(page)
    return LamodaClient(opener=opener), page, opened


class RequestTests(unittest.TestCase):
    def test_get_builds_the_url_and_parses_json(self):
        client, page, _ = client_with({"status": 200, "text": '{"total_quantity": 0}'})
        self.assertEqual(client.get("/cart/get", {"show_loyalty_error": "false"}),
                         {"total_quantity": 0})
        self.assertEqual(page.calls, [{"url": API_URL + "cart/get?show_loyalty_error=false",
                                       "method": "GET", "body": None}])

    def test_post_sends_a_json_body(self):
        client, page, _ = client_with({"status": 200, "text": "{}"})
        client.post("/cart/add", {"sku": "MP002XW0C362R380"})
        self.assertEqual(page.calls, [{"url": API_URL + "cart/add", "method": "POST",
                                       "body": '{"sku": "MP002XW0C362R380"}'}])

    def test_absolute_urls_and_cyrillic_are_encoded(self):
        client, page, _ = client_with({"status": 200, "text": "[]"})
        client.get("https://www.lamoda.ru/catalogsearch/result/", {"q": "Москва", "json": 1})
        self.assertEqual(page.calls[0]["url"],
                         "https://www.lamoda.ru/catalogsearch/result/?q=%D0%9C%D0%BE%D1%81%D0%BA%D0%B2%D0%B0&json=1")

    def test_403_is_the_blocked_message(self):
        client, _, _ = client_with({"status": fixture("blocked_403")["status"],
                                    "text": fixture("blocked_403")["body"]})
        with self.assertRaisesRegex(LamodaError, "call login"):
            client.get("/cart/get")

    def test_html_challenge_with_200_is_the_blocked_message(self):
        client, _, _ = client_with({"status": 200, "text": fixture("challenge_200")["body"]})
        with self.assertRaisesRegex(LamodaError, "call login"):
            client.get("/cart/get")

    def test_api_error_carries_code_and_message(self):
        missing = fixture("product_get_missing")
        client, _, _ = client_with(missing)
        with self.assertRaisesRegex(LamodaError, "14402.*Product not found"):
            client.get("/product/get", {"sku": "MP002XW0ZZZZ"})

    def test_unexpected_non_json_answer(self):
        client, _, _ = client_with({"status": 200, "text": "<html>maintenance</html>"})
        with self.assertRaisesRegex(LamodaError, "unexpected response"):
            client.get("/cart/get")


class SessionTests(unittest.TestCase):
    def test_one_tab_per_session_and_a_short_one_per_call(self):
        client, page, opened = client_with(*[{"status": 200, "text": "1"}] * 3)
        with client.session():
            client.get("/cart/get")
            with client.session():
                client.get("/cart/get")
        client.get("/cart/get")
        self.assertEqual(len(opened), 2)

    def test_geo_comes_from_the_profile_cookies(self):
        page = FakePage([{"status": 200, "text": "1"}])
        page.context.cookies = lambda urls=None: [{"name": "gd_aoid", "value": "7700000000000"}]
        with LamodaClient(opener=lambda: contextlib.nullcontext(page)).session() as client:
            self.assertEqual(client.geo, {"geoAoID": "7700000000000", "geoAoIDReg": ""})
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_client -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'lamoda.client'`.

- [ ] **Step 3: Implement `lamoda/client.py`**

- `_FETCH`, the script passed to `page.evaluate`, takes `{"url", "method", "body"}` and returns
  `{"status", "text"}`; it sends `credentials: "include"`, `Accept: application/json`, and
  `Content-Type: application/json` when `body` is not `None`.
- `get` builds `API_URL + path` + `"?" + urlencode(params)`; `post` serialises `body` with
  `json.dumps` (compact, `ensure_ascii=False` is not needed — keys are ASCII).
- `_parse(response)`: blocked when `status == 403`, or the text contains `Запрос отклонен` or
  `servicepipe.tech/loaders` → `LamodaError(browser.BLOCKED_MESSAGE)`. Other non-200 →
  `LamodaError(f"Lamoda API error HTTP {status}: {code}: {message or title}")` when the body is a
  JSON object with `code`, else the first 200 characters. 200 with a body that is not JSON →
  `LamodaError(f"Lamoda returned an unexpected response (HTTP {status})")`.
- `session()` as in Interfaces; store the open page in `self._page`, clear it in `finally`.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: request transport through the trusted browser`

---

### Task 5: search

**Files:**
- Modify: `lamoda/client.py`; Create: `tests/test_search.py`

**Interfaces:**
- Consumes: Task 4 transport
- Produces:
  - `client.MAX_SEARCH_PAGES = 3`
  - `client.product_url(sku: str, seo_tail: str | None) -> str` —
    `https://www.lamoda.ru/p/<sku lowercased>/<seo_tail>/`, without the tail segment when it is
    `None`
  - `client.search(self, query: str, limit: int = 10) -> list[dict]`
  - each item: `{"sku", "name", "brand", "price_rub", "old_price_rub", "rating", "review_count",
    "url"}`; `name` is `title` plus `model_title` when present; `old_price_rub` is `None` unless
    above `price`

- [ ] **Step 1: Write the failing tests `tests/test_search.py`**

Reuse `FakePage` and `client_with` from `tests/test_client.py` (import them).

```python
import unittest

from tests.helpers import fixture
from tests.test_client import client_with


class SearchTests(unittest.TestCase):
    def test_one_page_and_item_fields(self):
        client, page, _ = client_with(fixture("search_page1"))
        items = client.search("кроссовки", limit=3)
        self.assertEqual(len(page.calls), 1)
        self.assertIn("page=1", page.calls[0]["url"])
        self.assertIn("q=%D0%BA%D1%80%D0%BE%D1%81%D1%81%D0%BE%D0%B2%D0%BA%D0%B8", page.calls[0]["url"])
        self.assertEqual(items[0], {
            "sku": "MP002XW0C362", "name": "Кроссовки Flink", "brand": "Northland", "price_rub": 7776,
            "old_price_rub": None, "rating": 4.8, "review_count": 815,
            "url": "https://www.lamoda.ru/p/mp002xw0c362/shoes-northland-krossovki/"})
        self.assertEqual((items[2]["name"], items[2]["price_rub"], items[2]["old_price_rub"]),
                         ("Кроссовки", 1693, 5299))

    def test_limit_beyond_one_page_reads_the_next_page(self):
        client, page, _ = client_with(fixture("search_page1"), fixture("search_page2"))
        items = client.search("кроссовки", limit=10)
        self.assertEqual([c["url"].split("page=")[1][:1] for c in page.calls], ["1", "2"])
        self.assertEqual(len(items), 10)
        self.assertEqual(items[6]["sku"], "RTLAFU162701")

    def test_limit_is_capped_at_three_pages(self):
        client, page, _ = client_with(*[fixture("search_page1")] * 3)
        self.assertEqual(len(client.search("кроссовки", limit=200)), 18)
        self.assertEqual(len(page.calls), 3)

    def test_nothing_requested_for_a_non_positive_limit(self):
        client, page, _ = client_with()
        self.assertEqual(client.search("кроссовки", limit=0), [])
        self.assertEqual(page.calls, [])

    def test_no_results(self):
        client, _, _ = client_with(fixture("search_empty"))
        self.assertEqual(client.search("zzqxv7439qq"), [])
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_search -v`
Expected: FAIL — `AttributeError: 'LamodaClient' object has no attribute 'search'`.

- [ ] **Step 3: Implement search in `lamoda/client.py`**

- `GET https://www.lamoda.ru/catalogsearch/result/` with params `{"q": query, "submit": "y",
  "page": n, "json": 1}`.
- A page yields the entries of `payload["products"]` whose `type` is `"product"`, cut to
  `payload["pagination"]["limit"]`.
- Stop when `limit` items are collected, the page number reaches `pagination["pages"]`, or three
  pages were read; return `items[:limit]`. `limit <= 0` returns `[]` without a request.
- Item fields: `sku`, `name`, `brand` (`brand["title"]`), `price_rub` (`price`), `old_price_rub`,
  `rating` (`average_rating`), `review_count` (`counters["reviews"]`), `url` via `product_url`.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: product search`

---

### Task 6: product card and reviews

**Files:**
- Modify: `lamoda/client.py`; Create: `tests/test_catalog.py`

**Interfaces:**
- Consumes: Task 4 transport, Task 5 `product_url`
- Produces:
  - `client.old_price_of(price, old_price) -> int | None`
  - `client.summarize_card(card: dict) -> dict` — `{"sku", "name", "brand", "category",
    "description", "price_rub", "old_price_rub", "discount_percent", "rating", "review_count",
    "in_stock", "sizes", "url"}`; `sizes` are the `title`s of sizes with `stock_quantity > 0`, in
    order; `discount_percent` is `None` without an old price, else
    `round((old - price) / old * 100)`
  - `client.in_stock_sizes(card: dict) -> list[dict]` — the size entries with stock
  - `client.get_card(self, sku: str) -> dict` — raw `product/get` answer; `sku` is stripped and
    upper-cased
  - `client.get_reviews_info(self, sku: str) -> dict`
  - `client.get_reviews(self, sku: str, limit: int) -> dict` — `reviews_v2` answer
  - `client.summarize_reviews(info: dict, page: dict, sku: str, limit: int) -> dict` — `{"sku",
    "rating", "review_count", "photo_count", "question_count", "fit", "sample_reviews"}`:
    `rating` = `average_rating`, counts from `info` (`total_review_count`, `total_photos_count`,
    `total_questions_count`); `fit` = titles of `average_fittings` `matches_photo`, `shoe`,
    `size` (each only when its `title` is set) plus `"temperature": "<min title>…<max title>"`;
    each sample is `{"rating", "date" (first 10 chars of `created_time`), "author"
    (`snippet.header.author` or `username`), "size" (`purchases.size` or `None`), "text"}`

- [ ] **Step 1: Write the failing tests `tests/test_catalog.py`**

```python
import json
import unittest

from lamoda import client
from lamoda.client import API_URL
from lamoda.errors import LamodaError
from tests.helpers import fixture, payload
from tests.test_client import client_with


class CardTests(unittest.TestCase):
    def test_card_fields(self):
        card = payload("product_get")
        self.assertEqual(client.summarize_card(card), {
            "sku": "MP002XW0C362", "name": "Кроссовки Flink", "brand": "Northland",
            "category": "Кроссовки", "description": card["description"], "price_rub": 7776,
            "old_price_rub": None, "discount_percent": None, "rating": 4.8, "review_count": 815,
            "in_stock": True, "sizes": ["36", "37", "38", "39", "40", "41"],
            "url": "https://www.lamoda.ru/p/mp002xw0c362/shoes-northland-krossovki/"})

    def test_discount(self):
        summary = client.summarize_card(payload("product_get_discounted"))
        self.assertEqual((summary["price_rub"], summary["old_price_rub"], summary["discount_percent"]),
                         (6499, 12999, 50))

    def test_out_of_stock_sizes_are_left_out(self):
        card = payload("product_get")
        card["sizes"][2]["stock_quantity"] = 0
        self.assertEqual(client.in_stock_sizes(card)[2]["title"], "39")

    def test_old_price_equal_to_price_is_no_discount(self):
        self.assertIsNone(client.old_price_of(7776, 7776))
        self.assertEqual(client.old_price_of(6499, 12999), 12999)

    def test_get_card_normalises_the_sku(self):
        instance, page, _ = client_with(fixture("product_get"))
        instance.get_card(" mp002xw0c362 ")
        self.assertIn("sku=MP002XW0C362", page.calls[0]["url"])
        self.assertIn("is_hybrid_supported=true", page.calls[0]["url"])

    def test_unknown_sku(self):
        instance, _, _ = client_with(fixture("product_get_missing"))
        with self.assertRaisesRegex(LamodaError, "Product not found"):
            instance.get_card("MP002XW0ZZZZ")


class ReviewTests(unittest.TestCase):
    def test_reviews_summary(self):
        summary = client.summarize_reviews(payload("reviews_info"), payload("reviews_v2"),
                                           "MP002XW0C362", limit=2)
        self.assertEqual({k: summary[k] for k in ("sku", "rating", "review_count", "photo_count",
                                                   "question_count")},
                         {"sku": "MP002XW0C362", "rating": 4.8, "review_count": 1079,
                          "photo_count": 259, "question_count": 8})
        self.assertEqual(summary["fit"], {"matches_photo": "Соответствует фотографии",
                                          "shoe": "Полнота средняя", "size": "Идет размер в размер",
                                          "temperature": "+8…+25"})
        self.assertEqual(len(summary["sample_reviews"]), 2)
        first = summary["sample_reviews"][0]
        self.assertEqual((first["rating"], first["date"], first["author"], first["size"]),
                         (5, "2026-12-02", "Покупатель 1", "39"))

    def test_limit_above_the_answer_returns_all(self):
        summary = client.summarize_reviews(payload("reviews_info"), payload("reviews_v2"),
                                           "MP002XW0C362", limit=15)
        self.assertEqual(len(summary["sample_reviews"]), 3)

    def test_reviews_request(self):
        instance, page, _ = client_with({"status": 200, "text": '{"reviews": [], "total": 0}'})
        instance.get_reviews("mp002xw0c362", limit=15)
        self.assertEqual(page.calls[0]["url"], API_URL + "product/reviews_v2")
        self.assertEqual(json.loads(page.calls[0]["body"])["sku"], "MP002XW0C362")
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_catalog -v`
Expected: FAIL — `AttributeError: module 'lamoda.client' has no attribute 'summarize_card'`.

- [ ] **Step 3: Implement card and reviews in `lamoda/client.py`**

Endpoints per Global Constraints. `reviews_v2` body: `{"sku": SKU, "limit": limit, "offset": 0,
"only_with_photos": False, "sort": "date", "sort_direction": "desc", "with_related": False}`.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: product card and reviews`

---

### Task 7: cart, wishlist and account

**Files:**
- Modify: `lamoda/client.py`; Create: `lamoda/account.py`, `tests/test_account.py`

**Interfaces:**
- Consumes: Tasks 4–6
- Produces in `client.py`:
  - `client.summarize_cart(cart: dict) -> list[dict]` — items of every package, each
    `{"sku" (product), "full_sku" (size), "name", "brand", "size", "quantity", "price_rub"
    (int of `prices.final`)}`
  - `client.get_customer(self) -> dict | None` — `None` on code 20405, else the answer
  - `client.get_cart(self) -> dict`
  - `client.add_to_cart(self, full_sku: str) -> dict` — posts `{"sku": full_sku, "geo": self.geo}`,
    returns the cart
  - `client.remove_from_cart(self, full_skus: list[str]) -> dict` — posts
    `{"skus": full_skus, "geo": self.geo}`, returns the cart
  - `client.get_wish_skus(self) -> list[str]`, `client.get_wish_products(self) -> list[dict]`
  - `client.add_to_wishes(self, sku: str) -> None`, `client.remove_from_wishes(self, sku: str) -> None`
    — a response with a truthy `code` raises `LamodaError`
- Produces in `account.py` (plain functions; tools decorate themselves with `in_browser`):
  - `account.normalize(text: str) -> str`, `account.same_size(label: str, wanted: str) -> bool`
  - `account.pick_size(card: dict, size: str | None) -> str` — the label of the chosen in-stock
    size; `AccountError` when `size` is `None` and several sizes are in stock (message lists them),
    or when `size` is not an in-stock label (message lists them)
  - `account.full_sku(card: dict, label: str) -> str`
  - `account.status(client) -> dict` — `{"signed_in": bool, "cart_items": int}`; while the window
    is open `{"signed_in": False, "sign_in_window_open": True}` without touching the browser
  - `account.add_to_cart(client, sku: str, size: str | None = None) -> dict` —
    `{"sku", "name", "size", "cart_items"}`
  - `account.get_cart(client) -> dict` — `{"count", "items"}`
  - `account.remove_from_cart(client, sku: str, size: str | None = None) -> dict` —
    `{"removed": [{"sku", "name", "size"}], "cart_items"}`; `AccountError` when the product is
    not in the cart
  - `account.add_to_favorites(client, sku: str) -> dict` — checks the card first; returns
    `{"sku", "in_wishlist": True, "wishlist_count"}`
  - `account.remove_from_favorites(client, sku: str) -> dict` — same shape with `False`; no
    request when the product is not in the wishlist
  - `account.get_favorites(client) -> dict` — `{"count", "items": [{"sku", "name", "brand",
    "price_rub", "url"}]}`

- [ ] **Step 1: Write the failing tests `tests/test_account.py`**

```python
import contextlib
import copy
import json
import unittest
from unittest import mock

from lamoda import account, browser, client
from lamoda.errors import AccountError, LamodaError
from tests.helpers import fixture, payload
from tests.test_client import client_with

SKU, FULL = "MP002XW0C362", "MP002XW0C362R380"


class CartTransportTests(unittest.TestCase):
    def test_cart_items(self):
        items = client.summarize_cart(payload("cart_get_one_item"))
        self.assertEqual(items, [{"sku": SKU, "full_sku": FULL, "name": "Кроссовки",
                                  "brand": "Northland", "size": "38", "quantity": 1, "price_rub": 7776}])
        self.assertEqual(client.summarize_cart(payload("cart_get_empty")), [])

    def test_guest_is_none_and_other_errors_pass(self):
        instance, _, _ = client_with(fixture("customer_get_guest"))
        self.assertIsNone(instance.get_customer())
        instance, _, _ = client_with(fixture("product_get_missing"))
        with self.assertRaises(LamodaError):
            instance.get_customer()

    def test_cart_requests_carry_geo(self):
        instance, page, _ = client_with(*[{"status": 200, "text": "{}"}] * 2)
        instance.add_to_cart(FULL)
        instance.remove_from_cart([FULL])
        self.assertEqual(json.loads(page.calls[0]["body"]), {"sku": FULL, "geo": {"geoAoID": "", "geoAoIDReg": ""}})
        self.assertEqual(json.loads(page.calls[1]["body"]), {"skus": [FULL], "geo": {"geoAoID": "", "geoAoIDReg": ""}})

    def test_wish_error_code_raises(self):
        instance, _, _ = client_with({"status": 200, "text": '{"code": 5, "title": "Нет"}'})
        with self.assertRaisesRegex(LamodaError, "Нет"):
            instance.add_to_wishes(SKU)


class FakeClient:
    """Stands in for the real client: recorded answers, and every call is noted."""

    def __init__(self, cart=None, skus=None):
        self.cart, self.skus, self.calls, self.sessions = cart or payload("cart_get_empty"), skus or [], [], 0
        self.card = payload("product_get")

    def session(self):
        self.sessions += 1
        return contextlib.nullcontext(self)

    def get_card(self, sku):
        self.calls.append(("get_card", sku))
        if sku.endswith("ZZZZ"):
            raise LamodaError("Lamoda API error HTTP 400: 14402: Product not found")
        return self.card

    def get_customer(self):
        return None

    def get_cart(self):
        return self.cart

    def add_to_cart(self, full_sku):
        self.calls.append(("add_to_cart", full_sku))
        return self.cart

    def remove_from_cart(self, full_skus):
        self.calls.append(("remove_from_cart", full_skus))
        return payload("cart_get_empty")

    def get_wish_skus(self):
        self.calls.append(("get_wish_skus",))
        return self.skus

    def add_to_wishes(self, sku):
        self.calls.append(("add_to_wishes", sku))
        self.skus = self.skus + [sku]

    def remove_from_wishes(self, sku):
        self.calls.append(("remove_from_wishes", sku))
        self.skus = [s for s in self.skus if s != sku]

    def get_wish_products(self):
        self.calls.append(("get_wish_products",))
        return payload("wishes_products")["products"]


class SizeTests(unittest.TestCase):
    CARD = payload("product_get")

    def test_single_size_needs_no_size(self):
        card = {"sizes": [self.CARD["sizes"][0]]}
        self.assertEqual(account.pick_size(card, None), "36")

    def test_several_sizes_need_one(self):
        with self.assertRaisesRegex(AccountError, "36, 37, 38, 39, 40, 41"):
            account.pick_size(self.CARD, None)

    def test_size_matches_after_normalising(self):
        self.assertEqual(account.pick_size(self.CARD, " 38 "), "38")

    def test_unknown_or_sold_out_size(self):
        card = copy.deepcopy(self.CARD)
        card["sizes"][2]["stock_quantity"] = 0
        with self.assertRaisesRegex(AccountError, "36, 37, 39, 40, 41"):
            account.pick_size(card, "38")
        with self.assertRaises(AccountError):
            account.pick_size(card, "99")
        self.assertEqual(account.full_sku(card, "37"), "MP002XW0C362R370")


class AccountActionTests(unittest.TestCase):
    def test_add_to_cart(self):
        fake = FakeClient(cart=payload("cart_get_one_item"))
        self.assertEqual(account.add_to_cart(fake, " mp002xw0c362 ", "38"),
                         {"sku": SKU, "name": "Кроссовки Flink", "size": "38", "cart_items": 1})
        self.assertEqual(fake.calls[-1], ("add_to_cart", FULL))

    def test_add_to_cart_without_a_size_changes_nothing(self):
        fake = FakeClient()
        with self.assertRaises(AccountError):
            account.add_to_cart(fake, SKU)
        self.assertNotIn(("add_to_cart", FULL), fake.calls)

    def test_get_and_remove(self):
        fake = FakeClient(cart=payload("cart_get_one_item"))
        self.assertEqual(account.get_cart(fake)["count"], 1)
        self.assertEqual(account.remove_from_cart(fake, SKU),
                         {"removed": [{"sku": SKU, "name": "Кроссовки", "size": "38"}], "cart_items": 0})
        self.assertEqual(fake.calls[-1], ("remove_from_cart", [FULL]))
        with self.assertRaises(AccountError):
            account.remove_from_cart(FakeClient(), SKU, "40")

    def test_favorites(self):
        fake = FakeClient()
        self.assertEqual(account.add_to_favorites(fake, SKU),
                         {"sku": SKU, "in_wishlist": True, "wishlist_count": 1})
        self.assertEqual(account.get_favorites(fake), {"count": 1, "items": [{
            "sku": SKU, "name": "Кроссовки Flink", "brand": "Northland", "price_rub": 7776,
            "url": "https://www.lamoda.ru/p/mp002xw0c362/shoes-northland-krossovki/"}]})
        self.assertEqual(account.remove_from_favorites(fake, SKU),
                         {"sku": SKU, "in_wishlist": False, "wishlist_count": 0})
        self.assertNotIn(("remove_from_wishes", SKU), FakeClient().calls)

    def test_favorites_checks_the_product_first(self):
        fake = FakeClient()
        with self.assertRaisesRegex(LamodaError, "Product not found"):
            account.add_to_favorites(fake, "MP002XW0ZZZZ")
        self.assertNotIn(("add_to_wishes", "MP002XW0ZZZZ"), fake.calls)

    def test_status(self):
        fake = FakeClient(cart=payload("cart_get_one_item"))
        self.assertEqual(account.status(fake), {"signed_in": False, "cart_items": 1})
        fake.get_customer = lambda: {"id": 1}
        self.assertTrue(account.status(fake)["signed_in"])
        with mock.patch.object(browser, "login_window_open", return_value=True):
            self.assertEqual(account.status(fake), {"signed_in": False, "sign_in_window_open": True})
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_account -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'lamoda.account'`.

- [ ] **Step 3: Implement the client additions and `lamoda/account.py`**

- `get_customer`: call `customer/get`; a `LamodaError` whose text contains `20405` becomes `None`.
- `account.same_size(label, wanted)`: equal after `normalize` (case-fold, `ё`→`е`, whitespace
  collapsed), as Wildberries' `_same_size` without the token variant.
- `account.status`: `browser.login_window_open()` → the window answer; otherwise inside
  `client.session()`: `{"signed_in": client.get_customer() is not None,
  "cart_items": len(client.summarize_cart(client.get_cart()))}`.
- `add_to_cart`: `card = client.get_card(sku)`; `label = pick_size(card, size)`;
  `cart = client.add_to_cart(full_sku(card, label))`; return with `name` from
  `client.summarize_card(card)["name"]` and `cart_items = len(client.summarize_cart(cart))`.
- `remove_from_cart`: items in the cart whose `sku` matches and (no `size` or
  `same_size(item["size"], size)`); remove their `full_sku`s together.
- Favorites: `get_wish_skus()`; `get_favorites` maps `get_wish_products()` through the search-item
  shaping from Task 5 (`name`, `brand`, `price_rub`, `url` via `product_url`).

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: cart, wishlist and account status`

---

### Task 8: `server.py` — the twelve tools

**Files:**
- Create: `server.py`, `tests/test_server.py`

**Interfaces:**
- Consumes: `LamodaClient` methods, `account` functions, `browser.in_browser`, `browser.start_login`
- Produces: `server.mcp = FastMCP("lamoda")`, `server.client = LamodaClient()`, and the tool
  functions below, each decorated `@mcp.tool()` then `@browser.in_browser`:

| Tool | Body |
|---|---|
| `search_products(query: str, limit: int = 10) -> list[dict]` | `with client.session(): return client.search(query, limit=limit)` |
| `get_product(sku: str) -> dict` | `client.summarize_card(client.get_card(sku))` inside one session |
| `get_reviews(sku: str, limit: int = 15) -> dict` | one session; `client.summarize_reviews(client.get_reviews_info(sku), client.get_reviews(sku, limit), sku.strip().upper(), limit)` |
| `compare_products(skus: list[str]) -> list[dict]` | one session for all; a `LamodaError` per SKU becomes `{"sku": sku, "error": str(error)}` |
| `login() -> dict` | `return browser.start_login()` |
| `get_account_status() -> dict` | `return account.status(client)` |
| `add_to_cart(sku: str, size: str | None = None) -> dict` | `return account.add_to_cart(client, sku, size)` |
| `get_cart() -> dict` | `return account.get_cart(client)` |
| `remove_from_cart(sku: str, size: str | None = None) -> dict` | `return account.remove_from_cart(client, sku, size)` |
| `add_to_favorites(sku: str) -> dict` | `return account.add_to_favorites(client, sku)` |
| `get_favorites() -> dict` | `return account.get_favorites(client)` |
| `remove_from_favorites(sku: str) -> dict` | `return account.remove_from_favorites(client, sku)` |

Docstrings, one short block each, in Wildberries' voice:
- `search_products`: search by keyword; returns SKU, name, brand, prices, rating, review count.
- `get_product`: card by SKU with the size labels in stock — the labels `add_to_cart` needs.
- `get_reviews`: aggregate rating, counts, Lamoda's fit summary and sample review texts.
- `compare_products`: several products side by side.
- `login`: opens a Lamoda window on the user's computer; on a new profile Lamoda asks for a
  security check there (rotate a picture) that only a human can pass, and the user may sign in;
  returns at once — ask the user to pass the check and close the window, then check
  `get_account_status`; needed once before any other tool and again whenever a tool reports
  `Lamoda's security check is needed`; orders are never placed.
- `get_account_status`: signed in or not, and how many items are in the cart.
- `add_to_cart`: `size` is a size label from `get_product` (e.g. "38" or "M"); leave it out only
  for a product with a single size in stock.
- `get_cart`, `remove_from_cart`, `add_to_favorites`, `get_favorites`, `remove_from_favorites`:
  one line each, like their Wildberries namesakes; the wishlist tools take no `size`.

`if __name__ == "__main__": mcp.run()`.

- [ ] **Step 1: Write the failing tests `tests/test_server.py`**

```python
import asyncio
import unittest
from unittest import mock

import server
from tests.helpers import payload
from tests.test_account import FakeClient

TOOLS = ["add_to_cart", "add_to_favorites", "compare_products", "get_account_status", "get_cart",
         "get_favorites", "get_product", "get_reviews", "login", "remove_from_cart",
         "remove_from_favorites", "search_products"]


class RegistrationTests(unittest.TestCase):
    def test_twelve_tools_with_the_wildberries_names(self):
        self.assertEqual(sorted(t.name for t in asyncio.run(server.mcp.list_tools())), TOOLS)

    def test_every_tool_has_a_description(self):
        for tool in asyncio.run(server.mcp.list_tools()):
            self.assertTrue(tool.description and len(tool.description) > 20, tool.name)


class ToolTests(unittest.TestCase):
    def test_compare_keeps_one_session_and_reports_a_bad_sku(self):
        fake = FakeClient()
        fake.get_reviews_info = lambda sku: payload("reviews_info")
        with mock.patch.object(server, "client", fake):
            result = server.compare_products(["mp002xw0c362", "MP002XW0ZZZZ"])
        self.assertEqual(result[0]["sku"], "MP002XW0C362")
        self.assertEqual(result[1], {"sku": "MP002XW0ZZZZ", "error": "Lamoda API error HTTP 400: 14402: Product not found"})
        self.assertEqual(fake.sessions, 1)

    def test_reviews_tool(self):
        fake = FakeClient()
        fake.get_reviews_info = lambda sku: payload("reviews_info")
        fake.get_reviews = lambda sku, limit: payload("reviews_v2")
        with mock.patch.object(server, "client", fake):
            summary = server.get_reviews("mp002xw0c362", limit=2)
        self.assertEqual(summary["review_count"], 1079)
```

- [ ] **Step 2: Run the tests**

Run: `venv/bin/python -m unittest tests.test_server -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'server'`.

- [ ] **Step 3: Implement `server.py`**

Same shape as Wildberries' `server.py`: module docstring, `logging.basicConfig(level=logging.INFO)`,
`mcp`, `client`, the tools, `mcp.run()` under the main guard.

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m unittest discover -s tests -v`
Expected: all PASS.

- [ ] **Step 5: Commit** — `feat: MCP server with twelve Lamoda tools`

---

### Task 9: README and the live run

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write `README.md`**

Same structure as the Wildberries README, in English:
`# lamoda-mcp` and a two-sentence intro; `## Tools` (table of the twelve tools: name and what it
returns); `## Security check and sign in` (one human captcha per profile in the window the `login`
tool opens, session kept in the app-data folder `lamoda-mcp/browser-profile`, nothing is typed into
the server, orders are never placed; call `login` again when a tool reports that the check is
needed); `## How it works (the interesting part)` (ServicePipe: plain HTTP and pages driven by an
automated browser are rejected, trust lives in a browser profile, every request is a JSON call made
with `fetch()` from a script-free same-origin tab, the window process has no debugging flags);
`## Setup` (`python -m venv venv`, `pip install -r requirements.txt`,
`python -m playwright install chromium`, first call `login` to pass the check); `## Use it with
Claude / any MCP client` (the `mcpServers` entry with the venv interpreter); `## Example
(get_product)` (the card from `product_get.json`); `## Limitations` (unofficial endpoints; the
check may be needed again after an IP or browser change; no price history; no star distribution;
delivery city is taken from the profile).

The live run (Steps 2–6) happens on a **signed-in** account, in this order: the user signs in
first, then search and the other tools run on that profile. The helper browser must still be
stopped (Task 2, Step 5).

- [ ] **Step 2: Open the window; the user signs in**

`venv/bin/python -c "import server; print(server.login())"` — expect `{'opened': True, ...}` at
once and the Lamoda homepage in the window (no captcha on the trusted profile). Ask the user to
sign in to Lamoda there and close the window. Then wait until
`venv/bin/python -c "from lamoda import browser; print(browser.login_window_open())"` prints
`False`.

- [ ] **Step 3: Signed-in status**

`venv/bin/python -c "import server; print(server.get_account_status())"`
Expected: `{'signed_in': True, 'cart_items': N}`, where `N` is the number of lines in the user's
own cart (it may be anything). If `customer/get` answers something other than 200 or code 20405,
read the frontend's `customerGet` call site for the parameters it needs, adjust `get_customer`, and
add a unit test for that answer.

- [ ] **Step 4: Search and product tools on the signed-in profile**

```bash
venv/bin/python -c "import server, json; print(json.dumps(server.search_products('кроссовки', 3), ensure_ascii=False, indent=1))"
venv/bin/python -c "import server, json; print(json.dumps(server.get_product('mp002xw0c362'), ensure_ascii=False, indent=1))"
venv/bin/python -c "import server, json; print(json.dumps(server.get_reviews('MP002XW0C362', 2), ensure_ascii=False, indent=1))"
venv/bin/python -c "import server, json; print(json.dumps(server.compare_products(['MP002XW0C362', 'RTLAFN438901']), ensure_ascii=False)[:300])"
```

Expected: three search items; the card with six sizes; reviews with `review_count` 1079; two
products in the comparison.

- [ ] **Step 5: Cart and wishlist on the real account — only a test product**

This is the user's real cart and wishlist. Nothing of theirs may change.

1. Record the starting point: `venv/bin/python -c "import server; c, w = server.get_cart(), server.get_favorites(); print(c['count'], [i['sku'] for i in c['items']], w['count'], [i['sku'] for i in w['items']])"`
2. The test product is `MP002XW0C362`, size `38`. If that SKU is already in the printed cart or
   wishlist SKUs, pick another in-stock product from Step 4's search output and one of its sizes,
   and use it in every line below instead.
3. Add, see, remove — and the same for the wishlist:

```bash
venv/bin/python -c "import server, json; print(server.add_to_cart('MP002XW0C362', '38'))"
venv/bin/python -c "import server, json; print(json.dumps(server.get_cart(), ensure_ascii=False))"
venv/bin/python -c "import server, json; print(server.remove_from_cart('MP002XW0C362'))"
venv/bin/python -c "import server, json; print(server.add_to_favorites('MP002XW0C362'))"
venv/bin/python -c "import server, json; print(json.dumps(server.get_favorites(), ensure_ascii=False))"
venv/bin/python -c "import server, json; print(server.remove_from_favorites('MP002XW0C362'))"
```

4. Run the command from item 1 again.
Expected: after the add the cart shows exactly one line more and `get_cart` names the test product
with size `38`; after the remove it is gone. The wishlist shows one item more after the add and
none of the test product after the remove. The last run prints the same counts and SKU lists as the
first one.

- [ ] **Step 6: Talk MCP over stdio**

```bash
venv/bin/python - <<'EOF'
import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    params = StdioServerParameters(command="venv/bin/python", args=["server.py"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()
        print(len(tools.tools), sorted(t.name for t in tools.tools)[:3])
        result = await session.call_tool("get_account_status", {})
        print(result.content[0].text)

asyncio.run(main())
EOF
```

Expected: `12 ['add_to_cart', 'add_to_favorites', 'compare_products']` and a JSON text with
`"signed_in": true`.

- [ ] **Step 7: Clean up and report**

- Delete `/tmp/lm-profile-copy` if it still exists (a copy of the trusted profile) and the recon
  folders `/tmp/lm-dl.vh1ysN`, `/tmp/lm-scripts.yXpsTK`, `/tmp/lm-fixtures`.
- Report to the user: what was verified live on their signed-in account; that the profile in the
  app-data folder now holds their Lamoda session (that is how the account tools work, and deleting
  the folder costs another captcha); and offer to register the server in the Claude Code MCP config.

- [ ] **Step 8: Commit** — `docs: README`
