"""Emoji reactions: one each, told to the agent once, and never a reason to work."""

import json
from unittest import mock

from test_boundary import CSRF, KEYS, WorkerCase
import test_comms

import comms
import native_tools

DONE = dict(role="assistant", content="Done.")


class Chat(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.run_action("save", self.config())
        for k, v in dict(active=True, approved=True, onboarding=False).items():
            self.worker.put(k, v)

    async def rows(self):
        return (await self.run_action("state")).json()["messages"]

    async def test_the_owner_reacts_and_the_agent_reads_it_once(self):
        with self.model(DONE, DONE, DONE):
            await self.worker.run("Hi", None, "chat")
            ident = (await self.rows())[-1]["id"]
            for kind, shown in (("heart", "❤️"), ("like", "👍")):  # a new one replaces it
                r = await self.run_action("react", dict(id=ident, kind=kind))
                self.assertEqual(r.json(), {"reactions": {"owner": shown}})
            self.assertEqual(len(self.requests), 1)  # nothing starts because of it
            await self.worker.run("Next", None, "chat")
            self.assertIn('the owner put 👍 on \\"Done.\\"', json.dumps(self.requests[-1], ensure_ascii=False))
            await self.worker.run("Last", None, "chat")
            self.assertNotIn("the owner put", json.dumps(self.requests[-1]))
        self.assertNotIn("the owner put", json.dumps(await self.rows()))
        self.assertEqual((await self.run_action("react", dict(id=ident, kind=None))).json(), {"reactions": {}})
        for bad in (dict(id=ident, kind="bomb"), dict(id=ident - 1, kind="like"), dict(id="1", kind="like"), dict(id=999, kind="like")):
            self.assertEqual((await self.run_action("react", bad)).status_code, 400, bad)

    async def test_the_agent_reacts_to_the_owner(self):
        quoted = dict(reaction="laugh", quote="BANANA")
        with self.model(DONE, self.tool_call("react", dict(reaction="care")), DONE, self.tool_call("react", quoted), DONE, self.tool_call("react", dict(reaction="like", quote="never said")), DONE):
            await self.worker.run("A banana walks into a bar", None, "chat")
            await self.worker.run("I am so tired", None, "chat")
            await self.worker.run("ok", None, "chat")
            await self.worker.run("fine", None, "chat")
        said = {m["text"]: m["reactions"] for m in await self.rows() if m["role"] == "user"}
        self.assertEqual(said, {"A banana walks into a bar": {"me": "😂"}, "I am so tired": {"me": "🫂"}, "ok": {}, "fine": {}})
        self.assertIn("react", native_tools.ids("genesis"))

    async def test_another_agent_gets_one_instead_of_a_message(self):
        posted = []

        async def post(slot, key, action, body, timeout):
            posted.append((action, body))
            return mock.Mock(status_code=200, json=lambda: dict(open=True, state="queued"), raise_for_status=lambda: None)

        news = {"from": "Ada", "text": "All done", "reply": True, "slot": "1", "wait": 30, "open": True}
        with mock.patch.object(comms, "message_tools", mock.AsyncMock(return_value=([], {}))), mock.patch.object(comms, "_post", post), self.model(
            self.tool_call("react", dict(reaction="like")), dict(role="assistant", content="TO: nobody"), DONE, DONE
        ):
            await self.run_action("inbox", news)
            self.assertEqual(posted, [("react", {"kind": "like"})])
            self.assertEqual((await self.rows())[-2]["reactions"], {"me": "👍"})
            # The other side: a badge where its words are in the chat, and a note with its next turn.
            self.worker.message("assistant", "Here is the list", sender="to Ada")
            await self.run_action("reacted", dict(name="Ada", kind="like", text="Here is the list"))
            self.assertEqual((await self.rows())[-1]["reactions"], {"Ada": "👍"})
            await self.worker.run("Anything new?", None, "chat")
            self.assertIn('Ada, another agent, put 👍 on', json.dumps(self.requests[-1], ensure_ascii=False))
            await self.worker.run("And now?", None, "chat")
            self.assertNotIn("another agent, put", json.dumps(self.requests[-1]))


class Passing(test_comms.Messages):
    """Only while answering that agent, and without using up a message."""

    async def test_it_reaches_only_the_sender(self):
        react = lambda slot, kind: self.http.post(f"/comms/{slot}/react", json={"kind": kind}, headers={**CSRF, "x-key": KEYS[slot]})
        await self.link()
        self.assertEqual((await react("1", "like")).status_code, 409)
        codes = []

        async def answer(slot, body):
            if "reply" in body and not codes:
                codes.append((await react("1", "like")).status_code)
                codes.append((await react("1", "x" * 20)).status_code)
            return test_comms.JSONResponse({"reply": "ok"})

        self.answer = answer
        await self.send()
        await self.settle()
        self.assertEqual(codes, [200, 409])
        self.assertEqual([c for c in self.inbox if c[1] == "reacted"], [("0", "reacted", dict(name="Bo", kind="like", text="hello"))])
        self.assertEqual(len(self.comms.feed()), 2)
        await self.login()
        for action in ("hand", "reacted"):
            self.assertEqual((await self.http.post(f"/api/0/{action}", json={}, headers=CSRF)).status_code, 403)


for name in [n for n in dir(test_comms.Messages) if n.startswith("test_")]:
    setattr(Passing, name, None)  # those run where they belong
