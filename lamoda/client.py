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
MAX_SEARCH_PAGES = 3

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

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """Up to `limit` products from the catalogsearch listing, reading at most MAX_SEARCH_PAGES pages."""
        if limit <= 0:
            return []
        items: list[dict] = []
        for page_number in range(1, MAX_SEARCH_PAGES + 1):
            payload = self.get("https://www.lamoda.ru/catalogsearch/result/",
                               {"q": query, "submit": "y", "page": page_number, "json": 1})["payload"]
            # Listings interleave ads (e.g. ads_row_banner) with real products.
            entries = [entry["product"] for entry in payload.get("products") or [] if entry["type"] == "product"]
            items += [summarize_search_item(product) for product in entries[:payload["pagination"]["limit"]]]
            if len(items) >= limit or page_number >= payload["pagination"]["pages"]:
                break
        return items[:limit]

    def _request(self, method: str, url: str, body: str | None) -> Any:
        with self.session():
            response = self._page.evaluate(_FETCH, {"url": url, "method": method, "body": body})
        return _parse(response)


def product_url(sku: str, seo_tail: str | None) -> str:
    """The product's catalog page; the SEO tail is a readable slug and is omitted when missing."""
    tail = f"{seo_tail}/" if seo_tail else ""
    return f"https://www.lamoda.ru/p/{sku.lower()}/{tail}"


def summarize_search_item(product: dict) -> dict:
    """The listing fields of one search entry's product; the wishlist task reuses this shaping."""
    name = product["title"]
    if product.get("model_title"):
        name += f" {product['model_title']}"
    old_price = product.get("old_price")
    return {
        "sku": product["sku"],
        "name": name,
        "brand": product["brand"]["title"],
        "price_rub": product["price"],
        "old_price_rub": old_price if old_price and old_price > product["price"] else None,
        "rating": product.get("average_rating"),
        "review_count": (product.get("counters") or {}).get("reviews"),
        "url": product_url(product["sku"], product.get("seo_tail")),
    }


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
    status = response["status"]
    text = response["text"]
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
