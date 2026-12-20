"""Request transport for Lamoda's site APIs.

Lamoda rejects plain HTTP clients, so every request runs inside the trusted browser: the
origin tab evaluates a fetch() with `credentials: "include"`, which carries the profile's
cookies. Catches: the anti-bot answers with a blocked page (HTTP 403, or 200 HTML carrying
the challenge loader), and API errors arrive as JSON objects with a numeric `code`.
"""
import json
import threading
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
        self._depth = threading.local()  # session() nesting within one thread
        self._lock = threading.Lock()  # the tab answers one thread at a time; the others wait here

    @contextmanager
    def session(self) -> Iterator["LamodaClient"]:
        """The open tab: the server may run tools on several threads at once, but a Playwright page
        belongs to one thread, so one thread holds the tab and the rest wait; within that thread the
        first entry opens the browser and reads the geo cookies, nested entries reuse it."""
        depth = getattr(self._depth, "value", 0)
        if depth:  # re-entrant in this thread: the tab is already open
            self._depth.value = depth + 1
            try:
                yield self
            finally:
                self._depth.value = depth
            return
        with self._lock, self._opener() as page:
            self._page, self._depth.value = page, 1
            try:
                self.geo = _geo_of(page)
                yield self
            finally:
                self._depth.value, self._page = 0, None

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

    def get_card(self, sku: str) -> dict:
        """The raw product/get answer: price, sizes with stock, description, rating."""
        return self.get("/product/get", {"sku": _sku(sku), "size_id": 0, "is_hybrid_supported": "true"})

    def get_reviews_info(self, sku: str) -> dict:
        """The raw reviews_info answer: average fittings and the review/photo/question totals."""
        return self.get("/product/reviews_info", {"sku": _sku(sku), "with_related": "true"})

    def get_reviews(self, sku: str, limit: int) -> dict:
        """The raw reviews_v2 answer: up to `limit` newest reviews."""
        body = {"sku": _sku(sku), "limit": limit, "offset": 0, "only_with_photos": False,
                "sort": "date", "sort_direction": "desc", "with_related": False}
        return self.post("/product/reviews_v2", body)

    def get_customer(self) -> dict | None:
        """The signed-in customer, or None for a guest session (Lamoda answers code 20405)."""
        try:
            return self.get("/customer/get")
        except LamodaError as error:
            if "20405" not in str(error):
                raise
            return None

    def get_cart(self) -> dict:
        """The raw cart/get answer: the packages with their items."""
        return self.get("/cart/get", {"show_loyalty_error": "false", "item_selection_enabled": "true"})

    def add_to_cart(self, full_sku: str) -> dict:
        """Puts one size line into the cart and returns the fresh cart."""
        return self.post("/cart/add", {"sku": full_sku, "geo": self.geo})

    def remove_from_cart(self, full_skus: list[str]) -> dict:
        """Takes the given size lines out of the cart and returns the fresh cart."""
        return self.post("/cart/remove", {"skus": full_skus, "geo": self.geo})

    def get_wish_skus(self) -> list[str]:
        """The SKUs currently in the wishlist."""
        return [entry["sku"] for entry in self.get("/wishes/list")]

    def get_wish_products(self) -> list[dict]:
        """The wishlist's products, shaped like a search listing's products."""
        return self.get("/wishes/products", {"limit": 60, "offset": 0})["products"]

    def add_to_wishes(self, sku: str) -> None:
        """Adds the product to the wishlist; a refused change still arrives as HTTP 200."""
        self._wishes("/wishes/add", sku)

    def remove_from_wishes(self, sku: str) -> None:
        """Takes the product out of the wishlist."""
        self._wishes("/wishes/delete", sku)

    def _wishes(self, path: str, sku: str) -> None:
        """Sends a wishes change; HTTP 200 can still carry an error code, which decides."""
        answer = self.post(path, {"sku": _sku(sku)})
        if isinstance(answer, dict) and answer.get("code"):
            raise LamodaError(f"Lamoda API error {answer['code']}: {answer.get('message') or answer.get('title')}")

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
    return {
        "sku": product["sku"],
        "name": _name(product["title"], product.get("model_title")),
        "brand": product["brand"]["title"],
        "price_rub": product["price"],
        "old_price_rub": old_price_of(product["price"], product.get("old_price")),
        "rating": product.get("average_rating"),
        "review_count": (product.get("counters") or {}).get("reviews"),
        "url": product_url(product["sku"], product.get("seo_tail")),
    }


