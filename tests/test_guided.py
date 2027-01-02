"""Guided setup: the overseer drafts, the owner confirms, and Resonance creates in recorded steps."""

import asyncio
import json
import time
import unittest

import httpx

from unittest.mock import AsyncMock

from test_boundary import CSRF, KEYS, ServerCase, WorkerCase, fake_http

import engines
import native_tools

FULL = dict(
    role=dict(name="Scout", title="Lookout", instructions="Watch the lamp"),
    personality=dict(persona="", voice=""),
    engine=dict(engine="genesis", endpoint=""),
    internet=dict(fetch=True, search=False),
    tools=dict(tools=["remember"]),
    connections=dict(connections=[]),
    contacts=dict(contacts=[]),
    schedule=dict(interval=0, task="", timezone="UTC"),
)


class Guided(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.root = self.server.password.parent
        lead = dict(name="Lead", active=True, busy=False, engine="genesis", gateway="")
        self.bots = {s: dict(lead) if s == "0" else dict(name=None, active=False, busy=False, engine="genesis", gateway="") for s in KEYS}
        self.calls, self.broken = [], {}
        self.seen, self.fails = None, []
        fake = fake_http(self.server, self.worker)
        fake.start() if hasattr(fake, "start") else fake.__enter__()
        self.addCleanup(fake.stop if hasattr(fake, "stop") else lambda: fake.__exit__(None, None, None))
        self.guided = self.server.guided_state
        self.guided.pause = 0.01
        self.server.team_state.store("0")
        await self.login()

    def worker(self, request):
        slot, action = request.url.host.removeprefix("bot"), request.url.path.split("/")[-1]
        body, bot = json.loads(request.content or b"{}"), self.bots[slot]
        if action in self.broken:
            return httpx.Response(409, json={"detail": self.broken[action]})
        if action == "status":
            return httpx.Response(200, json=bot)
        self.calls.append((slot, action, body))
        if action == "save":
            bot.update(name=body["name"], active=True)
        if action == "pending":
            return httpx.Response(200, json=dict(draft=dict(id="d1"), requests=[]))
        if action in ("pause", "resume"):
            bot["active"] = action == "resume"
        if action == "engine":
            bot["want"] = body["engine"]
        if action == "own-tools":
            return httpx.Response(200, json=dict(engine="genesis", tools={}) if bot["engine"] == "genesis" else {})
        if action == "web-settings":
            return httpx.Response(200, json=dict(fetch=body.get("fetch", False), search=False, has_key=False))
        if action == "connections" and "items" not in body:
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=True)

    async def post(self, code=200, **body):
        r = await self.http.post("/api/guided", json=body, headers=CSRF)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    async def confirm(self, key, **changes):
        for page, values in {**FULL, **changes}.items():
            await self.post(action="confirm", id=key, page=page, values=values)

    async def finish(self):
        while self.guided.jobs:
            await asyncio.wait_for(asyncio.gather(*self.guided.jobs.values()), 10)
        return self.guided.items[-1]

    async def test_needs_a_session(self):
        self.http.cookies.clear()
        self.assertEqual((await self.http.get("/api/guided")).status_code, 401)
        self.assertEqual((await self.http.post("/api/guided", json={"action": "start"}, headers=CSRF)).status_code, 401)

    async def test_pages_are_confirmed_in_order(self):
        key = (await self.post(action="start"))["id"]
        await self.post(409, action="confirm", id=key, page="engine", values=FULL["engine"])
        await self.post(409, action="create", id=key)
        for page, bad in (
            ("role", dict(name="", instructions="x")), ("role", dict(name="x", instructions=" ")), ("role", None),
        ):
            await self.post(400, action="confirm", id=key, page=page, values=bad)
        await self.confirm(key)
        for page, bad in (
            ("engine", dict(engine="other")), ("internet", dict(fetch=True, search=True)), ("internet", dict(fetch=1, search=False)),
            ("tools", dict(tools=["exec"])), ("connections", dict(connections=[dict(id="x")])),
            ("contacts", dict(contacts=[dict(slot="99", to="ask", **{"from": None})])),
            ("schedule", dict(interval=5, task="", timezone="UTC")), ("schedule", dict(interval=0, task="", timezone="Nowhere")),
            ("schedule", dict(interval=60, at="07:00", task="x", timezone="UTC")), ("schedule", dict(interval=1440, at="7am", task="x", timezone="UTC")),
        ):
            r = await self.http.post("/api/guided", json=dict(action="confirm", id=key, page=page, values=bad), headers=CSRF)
            self.assertIn(r.status_code, (400, 404), (page, bad))
        # Another engine has other tools, so that page must be looked at again.
        got = await self.post(action="confirm", id=key, page="engine", values=dict(engine="openclaw"))
        self.assertNotIn("tools", got["confirmed"])
        self.assertEqual(got["plan"]["tools"], ["session_status"])
        self.assertEqual([c for c in self.calls if c[1] not in ("own-tools", "connections")], [])

    async def test_starts_on_the_chosen_engine(self):
        for engine in ("genesis", *engines.CATALOG):
            got = await self.post(action="start", engine=engine)
            self.assertEqual((got["plan"]["engine"], got["confirmed"]), (engine, []))
            self.assertEqual(got["plan"]["tools"], native_tools.usual(engine))
        for bad in ("other", "", None, 5, ["openclaw"], "gone:tool"):
            await self.post(400, action="start", engine=bad)

    async def test_creates_a_genesis_agent(self):
        house = (await self.http.post("/api/connections", headers=CSRF, json=dict(
            action="save", kind="ha", name="House", url="http://home.test:8123", token="fake-secret", allow=["light.desk", "light.bed"], write=True))).json()[0]
        key = (await self.post(action="start"))["id"]
        await self.confirm(
            key,
            connections=dict(connections=[dict(id=house["id"], policy="ask", scope=["light.desk"])]),
            contacts=dict(contacts=[{"slot": "0", "to": "ask", "from": "allow"}]),
            schedule=dict(interval=1440, at="07:00", task="Check", timezone="Europe/Paris"),
        )
        await self.post(action="create", id=key)
        done = await self.finish()
        self.assertEqual((done["state"], done["error"], done["slot"]), ("done", "", "1"))
        mine = [(a, b) for s, a, b in self.calls if s == "1"]
        order = [a for a, _ in mine if a not in ("connections", "own-tools", "web-settings")]
        self.assertEqual(order, ["save", "pending", "decision", "pause", "resume"])
        calls = dict(mine)
        self.assertEqual([calls["save"][k] for k in ("interval", "at", "timezone")], [1440, "07:00", "Europe/Paris"])
        self.assertEqual(calls["decision"], dict(id="d1", approve=True))
        self.assertEqual((calls["connections"]["items"][0]["allow"], calls["connections"]["items"][0]["policy"]), (["light.desk"], "ask"))
        self.assertEqual({t for t, on in calls["own-tools"]["tools"].items() if on}, {"remember"})
        self.assertEqual({(l["src"], l["dst"], l["mode"]) for l in self.server.comms_state.links()}, {("1", "0", "ask"), ("0", "1", "allow")})

    async def test_failure_can_be_retried_without_repeating(self):
        key = (await self.post(action="start"))["id"]
        await self.confirm(key, internet=dict(fetch=True, search=True, key="brave-secret"))
        self.assertNotIn("brave-secret", (await self.http.get("/api/guided")).text)
        self.broken["web-settings"] = "Not now"
        await self.post(action="create", id=key)
        got = await self.finish()
        self.assertEqual((got["state"], got["error"]), ("failed", "Not now"))
        self.broken.clear()
        await self.post(action="create", id=key)
        got = await self.finish()
        self.assertEqual((got["state"], got["key"]), ("done", ""))
        self.assertEqual(sum(a == "save" for _, a, _ in self.calls), 1)
        self.assertEqual(next(b for _, a, b in self.calls if a == "web-settings" and b)["key"], "brave-secret")

    async def test_carries_on_after_a_restart(self):
        key = (await self.post(action="start"))["id"]
        await self.confirm(key)
        item = self.guided.find(key)
        item.update(state="creating", slot="1", done=["slot"])
        self.bots["1"].update(name="Scout", active=True)  # saved just before the restart
        self.guided.save()
        self.guided.items = json.loads(self.guided.path.read_text())
        self.guided.wake()
        self.assertEqual((await self.finish())["state"], "done")
        self.assertNotIn("save", [a for _, a, _ in self.calls])

    async def helper(self):
        """Stands in for engine_host.py: installs, reads and changes."""
        rows = {t: False for t in native_tools.switchable("openclaw")}
        rows["session_status"] = True
        self.jobs, last, self.fail = [], None, False
        while True:
            path = self.root / "engines.json"
            job = json.loads(path.read_text()) if path.exists() else None
            status = dict(seen=time.time(), can_control=True, can_sync=True, can_adopt=True, message="Ready", found=self.seen)
            if job:
                if job["id"] != last:
                    last = job["id"]
                    self.jobs.append(job)
                    self.fail = bool(self.fails and self.fails.pop(0))
                    if "find" in job:
                        self.seen = [dict(id="f" * 32, engine="openclaw", name="Molty", where="C:/home/.openclaw", instructions="Be kind", memory=2, skills=1, bytes=9)]
                        status["found"] = self.seen
                    elif "adopt" in job or self.fail:
                        pass
                    elif "controls" in job:
                        rows.update({k: v for k, v in job["changes"].items() if k != "tools"}, **job["changes"].get("tools", {}))
                    else:
                        self.bots[job["slot"]].update(engine=job["engine"], gateway=job["engine"])
                quick = {k: rows[k] for k in ("web_fetch", "web_search")}
                rest = [r for r in native_tools.catalog("openclaw", rows) if r["id"] not in quick]
                status.update(job=last, done=last, failed=self.fail, native={**quick, "catalog": rest})
            (self.root / "engines-status.json").write_text(json.dumps(status))
            await asyncio.sleep(0.005)

    async def test_installs_an_engine_then_sets_its_tools(self):
        task = asyncio.create_task(self.helper())
        try:
            await asyncio.sleep(0.02)
            key = (await self.post(action="start"))["id"]
            await self.confirm(key, engine=dict(engine="openclaw", endpoint=""), tools=dict(tools=["web_fetch", "exec"]))
            await self.post(action="create", id=key)
            got = await self.finish()
            self.assertEqual((got["state"], got["error"]), ("done", ""))
            change = self.jobs[-1]
            self.assertEqual(change["changes"], {"web_fetch": True, "tools": {"exec": True, "session_status": False}})
            self.assertEqual([j.get("controls", "install") for j in self.jobs], ["install", "read", "apply"])
            self.assertTrue(self.bots["1"]["active"])
        finally:
            task.cancel()

    async def test_adopts_a_found_agent(self):
        await self.post(409, action="look")
        task = asyncio.create_task(self.helper())
        try:
            await asyncio.sleep(0.02)
            await self.post(404, action="adopt", found="f" * 32)
            await self.post(action="look")
            await asyncio.sleep(0.05)
            (found,) = (await self.http.get("/api/guided")).json()["found"]
            draft = await self.post(action="adopt", found=found["id"])
            self.assertEqual([draft["plan"][k] for k in ("name", "instructions", "engine")], ["Molty", "Be kind", "openclaw"])
            self.assertEqual(draft["confirmed"], [])
            key = draft["id"]
            await self.post(action="confirm", id=key, page="role", values=FULL["role"])
            await self.post(action="confirm", id=key, page="personality", values=FULL["personality"])
            await self.post(400, action="confirm", id=key, page="engine", values=dict(engine="hermes"))
            await self.confirm(key, engine=dict(engine="openclaw", endpoint=""), tools=dict(tools=["session_status"]))
            self.fails = [False, True]  # the engine installs, then copying fails
            await self.post(action="create", id=key)
            got = await self.finish()
            self.assertEqual((got["state"], got["done"][-1]), ("failed", "engine"))
            await self.post(action="create", id=key)
            got = await self.finish()
            self.assertEqual((got["state"], got["error"]), ("done", ""))
            copies = [j for j in self.jobs if "adopt" in j]
            self.assertEqual([(j["slot"], j["engine"], j["adopt"]) for j in copies], [("1", "openclaw", "f" * 32)] * 2)
        finally:
            task.cancel()

    async def test_no_room_and_no_helper(self):
        for b in self.bots.values():
            b["name"] = b["name"] or "Taken"
        key = (await self.post(action="start"))["id"]
        await self.confirm(key)
        await self.post(action="create", id=key)
        got = await self.finish()
        self.assertEqual(got["state"], "failed")
        self.assertIn("helper", got["error"])
        self.assertIsNone(got["slot"])
        await self.post(action="discard", id=key)
        self.assertEqual(self.guided.items, [])

    async def overseer(self, action, body, key=None, code=200):
        r = await self.http.post("/team/0/" + action, json=body, headers={"x-key": key or KEYS["0"], "x-genesis": "1"})
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    async def test_chat_beside_the_setup(self):
        item = await self.post(action="start")
        key = item["id"]
        await self.overseer("setup-draft", dict(draft_id=key, name="X"), code=400)  # not shared yet
        got = await self.post(action="ask", id=key, page="role", text="What goes here?", values=dict(name="Scout", instructions=""))
        self.assertEqual((got["plan"]["name"], got["confirmed"], got["source"]), ("Scout", [], "0"))
        slot, action, sent = self.calls[-1]
        self.assertEqual((slot, action, sent["text"]), ("0", "chat", "What goes here?"))
        self.assertIn(key, sent["about"])
        self.assertIn("finished agent", sent["about"])
        self.assertIn('"Scout"', sent["about"])
        await self.confirm(key)
        self.guided.find(key)["key"] = "secret-key"
        await self.post(action="ask", id=key, page="internet", text="Is this safe?", values=dict(fetch=True, search=False))
        self.assertNotIn("secret-key", json.dumps(self.calls[-1][2]))
        self.assertEqual(len(self.guided.find(key)["confirmed"]), 8)  # a question changes nothing
        await self.overseer("setup-draft", dict(draft_id=key, repeat_at="07:00", repeat_task="Look"))
        item = self.guided.find(key)
        self.assertEqual((item["plan"]["at"], "schedule" in item["confirmed"], "role" in item["confirmed"]), ("07:00", False, True))
        # The owner route cannot put words in the overseer's mouth.
        await self.http.post("/api/0/chat", headers=CSRF, json=dict(text="hi", about="fake"))
        self.assertNotIn("about", self.calls[-1][2])
        await self.post(400, action="ask", text=" ")
        self.bots["0"]["busy"] = True
        await self.post(409, action="ask", text="hi")
        self.bots["0"].update(busy=False, active=False)
        await self.post(409, action="ask", text="hi")
        self.server.team_state.store(None)
        await self.post(409, action="ask", text="hi")

    async def test_overseer_knows_the_models_and_the_room(self):
        from unittest import mock

        router, add = self.server.router, lambda **b: self.http.post("/api/endpoints", headers=CSRF, json=dict(action="save", **b))
        router.data["endpoints"].clear()
        for name, url in (("Lab", "http://gpu.tail1.ts.net:11434/v1"), ("Paid", "https://api.example.com/v1")):
            self.assertEqual((await add(name=name, url=url, model=name + "-model", token="fake-secret")).status_code, 200)
        near = [dict(url="http://host.docker.internal:1234/v1", status="Connected", models=["small"])]
        for b in self.bots.values():
            b["name"] = b["name"] or "Taken"
        online = {**self.server.engine_state.state(), "online": True}
        with mock.patch.object(router, "discover", mock.AsyncMock(return_value=near)), mock.patch.object(self.guided.engines, "state", lambda: online):
            seen = await self.overseer("setup-options", {})
            lab, paid = seen["models"]["set_up"]
            self.assertEqual((lab["name"], lab["runs_on"], "Lead" in lab["answers_for"]), ("Lab", "the owner's own network", True))
            self.assertEqual((paid["runs_on"], paid["answers_for"]), ("an outside service", []))
            self.assertEqual(seen["models"]["found_but_not_set_up"], [dict(name="LM Studio", runs_on="this computer", models=["small"])])
            self.assertTrue(seen["room_for_another_agent"].startswith("Yes"))  # every slot is taken, but one more can be added
            self.assertNotIn("free_slots", seen)
            await self.post(action="ask", text="I want a finance helper")
            about = self.calls[-1][2]["about"]
            self.assertIn('"Lab"', about)
            self.assertIn("finished agent", about)
            for hidden in ("fake-secret", "ts.net", "example.com"):
                self.assertNotIn(hidden, json.dumps(seen) + about)
        got = await self.overseer("setup-draft", dict(name="Penny", instructions="Explain", model="lab"))
        item = self.guided.find(got["id"])
        self.assertEqual(item["plan"]["endpoint"], router.data["endpoints"][0]["id"])
        item["confirmed"] = ["role", "engine"]
        got = await self.overseer("setup-draft", dict(draft_id=item["id"], model="Gone"))
        self.assertIn("model: Gone", got["left_out"][0])
        await self.overseer("setup-draft", dict(draft_id=item["id"], model="automatic"))
        self.assertEqual((item["plan"]["endpoint"], item["confirmed"]), ("", ["role"]))

    async def test_a_personality_and_a_voice_reach_the_agent(self):
        self.guided.voices.voices = AsyncMock(return_value=["af_sky", "am_adam"])
        self.assertEqual((await self.overseer("setup-options", {}))["voices"], ["af_sky", "am_adam"])
        got = await self.overseer("setup-draft", dict(name="Scout", instructions="Look around.", personality="Scout is dry and brief.", voice="AF_Sky"))
        plan = self.guided.find(got["id"])["plan"]
        self.assertEqual((plan["persona"], plan["voice"]), ("Scout is dry and brief.", "af_sky"))
        got = await self.overseer("setup-draft", dict(draft_id=got["id"], name="Nora", voice="nobody"))
        self.assertIn("voice", got["left_out"][0])
        await self.post(action="confirm", id=got["id"], page="role", values=FULL["role"])
        await self.post(400, action="confirm", id=got["id"], page="personality", values=dict(persona="x" * 1201, voice=""))
        await self.confirm(got["id"], personality=dict(persona="Dry and brief.", voice="am_adam"))
        await self.post(action="create", id=got["id"])
        item = await self.finish()
        self.assertEqual(next(b for _, a, b in self.calls if a == "save")["persona"], "Dry and brief.")
        self.assertEqual(self.guided.voices.now["agents"][item["slot"]], dict(voice="am_adam"))

    async def test_a_new_name_reaches_the_whole_draft(self):
        got = await self.overseer("setup-draft", dict(
            name="Scout", instructions="You are Scout, a researcher. Scout never buys. Keep Scouting reports short.", internet="search",
            repeat_minutes=10080, repeat_task="You are Scout. Scan the market", reasons=dict(role="It does one job")))
        self.assertIn("Internet page", got["result"])
        item = self.guided.find(got["id"])
        await self.overseer("setup-draft", dict(draft_id=item["id"], name="Nora"))
        self.assertEqual(item["plan"]["instructions"], "You are Nora, a researcher. Nora never buys. Keep Scouting reports short.")
        self.assertEqual((item["plan"]["task"], item["notes"]["role"]), ("You are Nora. Scan the market", "It does one job"))
        # New instructions that still use the old name.
        await self.overseer("setup-draft", dict(draft_id=item["id"], name="Ada", instructions="You are Nora. Be brief."))
        self.assertEqual((item["plan"]["instructions"], "role" in item["notes"]), ("You are Ada. Be brief.", False))
        # The owner changes only the name on the page.
        await self.post(action="confirm", id=item["id"], page="role", values=dict(name="Zoë", instructions="You are Ada. Be brief."))
        self.assertEqual(item["plan"]["instructions"], "You are Zoë. Be brief.")
        got = await self.overseer("setup-draft", dict(draft_id=item["id"], name="Max", instructions="Ask Zoë first."))
        self.assertIn("still say Zoë", got["result"])
        import guided
        self.assertEqual(guided.renamed("Scout is a helper. Ask Scout.", "Scout", "Nora"), "Nora is a helper. Ask Nora.")
        # An ordinary word is left alone.
        self.assertEqual(guided.renamed("Research the web. Research daily.", "Research", "Nora"), "Research the web. Research daily.")

    def test_where_a_model_runs(self):
        import routing

        for url, place in (("http://host.docker.internal:1/v1", "this computer"), ("http://192.168.1.5/v1", "the owner's own network"),
                           ("http://100.101.2.3/v1", "the owner's own network"), ("http://ailab:80/v1", "the owner's own network"),
                           ("https://8.8.8.8/v1", "an outside service"), ("https://ts.net.evil.com/v1", "an outside service")):
            self.assertEqual(routing.where(url), place, url)

    async def test_a_new_overseer_takes_over_and_an_unnamed_draft_is_found(self):
        key = (await self.post(action="start"))["id"]
        await self.post(action="ask", text="Help", id=key, page="role", values={})
        await self.overseer("setup-draft", dict(name="Scout", instructions="Watch"))
        (item,) = self.guided.items
        self.assertEqual((item["id"], item["plan"]["name"]), (key, "Scout"))
        self.bots["1"].update(name="Second", active=True)
        self.server.team_state.store("1")
        await self.post(action="ask", text="Hi", id=key, page="role", values={})
        self.assertEqual((self.calls[-1][0], item["source"]), ("1", "1"))
        item["plan"].update(adopt=dict(engine="openclaw", id="x", where="home", memory=1, skills=0), engine="openclaw")
        await self.post(action="ask", text="Hi", id=key, page="role", values={})
        r = await self.http.post("/team/1/setup-draft", json=dict(draft_id=key, engine="hermes"), headers={"x-key": KEYS["1"], "x-genesis": "1"})
        self.assertIn("only fits", r.json()["left_out"][0])
        self.assertEqual(item["plan"]["engine"], "openclaw")

    async def test_overseer_can_only_draft(self):
        await self.http.post("/api/connections", headers=CSRF, json=dict(
            action="save", kind="ha", name="House", url="http://home.test:8123", token="fake-secret", allow=["light.desk", "light.bed"], write=True))
        seen = await self.overseer("setup-options", {"engine": "openclaw"})
        self.assertIn("exec", seen["tools"])
        self.assertNotIn("fake-secret", json.dumps(seen))
        self.assertNotIn("home.test", json.dumps(seen))
        ask = dict(
            name="Scout", instructions="Watch", engine="openclaw", internet="search", tools=["exec", "nope", 3],
            connections=[dict(name="house", items=["light.desk", "light.garage"], policy="allow"), "Missing"],
            can_message=["Lead", "Ghost"], repeat_at="07:00", timezone="America/Chicago", repeat_task="Look", reasons=dict(tools="Runs a script", other="x"),
            confirmed=["role"], state="creating",
        )
        got = await self.overseer("setup-draft", ask)
        self.assertEqual(len(got["left_out"]), 4)
        self.assertIn("every single day at 07:00", got["schedule"])
        for minutes, words in ((0, "only when asked"), (43200, "every 30 days"), (120, "every 2 hours"), (45, "every 45 minutes")):
            self.assertIn(words, self.guided.rhythm(dict(interval=minutes, at="")))
        item = self.guided.find(got["id"])
        self.assertEqual((item["state"], item["confirmed"], item["source"]), ("draft", [], "0"))
        self.assertEqual((item["plan"]["connections"][0]["policy"], item["plan"]["connections"][0]["scope"]), ("ask", ["light.desk"]))
        self.assertEqual(item["plan"]["contacts"], [{"slot": "0", "to": "ask", "from": None}])
        self.assertEqual([item["plan"][k] for k in ("interval", "at", "timezone")], [1440, "07:00", "America/Chicago"])
        self.assertEqual(item["notes"], {"tools": "Runs a script"})
        self.assertEqual({a for _, a, _ in self.calls} - {"connections", "own-tools"}, set())
        # A revision keeps what the owner confirmed, unless it changed.
        for page in ("role", "personality", "engine"):
            await self.post(action="confirm", id=got["id"], page=page, values=dict(FULL[page], engine="openclaw", name="Scout", instructions="Watch"))
        again = await self.overseer("setup-draft", dict(ask, instructions="Watch closely"))
        self.assertEqual(again["id"], got["id"])
        self.assertEqual(self.guided.find(got["id"])["confirmed"], ["personality", "engine"])
        # Under a new name, with only what changes. The rest stays.
        (open_,) = (await self.overseer("setup-options", {}))["open_drafts"]
        await self.overseer("setup-draft", dict(draft_id=open_["draft_id"], name="Scout Two", internet="read", repeat_at="08:15"))
        (item,) = self.guided.items
        self.assertEqual([item["plan"][k] for k in ("name", "engine", "fetch", "search", "at", "task")], ["Scout Two", "openclaw", True, False, "08:15", "Look"])
        self.assertIn("exec", item["plan"]["tools"])
        self.assertEqual(item["plan"]["contacts"], [{"slot": "0", "to": "ask", "from": None}])
        await self.overseer("setup-draft", dict(draft_id="gone", name="X"), code=400)
        got = await self.overseer("setup-draft", dict(name="Other", instructions="x", repeat_at="09:00"))
        self.assertIn("repeat_task", got["left_out"][0])
        await self.overseer("setup-draft", dict(ask, name=""), code=400)
        await self.overseer("setup-draft", ask, key="wrong", code=403)
        r = await self.http.post("/team/1/setup-draft", json=ask, headers={"x-key": KEYS["1"], "x-genesis": "1"})
        self.assertEqual(r.status_code, 403)


