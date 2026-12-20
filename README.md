# lamoda-mcp

An [MCP](https://modelcontextprotocol.io) server that turns Lamoda (the leading Russian fashion e-commerce site) into a toolkit for LLM agents. It lets a model search the catalogue, inspect a product card, read reviews with Lamoda's fit summary, compare products side by side, and manage the cart and wishlist of the account signed in on this computer — i.e. do **cross-product research** and shopping prep; orders are never placed.

## Tools

| Tool | What it does |
|------|--------------|
| `search_products(query, limit)` | Search by keyword → SKU, name, brand, price, old price, rating, review count, product URL |
| `get_product(sku)` | Full card: name, brand, category, description, prices, discount, rating, review count, in stock, and the in-stock size labels — the labels `add_to_cart` needs |
| `get_reviews(sku, limit)` | Aggregate rating, review/photo/question counts, Lamoda's fit summary (matches the photo, runs in size, warmth), sample review texts |
| `compare_products([skus])` | Side-by-side comparison of several products; a SKU Lamoda does not know comes back as `{sku, error}` instead of failing the whole call |
| `login()` | Opens a Lamoda window for the security check and sign-in; returns at once, the session stays on this computer |
| `get_account_status()` | Whether signed in, and how many items are in the cart |
| `add_to_cart(sku, size)` | Add a product to the user's cart; `size` is a label from `get_product`, required when several sizes are in stock |
| `get_cart()` | The user's cart: SKU, name, brand, size, quantity, price of each line |
| `remove_from_cart(sku, size)` | Remove a product from the cart: all its sizes, or only the one given |
| `add_to_favorites(sku)` | Save a product to the user's wishlist (favorites) |
| `get_favorites()` | The user's wishlist: SKU, brand, name, price |
| `remove_from_favorites(sku)` | Remove a product from the wishlist |

## Security check and sign in

Lamoda guards its site with a security check — rotate the picture until it is horizontal — that only a human can pass. It is shown in the window the `login` tool opens: a browser window on the computer running the server, one check per browser profile, on a trusted profile the site simply opens. The user may sign in to Lamoda in the same window while they are there; the session is then kept in a browser profile under the user's application-data folder (`lamoda-mcp/browser-profile`). Nothing is typed into the server, and orders are never placed.

The window process has no debugging port or pipe, and it learns what happens only by reading the profile's cookie store on disk — nothing is decrypted and no cookie leaves the profile. It closes the browser by itself: three seconds after the user signs in, about a minute and a half after a passed check without signing in, or after ten minutes; on a Mac, closing the window alone does not quit the browser. When it closes, it makes Lamoda's sign-in cookie persistent for 30 days, so the account session survives browser restarts.

Every other tool opens the headless browser on that profile and answers from a JSON call, so each takes a second or so. Call `login` again when a tool reports *"Lamoda's security check is needed"* (after an IP or browser change, or when trust simply lapses), or when `get_account_status` says you are signed out.

## How it works (the interesting part)

Lamoda sits behind ServicePipe, an anti-bot system, and it rejects everything a scraper would naturally try: plain HTTP answers 403 "Запрос отклонен" even when the request carries the trusted cookies, and a Lamoda page loaded by an automated browser — headless Chromium with a genuine Chrome User-Agent included — gets a JS challenge instead of the page. That drives the whole design; there is no `requests` dependency here, and no Lamoda HTML page is ever fetched:

- **Trust lives in a browser profile, not in cookies you can copy.** Passing the check once stores it in the profile, and Lamoda binds it to the browser's network fingerprint — exporting the cookies and going back to plain HTTP is still rejected. That is why the project keeps a profile at all, and why it is one captcha per profile.
- **Every request is a JSON call made with `fetch()` from a script-free same-origin tab.** The headless browser opens on `https://www.lamoda.ru/favicon.ico` — a same-origin URL that is not an HTML page, so the site's scripts never run there — and each tool call is one `fetch(url, {credentials: "include"})` from that tab: the right origin, the profile's cookies riding along, the anti-bot script never running. Search uses the JSON form of the listing (`…&json=1`, the same call the site's own "show more" button makes), so there is no markup to parse.
- **The window process has no debugging flags.** `login` runs `python -m lamoda.login`, which starts a plain Chromium process — no debugging port, no pipe — because automation contact during the check gets the session rejected even though the captcha itself was accepted (verified during development: polling the window's page is enough). It is started with the same two storage flags as the tool sessions (`--use-mock-keychain`, `--password-store=basic`, the flags Playwright passes), so both browsers encrypt the profile's cookies with one key and each can read what the other writes. The window process instead watches the profile's cookie store passively, reading a copy of its SQLite file from disk, and once the browser is closed it makes the sign-in cookie persistent with a direct update of the same store — otherwise Chromium would drop the session cookie on exit.

## Setup

```bash
cd path/to/lamoda-mcp

python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/Mac

pip install -r requirements.txt
python -m playwright install chromium   # once: the browser every request runs through
```

The first call should be `login` — Lamoda asks for its security check in the window that opens (see above).

## Use it with Claude / any MCP client

Add to your MCP client config (e.g. Claude Desktop `claude_desktop_config.json`); the command must be the project's virtual-environment interpreter, because the server needs `mcp` and `playwright`:

```json
{
  "mcpServers": {
    "lamoda": {
      "command": "/path/to/lamoda-mcp/venv/bin/python",
      "args": ["/path/to/lamoda-mcp/server.py"]
    }
  }
}
```

On Windows the interpreter is `C:\path\to\lamoda-mcp\venv\Scripts\python.exe`.

Then ask the agent things like *"Find grey women's trail sneakers under 5000₽ with a rating above 4.5, read the reviews of the top two and compare them side by side."*

## Example (`get_product`)

```json
{
  "sku": "MP002XW0C362",
  "name": "Кроссовки Flink",
  "brand": "Northland",
  "category": "Кроссовки",
  "description": "Кроссовки выполнены из искусственной кожи и сетчатого текстиля. Модель с усиленным мысом. Детали: … (truncated here)",
  "price_rub": 7776,
  "old_price_rub": null,
  "discount_percent": null,
  "rating": 4.8,
  "review_count": 815,
  "in_stock": true,
  "sizes": ["36", "37", "38", "39", "40", "41"],
  "url": "https://www.lamoda.ru/p/mp002xw0c362/shoes-northland-krossovki/"
}
```

## Limitations

- Relies on Lamoda's unofficial internal endpoints — a change on their side can break tools; each source is isolated so it is easy to fix.
- The security check may be needed again after an IP or browser change; the tools report it themselves, and `login` fixes it.
- No price history — Lamoda publishes none; `get_product` gives the current price, the old price and the discount instead.
- No star distribution in reviews — Lamoda's API does not publish one; `get_reviews` returns the totals, the fit summary and sample texts instead.
- The delivery city is taken from the browser profile — whatever city is set there (the user can pick it in the Lamoda window) is what Lamoda's API uses.
- The profile's cookies are encrypted with Chromium's fixed test key, as in any Playwright-driven browser, so the profile folder's permissions (`0700`) are what protect them.
- `get_favorites` lists the products Lamoda's wishlist page shows — at most 60, available items only — while `wishlist_count` in the other wishlist tools counts every saved SKU, and the cart may carry its own price for a signed-in customer.
- The server was tested on macOS only.
