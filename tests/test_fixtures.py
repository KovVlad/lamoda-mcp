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
