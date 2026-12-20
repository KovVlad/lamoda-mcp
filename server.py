"""Lamoda MCP server.

Exposes Lamoda shopping as MCP tools so an LLM/agent can search the catalogue,
read product cards and reviews, compare products, and manage the cart and
wishlist of the Lamoda account signed in on this computer. Orders are never placed.

Run (stdio):  venv/bin/python server.py
"""
import logging

from mcp.server.fastmcp import FastMCP

from lamoda import LamodaClient, LamodaError
from lamoda import account, browser
from lamoda.client import summarize_card, summarize_reviews

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

mcp = FastMCP("lamoda")
client = LamodaClient()


@mcp.tool()
@browser.in_browser
def search_products(query: str, limit: int = 10) -> list[dict]:
    """Search Lamoda for products by keyword.

    Returns a list of products with SKU, name, brand, prices, rating and
    review count — enough for an agent to pick candidates to compare.
    """
    with client.session():
        return client.search(query, limit=limit)


@mcp.tool()
@browser.in_browser
def get_product(sku: str) -> dict:
    """Get a detailed card for one product by its SKU: name, brand, category,
    description, prices, rating and the size labels in stock — the labels
    add_to_cart needs.
    """
    with client.session():
        return summarize_card(client.get_card(sku))


@mcp.tool()
@browser.in_browser
def get_reviews(sku: str, limit: int = 15) -> dict:
    """Get a product's aggregate rating, review counts, Lamoda's fit summary
    (how it matches the photo, runs in size, warmth) and a sample of review
    texts, so an agent can judge the product beyond its card.
    """
    with client.session():
        return summarize_reviews(client.get_reviews_info(sku), client.get_reviews(sku, limit),
                                 sku.strip().upper(), limit)


@mcp.tool()
@browser.in_browser
def compare_products(skus: list[str]) -> list[dict]:
    """Compare several products by SKU side by side (name, brand, category,
    prices, rating, review count) — the core of cross-product research. A SKU
    Lamoda does not know comes back as {"sku": ..., "error": ...} instead of
    failing the whole call.
    """
    result = []
    with client.session():
        for sku in skus:
            try:
                result.append(summarize_card(client.get_card(sku)))
            except LamodaError as error:
                result.append({"sku": sku, "error": str(error)})
    return result


@mcp.tool()
@browser.in_browser
def login() -> dict:
    """Open a Lamoda window on the user's computer and return at once: on a new
    profile Lamoda asks there for a security check (rotating a picture) that only
    a human can pass, and the user may sign in as well. The window closes by
    itself once the user signs in (shortly after a passed check alone, and after
    ten minutes at the latest); on a Mac, closing the window does not quit the
    browser. Then call get_account_status.

    Every other tool needs the check passed first, and again whenever a tool
    reports "Lamoda's security check is needed". Orders are never placed.
    """
    return browser.start_login()


@mcp.tool()
@browser.in_browser
def get_account_status() -> dict:
    """Whether Lamoda is signed in on this computer, and how many items are in the user's cart."""
    return account.status(client)


@mcp.tool()
@browser.in_browser
def add_to_cart(sku: str, size: str | None = None) -> dict:
    """Add a product to the user's Lamoda cart. `size` is a size label from get_product
    (e.g. "38" or "M"); leave it out only for a product with a single size in stock.
    Returns the size added and the new cart size.
    """
    return account.add_to_cart(client, sku, size)


@mcp.tool()
@browser.in_browser
def get_cart() -> dict:
    """What is in the user's Lamoda cart: SKU, name, brand, size, quantity and price of each line."""
    return account.get_cart(client)


@mcp.tool()
@browser.in_browser
def remove_from_cart(sku: str, size: str | None = None) -> dict:
    """Remove a product from the user's Lamoda cart: all its size lines, or only the one given as `size`."""
    return account.remove_from_cart(client, sku, size)


@mcp.tool()
@browser.in_browser
def add_to_favorites(sku: str) -> dict:
    """Save a product to the user's Lamoda wishlist (favorites)."""
    return account.add_to_favorites(client, sku)


@mcp.tool()
@browser.in_browser
def get_favorites() -> dict:
    """Products in the user's Lamoda wishlist: SKU, brand, name and price of each."""
    return account.get_favorites(client)


@mcp.tool()
@browser.in_browser
def remove_from_favorites(sku: str) -> dict:
    """Remove a product from the user's Lamoda wishlist."""
    return account.remove_from_favorites(client, sku)


if __name__ == "__main__":
    mcp.run()
