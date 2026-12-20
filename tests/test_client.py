import contextlib
import unittest
from types import SimpleNamespace

from lamoda.client import API_URL, LamodaClient
from lamoda.errors import LamodaError
from tests.helpers import fixture


class FakePage:
    """Stands in for the origin tab: each evaluate() takes the next recorded answer."""

    def __init__(self, answers):
        # Recorded fixtures wrap the body as {"status", "body"}; the transport reads {"status", "text"}.
        self.answers = [a if "text" in a else {"status": a["status"], "text": a["body"]} for a in answers]
        self.calls = []
        self.context = SimpleNamespace(cookies=lambda urls=None: [])

    def evaluate(self, script, arg):
        self.calls.append(arg)
        return self.answers.pop(0)


def client_with(*answers):
    """A client whose session yields a FakePage with the given answers. Returns (client, page, opener-call count list)."""
    page = FakePage(answers)
    opened = []
    def opener():
        opened.append(1)
        return contextlib.nullcontext(page)
    return LamodaClient(opener=opener), page, opened


class RequestTests(unittest.TestCase):
    def test_get_builds_the_url_and_parses_json(self):
        client, page, _ = client_with({"status": 200, "text": '{"total_quantity": 0}'})
        self.assertEqual(client.get("/cart/get", {"show_loyalty_error": "false"}),
                         {"total_quantity": 0})
        self.assertEqual(page.calls, [{"url": API_URL + "cart/get?show_loyalty_error=false",
                                       "method": "GET", "body": None}])

    def test_post_sends_a_json_body(self):
        client, page, _ = client_with({"status": 200, "text": "{}"})
        client.post("/cart/add", {"sku": "MP002XW0C362R380"})
        self.assertEqual(page.calls, [{"url": API_URL + "cart/add", "method": "POST",
                                       "body": '{"sku": "MP002XW0C362R380"}'}])

    def test_absolute_urls_and_cyrillic_are_encoded(self):
        client, page, _ = client_with({"status": 200, "text": "[]"})
        client.get("https://www.lamoda.ru/catalogsearch/result/", {"q": "Москва", "json": 1})
        self.assertEqual(page.calls[0]["url"],
                         "https://www.lamoda.ru/catalogsearch/result/?q=%D0%9C%D0%BE%D1%81%D0%BA%D0%B2%D0%B0&json=1")

    def test_403_is_the_blocked_message(self):
        client, _, _ = client_with({"status": fixture("blocked_403")["status"],
                                    "text": fixture("blocked_403")["body"]})
        with self.assertRaisesRegex(LamodaError, "call login"):
            client.get("/cart/get")

    def test_html_challenge_with_200_is_the_blocked_message(self):
        client, _, _ = client_with({"status": 200, "text": fixture("challenge_200")["body"]})
        with self.assertRaisesRegex(LamodaError, "call login"):
            client.get("/cart/get")

    def test_api_error_carries_code_and_message(self):
        missing = fixture("product_get_missing")
        client, _, _ = client_with({"status": missing["status"], "text": missing["body"]})
        with self.assertRaisesRegex(LamodaError, "14402.*Product not found"):
            client.get("/product/get", {"sku": "MP002XW0ZZZZ"})

    def test_unexpected_non_json_answer(self):
        client, _, _ = client_with({"status": 200, "text": "<html>maintenance</html>"})
        with self.assertRaisesRegex(LamodaError, "unexpected response"):
            client.get("/cart/get")


class SessionTests(unittest.TestCase):
    def test_one_tab_per_session_and_a_short_one_per_call(self):
        client, page, opened = client_with(*[{"status": 200, "text": "1"}] * 3)
        with client.session():
            client.get("/cart/get")
            with client.session():
                client.get("/cart/get")
        client.get("/cart/get")
        self.assertEqual(len(opened), 2)

    def test_geo_comes_from_the_profile_cookies(self):
        page = FakePage([{"status": 200, "text": "1"}])
        page.context.cookies = lambda urls=None: [{"name": "gd_aoid", "value": "7700000000000"}]
        with LamodaClient(opener=lambda: contextlib.nullcontext(page)).session() as client:
            self.assertEqual(client.geo, {"geoAoID": "7700000000000", "geoAoIDReg": ""})
