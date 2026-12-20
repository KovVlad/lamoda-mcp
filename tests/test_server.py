import asyncio
import unittest
from unittest import mock

import server
from tests.helpers import payload
from tests.test_account import FakeClient

TOOLS = ["add_to_cart", "add_to_favorites", "compare_products", "get_account_status", "get_cart",
         "get_favorites", "get_product", "get_reviews", "login", "remove_from_cart",
         "remove_from_favorites", "search_products"]


class RegistrationTests(unittest.TestCase):
    def test_twelve_tools_with_the_wildberries_names(self):
        self.assertEqual(sorted(t.name for t in asyncio.run(server.mcp.list_tools())), TOOLS)

    def test_every_tool_has_a_description(self):
        for tool in asyncio.run(server.mcp.list_tools()):
            self.assertTrue(tool.description and len(tool.description) > 20, tool.name)


class ToolTests(unittest.TestCase):
    def test_compare_keeps_one_session_and_reports_a_bad_sku(self):
        fake = FakeClient()
        fake.get_reviews_info = lambda sku: payload("reviews_info")
        with mock.patch.object(server, "client", fake):
            result = server.compare_products(["mp002xw0c362", "MP002XW0ZZZZ"])
        self.assertEqual(result[0]["sku"], "MP002XW0C362")
        self.assertEqual(result[1], {"sku": "MP002XW0ZZZZ", "error": "Lamoda API error HTTP 400: 14402: Product not found"})
        self.assertEqual(fake.sessions, 1)

    def test_reviews_tool(self):
        fake = FakeClient()
        fake.get_reviews_info = lambda sku: payload("reviews_info")
        fake.get_reviews = lambda sku, limit: payload("reviews_v2")
        with mock.patch.object(server, "client", fake):
            summary = server.get_reviews("mp002xw0c362", limit=2)
        self.assertEqual(summary["review_count"], 1079)
