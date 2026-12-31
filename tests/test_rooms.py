"""Room setup, owner decisions, scheduled work and reusable templates."""

import json
import asyncio
import time
from unittest import mock

from test_boundary import CSRF, HA, ServerCase, WorkerCase

DONE = {"role": "assistant", "content": "Done"}
class Daily(WorkerCase):
    async def test_runs_at_a_time_of_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        daily = self.config(interval=1440, at="07:30", task="Report", timezone="America/Chicago")
        for bad in ({"at": "7:30"}, {"at": "24:00"}, {"interval": 60}):
            self.assertEqual((await self.run_action("save", {**daily, **bad})).status_code, 400, bad)
        self.assertEqual((await self.run_action("save", daily)).status_code, 200)
        due = datetime.fromtimestamp(self.worker.get("next"), ZoneInfo("America/Chicago"))
        self.assertEqual((due.hour, due.minute), (7, 30))
        with self.model({"role": "assistant", "content": "Done"}):
            self.worker.put("next", 1)
            await self.worker.tick()
            await self.worker.running
        self.assertGreater(self.worker.get("next"), 1000)


class Hermes(WorkerCase):
    async def reply(self, *lines, code=200):
        import httpx

        from test_boundary import fake_http

        seen = []

        def handler(request):
            seen.append(json.loads(request.content))
            return httpx.Response(code, text="\n\n".join(lines) + "\n\n", headers={"X-Hermes-Session-Id": "s1"})

        self.worker.agent = "hermes"
        with mock.patch.dict("os.environ", AGENT_TOKEN="t" * 64, AGENT_URL="http://hermes.test/v1"), fake_http(self.worker, handler), \
                mock.patch.object(self.worker, "engine_note", mock.AsyncMock(return_value="")):
            try:
                return await self.worker.gateway_reply({"engine": "hermes", "prompt": "x"}, "Hi")
            finally:
                self.assertIs(seen[0]["stream"], True)

    async def test_reads_a_streamed_reply(self):
        def say(text, end=None):
            return "data: " + json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": end}]})

        tool = 'event: hermes.tool.progress\ndata: {"tool": "terminal"}'
        got = await self.reply(": keepalive", say("Let me look."), tool, say("It is "), say("done."), say("", "stop"), "data: [DONE]")
        self.assertEqual((got, self.worker.get("hermes_id")), ("It is done.", "s1"))
        self.assertEqual(await self.reply(say("", "stop")), "Gateway returned no text.")
        for bad in ([say("Half")], [say("", "error")], ['data: {"error": {"message": "secret"}}']):
            with self.assertRaisesRegex(RuntimeError, "could not finish"):
                await self.reply(*bad)


JOB = {"name": "Inspect", "steps": ["Check state", "Summarize"], "interval": 5}


