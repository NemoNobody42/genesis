"""Independent review of endpoint settings, priority and failover (task 005).

Everything runs against mocks or a loopback server. No provider is contacted.
"""

import asyncio
import contextlib
import json
import pathlib
import re
import socket
import sys
import tempfile
import time
import unittest
from unittest import mock

import httpx
import uvicorn
from fastapi import HTTPException

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import context
import routing
from test_boundary import CSRF, KEYS, PASSWORD, RealClient, client, load

ROUTE_KEYS = {"0": "fake-route-zero", "1": "fake-route-one"}
CHAT = {"model": "genesis", "messages": [{"role": "user", "content": "hi"}]}
IMAGE = {
    "messages": [
        {
            "role": "user",
            "content": [{"type": "image_url", "image_url": {"url": "data:,x"}}],
        }
    ]
}


def endpoint(name, **changes):
    return {
        "id": name,
        "name": name,
        "url": f"http://{name}.test/v1",
        "model": name + "-model",
        "token": name + "-secret",
        "files": True,
        "enabled": True,
        **changes,
    }


def reply(name):
    return httpx.Response(200, json={"choices": [{"message": {"content": name}}]})


class RoutingCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        quick = mock.patch.object(routing, "PAUSES", (0, 0.01))
        quick.start()
        self.addCleanup(quick.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = pathlib.Path(temp.name, "state", "endpoints.json")
        self.server = load(
            "server",
            temp.name,
            {
                "KEYS": json.dumps(KEYS),
                "ROUTE_KEYS": json.dumps(ROUTE_KEYS),
                "INITIAL_PASSWORD": PASSWORD,
                "MODEL_URL": "http://initial.test/v1",
                "MODEL": "initial-model",
            },
        )
        self.addCleanup(self.server.comms_state.db.close)
        self.addCleanup(self.server.oversight_state.db.close)
        self.router = self.server.router
        self.router.data = {
            "endpoints": [endpoint("alpha"), endpoint("beta")],
            "bindings": {},
        }
        self.server.sessions["owner"] = time.time() + 600
        self.seen = []
        self.answers = {}
        patcher = mock.patch.object(
            routing.httpx,
            "AsyncClient",
            lambda **kw: RealClient(transport=httpx.MockTransport(self.provider), **kw),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    async def asyncSetUp(self):
        self.http = client(self.server.app)
        self.addAsyncCleanup(self.http.aclose)

    def provider(self, request):
        """Answer as the host's configured response, exception or callable."""
        self.seen.append(request)
        name = request.url.host.removesuffix(".test")
        answer = self.answers.get(name) or reply(name)
        if isinstance(answer, Exception):
            raise answer
        return answer(request) if callable(answer) else answer

    @property
    def hosts(self):
        return [r.url.host.removesuffix(".test") for r in self.seen]

    async def chat(self, slot="0", body=CHAT, **headers):
        return await self.http.post(
            f"/inference/{slot}/v1/chat/completions",
            json=body,
            headers={"authorization": "Bearer " + ROUTE_KEYS[slot], **headers},
        )

    async def models(self):
        return await self.http.get(
            "/inference/0/v1/models",
            headers={"authorization": "Bearer " + ROUTE_KEYS["0"]},
        )

    async def settings(self, **body):
        return await self.http.post(
            "/api/endpoints",
            json=body,
            headers={**CSRF, "cookie": "genesis=owner"},
        )


class Access(RoutingCase):
    async def test_settings_require_a_session(self):
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                r = await self.http.request(
                    method, "/api/endpoints", json={"action": "check"}, headers=CSRF
                )
                self.assertEqual(r.status_code, 401)
        self.assertEqual(self.seen, [])

    async def test_inference_requires_that_slots_own_key(self):
        for value in (
            None,
            "Bearer ",
            "Bearer wrong",
            "Bearer " + KEYS["0"],
            "Bearer " + ROUTE_KEYS["1"],
        ):
            with self.subTest(value=value):
                r = await self.http.post(
                    "/inference/0/v1/chat/completions",
                    json=CHAT,
                    headers={"authorization": value} if value else {},
                )
                self.assertEqual(r.status_code, 401)
        owner = await self.http.get(
            "/inference/0/v1/models", headers={"cookie": "genesis=owner"}
        )
        self.assertEqual(owner.status_code, 401)
        self.assertEqual(self.seen, [])

    async def test_provider_keys_never_reach_browser_or_worker(self):
        views = [
            await self.http.get("/api/endpoints", headers={"cookie": "genesis=owner"}),
            await self.settings(action="check"),
            await self.settings(action="toggle", id="alpha"),
            await self.chat(),
        ]
        for r in views:
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("-secret", r.text + str(r.headers))
        self.assertTrue(views[0].json()["endpoints"][0]["has_key"])

    async def test_only_the_chosen_providers_key_is_sent(self):
        self.answers["alpha"] = httpx.Response(503)
        await self.chat()
        self.assertEqual(
            [(r.url.host, r.headers["authorization"]) for r in self.seen],
            [
                ("alpha.test", "Bearer alpha-secret"),
                ("beta.test", "Bearer beta-secret"),
            ],
        )

    async def test_provider_error_text_is_not_relayed(self):
        self.answers["alpha"] = httpx.Response(400, text="echo alpha-secret")
        r = await self.chat()
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("alpha-secret", r.text)


class SavedKeys(RoutingCase):
    def form(self, **changes):
        return {
            "id": "alpha",
            "name": "alpha",
            "url": "http://alpha.test/v1",
            "model": "m",
            "files": True,
            **changes,
        }

    async def test_saved_key_is_not_sent_to_a_changed_url(self):
        for action in ("test", "save"):
            with self.subTest(action=action):
                r = await self.settings(
                    action=action, **self.form(url="http://evil.test/v1")
                )
                self.assertEqual(r.status_code, 400)
        self.assertEqual(self.seen, [])

    async def test_blank_key_keeps_it_and_clear_removes_it(self):
        await self.settings(action="save", **self.form())
        self.assertEqual(self.router.find("alpha")["token"], "alpha-secret")
        await self.settings(action="save", **self.form(clear_key=True))
        self.assertEqual(self.router.find("alpha")["token"], "")

    async def test_header_injection_in_key_is_rejected(self):
        for token in ("a\r\nx: y", "a b", "clé"):
            with self.subTest(token=token):
                r = await self.settings(action="save", **self.form(token=token))
                self.assertEqual(r.status_code, 400)

    async def test_name_with_a_line_break_is_rejected(self):
        # The name is copied into the X-Genesis-Endpoint response header.
        r = await self.settings(action="save", **self.form(name="a\nx: y"))
        self.assertEqual(r.status_code, 400)

    async def test_settings_survive_restart_in_order(self):
        await self.settings(action="up", id="beta")
        await self.settings(action="bind", slot="1", endpoint="alpha")
        again = routing.Router(self.path, KEYS)
        self.assertEqual([e["id"] for e in again.data["endpoints"]], ["beta", "alpha"])
        self.assertEqual(again.data["bindings"], {"1": "alpha"})


class Urls(RoutingCase):
    def test_normalisation(self):
        for given, wanted in (
            ("http://localhost:11434", "http://host.docker.internal:11434/v1"),
            ("http://127.0.0.1:1234/v1/", "http://host.docker.internal:1234/v1"),
            ("http://[::1]:8080", "http://host.docker.internal:8080/v1"),
            ("https://api.example.test", "https://api.example.test/v1"),
            ("https://api.example.test/v1beta/openai",) * 2,
        ):
            with self.subTest(given=given):
                self.assertEqual(routing.base_url(given), wanted)

    def test_unsafe_addresses_are_rejected(self):
        for value in (
            "",
            "file:///etc/passwd",
            "http://user:pw@host/v1",
            "http://host/v1?key=x",
            "http://host/v1#x",
            "http://host:99999/v1",
            "http://[bad/v1",
            "http://console:8000/v1",
            "http://GRAPH:6379/v1",
            "http://169.254.169.254/v1",
            "http://host/v1/chat/completions",
        ):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                routing.base_url(value)

    def test_other_spellings_of_blocked_addresses_are_rejected(self):
        for value in (
            "http://console.:8000/v1",
            "http://127.0.0.2:8000/v1",
            "http://2130706433:8000/v1",
            "http://2852039166/v1",
            "http://[::ffff:169.254.169.254]/v1",
        ):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                routing.base_url(value)

    async def test_address_httpx_cannot_use_is_rejected_cleanly(self):
        r = await self.settings(
            action="save", name="bad", model="m", url="http://bad\x7fhost/v1"
        )
        self.assertEqual(r.status_code, 400)

    async def test_one_unusable_address_does_not_break_the_rest(self):
        self.router.data["endpoints"].insert(
            0, endpoint("bad", url="http://xn--\u00e9.test/v1")
        )
        with self.subTest("health check"):
            self.assertEqual((await self.settings(action="check")).status_code, 200)
        with self.subTest("chat"):
            self.assertEqual((await self.chat()).status_code, 200)


class Priority(RoutingCase):
    async def test_first_endpoint_is_used_with_its_own_model(self):
        r = await self.chat()
        self.assertEqual(r.json()["choices"][0]["message"]["content"], "alpha")
        self.assertEqual(json.loads(self.seen[0].content)["model"], "alpha-model")
        self.assertEqual(self.router.last["0"]["id"], "alpha")

    async def test_reordering_changes_the_choice(self):
        await self.settings(action="down", id="alpha")
        await self.chat()
        self.assertEqual(self.hosts, ["beta"])

    async def test_moving_past_either_end_is_harmless(self):
        await self.settings(action="up", id="alpha")
        r = await self.settings(action="down", id="beta")
        self.assertEqual([e["id"] for e in r.json()["endpoints"]], ["alpha", "beta"])

    async def test_failover_then_cooldown_then_recovery(self):
        for failure in (httpx.Response(503), httpx.ConnectError("down")):
            with self.subTest(failure=failure):
                self.seen.clear()
                self.router.cooldown.clear()
                self.answers["alpha"] = failure
                await self.chat()
                await self.chat()
                self.assertEqual(self.hosts, ["alpha", "beta", "beta"])
                self.answers.clear()
                self.router.cooldown["alpha"] = 0
                await self.chat()
                self.assertEqual(self.hosts[-1], "alpha")

    async def test_all_down_is_503_and_still_retried(self):
        self.answers = {n: httpx.ConnectError("down") for n in ("alpha", "beta")}
        self.assertEqual((await self.chat()).status_code, 503)
        self.answers.clear()
        self.assertEqual((await self.chat()).status_code, 200)

    async def test_disabled_endpoint_is_skipped(self):
        await self.settings(action="toggle", id="alpha")
        await self.chat()
        self.assertEqual(self.hosts, ["beta"])

    async def test_pin_applies_to_one_slot_and_never_falls_back(self):
        await self.settings(action="bind", slot="0", endpoint="beta")
        self.answers["beta"] = httpx.Response(503)
        self.assertEqual((await self.chat("0")).status_code, 503)  # asked again, because it was only busy
        self.assertEqual((await self.chat("1")).status_code, 200)
        self.assertEqual(self.hosts, ["beta", "beta", "alpha"])

    async def test_pinned_endpoint_cannot_be_deleted(self):
        await self.settings(action="bind", slot="0", endpoint="beta")
        r = await self.settings(action="delete", id="beta")
        self.assertEqual(r.status_code, 409)

    async def test_files_only_go_to_endpoints_that_accept_them(self):
        self.router.find("alpha")["files"] = False
        await self.chat(body=IMAGE)
        await self.chat(**{"x-genesis-files": "1"})
        self.assertEqual(self.hosts, ["beta", "beta"])
        self.router.find("beta")["files"] = False
        self.assertEqual((await self.chat(body=IMAGE)).status_code, 503)

    async def test_bad_request_is_not_repeated_elsewhere(self):
        self.answers["alpha"] = httpx.Response(400)
        self.assertEqual((await self.chat()).status_code, 400)
        self.assertEqual(self.hosts, ["alpha"])

    async def test_misconfigured_endpoint_fails_over(self):
        # A revoked key or a removed model is specific to one provider.
        for status in (401, 403, 404):
            with self.subTest(status=status):
                self.seen.clear()
                self.answers["alpha"] = httpx.Response(status)
                self.assertEqual((await self.chat()).status_code, 200)
                self.assertEqual(self.hosts, ["alpha", "beta"])

    async def test_hung_endpoint_fails_over_before_the_worker_gives_up(self):
        worker = context.PATIENCE
        used = []

        def hang(request):
            used.append(request.extensions["timeout"]["read"])
            raise httpx.ReadTimeout("hung")

        self.answers["alpha"] = hang
        self.assertEqual((await self.chat()).status_code, 200)
        self.assertLess(used[0], worker)

    async def test_three_hung_endpoints_fit_inside_the_worker_timeout(self):
        worker = context.PATIENCE
        self.router.data["endpoints"].append(endpoint("gamma"))
        used = []

        def hang(request):
            used.append(request.extensions["timeout"]["read"])
            raise httpx.ReadTimeout("hung")

        self.answers = {n: hang for n in ("alpha", "beta", "gamma")}
        self.assertEqual((await self.chat()).status_code, 503)
        self.assertEqual(len(used), 3)
        self.assertLess(sum(used), worker)

    async def test_a_busy_server_gets_another_chance(self):
        del self.router.data["endpoints"][1:]
        calls = []

        def busy(request):
            calls.append(1)
            return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"choices": []})

        self.answers["alpha"] = busy
        with mock.patch.object(routing, "PAUSES", (0, 0, 0, 0)):
            self.assertEqual((await self.chat()).status_code, 200)
        self.assertEqual(3, len(calls))

    async def test_an_answer_nobody_waits_for_is_dropped(self):
        ended = asyncio.Event()

        async def slow(*_):
            try:
                await asyncio.sleep(60)
            finally:
                ended.set()

        gone = mock.Mock(body=mock.AsyncMock(), receive=mock.AsyncMock(return_value={"type": "http.disconnect"}))
        with mock.patch.object(self.router, "_relay", slow), self.assertRaises(HTTPException):
            await self.router.relay("0", gone, "chat/completions")
        await asyncio.wait_for(ended.wait(), 2)

    async def test_everyone_waits_longer_than_who_they_wait_for(self):
        import openclaw_setup
        config = json.dumps(openclaw_setup.service("console", "x" * 40, "http://console:8000/v1", "m", ""))
        waits = int(re.search(r'timeoutSeconds\D+(\d+)', config)[1])
        self.assertLess(context.ANSWER, context.PATIENCE)
        self.assertLess(context.PATIENCE, waits)
        self.assertLess(waits, context.TASK)

    async def test_worker_is_told_which_endpoint_answered(self):
        # worker.py logs this header when it is present.
        self.assertIn("x-genesis-endpoint", (await self.chat()).headers)


