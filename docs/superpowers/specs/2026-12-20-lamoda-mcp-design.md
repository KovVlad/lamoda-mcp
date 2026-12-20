# lamoda-mcp — design

Date: 2026-12-20

## Intent

Build `lamoda-mcp`, an MCP server for the Lamoda marketplace (`www.lamoda.ru`), modelled on the
existing `wildberries-mcp` project: twelve of its thirteen tools, the same stack, the same style. It
lets an LLM agent search products, read a product card and reviews, compare products, and manage the
user's cart and wishlist. Orders are never placed.

**Why:** the user already shops through agents on Wildberries and Ozon and wants the same for Lamoda.
Wildberries' tools are the reference for names, behaviour and code style.

## Goals, non-goals, anti-goals

**Goals**

- Tool parity with `wildberries-mcp`, minus `get_price_history`: `search_products`, `get_product`,
  `get_reviews`, `compare_products`, `login`, `get_account_status`, `add_to_cart`, `get_cart`,
  `remove_from_cart`, `add_to_favorites`, `get_favorites`, `remove_from_favorites`.
- Works on this computer today, behind Lamoda's anti-bot protection, without the user editing their
  network or proxy setup.
- Code, comments and README in English, laid out like the Wildberries project (`server.py` plus one
  package), ready to publish the same way.

**Non-goals**

- Seller or partner API, checkout, orders, payments, returns.
- Solving Lamoda's captcha automatically. A human passes it.
- Filters, sorting parameters (the site supports `sort=price_asc`, `price_desc`, `discount`, `new`),
  category browsing, price alerts, delivery and address handling.
- Price history. Lamoda publishes none; the user chose to drop the tool rather than keep a local
  observation log. The agent gets the current price, the old price and the discount instead.

**Anti-goals (a failure even if it technically works)**

- Getting the user's Lamoda session flagged or blocked by the anti-bot system.
- Reading or modifying anything on the user's real Lamoda account beyond cart and wishlist.
- Dependence on the user's personal Chrome profile.

## Constraints found during recon (all verified live on 2026-12-20)

Lamoda sits behind ServicePipe, an anti-bot edge. Its rules drive the whole design:

| Situation | Result |
|---|---|
| Plain HTTP (curl, Python `requests`), with or without the trusted cookies | 403 "Запрос отклонен" |
| New browser profile | JS check, then (from this network) a captcha: "Подтвердите, что вы человек — разверните картинку горизонтально" |
| Browser profile that passed the captcha | Trust stored in cookies `spid`, `spjs`, `spsc` on `www.lamoda.ru` (about 400 days), bound to the browser's network fingerprint |
| Playwright `browser.new_context()` (ephemeral, incognito-like) | Rejected by the JS check |
| Playwright `launch_persistent_context()` with a profile | Passes the JS check |
| Headless browser loading a Lamoda HTML page, even with a Chrome User-Agent | Rejected by the JS check |
| Google Chrome launched by Playwright | Rejected by the JS check; Playwright's bundled Chromium passes |
| DevTools contact with the page during the captcha (polling URL/title every 2 s) | Captcha accepted, session rejected right after |
| Same, with no contact at all during the captcha | Passes |
| API called with `fetch()` from a tab opened on a non-HTML same-origin URL | 200 |
| Navigating a tab to an API URL | Rejected |
| Headless persistent context with a Chrome User-Agent, API calls only | 200 (`address/ipsearch` on the trusted profile, then `product/get` and `product/reviews_info` on a copy of it, three runs); a later 403 does not revoke the trust |
| HTML page requested from the script-free tab | Full page at first; about an hour after the captcha it came back as a JS-challenge page again, while JSON endpoints kept answering |
| `POST /api/v1/wishes/add` with a SKU that does not exist | 200: the SKU is added to the wishlist |
| Window closed on macOS | The browser keeps running without windows |
| Signed in, then the browser exits | Signed out at the next start: the sign-in cookie `authType` is a session cookie, dropped at exit while its row stays in the cookie store |
| Same, after the row is made persistent in the store | Signed in after every restart |
| Window launched plainly (Keychain key) and tool sessions launched by Playwright (fixed test key) | Each browser drops the other's cookies as unreadable; the tool sessions are always guests |
| Window launched with Playwright's two storage flags | One key; a tool session loads everything the window wrote and the API answers 200 |

Consequences:

