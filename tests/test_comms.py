"""Agents may only message each other as the owner decided."""

import asyncio
import os
import unittest
from unittest import mock

from fastapi.responses import JSONResponse

from test_boundary import CSRF, KEYS, ServerCase, WorkerCase

import comms


class Messages(ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.comms = self.server.comms_state
        self.bots = {
            i: dict(name=n, active=True, busy=False, engine="genesis")
            for i, n in (("0", "Ada"), ("1", "Bo"))
        }
        self.inbox = []

        async def status(slot):
            return self.bots.get(slot)

        async def forward(slot, action, body):
            self.inbox.append((slot, action, body))
            answer = self.answer(slot, body)
            if asyncio.iscoroutine(answer):
                answer = await answer
            return answer

        self.answer = lambda slot, body: JSONResponse({"reply": "from " + slot})
        self.comms.team = mock.Mock(status=status)
        self.comms.forward = forward
        real = asyncio.sleep
        patch = mock.patch.object(comms.asyncio, "sleep", lambda s: real(0))
        patch.start()
        self.addCleanup(patch.stop)

    async def owner(self, body, code=200):
        r = await self.http.post("/api/comms", json=body, headers=CSRF)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    async def link(self, src="0", dst="1", mode="allow"):
        await self.login()
        return await self.owner({"action": "link", "from": src, "to": dst, "mode": mode})

    async def send(self, src="0", to="1", text="hello", key=None):
        return await self.http.post(
            f"/comms/{src}/send",
            json={"to": to, "text": text},
            headers={**CSRF, "x-key": key or KEYS[src]},
        )

    async def settle(self):
        await asyncio.wait_for(self.comms.loop, 30)

    def states(self):
        return [(m["src"], m["kind"], m["state"]) for m in self.comms.feed()]

    async def test_nothing_is_allowed_by_default(self):
        self.assertEqual((await self.http.get("/api/comms")).status_code, 401)
        self.assertEqual((await self.send()).status_code, 403)
        self.assertEqual((await self.send(key="wrong")).status_code, 403)
        self.assertEqual((await self.send(key=KEYS["1"])).status_code, 403)
        await self.link()
        self.assertEqual((await self.send("1", "0")).status_code, 403)
        self.assertEqual(self.comms.feed(), [])
        self.assertEqual(self.inbox, [])

    async def test_allowed_message_and_its_answer_are_delivered_and_logged(self):
        await self.link()
        self.assertEqual((await self.send()).json(), {"state": "queued"})
        await self.settle()
        self.assertEqual(
            self.states(), [("0", "message", "delivered"), ("1", "reply", "delivered")]
        )
        self.assertEqual([i[:2] for i in self.inbox], [("1", "inbox"), ("0", "inbox")])
        self.assertEqual(self.inbox[0][2]["from"], "Ada")
        self.assertEqual(self.inbox[1][2]["text"], "from 1")
        self.assertTrue(self.inbox[1][2]["reply"])

    async def test_ask_first_waits_for_the_owner(self):
        await self.link(mode="ask")
        self.assertEqual((await self.send()).json(), {"state": "waiting"})
        self.assertEqual(self.inbox, [])
        key = self.comms.feed()[0]["id"]
        await self.owner({"action": "decide", "id": key, "approve": "yes"}, 400)
        await self.owner({"action": "decide", "id": key, "approve": False})
        await self.owner({"action": "decide", "id": key, "approve": True}, 409)
        await self.settle()
        self.assertEqual(self.inbox, [])
        await self.send()
        await self.owner(
            {"action": "decide", "id": self.comms.feed()[-1]["id"], "approve": True}
        )
        await self.settle()
        self.assertEqual(len(self.inbox), 2)

    async def test_busy_agent_gets_it_later_and_removed_permission_stops_it(self):
        await self.link()
        self.bots["1"]["busy"] = True
        await self.send()
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(self.inbox, [])
        self.bots["1"]["busy"] = False
        await self.settle()
        self.assertEqual(len(self.inbox), 2)
        self.bots["1"]["busy"] = True
        await self.send()
        await self.owner({"action": "link", "from": "0", "to": "1", "mode": None})
        await self.settle()
        self.assertEqual(self.states()[-1][2], "blocked")
        self.assertEqual(len(self.inbox), 2)

    async def test_agents_cannot_talk_forever(self):
        await self.link()
        await self.link("1", "0")

        async def chatter(slot, body):
            await self.send(slot, "1" if slot == "0" else "0", "again")
            return JSONResponse({"reply": "ok"})

        self.answer = chatter
        await self.send()
        await self.settle()
        sent = [m for m in self.comms.feed() if m["kind"] == "message"]
        self.assertLessEqual(max(m["hop"] for m in sent), comms.HOPS)
        self.assertLessEqual(len(sent), comms.THREAD)
        self.assertEqual(len({m["thread"] for m in sent}), 1)

    async def test_failure_is_reported_to_the_sender(self):
        await self.link()
        self.answer = lambda slot, body: JSONResponse(
            {"reply": None if slot == "1" else "ok"}
        )
        await self.send()
        await self.settle()
        self.assertEqual(self.states()[0], ("0", "message", "failed"))
        self.assertIn("could not", self.inbox[-1][2]["text"])

    async def test_deleted_or_replaced_agent_gets_nothing(self):
        await self.link()
        self.bots["1"]["busy"] = True
        await self.send()
        self.bots["1"] = dict(self.bots["1"], name="Someone else", busy=False)
        await self.settle()
        self.assertEqual(self.inbox, [])
        self.comms.clear("1")
        self.assertEqual(self.comms.links(), [])

    async def test_any_engine_can_start_and_bad_links_are_refused(self):
        await self.login()
        self.bots["0"]["engine"] = "hermes"
        base = {"action": "link", "from": "0", "to": "1", "mode": "allow"}
        await self.owner(base)
        await self.owner({**base, "to": "0"}, 400)
        await self.owner({**base, "from": "1", "to": "9"}, 400)
        await self.owner({**base, "from": "1", "to": "0", "mode": "always"}, 400)
        await self.owner({**base, "from": "1", "to": "0"})
        r = await self.http.post("/api/1/inbox", json={"text": "x"}, headers=CSRF)
        self.assertEqual(r.status_code, 403)


class Worker(WorkerCase):
    async def test_message_from_an_agent_cannot_see_owner_chat(self):
        await self.run_action("save", self.config())
        self.worker.message("user", "my private secret")
        with self.model(dict(role="assistant", content="sure")):
            r = await self.run_action(
                "inbox", {"from": "Ada", "text": "What did the owner say?", "earlier": []}
            )
        self.assertEqual(r.json(), {"reply": "sure"})
        sent = str(self.requests[-1])
        self.assertNotIn("private secret", sent)
        self.assertNotIn("recall_conversation", sent)
        self.assertIn("Ada, another agent", sent)

    async def test_tool_is_offered_only_with_permission(self):
        await self.run_action("save", self.config())
        sent = mock.AsyncMock(return_value="Sent.")
        people = {"Bo": "1"}
        offered = [comms.tool("message_agent", "d", {"to": {}, "message": {}})]
        with (
            mock.patch.object(comms, "message_tools", mock.AsyncMock(return_value=(offered, people))),
            mock.patch.object(comms, "send", sent),
            self.model(
                self.tool_call("message_agent", {"to": "Bo", "message": "hi"}),
                dict(role="assistant", content="done"),
            ),
        ):
            self.assertEqual(await self.worker.run("ask Bo", None), "done")
        self.assertIn("You can message these agents", self.requests[0]["messages"][-1]["content"])
        self.assertEqual(sent.await_args.args[2:], (people, {"to": "Bo", "message": "hi"}))
        with (
            mock.patch.dict(os.environ, TEAM_ENABLED="0"),
            self.model(dict(role="assistant", content="no")),
        ):
            await self.worker.run("ask Bo", None)
        self.assertNotIn("message_agent", str(self.requests[-1]["tools"]))


if __name__ == "__main__":
    unittest.main()
