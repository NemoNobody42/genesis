"""Agents may only message each other as the owner decided."""

import asyncio
import os
import time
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
        self.assertEqual((await self.send()).json()["state"], "queued")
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
        self.assertEqual((await self.send()).json()["state"], "waiting")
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

    async def test_an_answer_can_be_answered_up_to_the_limit(self):
        await self.link()
        self.assertEqual((await self.owner({"action": "rules", "share": 2, "wait": 30}))["rules"], {"wait": 30, "share": 2, "span": 3600})
        for bad in ({"share": -1}, {"share": 99}, {"span": 1}, {"wait": True}, {"wait": 5}, {}):
            await self.owner({"action": "rules", **bad}, 400)
        tried = []

        async def chatter(slot, body):
            if body["reply"]:
                still = await self.http.post("/comms/0/still", json={"to": "1"}, headers={**CSRF, "x-key": KEYS["0"]})
                again = [
                    (await self.http.post("/comms/0/send", json={"to": "1", "text": "and?", "answering": True}, headers={**CSRF, "x-key": KEYS["0"]})).status_code
                    for _ in range(2)
                ]
                tried.append((body["open"], body["slot"], body["wait"], still.json()["open"], again))
            return JSONResponse({"reply": "ok"})

        self.answer = chatter
        await self.send()
        await self.settle()
        # Each answer goes back once, never twice, and after the limit not at all.
        self.assertEqual(tried, [(True, "1", 30, True, [200, 409])] + [(False, "1", 30, False, [429, 429])])
        r = await self.http.post("/comms/0/send", json={"to": "1", "text": "x", "answering": True}, headers={**CSRF, "x-key": KEYS["0"]})
        self.assertEqual(r.status_code, 409)  # nothing is being answered now

    async def test_the_allowance_rolls_and_the_owner_goes_first(self):
        await self.link()
        await self.link("1", "0")
        seen = []
        for _ in range(3):
            r = await self.send()
            self.assertEqual(r.status_code, 200)
            await self.settle()
            seen.append((r.json()["room"]["left"], [b["room"]["left"] for _, a, b in self.inbox[-2:]]))
        self.assertEqual(seen, [(2, [2, 2]), (1, [1, 1]), (0, [0, 0])])
        # Three each, answers included, so neither can start another now.
        for a, b in (("0", "1"), ("1", "0")):
            no = await self.send(a, b)
            self.assertEqual(no.status_code, 429)
            self.assertIn("60 min", no.json()["detail"])
        r = await self.http.post("/comms/0/send", json={"to": "1", "text": "x", "asked": True}, headers={**CSRF, "x-key": KEYS["0"]})
        self.assertEqual(r.status_code, 200)
        await self.settle()
        self.comms.db.execute("UPDATE mail SET t=t-3700 WHERE id<=4")  # the oldest two exchanges drop out
        self.assertEqual((await self.send("1", "0")).status_code, 200)
        await self.settle()
        self.assertEqual((await self.send()).status_code, 429)
        await self.owner({"action": "rules", "share": 0})
        self.assertIsNone((await self.send()).json()["room"])

    async def test_an_agent_waits_for_the_answer_before_it_writes_again(self):
        await self.link()
        self.bots["1"]["busy"] = True  # Bo cannot answer yet
        ask = lambda **more: self.http.post("/comms/0/send", json={"to": "1", "text": "hi", **more}, headers={**CSRF, "x-key": KEYS["0"]})
        began = int(time.time()) - 5
        self.assertEqual((await ask(asked=True, since=began)).status_code, 200)
        for again in (ask(asked=True, since=began), ask(), ask(since=began + 99)):
            no = await again
            self.assertEqual(no.status_code, 409)
            self.assertIn("has not answered", no.json()["detail"])
        # The owner asking again later is a new task.
        self.assertEqual((await ask(asked=True, since=int(time.time()) + 1)).status_code, 200)
        self.bots["1"]["busy"] = False
        await self.settle()
        self.assertEqual((await ask()).status_code, 200)

    async def test_an_agent_sees_its_own_answers_that_are_still_on_their_way(self):
        await self.link()
        self.bots["0"]["busy"] = self.bots["1"]["busy"] = True  # neither has room yet
        for n in range(3):
            await self.http.post("/comms/0/send", json={"to": "1", "text": f"hello {n}", "asked": True, "since": int(time.time()) + 1}, headers={**CSRF, "x-key": KEYS["0"]})
        self.answer = lambda slot, body: JSONResponse({"reply": "re " + body["text"]})
        self.bots["1"]["busy"] = False
        for _ in range(400):
            await asyncio.sleep(0)
        self.assertEqual([[e["text"] for e in b["earlier"]] for _, _, b in self.inbox],
                         [[], ["hello 0", "re hello 0"], ["hello 0", "hello 1", "re hello 0", "re hello 1"]])
        self.bots["0"]["busy"] = False
        await self.settle()

    async def test_an_answer_is_not_sent_twice(self):
        await self.link()
        await self.link("1", "0")
        codes = []

        async def double(slot, body):
            codes.append((await self.send(slot, "0" if slot == "1" else "1", "same again")).status_code)
            return JSONResponse({"reply": "ok"})

        self.answer = double
        await self.send()
        await self.settle()
        self.assertEqual(codes[0], 409)  # its words already go back as the answer
        self.assertLessEqual(len(self.comms.feed()), 6)

    async def test_files_travel_only_with_an_allowed_message(self):
        await self.link(mode="ask")
        h = "a" * 64
        item = dict(kind="document", id=3, name="plan.md", size=5, hash=h)
        put = lambda files: self.http.post("/comms/0/send", json={"to": "1", "text": "look", "files": files}, headers={**CSRF, "x-key": KEYS["0"]})
        for bad in ("x", [1], [{**item, "kind": "secret"}], [{**item, "id": "3"}], [{**item, "hash": "a"}], [{**item, "size": 10**9}], [item] * 7):
            self.assertEqual((await put(bad)).status_code, 400, bad)
        big = {**item, "id": 4, "name": "film.mp4", "size": 10**9, "left": True}
        self.assertEqual((await put([item, big])).json()["state"], "waiting")
        (card,) = (await self.http.get("/api/comms")).json()["waiting"]
        self.assertEqual(card["files"], [dict(name="plan.md", size=5, left=False), dict(name="film.mp4", size=10**9, left=True)])
        self.assertEqual(self.inbox, [])  # nothing is read before the owner agrees
        calls = []

        async def forward(slot, action, body):
            calls.append((slot, action, body))
            if action == "hand":
                return JSONResponse({"data": "aGVsbG8="}) if body["id"] == 3 else JSONResponse({}, 409)
            return JSONResponse({"reply": "done", "files": [{**item, "id": 9, "name": "answer.csv"}]} if slot == "1" else {"reply": "thanks"})

        self.comms.forward = forward
        await self.owner({"action": "decide", "id": card["id"], "approve": True})
        await self.settle()
        self.assertEqual([c[:2] for c in calls], [("0", "hand"), ("1", "inbox"), ("1", "hand"), ("0", "inbox")])
        self.assertEqual(calls[0][2], dict(kind="document", id=3, hash=h))
        self.assertEqual(calls[1][2]["files"], [dict(name="plan.md", data="aGVsbG8="), dict(name="film.mp4", why="too large to send")])
        self.assertEqual(calls[3][2]["files"], [dict(name="answer.csv", why="no longer there")])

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

    async def test_an_agent_has_its_own_log(self):
        await self.link()
        await self.send()
        await self.settle()
        for _ in range(2):
            self.comms.record("1", "2", ("Bo", "Cy"), "other", "delivered")
        names = lambda slot: self.http.get("/api/comms?agent=" + slot, headers=CSRF)
        self.assertEqual({(m["src_name"], m["dst_name"]) for m in (await names("0")).json()["messages"]}, {("Ada", "Bo"), ("Bo", "Ada")})
        self.assertEqual(len((await names("1")).json()["messages"]), 4)
        self.assertEqual((await names("77")).status_code, 404)
        self.comms.clear("0")  # the next agent in this slot starts with an empty log
        self.assertEqual((await names("0")).json()["messages"], [])
        self.assertEqual(len((await names("1")).json()["messages"]), 4)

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