class Responses(RoutingCase):
    async def test_models_are_presented_under_the_stable_alias(self):
        self.answers["alpha"] = httpx.Response(
            200, json={"data": [{"id": "alpha-model", "meta": {"n_ctx": 65536}}]}
        )
        data = (await self.models()).json()["data"]
        self.assertEqual([m["id"] for m in data], ["genesis"])
        self.assertEqual(data[0]["meta"], {"n_ctx": 65536})

    async def test_invalid_model_list_is_not_a_server_error(self):
        for body in ("<html>", "{}", "[]", '{"data":[{}]}'):
            with self.subTest(body=body):
                self.answers["alpha"] = httpx.Response(200, text=body)
                self.assertNotEqual((await self.models()).status_code, 500)

    async def test_invalid_request_body_is_not_a_server_error(self):
        for body in ("nope", "[]", '{"messages":null}'):
            with self.subTest(body=body):
                r = await self.http.post(
                    "/inference/0/v1/chat/completions",
                    content=body,
                    headers={"authorization": "Bearer " + ROUTE_KEYS["0"]},
                )
                self.assertLess(r.status_code, 500)

    async def test_non_ascii_authorization_is_rejected_cleanly(self):
        r = await self.http.get(
            "/inference/0/v1/models", headers={"authorization": b"Bearer \xe9"}
        )
        self.assertEqual(r.status_code, 401)

    async def test_stream_is_passed_through(self):
        self.answers["alpha"] = httpx.Response(200, text="data: 1\n\ndata: [DONE]\n\n")
        r = await self.chat(body={**CHAT, "stream": True})
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(r.text, "data: 1\n\ndata: [DONE]\n\n")

    async def test_chunked_body_still_has_a_size_limit(self):
        async def body():
            for _ in range(41):
                yield b" " * 1_000_000

        r = await self.http.post(
            "/inference/0/v1/chat/completions",
            content=body(),
            headers={"authorization": "Bearer " + ROUTE_KEYS["0"]},
        )
        self.assertEqual(r.status_code, 413)