def old_price_of(price: int, old_price: int | None) -> int | None:
    """The crossed-out price, but only when it is a real discount."""
    return old_price if old_price and old_price > price else None


def rubles(value: int | str) -> int:
    """A money value of any shape as whole rubles: strings carry spaces and kopecks."""
    if isinstance(value, int):
        return value
    return round(float(value.replace("\xa0", "").replace(" ", "")))


def in_stock_sizes(card: dict) -> list[dict]:
    """The card's size entries that can be bought, in the card's order."""
    return [size for size in card["sizes"] if size["stock_quantity"] > 0]


def summarize_card(card: dict) -> dict:
    """The agent-facing product card; `sizes` lists the titles that `add_to_cart` needs."""
    price = card["price"]
    old_price = old_price_of(price, card.get("old_price"))
    return {
        "sku": card["sku"],
        "name": _name(card["title"], card.get("model_title")),
        "brand": card["brand"]["title"],
        "category": card["best_category"]["title"],
        "description": card["description"],
        "price_rub": price,
        "old_price_rub": old_price,
        "discount_percent": None if old_price is None else round((old_price - price) / old_price * 100),
        "rating": card.get("average_rating"),
        "review_count": (card.get("counters") or {}).get("reviews"),
        "in_stock": card["is_in_stock"],
        "sizes": [size["title"] for size in in_stock_sizes(card)],
        "url": product_url(card["sku"], card.get("seo_tail")),
    }


def summarize_cart(cart: dict) -> list[dict]:
    """The cart's size lines as the agent reads them; one entry per package item."""
    return [{"sku": item["product"]["sku"], "full_sku": item["size"]["sku"],
             "name": _name(item["product"]["title"], item["product"].get("model_title")),
             "brand": item["product"]["brand"]["title"], "size": item["size"]["title"],
             "quantity": item["quantity"], "price_rub": rubles(item["prices"]["final"])}
            for package in cart["packages"] for item in package["items"]]


def summarize_reviews(info: dict, page: dict, sku: str, limit: int) -> dict:
    """Review totals plus how the shoe fits, with up to `limit` sample reviews."""
    fittings = info["average_fittings"]
    fit = {key: fitting["title"] for key in ("matches_photo", "shoe", "size")
           if (fitting := fittings.get(key)) and fitting.get("title")}
    temperature = fittings.get("temperature")
    if temperature:
        fit["temperature"] = f"{temperature['min']['title']}…{temperature['max']['title']}"
    return {
        "sku": sku,
        "rating": info["average_rating"],
        "review_count": info["total_review_count"],
        "photo_count": info["total_photos_count"],
        "question_count": info["total_questions_count"],
        "fit": fit,
        "sample_reviews": [_sample_review(review) for review in page["reviews"][:limit]],
    }


def _sample_review(review: dict) -> dict:
    """One review as the agent reads it: stars, day, who, which size, the text."""
    return {
        "rating": review["rating"],
        "date": review["created_time"][:10],
        "author": ((review.get("snippet") or {}).get("header") or {}).get("author") or review.get("username"),
        "size": (review.get("purchases") or {}).get("size"),
        "text": review["text"],
    }


def _name(title: str, model_title: str | None) -> str:
    """The display name: the product type followed by the model."""
    return f"{title} {model_title}" if model_title else title


def _sku(sku: str) -> str:
    """The SKU as the API wants it: stripped and upper-cased."""
    return sku.strip().upper()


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