class Choice(unittest.IsolatedAsyncioTestCase):
    async def choose(self, text, said=None, open=True, state="queued", code=200, wait=5):
        """What becomes of an answer: the words, the label, what was sent, and how often the agent was asked."""
        sent, asked, notes = [], [], []

        async def post(slot, key, action, body, timeout):
            if action == "send":
                sent.append(body)
            return mock.Mock(status_code=code if action == "send" else 200, json=lambda: dict(open=open, state=state, detail="No"))

        async def ask(question):
            asked.append(question)
            if said is None:
                await asyncio.sleep(30)
            return said

        with mock.patch.object(comms, "_post", post):
            words, label = await comms.settle("0", "k", dict(name="Astra", slot="1", wait=wait, owner="Sam Hill"), text, ask, notes.append)
        return words, label, [b["text"] for b in sent], len(asked)

    async def test_the_first_line_decides(self):
        self.assertEqual(await self.choose("TO: Astra\nHi there"), ("Hi there", "to Astra", ["Hi there"], 0))
        self.assertEqual(await self.choose("**To: astra**\n\nHi"), ("Hi", "to Astra", ["Hi"], 0))
        self.assertEqual(await self.choose("TO: owner\nAstra is fine"), ("Astra is fine", None, [], 0))
        self.assertEqual(await self.choose("TO: nobody"), ("Nothing more to say to Astra.", "to nobody", [], 0))
        self.assertEqual((await self.choose("TO: Astra\nHi", state="waiting"))[1], "to Astra, once you approve it")
        self.assertEqual(await self.choose("TO: Astra\nHi", code=429), ("Hi", "not sent to Astra", ["Hi"], 0))

    async def test_otherwise_it_is_asked_once(self):
        self.assertEqual(await self.choose("Hey Astra", "Astra."), ("Hey Astra", "to Astra", ["Hey Astra"], 1))
        self.assertEqual(await self.choose("Hey Astra", "<think>hm</think>TO: Astra"), ("Hey Astra", "to Astra", ["Hey Astra"], 1))
        self.assertEqual(await self.choose("She is fine", "the owner"), ("She is fine", None, [], 1))
        self.assertEqual(await self.choose("Hm", "Astra or the owner, hard to say"), ("Hm", "not sent to Astra", [], 1))
        self.assertEqual(await self.choose("Hm", "Owner \u2014 it's a summary of Astra's decisions, not for her."), ("Hm", None, [], 1))
        self.assertEqual(await self.choose("Hm?", "Astra - it asks her something."), ("Hm?", "to Astra", ["Hm?"], 1))
        self.assertEqual(await self.choose("Report. " * 40, "Nobody, it is a note about Astra."), ("Report. " * 40, None, [], 1))
        self.assertEqual(await self.choose("TO: Sam\nAll done"), ("All done", None, [], 0))
        self.assertEqual(await self.choose("Hm", "Sam Hill."), ("Hm", None, [], 1))
        self.assertEqual(await self.choose("Hm", "This is for the owner."), ("Hm", None, [], 1))
        self.assertEqual(await self.choose("Hm", "I would tell Astra"), ("Hm", "not sent to Astra", [], 1))
        self.assertEqual(await self.choose("To: Bob\nHi", "nobody"), ("To: Bob\nHi", "to nobody", [], 1))
        self.assertEqual(await self.choose("Hi", "Astra", open=False), ("Hi", None, [], 0))

    async def test_no_choice_in_time_sends_nothing(self):
        self.assertEqual(await self.choose("Hey Astra", wait=0.05), ("Hey Astra", "not sent to Astra", [], 1))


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

    async def test_an_agent_reads_how_many_messages_are_left(self):
        await self.run_action("save", self.config())
        with self.model(dict(role="assistant", content="sure")):
            await self.run_action("inbox", {"from": "Ada", "text": "Hi", "room": dict(left=2, most=3, minutes=20)})
        said = str(self.requests[-1])
        self.assertIn("You have 2 of 3 messages left with Ada, and this answer uses one. The next one frees up in 20 min.", said)
        self.assertNotIn("messages left", str((await self.run_action("state")).json()["messages"]))
        self.assertEqual(comms.room_note("Ada", None), "")

    async def test_files_are_handed_over_and_kept(self):
        await self.run_action("save", self.config())
        w = self.worker
        mine = w.shelf.keep("notes.md", b"# Hello", words="# Hello")
        secret = w.shelf.keep("env.txt", b"x", words="password = hunter2hunter2 sk-ant-api03-" + "a" * 90)
        sent = []

        async def post(slot, key, action, body, timeout):
            sent.append(body)
            return mock.Mock(status_code=200, json=lambda: dict(state="queued"))

        with mock.patch.object(comms, "_post", post):
            await w.write_agent({"Ada": "1"}, {"to": "Ada", "message": "see", "documents": [mine, mine]})
            for bad in ([99], [secret]):
                with self.assertRaises(w.firewall.Refused):
                    await w.write_agent({"Ada": "1"}, {"to": "Ada", "message": "see", "documents": bad})
            with mock.patch.object(comms, "ROOM", 3), self.assertRaises(w.firewall.Refused):
                await w.write_agent({"Ada": "1"}, {"to": "Ada", "message": "see", "documents": [mine]})
        (body,) = sent
        (f,) = body["files"]
        self.assertEqual((f["name"], f["size"], f["left"]), ("notes.md", 7, False))
        got = await self.run_action("hand", dict(kind="document", id=mine, hash=f["hash"]))
        self.assertEqual(got.json(), {"data": "IyBIZWxsbw=="})
        self.assertEqual((await self.run_action("hand", dict(kind="document", id=secret, hash=f["hash"]))).status_code, 409)
        # Arriving: kept, shown with the message, and named to the agent. What it writes goes back with its answer.
        call = dict(role="assistant", content="", tool_calls=[dict(id="1", type="function", function=dict(name="write_document", arguments='{"name":"out.csv","content":"a,b"}'))])
        files = [dict(name="in.md", data=got.json()["data"]), dict(name="bad.exe", data="AAAA"), dict(name="film.mp4", why="too large to send")]
        look = lambda ident: dict(role="assistant", content="", tool_calls=[dict(id="2", type="function", function=dict(name="read_document", arguments='{"id":%d}' % ident))])
        with self.model(look(mine), look(secret + 1), call, dict(role="assistant", content="Here")):
            r = (await self.run_action("inbox", {"from": "Ada", "text": "Read this", "files": files})).json()
        self.assertEqual((r["reply"], [x["name"] for x in r["files"]]), ("Here", ["out.csv"]))
        rows = [m for m in (await self.run_action("state")).json()["messages"]][-2:]
        self.assertEqual([[d["name"] for d in m["documents"]] for m in rows], [["in.md"], ["out.csv"]])
        self.assertIn("in.md: document", rows[0]["text"])
        # It opens what came with the message, never the owner's other files.
        told = str(self.requests[-1])
        self.assertIn(f"Document {mine} is not part of your exchange with Ada", told)
        self.assertNotIn(f"Document {secret + 1} is not part", told)
        self.assertIn("bad.exe (did not come along", rows[0]["text"])
        self.assertIn("film.mp4 (did not come along: too large to send)", rows[0]["text"])

    async def test_an_answer_goes_where_the_agent_says(self):
        await self.run_action("save", self.config())
        sent = []

        async def post(slot, key, action, body, timeout):
            sent.append((action, body))
            return mock.Mock(status_code=200, json=lambda: dict(open=True, state="queued"), raise_for_status=lambda: None)

        news = {"from": "Ada", "text": "I am well", "reply": True, "slot": "1", "wait": 30, "open": True}
        with mock.patch.object(comms, "message_tools", mock.AsyncMock(return_value=([], {}))), mock.patch.object(comms, "_post", post), self.model(
            dict(role="assistant", content="TO: Ada\nGlad to hear it"), dict(role="assistant", content="Good news"), dict(role="assistant", content="Ada")
        ):
            self.assertEqual((await self.run_action("inbox", news)).json(), {"reply": "Glad to hear it"})
            self.assertEqual((await self.run_action("inbox", news)).json(), {"reply": "Good news"})
        self.assertEqual([b["text"] for a, b in sent if a == "send"], ["Glad to hear it", "Good news"])
        rows = (await self.run_action("state")).json()["messages"]
        self.assertEqual([m["sender"] for m in rows if m["role"] == "assistant"], ["to Ada", "to Ada"])
        # What Resonance asks of it stays out of the chat.
        self.assertIn("TO: Ada", str(self.requests[0]))
        self.assertNotIn("TO:", str([m["text"] for m in rows]))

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
        self.assertEqual(sent.await_args.args[2:6], (people, {"to": "Bo", "message": "hi"}, [], False))
        with (
            mock.patch.dict(os.environ, TEAM_ENABLED="0"),
            self.model(dict(role="assistant", content="no")),
        ):
            await self.worker.run("ask Bo", None)
        self.assertNotIn("message_agent", str(self.requests[-1]["tools"]))


if __name__ == "__main__":
    unittest.main()