class Installation(unittest.TestCase):
    def test_changed_env_reaches_an_unedited_default(self):
        """GUIDE: edit .env, then rerun ./install.sh."""
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "endpoints.json")
            with mock.patch.dict(routing.os.environ, {"MODEL_URL": "http://old.test/v1"}):
                first = routing.Router(path, KEYS)
                first.bind("0", "default")  # any unrelated setting saves the file
            with mock.patch.dict(routing.os.environ, {"MODEL_URL": "http://new.test/v1"}):
                second = routing.Router(path, KEYS)
            self.assertEqual(second.find("default")["url"], "http://new.test/v1")


class Cancellation(unittest.IsolatedAsyncioTestCase):
    """Uses two loopback servers, because ASGITransport cannot disconnect."""

    @contextlib.asynccontextmanager
    async def serve(self, app):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off"))
            task = asyncio.create_task(server.serve([s]))
            while not server.started:
                await asyncio.sleep(0.01)
            try:
                yield "http://127.0.0.1:%d" % s.getsockname()[1]
            finally:
                server.force_exit = server.should_exit = True
                await task

    async def test_pausing_an_agent_stops_the_provider_request(self):
        started, stopped, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def provider(scope, receive, send):
            while (await receive()).get("more_body"):
                pass
            started.set()
            gone = asyncio.create_task(receive())  # resolves on disconnect
            await asyncio.wait(
                [gone, asyncio.create_task(release.wait())],
                return_when=asyncio.FIRST_COMPLETED,
            )
            if gone.done():
                stopped.set()
                return
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        with tempfile.TemporaryDirectory() as folder:
            module = load(
                "server",
                folder,
                {
                    "KEYS": json.dumps(KEYS),
                    "ROUTE_KEYS": json.dumps(ROUTE_KEYS),
                    "INITIAL_PASSWORD": PASSWORD,
                },
            )
            self.addCleanup(module.comms_state.db.close)
            self.addCleanup(module.oversight_state.db.close)
            async with contextlib.AsyncExitStack() as stack:
                stack.callback(module.comms_state.db.close)
                stack.callback(module.oversight_state.db.close)
                upstream = await stack.enter_async_context(self.serve(provider))
                console = await stack.enter_async_context(self.serve(module.app))
                module.router.data = {
                    "endpoints": [endpoint("alpha", url=upstream + "/v1")],
                    "bindings": {},
                }
                async with RealClient(trust_env=False) as http:
                    call = asyncio.create_task(
                        http.post(
                            console + "/inference/0/v1/chat/completions",
                            json=CHAT,
                            headers={"authorization": "Bearer " + ROUTE_KEYS["0"]},
                        )
                    )
                    await asyncio.wait_for(started.wait(), 5)
                    call.cancel()  # what worker.py does on pause
                    with contextlib.suppress(asyncio.CancelledError):
                        await call
                try:
                    await asyncio.wait_for(stopped.wait(), 3)
                    cancelled = True
                except TimeoutError:
                    cancelled = False
                release.set()
                await asyncio.sleep(0.1)
        self.assertTrue(cancelled, "provider kept working after the caller left")


if __name__ == "__main__":
    unittest.main()

