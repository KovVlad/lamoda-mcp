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