class OverseerChat(WorkerCase):
    async def test_setup_tools_reach_the_model(self):
        from unittest import mock

        import team

        await self.run_action("save", self.config())
        done = {"role": "assistant", "content": "Ready"}
        sent = mock.AsyncMock(return_value={"id": "x", "result": "ok"})
        with mock.patch.object(self.worker, "team_tools", mock.AsyncMock(return_value=team.SETUP_TOOLS)), \
                mock.patch.object(self.worker, "team_call", sent), \
                self.model(self.tool_call("draft_agent_setup", {"name": "Scout"}), done):
            await self.run_action("chat", {"text": "Set up an agent", "about": "\nOn page tools"})
            await self.worker.running
        self.assertIn("On page tools", self.requests[0]["messages"][0]["content"])
        self.assertNotIn("On page tools", json.dumps((await self.run_action("state")).json()["messages"]))
        self.assertIn("set up a new agent", self.requests[0]["messages"][0]["content"])
        self.assertEqual(sent.await_args.args[2:], ("draft_agent_setup", {"name": "Scout"}))
        await self.run_action("own-tools", {"tools": {"draft_agent_setup": False}})
        self.requests.clear()
        with mock.patch.object(self.worker, "team_tools", mock.AsyncMock(return_value=team.SETUP_TOOLS)), self.model(done):
            await self.run_action("chat", {"text": "Set up an agent"})
            await self.worker.running
        self.assertNotIn("set up a new agent", self.requests[0]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