class Rooms(WorkerCase):
    async def send(self, action, body=None, status=200):
        response = await self.run_action(action, body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def decide(self, item, approve=True, status=200):
        """After an approved action the agent goes on by itself, so let that end too."""
        with self.model(DONE):
            reply = await self.send("decision", {"approve": approve, "id": item["id"]}, status)
            if approve and reply is True:
                await self.rest()
        return reply

    async def chat(self, *answers):
        with self.model(*answers):
            await self.send("chat", {"text": "Help me"})
            return await self.worker.running

    async def test_draft_review_before_protocol_creation(self):
        await self.send("save", self.config(room=True, interval=1, task="Check state"))
        self.worker.put("next", 1)
        await self.worker.tick()
        self.assertFalse(self.worker.busy())
        self.worker.team_tools = mock.AsyncMock(return_value=[])
        await self.chat(self.tool_call("create_protocol", JOB), DONE)
        self.worker.team_tools.assert_not_awaited()
        self.assertEqual((await self.send("state"))["jobs"], [])
        await self.chat(
            self.tool_call("draft_instructions", {"instructions": "Report changes"})
        )
        state = await self.send("state")
        self.assertFalse(state["approved"])
        self.assertNotEqual(state["config"]["prompt"], "Report changes")
        await self.send("pause")
        await self.decide(state["draft"], status=409)
        await self.send("resume")
        await self.decide(state["draft"])
        await self.decide(state["draft"], status=409)
        await self.chat(self.tool_call("create_protocol", JOB), DONE)
        state = await self.send("state")
        self.assertTrue(state["approved"])
        self.assertEqual(state["config"]["prompt"], "Report changes")
        (job,) = state["jobs"]
        self.assertGreater(job["next"], time.time())
        self.assertEqual(job["steps"], JOB["steps"])
        job["next"] = 1
        self.worker.put("jobs", [job])
        with self.model(DONE):
            await self.worker.tick()
            await self.worker.running
        request = self.requests[-1]
        self.assertIn("2. Summarize", request["messages"][-1]["content"])
        self.assertNotIn(
            "create_protocol", [t["function"]["name"] for t in request["tools"]]
        )
        self.assertGreater(self.worker.get("jobs")[0]["next"], time.time())
        await self.send("protocol", {"id": job["id"], "command": "toggle"})
        await self.send("protocol", {"id": job["id"], "command": "run"}, 409)
        await self.send("protocol", {"id": job["id"], "command": "delete"})
        self.assertEqual(self.worker.get("jobs"), [])

    async def test_invalid_owner_decisions_and_replacement(self):
        await self.send("save", self.config(room=True, seed=True))
        first = (await self.send("pending"))["draft"]
        for value in (" ", None, 34, "x" * 12001):
            await self.send("draft", {"instructions": value}, 400)
        await self.send("decision", {"id": first["id"], "approve": "true"}, 400)
        self.assertEqual((await self.send("pending"))["draft"], first)
        await self.send("draft", {"instructions": "New role"})
        await self.decide(first, status=409)
        await self.decide((await self.send("pending"))["draft"], False)
        state = await self.send("state")
        self.assertIsNone(state["draft"])
        self.assertFalse(state["approved"])

    async def test_connector_once_deny_and_expire(self):
        await self.send("save", self.config(room=True, seed=True, connectors=[HA]))
        await self.decide((await self.send("pending"))["draft"])

        async def connector(config, *args):
            if args:
                return "success"
            return [{"type": "function", "function": {"name": "home"}}]

        self.worker.call = mock.AsyncMock(side_effect=connector)
        action = self.tool_call(
            "c0_home", {"entity": "light.desk", "action": "turn_on"}
        )
        for decision in (False, True, None):
            await self.chat(action)
            pending = await self.send("pending")
            self.assertNotIn(HA["token"], str(pending))
            (item,) = pending["requests"]
            if decision is None:
                item["expires"] = 1
                self.worker.put("pending", [item])
            else:
                await self.decide(item, decision)
            await self.decide(item, status=409)
        self.assertEqual(
            len([a for a in self.worker.call.await_args_list if len(a.args) > 1]), 1
        )

    async def working(self):
        """An agent in the middle of a task, with one action waiting for the owner."""
        await self.send("save", self.config(room=True, seed=True, connectors=[HA]))
        await self.decide((await self.send("pending"))["draft"])
        self.ran = []

        async def connector(config, *args):
            if args:
                self.ran.append(args[1]["entity"])
                return "success"
            return [{"type": "function", "function": {"name": "home"}}]

        self.worker.call = mock.AsyncMock(side_effect=connector)
        for entity in ("light.desk",):
            await self.chat(self.tool_call("c0_home", {"entity": entity, "action": "turn_on"}))
        finish, started = asyncio.Event(), asyncio.Event()

        async def step(*args):
            started.set()
            await finish.wait()
            return "Done"

        self.worker.generate = step
        await self.send("chat", {"text": "long job"})
        await asyncio.wait_for(started.wait(), 5)
        return (await self.send("pending"))["requests"][0], finish

    async def rest(self):
        while self.worker.busy():
            await asyncio.wait([self.worker.running])
            await asyncio.sleep(0)

    async def test_approval_during_work_runs_once_afterwards(self):
        item, finish = await self.working()
        for _ in range(2):
            self.assertEqual(await self.decide(item), {"queued": True})
        self.assertEqual(self.ran, [])
        status = await self.send("status")
        self.assertEqual((status["pending"], status["queued"], status["busy"]), (0, 1, True))
        finish.set()
        await self.rest()
        self.assertEqual(self.ran, ["light.desk"])
        self.assertEqual((await self.send("pending"))["requests"], [])
        await self.worker.tick()
        await self.rest()
        self.assertEqual(self.ran, ["light.desk"])

    async def test_deny_and_cancel_take_effect_during_work(self):
        item, finish = await self.working()
        await self.decide(item)
        await self.decide(item, False)
        finish.set()
        await self.rest()
        self.assertEqual(self.ran, [])

    async def test_stop_also_holds_what_was_queued(self):
        item, finish = await self.working()
        await self.decide(item)
        await self.send("stop")
        await self.rest()
        self.assertEqual(self.ran, [])
        self.assertEqual((await self.send("status"))["pending"], 1)
        finish.set()
        await self.decide(item)  # idle now, so it runs at once
        self.assertEqual(self.ran, ["light.desk"])

    async def test_queued_work_waits_for_resume_and_checks_the_connection(self):
        item, finish = await self.working()
        await self.decide(item)
        await self.send("pause")
        finish.set()
        await self.rest()
        self.assertEqual(self.ran, [])
        cfg = self.worker.get("config")
        cfg["connectors"][0]["url"] = "http://other.local:8123"
        self.worker.put("config", cfg)
        await self.send("resume")
        await self.rest()
        self.assertEqual(self.ran, [])
        self.assertIn("did not run", (await self.send("state"))["messages"][-1]["text"])

    async def test_instructions_and_protocols_queue_too(self):
        item, finish = await self.working()
        self.worker.agency.create(JOB)
        job = self.worker.get("jobs")[0]["id"]
        self.assertEqual(await self.send("protocol", {"id": job, "command": "run"}), {"queued": True})
        await self.send("draft", {"instructions": "New role"})
        await self.decide((await self.send("pending"))["draft"])
        self.assertNotEqual(self.worker.get("config")["prompt"], "New role")
        finish.set()
        await self.rest()
        self.assertEqual(self.worker.get("config")["prompt"], "New role")
        self.assertEqual(self.worker.get("runs"), [])
        self.assertIsNotNone(self.worker.get("jobs")[0]["last"])

    async def test_boundaries_for_schedules(self):
        await self.send("save", self.config(room=True, seed=True))
        await self.decide((await self.send("pending"))["draft"])
        create = self.worker.agency.create
        for overrides in (
            {"cron": "0 9 * * mon"},
            {"interval": -1},
            {"steps": [" "]},
            {"cron": "invalid", "interval": 0},
        ):
            with self.assertRaises(ValueError):
                create(JOB | overrides)
        create(JOB | {"cron": "0 9 * * mon-fri", "interval": 0})
        self.assertGreater(self.worker.get("jobs")[0]["next"], time.time())
        with self.assertRaises(ValueError):
            create(JOB | {"name": "inspect"})

    async def test_delegated_task_isolated_from_history_and_management(self):
        await self.send("save", self.config(room=True, seed=True))
        await self.decide((await self.send("pending"))["draft"])
        self.worker.message("user", "Private discussion")
        self.worker.team_tools = mock.AsyncMock(return_value=[])
        with self.model(self.tool_call("create_protocol", JOB), DONE):
            response = await self.send(
                "delegate", {"task": "Review the report", "source": "1"}
            )
        self.assertEqual(response["reply"], "Done")
        self.worker.team_tools.assert_not_awaited()
        self.worker.memory.assert_not_awaited()
        self.assertNotIn("Private discussion", str(self.requests))
        self.assertNotIn("tools", self.requests[0])
        self.assertEqual((await self.send("state"))["jobs"], [])

    async def test_external_gateway_waits_for_approval(self):
        self.worker.agent = "hermes"
        self.worker.gateway_reply = mock.AsyncMock(return_value="Hello")
        await self.send("save", self.config(engine="hermes", room=True, seed=True))
        await self.chat(DONE)
        self.worker.gateway_reply.assert_not_awaited()
        await self.decide((await self.send("pending"))["draft"])
        self.assertEqual(await self.chat(DONE), "Hello")
        self.worker.gateway_reply.assert_awaited_once()


class Templates(ServerCase):
    async def test_saved_template_lifecycle(self):
        async def update(body, status=200):
            response = await self.http.post("/api/templates", headers=CSRF, json=body)
            self.assertEqual(response.status_code, status, response.text)
            return response.json()

        self.assertEqual((await self.http.get("/api/templates")).status_code, 401)
        await self.login()
        starters = (await self.http.get("/api/templates")).json()
        self.assertTrue(starters)
        self.assertTrue(all(t["builtin"] for t in starters))
        await update({"action": "delete", "id": starters[0]["id"]}, 404)
        template = {"name": "Planner", "prompt": "Plan projects"}
        for props in ({"interval": 2}, {"connectors": [HA]}, {"token": "private"}):
            await update({"action": "save", "template": template | props}, 400)
        items = await update({"action": "save", "template": template})
        item = items[-1]
        self.assertFalse(item["builtin"])
        await update(
            {"action": "save", "template": template | {"name": "planner"}}, 409
        )
        items = await update(
            {
                "action": "save",
                "id": item["id"],
                "template": template | {"name": "Renamed"},
            }
        )
        self.assertEqual(items[-1]["name"], "Renamed")
        self.assertEqual(await update({"action": "delete", "id": item["id"]}), starters)
