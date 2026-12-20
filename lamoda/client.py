"""Request transport for Lamoda's site APIs.

Lamoda rejects plain HTTP clients, so every request runs inside the trusted browser: the
origin tab evaluates a fetch() with `credentials: "include"`, which carries the profile's
cookies. Catches: the anti-bot answers with a blocked page (HTTP 403, or 200 HTML carrying
the challenge loader), and API errors arrive as JSON objects with a numeric `code`.
"""
import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from urllib.parse import urlencode

from playwright.sync_api import Page

from . import browser
from .errors import LamodaError

API_URL = "https://www.lamoda.ru/api/v1/"

# Runs in the origin tab: one fetch per call; answers {"status", "text"}.
_FETCH = """async request => {
    const headers = {"Accept": "application/json"};
    if (request.body !== null) headers["Content-Type"] = "application/json";
    const response = await fetch(request.url, {method: request.method, body: request.body, headers, credentials: "include"});
    return {status: response.status, text: await response.text()};
}"""


class LamodaClient:
    """Sends the site API calls from the trusted tab and remembers the profile's geo ids."""

    def __init__(self, opener: Callable[[], AbstractContextManager[Page]] | None = None):
        self._opener = opener or browser.session
        self.geo = {"geoAoID": "", "geoAoIDReg": ""}
        self._page: Page | None = None
        self._depth = 0

    @contextmanager
    def session(self) -> Iterator["LamodaClient"]:
        """The open tab: the first entry opens the browser and reads the geo cookies, nested entries reuse it."""
        if self._depth:  # re-entrant: the tab is already open
            self._depth += 1
            try:
                yield self
            finally:
                self._depth -= 1
            return
        with self._opener() as page:
            self._page, self._depth = page, 1
            try:
                self.geo = _geo_of(page)
                yield self
            finally:
                self._depth, self._page = 0, None

    def get(self, path: str, params: dict | None = None) -> Any:
        return self._request("GET", _url(path, params), None)

    def post(self, path: str, body: dict | None = None) -> Any:
        return self._request("POST", _url(path), json.dumps(body) if body is not None else None)

    def _request(self, method: str, url: str, body: str | None) -> Any:
        with self.session():
            response = self._page.evaluate(_FETCH, {"url": url, "method": method, "body": body})
        return _parse(response)


def _url(path: str, params: dict | None = None) -> str:
    """The absolute URL: a path under API_URL, or an already absolute lamoda.ru URL."""
    url = path if path.startswith("https://") else API_URL + path.lstrip("/")
    if params:
        url += "?" + urlencode(params)
    return url


def _geo_of(page: Page) -> dict:
    """The geo ids of the profile's session, which the API wants as query parameters."""
    values = {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}
    return {"geoAoID": values.get("gd_aoid", ""), "geoAoIDReg": values.get("gd_aoid_reg", "")}


def _parse(response: dict) -> Any:
    """Turns a fetch answer into JSON, or raises: blocked, API error, or not JSON."""
    # fetch() hands the payload over as "text"; recorded fixtures keep it under "body".
    status = response["status"]
    text = response.get("text", response.get("body", ""))
    if status == 403 or "Запрос отклонен" in text or "servicepipe.tech/loaders" in text:
        raise LamodaError(browser.BLOCKED_MESSAGE)
    if status != 200:
        try:
            error = json.loads(text)
        except ValueError:
            error = None
        if isinstance(error, dict) and "code" in error:
            raise LamodaError(f"Lamoda API error HTTP {status}: {error['code']}: {error.get('message') or error.get('title')}")
        raise LamodaError(f"Lamoda API error HTTP {status}: {text[:200]}")
    try:
        return json.loads(text)
    except ValueError:
        raise LamodaError(f"Lamoda returned an unexpected response (HTTP {status})") from None
