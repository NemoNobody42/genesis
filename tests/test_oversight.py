"""Insights count, the log can be searched, limits hold and the owner's own steps are recorded."""

import json
import time
import unittest

import httpx
from test_boundary import CSRF, HA, KEYS, PASSWORD, ServerCase, WorkerCase, fake_http


class Console(ServerCase):
    async def post(self, path, body, status=200):
        r = await self.http.post(path, json=body, headers=CSRF)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def workers(self, **answers):
        self.seen = []

        def handler(request):
            action = request.url.path.split("/")[-1]
            self.seen.append((request.url.host, action, request.headers.get("x-genesis-shield")))
            return httpx.Response(200, json=answers.get(action, {}))

        return fake_http(self.server, handler)

    async def test_needs_a_session_and_checks_input(self):
        for path in ("/api/insights", "/api/log", "/api/safety"):
            self.assertEqual((await self.http.get(path)).status_code, 401)
        await self.login()
        for path in ("/api/insights?days=2", "/api/insights?offset=9999", "/api/log?slot=9", "/api/log?kind=x", "/api/log?limit=0"):
            self.assertEqual((await self.http.get(path)).status_code, 400, path)
        for bad in ({"level": "none"}, {"slot": "9", "limit": 5000}, {"slot": "0", "limit": 5}, {"slot": "0", "limit": "many"}):
            await self.post("/api/safety", bad, 400)

    async def test_model_calls_become_insights_with_cost(self):
        await self.login()
        o = self.server.oversight_state
        server = dict(name="Paid", model="big", price_in=2, price_out=10)
        o.call("0", server, (1_000_000, 100_000), 2000)
        o.call("0", server, None, 1000)
        o.call("1", dict(name="Local", model="small"), (10, 5), 10)
        with self.workers(insights={"tasks": 3, "tools": []}):
            for days, size in ((1, 24), (7, 7)):
                got = (await self.http.get(f"/api/insights?days={days}&offset=300")).json()
                self.assertEqual((len(got["buckets"]), len(got["series"]["0"])), (size, size))
                self.assertEqual(got["series"]["0"][-1], [1_000_000, 100_000])
        self.assertEqual((got["models"][0]["cost"], got["models"][0]["calls"], got["models"][0]["silent"]), (3, 2, 1))
        self.assertEqual((got["agents"]["0"]["tasks"], got["agents"]["1"]["input"]), (3, 10))
        o.clear("0")
        self.assertEqual(o.spent("0"), 0)

    async def test_a_limit_stops_model_calls(self):
        await self.login()
        await self.post("/api/safety", {"slot": "0", "limit": 1000})
        o = self.server.oversight_state
        o.check("0")
        o.call("0", dict(name="a", model="b"), (900, 100), 1)
        with self.assertRaises(self.server.HTTPException):
            o.check("0")
        o.check("1")
        await self.post("/api/safety", {"slot": "0", "limit": None})
        o.check("0")

    async def test_the_level_reaches_every_worker_and_survives(self):
        await self.login()
        with self.workers():
            await self.post("/api/safety", {"level": "strict"})
        self.assertEqual({(h, s) for h, _, s in self.seen}, {("bot0", "strict"), ("bot1", "strict")})
        self.assertEqual(json.loads(self.server.oversight_state.path.read_text())["level"], "strict")

    async def test_the_owners_steps_are_recorded_without_contents(self):
        await self.login("wrong-password")
        await self.login()
        with self.workers():
            await self.post("/api/1/pause", {})
            await self.post("/api/1/chat", {"text": "my secret plan"})
            await self.post("/api/0/decision", {"id": "x", "approve": True})
            rows = (await self.http.get("/api/log?kind=owner")).json()["rows"]
        self.assertEqual([(r["text"], r["slot"], r["ok"]) for r in rows], [
            ("Approved a request", "0", 1), ("Paused an agent", "1", 1), ("Signed in", "", 1), ("Someone entered a wrong password", "", 0)])
        for private in (PASSWORD, "secret plan", "wrong-password"):
            self.assertNotIn(private, json.dumps(rows))

    async def test_pages_of_the_log_lose_nothing(self):
        await self.login()
        lines = {"0": [dict(t=t, text=f"a{t}", kind="", ok=1, ms=0) for t in (9, 8, 8, 7, 5)], "1": [dict(t=t, text=f"b{t}", kind="", ok=1, ms=0) for t in (8, 6)]}

        def handler(request):
            want = json.loads(request.content)
            rows = [r for r in lines[request.url.host[3:]] if r["t"] < want["before"]]
            return httpx.Response(200, json=rows[: want["limit"] + 1])

        seen, before = [], 0
        with fake_http(self.server, handler):
            while before is not None:
                page = (await self.http.get(f"/api/log?limit=2&kind=tool&before={before}")).json()
                seen += [r["text"] for r in page["rows"]]
                before = page["more"]
        self.assertEqual(sorted(seen), sorted(r["text"] for rows in lines.values() for r in rows))

    async def test_browser_rules_and_caching(self):
        page = await self.http.get("/")
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertIn("object-src 'none'", page.headers["content-security-policy"])
        script = await self.http.get("/static/ui.js")
        self.assertEqual(script.headers["cache-control"], "no-cache")
        again = await self.http.get("/static/ui.js", headers={"if-none-match": script.headers["etag"]})
        self.assertEqual(again.status_code, 304)
        refused = await self.http.get("/api/bots")
        self.assertEqual((refused.status_code, refused.headers["x-content-type-options"], refused.headers["cache-control"]), (401, "nosniff", "no-store"))


class InWorker(WorkerCase):
    async def test_counts_and_search(self):
        await self.run_action("save", self.config())
        with self.model(self.tool_call("handbook", {"topic": "updates"}), self.tool_call("nope"), {"role": "assistant", "content": "ok"}):
            await self.worker.run("Hi", None)
        got = (await self.run_action("insights", {"since": int(time.time()) - 60})).json()
        self.assertEqual((got["uses"], got["failed"], got["tasks"], got["unfinished"]), (2, 1, 1, 0))
        rows = (await self.run_action("log", {"kind": "tool", "q": "Did not"})).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual((await self.run_action("log", {"q": "100%"})).json(), [])


if __name__ == "__main__":
    unittest.main()
