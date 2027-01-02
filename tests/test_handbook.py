"""The handbook answers setup questions, reaches every kind of agent, and names only buttons that exist."""

import re
import unittest
from pathlib import Path
from unittest import mock

from test_boundary import CSRF, ServerCase, WorkerCase

import handbook
from engines import CATALOG

ROOT = Path(__file__).resolve().parents[1]


class Book(unittest.TestCase):
    def test_every_named_control_exists(self):
        ui = " ".join(f.read_text(encoding="utf8") for f in (ROOT / "static").glob("*.js"))
        ui += (ROOT / "native_tools.py").read_text(encoding="utf8")
        # Two controls carry the name of who the owner signs in to.
        self.assertIn("Open ${maker}'s sign-in page", ui)
        self.assertIn("${account} account", ui)
        self.assertIn("Open ${account} account", ui)
        ui += " ".join(f"Open {e['maker']}'s sign-in page Open {e['account']} account" for e in CATALOG.values() if "maker" in e)
        named = set(re.findall(r"\*\*(.+?)\*\*", handbook.FILE.read_text(encoding="utf8")))
        self.assertGreater(len(named), 30)
        self.assertEqual([n for n in sorted(named) if n not in ui and not re.fullmatch("(OpenClaw|Hermes) settings", n)], [])

    def test_named_pages_exist(self):
        titles = {p["title"] for p in handbook.pages()}
        self.assertEqual(set(re.findall(r"See ([A-Z][^.]+)\.", handbook.FILE.read_text(encoding="utf8"))) - titles, set())
        self.assertTrue(all(p["summary"] and p["sections"] for p in handbook.pages()))

    def test_questions_find_the_right_page(self):
        for question, page in {
            "how do i give my bot internet access": "Internet access",
            "connect home assistant": "Connections: Home Assistant",
            "add an mcp server": "Connections: Tool servers",
            "run something every morning at 7": "Schedules and protocols",
            "let two bots talk to each other": "Agents working together",
            "which engine should I pick": "Choosing an engine",
            "import my existing openclaw": "Adopting an existing agent",
            "run an agent on my other laptop": "Agents on other machines",
            "sign in to google antigravity ai pro plan": "Choosing an engine",
            "let the overseer change hermes settings": "Overseer access",
            "ollama endpoint": "Models and endpoints",
            "show me a picture from the camera in chat": "Pictures and documents from agents",
            "agent does not answer": "Troubleshooting: The agent does not answer",
            "stop it from working": "Pause, Stop and status",
            "how to write good instructions": "Writing instructions",
            "turn on shell commands": "Built-in tools",
        }.items():
            with self.subTest(question):
                heads = re.findall(r"^## (.*)$", handbook.look_up(question), re.M)
                self.assertTrue(any(h.startswith(page) for h in heads), heads)

    def test_no_match_and_no_topic_list_the_pages(self):
        for topic in ("", "the", "zebra xylophone"):
            self.assertIn("- Getting started:", handbook.look_up(topic))
        self.assertLess(len(handbook.look_up("agent " * 5000)), 5001)
        with self.assertRaises(ValueError):
            handbook.look_up(["x"])


class Page(ServerCase):
    async def test_needs_a_session(self):
        self.assertEqual((await self.http.get("/api/handbook")).status_code, 401)
        await self.login()
        self.assertEqual((await self.http.get("/api/handbook")).json(), handbook.pages())


class Agent(WorkerCase):
    async def test_genesis_agent_looks_up_and_can_be_switched_off(self):
        await self.run_action("save", self.config())
        done = {"role": "assistant", "content": "See Internet access"}
        with self.model(self.tool_call("handbook", {"topic": "internet"}), done):
            await self.run_action("chat", {"text": "How do I give you internet access?"})
            await self.worker.running
        answer = next(m["content"] for m in self.requests[-1]["messages"] if m["role"] == "tool")
        self.assertIn("Read web pages", answer)
        await self.run_action("own-tools", {"tools": {"handbook": False}})
        self.requests.clear()
        with self.model(done):
            await self.run_action("chat", {"text": "Hello"})
            await self.worker.running
        self.assertNotIn("handbook", [t["function"]["name"] for t in self.requests[0].get("tools", [])])


if __name__ == "__main__":
    unittest.main()