- **Everything goes through the browser.** Each tool call opens Playwright's bundled Chromium on the
  trusted profile and sends requests with `fetch()` from a tab that sits on
  `https://www.lamoda.ru/favicon.ico`. That tab has the right origin and never runs site scripts.
- **No tool ever fetches a Lamoda HTML page.** Search has a JSON form, so the server talks to JSON
  endpoints only; HTML is behind a JS challenge that comes back from time to time.
- **`add_to_favorites` checks that the product exists first**, because Lamoda adds any text to the
  wishlist.
- **The unlock window gets no automation contact.** It is a plain browser process with no debugging
  flags; nothing attaches to it while the user passes the check.
- **No cookies ever leave the browser.**

The Wildberries project could fetch public data with plain `requests`; here that is impossible, so
`requests` is not a dependency.

## Approaches considered

1. **Trusted profile + requests through the browser's network stack** — chosen. One human captcha per
   profile; after that every tool is a JSON API call. Fast (0.8–1.2 s per call measured: browser
   start about 0.4 s, each request 0.01–0.3 s), immune to markup changes, and the anti-bot script
   never runs. Cart and wishlist work on a guest session too, so no sign-in is required for them.
2. **Drive the site's pages like the Wildberries account tools** (click through pages, read the DOM).
   Dropped: every page load runs the anti-bot script in an automated browser, which is exactly what
   gets a session rejected; also slow and tied to markup.
3. **Unlock once, then plain HTTP with exported cookies** (the Wildberries anti-bot token pattern).
   Dropped: verified 403; trust is bound to the browser's network fingerprint.

## How it works

### State

One folder in the user's application-data directory, named `lamoda-mcp` (same platform logic as
Wildberries' `antibot.state_dir`):

- `browser-profile/` — the Chromium profile holding the anti-bot trust and the Lamoda session.
  Mode `0700`. It is the only place cookies exist. **This profile already exists**: the user passed
  Lamoda's captcha in it during recon. Nothing in this project may delete or recreate it — doing so
  costs the user another captcha.
- `login-window.pid` — timestamp marker while the unlock window is open.

### Browser sessions (`lamoda/browser.py`)

- `session()` — context manager: `launch_persistent_context(PROFILE_DIR, channel="chromium",
  headless=True, user_agent=<UA with "HeadlessChrome" replaced by "Chrome">)`, one at a time under a
  module lock, then `page.goto(ORIGIN_URL)`. Refuses while the unlock window is open.
- `off_loop()` and the `in_browser` decorator, as in Wildberries: Playwright's sync API must run off
  the MCP server's asyncio loop.
- `start_login()` — spawns `python -m lamoda.login` as a separate process and returns at once.
- Only Playwright's bundled Chromium is used, for both the sessions and the window.

### Unlock window (`lamoda/login.py`)

Launched as a separate process by the `login` tool. It starts the bundled Chromium with
`subprocess.Popen([chromium, "--user-data-dir=<profile>", "--no-first-run",
"--no-default-browser-check", "--use-mock-keychain", "--password-store=basic",
"https://www.lamoda.ru/"])` — no debugging port or pipe, no Playwright. It writes the marker file
and removes it when it is done.

The two storage flags are the ones Playwright gives the tool sessions. Chromium encrypts the
profile's cookies with a key that depends on them: without them the window used the macOS Keychain
key while the tool sessions used the fixed test key, so neither could read the other's cookies and
the sign-in never reached a tool call. With the flags both use one key. The consequence to accept:
the profile's cookies are protected by its folder permissions (`0700`), not by the Keychain.

On a new profile Lamoda shows its captcha in this window; the user solves it and may sign in. On a
trusted profile the site simply opens.

The window process learns what happens only by reading the profile's cookie store on disk (a copy
of the SQLite file; nothing is decrypted, nothing contacts the browser):

- When the sign-in cookie `authType` appears or changes, it waits three seconds and closes the
  browser: the user signed in.
- When a trust cookie (`spsc` or `spjs`) changes, the user passed the captcha; it then waits up to
  90 seconds for a sign-in and closes the browser after that.
- Otherwise it closes the browser after ten minutes, or as soon as the user quits it.

Then it turns Lamoda's sign-in cookie into a persistent one (30 days) with a direct `UPDATE` on the
cookie store, so the sign-in survives browser restarts. Chromium drops session cookies when it
exits, but their rows are still in the store right after the exit.

