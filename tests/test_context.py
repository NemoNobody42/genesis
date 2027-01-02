"""Context limits must shorten a request, never stop an agent."""

import json
import pathlib
import random
import sys
import unittest

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import context
from test_boundary import WorkerCase
from test_routing_review import RoutingCase, reply


def turn(i, size=600):
    return [
        {"role": "user", "content": f"question {i} " + "word " * size},
        {"role": "assistant", "content": f"answer {i} " + "fact " * size},
    ]


def round_(i, size=2000):
    return [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": f"c{i}", "type": "function",
                 "function": {"name": f"look{i}", "arguments": json.dumps({"n": i})}}
            ],
        },
        {"role": "tool", "tool_call_id": f"c{i}", "content": f"result {i} " + "x y " * size},
    ]


SYSTEM = {"role": "system", "content": "Be useful"}


class Fit(unittest.TestCase):
    def check(self, body, window, limit=None):
        before = json.dumps(body)
        out, changes = context.fit(body, window, limit)
        self.assertEqual(json.dumps(body), before, "stored messages were changed")
        self.assertLess(context.estimate(out), window)
        # Every tool result still follows its call.
        calls = set()
        for m in out["messages"]:
            calls |= {c["id"] for c in m.get("tool_calls") or []}
            if m["role"] == "tool":
                self.assertIn(m["tool_call_id"], calls)
        json.dumps(out)
        return out, changes

    def test_small_requests_are_untouched(self):
        body = {"messages": [SYSTEM, *turn(1, 5)], "max_tokens": 100}
        out, changes = context.fit(body, 8192)
        self.assertIs(out, body)
        self.assertEqual(changes, [])

    def test_oldest_turns_become_notes_and_the_newest_stay_whole(self):
        messages = [SYSTEM] + [m for i in range(40) for m in turn(i)]
        messages.append({"role": "user", "content": "the current question"})
        out, _ = self.check({"messages": messages}, 32768)
        got = out["messages"]
        self.assertEqual(got[0], SYSTEM)
        self.assertEqual(got[-1]["content"], "the current question")
        self.assertEqual(got[-2], messages[-2])
        self.assertIn(context.NOTE, got[1]["content"])
        self.assertIn("question 20", got[1]["content"])

    def test_finished_tool_rounds_go_before_conversation(self):
        messages = [SYSTEM, *turn(1, 100), {"role": "user", "content": "research"}]
        for i in range(12):
            messages += round_(i)
        out, _ = self.check({"messages": messages}, 16384)
        text = json.dumps(out["messages"])
        self.assertIn("question 1", text)
        self.assertIn("look0", text)
        self.assertEqual(out["messages"][-1], messages[-1])
        self.assertIn(context.DONE[:30], text)

    def test_one_huge_message_and_tiny_window(self):
        for window in (1024, 2048, 4096, 8192):
            for body in (
                {"messages": [SYSTEM, {"role": "user", "content": "word " * 200000}]},
                {"messages": [{"role": "system", "content": "rule " * 9000},
                              {"role": "user", "content": "hi"}], "max_tokens": 9000},
                {"messages": [SYSTEM, {"role": "user", "content": "go"}, *round_(1, 90000)]},
                {"messages": [{"role": "user", "content": [
                    {"type": "text", "text": "see"},
                    *[{"type": "image_url", "image_url": {"url": "data:" + "A" * 9000}}] * 20]}]},
                {"messages": [{"role": "user", "content": "x"}] * 3000},
            ):
                with self.subTest(window=window):
                    out, _ = self.check(body, window)
                    self.assertTrue(out["messages"])

    def test_too_many_tools(self):
        tools = [
            {"type": "function", "function": {"name": f"t{i}", "description": "d " * 600}}
            for i in range(60)
        ]
        messages = [SYSTEM, {"role": "user", "content": "go"}, *round_(1, 10)]
        messages[2]["tool_calls"][0]["function"]["name"] = "t55"
        out, _ = self.check({"messages": messages, "tools": tools}, 16384)
        self.assertIn("t55", [t["function"]["name"] for t in out["tools"]])
        self.assertLess(len(out["tools"]), 60)

    def test_random_conversations_always_fit(self):
        rng = random.Random(7)
        for _ in range(60):
            messages = [SYSTEM]
            for i in range(rng.randint(1, 30)):
                messages += turn(i, rng.randint(0, 900))[: rng.randint(1, 2)]
                for j in range(rng.randint(0, 5)):
                    messages += round_(i * 10 + j, rng.randint(0, 3000))
            self.check({"messages": messages}, rng.choice((2048, 8192, 32768, 131072)))


