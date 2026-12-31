"""The per-agent summary that the home screen polls."""

import json
import tempfile
import time

from test_boundary import client, load
import unittest


class Summary(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.worker = load(
            "worker",
            temp.name,
            {
                "SLOT": "0",
                "KEY": "fake-key-zero",
                "MODEL": "m",
                "MODEL_URL": "http://model.test/v1",
            },
        )
        self.addCleanup(self.worker.db.close)
        self.http = client(self.worker.app)
        self.addAsyncCleanup(self.http.aclose)

    async def status(self):
        r = await self.http.post(
            "/run/status", json={}, headers={"x-key": "fake-key-zero"}
        )
        self.assertEqual(r.status_code, 200)
        return r.json()

    async def test_empty_slot(self):
        s = await self.status()
        self.assertIsNone(s["name"])
        self.assertEqual((s["trace"], s["upcoming"]), ([], []))
        self.assertIsNone(s["said"])
        self.assertIsNone(s["activity_t"])

    async def test_trace_is_recent_and_limited(self):
        now = int(time.time())
        add = "INSERT INTO logs(text,t) VALUES ('x',?)"
        self.worker.db.executemany(add, [(now - 50000,)] * 5 + [(now - 60,)] * 400)
        s = await self.status()
        self.assertEqual(len(s["trace"]), 300)
        self.assertEqual(set(s["trace"]), {now - 60})
        self.assertEqual(s["activity_t"], now - 60)

    async def test_upcoming_is_sorted_and_skips_paused_protocols(self):
        self.worker.put(
            "jobs",
            [
                {"name": "late", "enabled": True, "next": 900},
                {"name": "off", "enabled": False, "next": 100},
                {"name": "on demand", "enabled": True, "next": None},
                {"name": "early", "enabled": True, "next": 200},
            ],
        )
        self.worker.put("config", {"name": "A", "interval": 5, "task": "check"})
        self.worker.put("next", 500)
        s = await self.status()
        self.assertEqual(
            [u["name"] for u in s["upcoming"]], ["early", "Recurring task", "late"]
        )

    async def test_said_is_the_last_agent_reply_shortened(self):
        self.worker.message("assistant", "old")
        self.worker.message("assistant", "y" * 5000)
        self.worker.message("user", "private question")
        s = await self.status()
        self.assertEqual(s["said"]["text"], "y" * 600)
        self.assertNotIn("private question", json.dumps(s))


if __name__ == "__main__":
    unittest.main()