Found in the live run: on macOS closing the window does not quit the browser, so "the user closes
the window" cannot be the end condition by itself; and without the persistent cookie the sign-in
was lost at the next tool call.

### Transport (`lamoda/client.py`)

- `LamodaClient` opens one browser session per tool call; every request made inside
  `with client.session():` reuses the open tab.
- **Calls are serialized.** The MCP server may run several tools on separate threads at
  once; a client session is used by one thread at a time and any other call waits for it,
  because a Playwright page belongs to one thread.
- `get`/`post` run `fetch(url, {credentials: "include"})` in the tab and return `(status, text)`.
- A 403 or a body containing "Запрос отклонен" raises
  `LamodaError` telling the agent to call `login`, pass the check in the window and close it.
- Any other non-200 response raises `LamodaError` with the status and the API's message when it has one.
- Only the endpoints listed below are ever called.

### Endpoints (unofficial, used by the site's own frontend)

| Purpose | Call |
|---|---|
| Search | `GET https://www.lamoda.ru/catalogsearch/result/?q=<query>&submit=y&page=<n>&json=1` → `{payload: {products, pagination}}` (`json=1` is how the site's own "show more" loads the next page) |
| Product card | `GET /api/v1/product/get?sku=<SKU>&size_id=0&is_hybrid_supported=true` |
| Review totals | `GET /api/v1/product/reviews_info?sku=<SKU>&with_related=true` |
| Reviews | `POST /api/v1/product/reviews_v2` `{sku, limit, offset: 0, only_with_photos: false, sort: "date", sort_direction: "desc", with_related: false}` |
| Account | `GET /api/v1/customer/get` — 200 when signed in, 400 with code 20405 "Customer is not logged in" otherwise |
| Cart | `GET /api/v1/cart/get?show_loyalty_error=false&item_selection_enabled=true`; `POST /api/v1/cart/add` `{sku: <full SKU>, geo}`; `POST /api/v1/cart/remove` `{skus: [<full SKUs>], geo}` |
| Wishlist | `GET /api/v1/wishes/list` → `[SKU, …]`; `GET /api/v1/wishes/products?limit=<n>&offset=0` → `{products: [...]}`; `POST /api/v1/wishes/add` `{sku}`; `POST /api/v1/wishes/delete` `{sku}` |

`geo` is `{geoAoID, geoAoIDReg}`, taken from the profile's `gd_aoid` / `gd_aoid_reg` cookies when the
user picked a city in the window, otherwise two empty strings.

A search page lists `pagination.limit` (60) results, followed by extra entries the site appends
(recommendations, ad banners). Only entries with `type` "product" are products, and only the first
`pagination.limit` of them belong to the page; `search_products` reads further pages when `limit`
asks for more, up to three pages.

### SKUs and sizes

- A product SKU is what appears in the URL: `MP002XW0C362`. Tools accept it in any case.
- A full SKU names one size: `MP002XW0C362R380`. The cart API needs it.
- `size` is the label from the product card's `sizes[].title` (`"38"`, `"M"`, `"42/174"`), compared
  after normalising case and whitespace. When a product has several sizes in stock, `size` is
  required; when it has exactly one, it is optional.
- The wishlist is per product, so the wishlist tools take no `size`.

## Tools

Same names and defaults as `wildberries-mcp`, without `get_price_history`. Prices in rubles. `url`
is the product page.

| Tool | Returns |
|---|---|
| `search_products(query, limit=10)` | `[{sku, name, brand, price_rub, old_price_rub, rating, review_count, url}]` |
| `get_product(sku)` | `{sku, name, brand, category, description, price_rub, old_price_rub, discount_percent, rating, review_count, in_stock, sizes, url}` — `sizes` are the in-stock size labels, needed to call `add_to_cart` |
| `get_reviews(sku, limit=15)` | `{sku, rating, review_count, photo_count, question_count, fit, sample_reviews}` — `fit` is Lamoda's summary (for example "Идет размер в размер"); `sample_reviews` are `{rating, date, author, size, text}` |
| `compare_products(skus)` | `get_product` for each SKU; a failing SKU becomes `{sku, error}` |
| `login()` | `{opened, message}` — returns at once |
| `get_account_status()` | `{signed_in, cart_items}`; while the window is open `{signed_in: false, sign_in_window_open: true}` |
| `add_to_cart(sku, size=None)` | `{sku, name, size, cart_items}` |
| `get_cart()` | `{count, items: [{sku, full_sku, name, brand, size, quantity, price_rub}]}` |
| `remove_from_cart(sku, size=None)` | `{removed: [{sku, name, size}], cart_items}` — all sizes of the product, or only `size` |
| `add_to_favorites(sku)` | `{sku, in_wishlist, wishlist_count}` |
| `get_favorites()` | `{count, items: [{sku, name, brand, price_rub, url}]}` |
| `remove_from_favorites(sku)` | `{sku, in_wishlist, wishlist_count}` |

Behaviour shared with the Wildberries tools:

- Descriptions are written for the agent and say when a tool is needed (for example: call `login`
  when another tool reports that Lamoda's security check is pending).
- Errors are raised as exceptions (`LamodaError`, and `AccountError` for cart, wishlist and window
  problems) and reach the agent as tool errors.
- `add_to_favorites`, `add_to_cart` and the product tools raise `LamodaError` for an unknown SKU
  (Lamoda's answer: code 14402 "Product not found").
- `old_price_rub` is `null` unless it is above the current price; `discount_percent` is derived from it.

Differences from Wildberries, and why:

- **Every tool needs the trusted profile**, not only the account tools, because Lamoda protects
  public data as well.
- **`login` opens the window for the security check as well as for sign-in.** Its message asks the
  user to pass the check (and sign in if they want), then close the window.
- **There is no `get_price_history`.** `get_product` carries `old_price_rub` and `discount_percent`.
- **`get_reviews` has no star distribution** (Lamoda's API does not publish one); it returns review
  totals, the fit summary and sample texts instead.
- **Wishlist tools have no `size` parameter.**

## Layout

```
server.py               FastMCP("lamoda") and the twelve tools
lamoda/__init__.py      exports LamodaClient, LamodaError, AccountError
lamoda/browser.py       state folder, profile, window marker, session(), off_loop, in_browser, start_login
lamoda/login.py         the unlock window process: venv/bin/python -m lamoda.login
lamoda/client.py        transport, endpoint calls, shaping of search/card/review data
lamoda/account.py       cart, wishlist and account status
requirements.txt        mcp>=1.2.0,<2  and  playwright==1.66.0
README.md               same structure as the Wildberries README, including "How it works"
tests/                  unit tests with recorded responses as fixtures
```

Python 3.15 virtual environment, as in the Wildberries project.

## Verification

- Unit tests (stdlib `unittest`) for the pure parts, on responses recorded from the live site:
  search/card/review/cart/wishlist shaping, size matching, blocked-response detection.
  - The recordings exist now only in a temporary folder, so copying them into `tests/fixtures/` is
    the first step of the plan.
  - Fixtures are trimmed copies: a handful of items from each response, not the whole 1.4 MB page.
    Reviewer names are replaced and review texts cut to a sentence, because the repository is meant
    to be public; product data (names, brands, prices) is public catalogue data and stays as is.
- **First checkpoint, before anything is built on it:** the headless session path has only been run
  on a copy of the trusted profile. Stop the helper that holds the profile, run one real headless
  session on the profile itself (`favicon` tab → `product/get`), and expect 200.
- Each tool is then run for real against the trusted profile on this computer: search, card, reviews,
  compare, and add/get/remove for cart and wishlist on a guest session.
- **The live run happens on a signed-in account** (the user's decision): during testing the user
  opens the window with `login`, signs in to Lamoda there and closes it; search, account status,
  cart and wishlist are then exercised on that profile. Adding and removing touch only a test
  product that is not already in the user's cart or wishlist, so nothing of theirs changes.
- Unit tests use a guest profile's responses; a signed-in `customer/get` answer is only seen live.

## Risks

- The endpoints are unofficial; a change on Lamoda's side can break tools. Each source is isolated so
  it is easy to fix.
- Trust can lapse (IP change, Playwright's Chromium upgrade, Lamoda policy). Tools then fail with the
  "call login" message and the user passes the check again.
- Lamoda decides the delivery city from the network. Stock figures did not differ between cities in
  the recon; the user can pick a city in the window and the profile keeps it.

## Left to the builder

- Exact wording of docstrings and README, fixture selection, how `client.py` is split internally.
- How the window process finds the Chromium executable, provided it is the bundled one.
- Which recorded responses become fixtures.
