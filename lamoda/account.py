"""The account actions the tools call: status, cart and wishlist, through the site's APIs.

Plain functions on a client, so a tool can decorate itself with `in_browser` and pass its client;
they open one browser session per action and never touch a Lamoda HTML page.
"""
from . import browser
from .client import in_stock_sizes, summarize_card, summarize_cart, summarize_search_item
from .errors import AccountError


def status(client) -> dict:
    """The sign-in state and the cart's item count in units, as the site's badge shows it;
    an open sign-in window short-circuits both."""
    if browser.login_window_open():
        return {"signed_in": False, "sign_in_window_open": True}
    with client.session():
        return {"signed_in": client.get_customer() is not None,
                "cart_items": client.get_cart()["total_quantity"]}


def add_to_cart(client, sku: str, size: str | None = None) -> dict:
    """Puts the wanted size of the product into the cart and reports the new cart size in units."""
    with client.session():
        card = client.get_card(sku)
        summary = summarize_card(card)
        label = pick_size(card, size)
        cart = client.add_to_cart(full_sku(card, label))
        return {"sku": summary["sku"], "name": summary["name"], "size": label,
                "cart_items": cart["total_quantity"]}


def get_cart(client) -> dict:
    """The cart as lines: `count` counts the lines, and a zero-quantity line is still listed."""
    with client.session():
        items = summarize_cart(client.get_cart())
    return {"count": len(items), "items": items}


def remove_from_cart(client, sku: str, size: str | None = None) -> dict:
    """Takes the product's matching lines out of the cart and reports what went."""
    with client.session():
        items = [item for item in summarize_cart(client.get_cart())
                 if normalize(item["sku"]) == normalize(sku)
                 and (size is None or same_size(item["size"], size))]
        if not items:
            raise AccountError("sku %r is not in the cart" % sku)
        cart = client.remove_from_cart(list(dict.fromkeys(item["full_sku"] for item in items)))
    return {"removed": [{key: item[key] for key in ("sku", "name", "size")} for item in items],
            "cart_items": cart["total_quantity"]}


def add_to_favorites(client, sku: str) -> dict:
    """Puts the product into the wishlist; the card is checked first, as Lamoda adds any text."""
    with client.session():
        card = client.get_card(sku)
        client.add_to_wishes(card["sku"])
        return {"sku": card["sku"], "in_wishlist": True, "wishlist_count": len(client.get_wish_skus())}


def remove_from_favorites(client, sku: str) -> dict:
    """Takes the product out of the wishlist; no request when it is not there."""
    with client.session():
        card = client.get_card(sku)
        skus = client.get_wish_skus()
        count = len(skus)
        if card["sku"] in skus:
            client.remove_from_wishes(card["sku"])
            count = len(client.get_wish_skus())
        return {"sku": card["sku"], "in_wishlist": False, "wishlist_count": count}


def get_favorites(client) -> dict:
    """The wishlist as the agent reads it: the products with their prices and pages."""
    with client.session():
        items = [_favorite(product) for product in client.get_wish_products()]
    return {"count": len(items), "items": items}


def normalize(text: str) -> str:
    """The comparable form of a label: case-folded, ё folded into е, whitespace collapsed."""
    return " ".join(text.replace("ё", "е").casefold().split())


def same_size(label: str, wanted: str) -> bool:
    """True when the two size labels name the same size."""
    return normalize(label) == normalize(wanted)


def pick_size(card: dict, size: str | None) -> str:
    """The in-stock size label the agent wants, or the only one when it does not matter."""
    available = [entry["title"] for entry in in_stock_sizes(card)]
    if not available:
        raise AccountError("the product has no sizes in stock")
    if size is None:
        if len(available) > 1:
            raise AccountError("the product has several sizes (%s): pass the needed one as size"
                               % ", ".join(available))
        return available[0]
    label = next((one for one in available if same_size(one, size)), None)
    if not label:
        raise AccountError("size %r is not in stock; available: %s" % (size, ", ".join(available)))
    return label


def full_sku(card: dict, label: str) -> str:
    """The size line's SKU, which add_to_cart posts."""
    return next(entry["sku"] for entry in card["sizes"] if entry["title"] == label)


def _favorite(product: dict) -> dict:
    """One wishlist product, shaped like a search item but without the listing-only fields."""
    item = summarize_search_item(product)
    return {key: item[key] for key in ("sku", "name", "brand", "price_rub", "url")}
