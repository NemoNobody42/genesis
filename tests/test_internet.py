"""Exercise public internet tools using only synthetic DNS and local responses."""

import asyncio
import gzip
import json
import unittest
from unittest.mock import patch

import httpx

import internet


class Internet(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.addresses = ["93.184.216.34"]
        self.lookups = []
        self.requests = []
        self.responses = []

        async def resolve(host, port, **kwargs):
            self.lookups.append(host)
            return [(None, None, None, None, (addr, port)) for addr in self.addresses]

        def handler(request):
            self.requests.append(request)
            return self.responses.pop(0)

        real = httpx.AsyncClient

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            self.assertNotIn("verify", kwargs)
            return real(transport=httpx.MockTransport(handler), **kwargs)

        self.enterContext(
            patch.object(asyncio.get_running_loop(), "getaddrinfo", resolve)
        )
        self.enterContext(patch.object(internet.httpx, "AsyncClient", client))

    def response(self, body=b"", mime="text/plain", status=200, **headers):
        self.responses.append(
            httpx.Response(
                status,
                stream=httpx.ByteStream(body),
                headers={"Content-Type": mime, **headers},
            )
        )

    async def test_pin_and_extract_visible_text(self):
        self.response(
            b"<title>Forecast</title><style>hidden</style><script>ignored</script>"
            b"<p>Cold &amp; dry</p><img src='https://private.test'>",
            "text/html; charset=utf-8",
        )
        page = await internet.fetch("https://Example.org/weather?a=1#today")
        self.assertIn("Forecast Cold & dry", page)
        self.assertNotIn("ignored", page)
        self.assertNotIn("hidden", page)
        self.assertIn("Source: https://example.org/weather?a=1", page)
        self.assertEqual(self.lookups, ["example.org."])
        (req,) = self.requests
        self.assertEqual(str(req.url), "https://93.184.216.34/weather?a=1")
        self.assertEqual(req.headers["Host"], "example.org")
        self.assertEqual(req.extensions["sni_hostname"], "example.org")
        self.assertNotIn("authorization", req.headers)
        self.assertNotIn("cookie", req.headers)

    async def test_invalid_and_nonpublic_addresses_never_connect(self):
        for url in (
            None,
            "file:///etc/passwd",
            "http://example.org",
            "https://example.org:8443",
            "https://key@example.org",
            "https://@example.org",
            "https://intranet",
            "https://example.org\\@localhost",
            "https://example.org/\r\nX:header",
            "https://localhost.",
            "https://site.local",
            "https://host.docker.internal",
            "https://169.254.169.254",
            "https://168.63.129.16",
            "https://127.0.0.1",
            "https://100.64.0.1",
            "https://127.1",
            "https://2130706433",
            "https://[::1]",
            "https://[::ffff:8.8.8.8]",
            "https://[fe80::1%25eth0]",
            "https://[64:ff9b::7f00:1]",
            "https://[2002:7f00:1::1]",
            "https://224.0.0.1",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                await internet.fetch(url)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.lookups, [])

    async def test_dns_private_and_mixed_results_are_rejected(self):
        for blocked in ["127.0.0.1", "192.168.0.1", "10.2.3.4", "fd00::1", "::1"]:
            self.addresses = ["93.184.216.34", blocked]
            with self.subTest(addr=blocked), self.assertRaises(ValueError):
                await internet.fetch("https://example.org/")
        self.assertFalse(self.requests)

    async def test_redirect_revalidates_and_drops_cookies(self):
        self.response(
            status=302, location="//other.test/now", **{"set-cookie": "id=123"}
        )
        self.response(b"news")
        page = await internet.fetch("https://example.org/")
        self.assertIn("https://other.test/now", page)
        self.assertEqual(self.lookups, ["example.org.", "other.test."])
        self.assertNotIn("cookie", self.requests[-1].headers)
        self.response(status=301, location="https://127.0.0.1/")
        with self.assertRaises(ValueError):
            await internet.fetch("https://example.org/")
        self.assertEqual(len(self.requests), 3)

    async def test_redirects_are_bounded(self):
        for _ in range(internet.REDIRECTS + 1):
            self.response(status=307, location="/loop")
        with self.assertRaises(ValueError):
            await internet.fetch("https://example.org/")
        self.assertEqual(len(self.requests), internet.REDIRECTS + 1)

    async def test_media_and_size_limits(self):
        self.response(b"binary", "application/octet-stream")
        self.response(b"x" * (internet.MAX_BYTES + 1))
        self.response(
            gzip.compress(b"x" * (internet.MAX_BYTES + 1)),
            **{"Content-Encoding": "gzip"},
        )
        for _ in range(3):
            with self.assertRaises(ValueError):
                await internet.fetch("https://example.org/")
        self.response(gzip.compress(b"hello"), **{"Content-Encoding": "gzip"})
        self.assertIn("hello", await internet.fetch("https://example.org/"))

    async def test_brave_search_has_scoped_key_and_fixed_destination(self):
        secret = "test-key"
        payload = {
            "web": {
                "results": [
                    {
                        "title": "Breaking <b>news</b>",
                        "description": "New &amp; old",
                        "url": "https://news.test/",
                    },
                    {"title": "private", "url": "https://[::1]/"},
                ]
            }
        }
        self.response(json.dumps(payload).encode(), "application/json")
        summary = await internet.search("news & weather", secret)
        self.assertIn("Breaking news\nhttps://news.test/\nNew & old", summary)
        self.assertNotIn(secret, summary)
        self.assertNotIn("private", summary)
        self.assertEqual(self.lookups, ["api.search.brave.com."])
        (req,) = self.requests
        self.assertEqual(req.headers["x-subscription-token"], secret)
        self.assertEqual(req.headers["host"], "api.search.brave.com")
        self.assertEqual(req.url.params["q"], "news & weather")
        self.assertEqual(req.url.path, "/res/v1/web/search")
        self.assertNotIn(secret, str(req.url))
        self.response(status=302, location="https://other.test/")
        with self.assertRaises(RuntimeError):
            await internet.search("forecast", secret)
        self.assertEqual(len(self.requests), 2)

    async def test_invalid_search_never_sent(self):
        for query, key in [
            ("hello", ""),
            ("", "key"),
            ("a" * 401, "key"),
            ("hello", "a\nb"),
        ]:
            with self.assertRaises(ValueError):
                await internet.search(query, key)
        self.assertFalse(self.requests)
