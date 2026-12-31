"""Regression checks from the independent connector and isolation reviews."""


import json
import pathlib
import socket
import sys
import threading
import time
import unittest

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import integrations  # noqa: E402

TOKEN = "fake-token-for-tests"


class Server:
    """Run an ASGI app on an ephemeral loopback port."""

    def __init__(self, app):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.url = "http://127.0.0.1:%d" % self.sock.getsockname()[1]
        self.server = uvicorn.Server(
            uvicorn.Config(app, log_level="critical", timeout_graceful_shutdown=1)
        )
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True
        )

    def __enter__(self):
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started:
            if time.time() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.02)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(10)
        self.sock.close()


def recorder(seen, status=200, payload=None, redirect=None):
    """Plain HTTP app recording (method, path, authorization, body)."""

    async def handle(request):
        seen.append(
            (
                request.method,
                request.url.path,
                request.headers.get("authorization"),
                (await request.body()).decode(),
            )
        )
        if redirect:
            return RedirectResponse(redirect, 302)
        return JSONResponse({"state": "on"} if payload is None else payload, status)

    return Starlette(routes=[Route("/{path:path}", handle, methods=["GET", "POST"])])


def paged_mcp(seen):
    """Minimal JSON-response MCP server whose tool list spans two pages."""

    def listed(name):
        return {"name": name, "inputSchema": {"type": "object"}}

    async def handle(request):
        if request.method != "POST":
            return Response(status_code=405)
        msg = await request.json()
        seen.append((msg["method"], request.headers.get("authorization")))
        if "id" not in msg:
            return Response(status_code=202)
        params = msg.get("params") or {}
        if msg["method"] == "initialize":
            result = {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "paged", "version": "1"},
            }
        elif msg["method"] == "tools/list":
            result = (
                {"tools": [listed("second")]}
                if params.get("cursor")
                else {"tools": [listed("first")], "nextCursor": "p2"}
            )
        else:
            result = {"content": [{"type": "text", "text": "x" * 20000}]}
        return JSONResponse({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    return Starlette(routes=[Route("/mcp", handle, methods=["GET", "POST", "DELETE"])])


def fast_mcp(calls, **options):
    server = FastMCP("fixture", **options)

    @server.tool()
    def echo(text: str) -> str:
        """Echo text"""
        calls.append("echo")
        return text

    @server.tool()
    def danger() -> str:
        """Must never run"""
        calls.append("danger")
        return "ran"

    return server.streamable_http_app()


def conn(kind, url, **extra):
    return {
        "kind": kind,
        "url": url,
        "allow": [],
        "token": TOKEN,
        "method": "GET",
        "description": "fixture",
        **extra,
    }


def flatten(error):
    if isinstance(error, BaseExceptionGroup):
        return [leaf for sub in error.exceptions for leaf in flatten(sub)]
    return [error]


async def failure(*args):
    try:
        await integrations.call(*args)
    except Exception as error:
        return error
    raise AssertionError("call unexpectedly succeeded")


class Validation(unittest.TestCase):
    def test_rejects_unsafe_urls(self):
        for url in (
            "file:///etc/passwd",
            "ftp://host/",
            "http://",
            "http://user:pw@host/",
            "http://:pw@host/",
            "http://@host/",
            "http://host/#fragment",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                integrations.validate(conn("api", url))

    def test_rejects_unknown_kind_and_method(self):
        with self.assertRaises(ValueError):
            integrations.validate(conn("shell", "http://host/"))
        with self.assertRaises(ValueError):
            integrations.validate(conn("api", "http://host/", method="DELETE"))

    def test_rejects_malformed_entities(self):
        for entity in (
            "light",
            "light.a/../../config",
            "light.a?x=1",
            "LIGHT.A",
            "light.a\n",
            "light.*",
        ):
            with self.subTest(entity=entity), self.assertRaises(ValueError):
                integrations.validate(conn("ha", "http://host", allow=[entity]))

    def test_mcp_allowlist_must_be_a_list(self):
        # A str makes `name in allow` a substring test: 'get' is allowed by 'get_state'.
        with self.assertRaises(ValueError):
            integrations.validate(conn("mcp", "http://host/mcp", allow="get_state"))


class HomeAssistant(unittest.IsolatedAsyncioTestCase):
    async def test_state_read_uses_token_and_exact_path(self):
        seen = []
        with Server(recorder(seen)) as s:
            await integrations.call(
                conn("ha", s.url + "/", allow=["light.desk"]),
                "home",
                {"entity": "light.desk", "action": "state"},
            )
        self.assertEqual(
            seen, [("GET", "/api/states/light.desk", "Bearer " + TOKEN, "")]
        )

    async def test_approved_write(self):
        seen = []
        with Server(recorder(seen)) as s:
            await integrations.call(
                conn("ha", s.url, allow=["light.desk"], write=True),
                "home",
                {"entity": "light.desk", "action": "turn_on"},
            )
        self.assertEqual(seen[0][:2], ("POST", "/api/services/light/turn_on"))
        self.assertEqual(json.loads(seen[0][3]), {"entity_id": "light.desk"})

    async def test_denials_send_nothing(self):
        seen = []
        with Server(recorder(seen)) as s:
            read = conn("ha", s.url, allow=["light.desk", "lock.front"])
            write = dict(read, write=True)
            for c, name, entity, action in (
                (read, "home", "light.other", "state"),
                (read, "home", "light.desk", "turn_on"),
                (write, "home", "lock.front", "turn_off"),
                (write, "home", "light.desk", "toggle"),
                (write, "request", "light.desk", "state"),
            ):
                with (
                    self.subTest(name=name, entity=entity, action=action),
                    self.assertRaises(PermissionError),
                ):
                    await integrations.call(
                        c, name, {"entity": entity, "action": action}
                    )
        self.assertEqual(seen, [])

    async def test_camera_access_token_is_not_returned_to_model(self):
        # Home Assistant camera state attributes include a usable access_token.
        body = {"state": "idle", "attributes": {"access_token": "fake-camera-token"}}
        with Server(recorder([], payload=body)) as s:
            out = await integrations.call(
                conn("ha", s.url, allow=["camera.yard"]),
                "home",
                {"entity": "camera.yard", "action": "state"},
            )
        self.assertNotIn("fake-camera-token", out)


class Api(unittest.IsolatedAsyncioTestCase):
    async def test_redirect_is_not_followed(self):
        seen, stolen = [], []
        with (
            Server(recorder(stolen)) as other,
            Server(recorder(seen, redirect=other.url + "/x")) as s,
        ):
            await failure(conn("api", s.url + "/a"), "request", {})
        self.assertEqual((len(seen), stolen), (1, []))

    async def test_model_cannot_override_destination(self):
        seen = []
        with Server(recorder(seen)) as s:
            await integrations.call(
                conn("api", s.url + "/fixed", method="POST"),
                "request",
                {"body": {"a": 1}, "url": "http://127.0.0.1:1/", "method": "GET"},
            )
        self.assertEqual(seen[0][:2], ("POST", "/fixed"))
        self.assertEqual(json.loads(seen[0][3]), {"a": 1})

    async def test_http_error_does_not_expose_query_key(self):
        with Server(recorder([], status=500)) as s:
            error = await failure(
                conn("api", s.url + "/a?key=fake-query-key"), "request", {}
            )
        self.assertNotIn("fake-query-key", str(error))

    async def test_malformed_token_error_does_not_expose_token(self):
        # Typical cause: a secret file read without strip().
        with Server(recorder([])) as s:
            error = await failure(
                conn("api", s.url + "/a", token=TOKEN + "\n"), "request", {}
            )
        self.assertNotIn(TOKEN, str(error))


class Mcp(unittest.IsolatedAsyncioTestCase):
    async def check_transport(self, **options):
        calls = []
        with Server(fast_mcp(calls, **options)) as s:
            c = conn("mcp", s.url + "/mcp", allow=["echo"])
            tools = await integrations.call(c)
            self.assertEqual([t["function"]["name"] for t in tools], ["echo"])
            self.assertIn("text", tools[0]["function"]["parameters"]["properties"])
            self.assertEqual(await integrations.call(c, "echo", {"text": "hello"}), "hello")
            error = await failure(c, "danger", {})
            self.assertTrue(
                any(isinstance(e, PermissionError) for e in flatten(error)), repr(error)
            )
        self.assertEqual(calls, ["echo"])

    async def test_stateful_sse_responses(self):
        await self.check_transport()

    async def test_stateless_json_responses(self):
        await self.check_transport(stateless_http=True, json_response=True)

    async def test_token_is_sent_to_mcp_server(self):
        seen = []
        with Server(paged_mcp(seen)) as s:
            await integrations.call(conn("mcp", s.url + "/mcp", allow=["first"]))
        self.assertEqual({auth for _, auth in seen}, {"Bearer " + TOKEN})

    async def test_denied_tool_raises_plain_permission_error(self):
        # The SDK task group wraps it, so `except PermissionError` does not match.
        with Server(paged_mcp([])) as s:
            error = await failure(
                conn("mcp", s.url + "/mcp", allow=["first"]), "other", {}
            )
        self.assertIsInstance(error, PermissionError)

    async def test_denied_tool_makes_no_request(self):
        seen = []
        with Server(paged_mcp(seen)) as s:
            await failure(conn("mcp", s.url + "/mcp", allow=["first"]), "other", {})
        self.assertEqual(seen, [])

    async def test_tools_on_later_pages_are_found(self):
        with Server(paged_mcp([])) as s:
            tools = await integrations.call(
                conn("mcp", s.url + "/mcp", allow=["first", "second"])
            )
        self.assertEqual([t["function"]["name"] for t in tools], ["first", "second"])

    async def test_tool_list_is_remembered_for_the_same_connection_only(self):
        seen = []
        with Server(paged_mcp(seen)) as s:
            c = conn("mcp", s.url + "/mcp", allow=["first"])
            (await integrations.call(c))[0]["function"]["name"] = "changed by the caller"
            asked = len(seen)
            self.assertEqual((await integrations.call(c))[0]["function"]["name"], "first")
            self.assertEqual(len(seen), asked)
            await integrations.call({**c, "allow": ["second"]})
            self.assertGreater(len(seen), asked)

    async def test_large_result_is_shortened(self):
        with Server(paged_mcp([])) as s:
            out = await integrations.call(
                conn("mcp", s.url + "/mcp", allow=["first"]), "first", {}
            )
        self.assertLess(len(out), integrations.MOST + 200)
        self.assertIn("left out", out)


if __name__ == "__main__":
    unittest.main()
