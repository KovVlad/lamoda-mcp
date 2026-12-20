import unittest

from lamoda import client
from tests.helpers import fixture
from tests.test_client import client_with


class SearchTests(unittest.TestCase):
    def test_product_url_without_a_seo_tail(self):
        self.assertEqual(client.product_url("MP002XW0C362", None), "https://www.lamoda.ru/p/mp002xw0c362/")

    def test_one_page_and_item_fields(self):
        client, page, _ = client_with(fixture("search_page1"))
        items = client.search("кроссовки", limit=3)
        self.assertEqual(len(page.calls), 1)
        self.assertIn("page=1", page.calls[0]["url"])
        self.assertIn("q=%D0%BA%D1%80%D0%BE%D1%81%D1%81%D0%BE%D0%B2%D0%BA%D0%B8", page.calls[0]["url"])
        self.assertEqual(items[0], {
            "sku": "MP002XW0C362", "name": "Кроссовки Flink", "brand": "Northland", "price_rub": 7776,
            "old_price_rub": None, "rating": 4.8, "review_count": 815,
            "url": "https://www.lamoda.ru/p/mp002xw0c362/shoes-northland-krossovki/"})
        self.assertEqual((items[2]["name"], items[2]["price_rub"], items[2]["old_price_rub"]),
                         ("Кроссовки", 1693, 5299))

    def test_limit_beyond_one_page_reads_the_next_page(self):
        client, page, _ = client_with(fixture("search_page1"), fixture("search_page2"))
        items = client.search("кроссовки", limit=10)
        self.assertEqual([c["url"].split("page=")[1][:1] for c in page.calls], ["1", "2"])
        self.assertEqual(len(items), 10)
        self.assertEqual(items[6]["sku"], "RTLAFU162701")

    def test_limit_is_capped_at_three_pages(self):
        client, page, _ = client_with(*[fixture("search_page1")] * 3)
        self.assertEqual(len(client.search("кроссовки", limit=200)), 18)
        self.assertEqual(len(page.calls), 3)

    def test_nothing_requested_for_a_non_positive_limit(self):
        client, page, _ = client_with()
        self.assertEqual(client.search("кроссовки", limit=0), [])
        self.assertEqual(page.calls, [])

    def test_no_results(self):
        client, _, _ = client_with(fixture("search_empty"))
        self.assertEqual(client.search("zzqxv7439qq"), [])