class Routed(RoutingCase):
    LONG = {"messages": [SYSTEM] + [m for i in range(60) for m in turn(i)]
            + [{"role": "user", "content": "now"}], "max_tokens": 500}

    def sent(self):
        return [json.loads(r.content) for r in self.seen if r.url.path.endswith("completions")]

    async def test_ollama_window_is_respected(self):
        def ollama(request):
            if request.url.path == "/api/ps":
                model = self.router.data["endpoints"][0]["model"]
                return httpx.Response(200, json={"models": [{"name": model, "context_length": 8192}]})
            return reply("alpha")

        self.answers["alpha"] = ollama
        r = await self.chat(body=self.LONG)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["x-genesis-window"], "8192")
        self.assertIn("turns", r.headers["x-genesis-compacted"])
        self.assertLess(context.estimate(self.sent()[0]), 8192)
        self.assertEqual(self.sent()[0]["messages"][-1]["content"], "now")

    async def test_refusals_are_retried_smaller_until_accepted(self):
        sizes = []

        def strict(request):
            if not request.url.path.endswith("completions"):
                return httpx.Response(404)
            sizes.append(context.estimate(json.loads(request.content)))
            if sizes[-1] > 5000:
                return httpx.Response(400, json={"error": {"code": "context_length_exceeded"}})
            return reply("alpha")

        self.answers["alpha"] = strict
        self.assertEqual((await self.chat(body=self.LONG)).status_code, 200)
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(self.router.cooldown, {})
        first = len(sizes)
        self.assertEqual((await self.chat(body=self.LONG)).status_code, 200)
        self.assertLess(len(sizes) - first, first)

    async def test_other_errors_are_not_retried(self):
        self.answers["alpha"] = httpx.Response(400, json={"error": "bad temperature"})
        self.router.data["endpoints"] = self.router.data["endpoints"][:1]
        self.assertEqual((await self.chat()).status_code, 400)
        self.assertEqual(len(self.sent()), 1)


class Rolling(WorkerCase):
    def fill(self, n, size=300):
        for i in range(n):
            self.worker.message("user", f"topic{i} " + "word " * size)
            self.worker.message("assistant", f"reply{i} " + "fact " * size)

    async def test_view_stays_small_and_start_is_steady(self):
        self.worker.put("window", 16384)
        self.fill(60)
        starts, sizes = set(), []
        for i in range(8):
            self.worker.message("user", f"ask {i}")
            view = self.worker.rolling()
            self.assertIn(f"ask {i}", view[-1]["content"])
            self.worker.message("assistant", "ok " * 60)
            starts.add(self.worker.get("since"))
            sizes.append(sum(map(context.cost, view)))
        self.assertLess(max(sizes), 16384 * 0.6)
        self.assertEqual(len(starts), 1)
        self.assertIn(context.NOTE, view[0]["content"])
        self.assertEqual(
            self.worker.db.execute("SELECT count(*) FROM history").fetchone()[0], 136
        )

    async def test_agents_talking_leaves_room_for_the_owner(self):
        self.worker.put("window", 16384)
        say = self.worker.message
        say("user", "My cat is Juno " + "a " * 400, origin="chat")
        say("assistant", "Noted " + "b " * 400)
        for i in range(10):
            say("user", f"Message from Ada {i} " + "word " * 900, origin="reply" if i % 2 else "agent", sender="Agent · Ada")
            say("assistant", f"answer {i} " + "fact " * 900, sender="to Ada")
        say("assistant", "Report for the owner " + "c " * 400)
        say("user", "and now?", origin="chat")
        view = self.worker.rolling()
        sizes = [len(m["content"]) for m in view]
        self.assertEqual(len(view), 24)  # nothing left out, and no note of older turns needed
        self.assertTrue("Juno" in view[0]["content"] and sizes[0] > 800 and sizes[1] > 800 and sizes[22] > 800)
        self.assertTrue(all(s < 600 for s in sizes[2:18]))
        self.assertTrue(all(s > 1500 for s in sizes[18:22]))
        self.assertIn("fact fact", self.worker.db.execute("SELECT text FROM history WHERE text LIKE 'answer 0%'").fetchone()[0][3000:])

    async def test_old_details_can_be_looked_up(self):
        self.worker.message("user", "The gate code is 4417")
        self.fill(60)
        self.assertIn("4417", self.worker.recall({"query": "gate code"}))
        self.assertIn("4417", self.worker.recall({}))
        self.assertEqual(self.worker.recall({"query": "100%_zebra"}), "Nothing found.")

    async def test_reasoning_that_uses_the_whole_reply_gets_more_room(self):
        await self.run_action("save", self.config())
        limits = []

        def handler(request):
            body = json.loads(request.content)
            limits.append(body["max_tokens"])
            done = body["max_tokens"] > 4000
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "stop" if done else "length",
                "message": {"role": "assistant", "content": "done" if done else ""}}]})

        from test_boundary import fake_http

        with fake_http(self.worker, handler):
            self.assertEqual(await self.worker.run("think", None), "done")
        self.assertEqual(limits, [2048, 4096])

    async def test_a_long_tool_run_ends_with_an_answer(self):
        await self.run_action("save", self.config())
        seen = []

        def handler(request):
            body = json.loads(request.content)
            seen.append(body)
            message = (
                self.tool_call("recall_conversation", {"query": "x"})
                if body.get("tools")
                else {"role": "assistant", "content": "Here is what I found"}
            )
            return httpx.Response(200, json={"choices": [{"message": message}]})

        from test_boundary import fake_http

        with fake_http(self.worker, handler):
            answer = await self.worker.run("dig", None)
        self.assertEqual(answer, "Here is what I found")
        self.assertEqual(len(seen), self.worker.ROUNDS)


if __name__ == "__main__":
    unittest.main()
