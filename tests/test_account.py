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

    def test_wish_requests_post_the_sku(self):
        instance, page, _ = client_with(*[{"status": 200, "text": "{}"}] * 2)
        instance.add_to_wishes("mp002xw0c362")
        instance.remove_from_wishes("mp002xw0c362")
        self.assertEqual(page.calls[0]["url"], client.API_URL + "wishes/add")
        self.assertEqual(page.calls[1]["url"], client.API_URL + "wishes/delete")
        self.assertEqual([json.loads(call["body"]) for call in page.calls], [{"sku": SKU}, {"sku": SKU}])

    def test_wish_error_code_raises(self):
        instance, _, _ = client_with({"status": 200, "text": '{"code": 5, "title": "Нет"}'})
        with self.assertRaisesRegex(LamodaError, "Нет"):
            instance.add_to_wishes(SKU)

    def test_rubles_parses_any_money_shape(self):
        self.assertEqual([client.rubles(value) for value in ("7 776", "0.00", 1354, "1299.99")],
                         [7776, 0, 1354, 1300])

    def test_a_zero_quantity_line_is_listed_with_a_zero_price(self):
        items = client.summarize_cart(payload("cart_get_zero_line"))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], {"sku": SKU, "full_sku": FULL, "name": "Кроссовки",
                                    "brand": "Northland", "size": "38", "quantity": 1, "price_rub": 7776})
        self.assertEqual(items[1], {"sku": SKU, "full_sku": FULL, "name": "Кроссовки",
                                    "brand": "Northland", "size": "38", "quantity": 0, "price_rub": 0})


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

    def test_removing_a_product_that_is_not_a_favorite_makes_no_wishlist_request(self):
        fake = FakeClient()
        self.assertEqual(account.remove_from_favorites(fake, SKU),
                         {"sku": SKU, "in_wishlist": False, "wishlist_count": 0})
        self.assertNotIn(("remove_from_wishes", SKU), fake.calls)

    def test_zero_lines_are_listed_but_count_no_units(self):
        fake = FakeClient(cart=payload("cart_get_zero_line"))
        with mock.patch.object(browser, "login_window_open", return_value=False):
            self.assertEqual(account.status(fake), {"signed_in": False, "cart_items": 1})
            self.assertEqual(account.get_cart(fake)["count"], 2)
            self.assertEqual(account.remove_from_cart(fake, SKU),
                             {"removed": [{"sku": SKU, "name": "Кроссовки", "size": "38"},
                                          {"sku": SKU, "name": "Кроссовки", "size": "38"}],
                              "cart_items": 0})
            self.assertEqual(fake.calls[-1], ("remove_from_cart", [FULL]))

    def test_favorites_checks_the_product_first(self):
        fake = FakeClient()
        with self.assertRaisesRegex(LamodaError, "Product not found"):
            account.add_to_favorites(fake, "MP002XW0ZZZZ")
        self.assertNotIn(("add_to_wishes", "MP002XW0ZZZZ"), fake.calls)

    def test_status(self):
        fake = FakeClient(cart=payload("cart_get_one_item"))
        with mock.patch.object(browser, "login_window_open", return_value=False):
            self.assertEqual(account.status(fake), {"signed_in": False, "cart_items": 1})
            fake.get_customer = lambda: {"id": 1}
            self.assertTrue(account.status(fake)["signed_in"])
        with mock.patch.object(browser, "login_window_open", return_value=True):
            self.assertEqual(account.status(fake), {"signed_in": False, "sign_in_window_open": True})
