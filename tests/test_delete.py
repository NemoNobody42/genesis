"""Deleting an agent takes its engine and notes along, and nothing that belongs to another."""

import asyncio
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from test_boundary import CSRF, ServerCase, WorkerCase

from fastapi.responses import JSONResponse

import engine_host
import engines


class Request(unittest.TestCase):
    def test_only_an_exact_request_is_accepted(self):
        good = dict(id="a" * 32, slot="0", engine="", wipe=True, expires=1100)
        self.assertTrue(engines.valid_job(good, 2, 1000))
        for change in ({"wipe": 1}, {"engine": "openclaw"}, {"slot": "2"}, {"slot": "../0"}, {"sync": True}, {"volume": "x"}):
            with self.subTest(change):
                self.assertFalse(engines.valid_job({**good, **change}, 2, 1000))


class Host(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = pathlib.Path(temp.name, ".engines")
        self.file.write_text('{"0": "hermes", "3": "hermes"}')
        self.calls = []
        # openclaw-0 is left from an engine this agent used before.
        self.volumes = {"hermes-0": "p_hermes-0", "openclaw-0": "p_openclaw-0", "hermes-3": "p_hermes-3"}

        def output(*args):
            if "ps" in args:
                return ["c1"]
            if "inspect" in args:
                return ["p"]
            self.assertIn("label=com.docker.compose.project=p", args)
            found = self.volumes.get(args[-1].rsplit("=", 1)[1])
            return [found] if found else []

        for name, value in (
            ("CHOICES", self.file), ("output", output), ("services", lambda: ["console", "bot0", "hermes-0", "hermes-3"]),
            ("run", lambda *a, **k: self.calls.append(a)),
            ("apply", lambda: self.calls.append(("apply", json.loads(self.file.read_text())))),
        ):
            patch = mock.patch.object(engine_host, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_removes_every_engine_of_this_agent_only(self):
        engine_host.perform(dict(slot="0", engine="", wipe=True), lambda text: None)
        self.assertEqual(self.calls, [
            ("apply", {"0": "", "3": "hermes"}),
            ("docker", "volume", "rm", "p_openclaw-0"),
            ("docker", "volume", "rm", "p_hermes-0"),
        ])

    def test_no_restart_when_there_is_no_engine(self):
        engine_host.perform(dict(slot="1", engine="", wipe=True), lambda text: None)
        self.assertEqual(self.calls, [])


class Console(ServerCase):
    def setUp(self):
        super().setUp()
        self.root = self.server.password.parent
        self.gateway, self.sent = "", []

        async def answer(url, **kw):
            action = str(url).rsplit("/", 1)[1]
            self.sent.append(action)
            return mock.Mock(status_code=200, json=lambda: dict(name="A", gateway=self.gateway) if action == "status" else True)

        patch = mock.patch.object(self.server.httpx, "AsyncClient")
        client = patch.start().return_value
        client.__aenter__ = mock.AsyncMock(return_value=mock.Mock(post=answer))
        client.__aexit__ = mock.AsyncMock(return_value=False)
        self.addCleanup(patch.stop)

    def helper(self, **more):
        (self.root / "engines-status.json").write_text(json.dumps({"seen": time.time(), **more}))

    async def delete(self, status):
        r = await self.http.post("/api/0/delete", headers=CSRF, json={"confirm": "A"})
        self.assertEqual(r.status_code, status, r.text)
        return r

    async def test_engine_agent_needs_the_helper_before_anything_is_deleted(self):
        await self.login()
        self.gateway = "openclaw"
        await self.delete(409)
        self.helper(can_adopt=True)  # an older helper
        await self.delete(409)
        self.assertNotIn("delete", self.sent)
        self.helper(can_wipe=True)
        self.server.guided_state.items = [
            dict(id="x", slot="0", state="done", plan=dict(contacts=[])),
            dict(id="y", slot=None, state="draft", plan=dict(contacts=[dict(slot="0", to="ask"), dict(slot="1", to="ask")])),
        ]
        await self.delete(200)
        job = json.loads((self.root / "engines.json").read_text())
        self.assertTrue(engines.valid_job(job, 2, time.time()))
        self.assertEqual((job["slot"], job["wipe"]), ("0", True))
        left = self.server.guided_state.items
        self.assertEqual([(i["id"], [c["slot"] for c in i["plan"]["contacts"]]) for i in left], [("y", ["1"])])
        await self.delete(409)  # the cleanup is still pending

    async def test_genesis_agent_can_go_without_the_helper(self):
        await self.login()
        await self.delete(200)
        self.assertFalse((self.root / "engines.json").exists())

    async def test_not_while_it_is_being_created(self):
        await self.login()
        self.server.guided_state.items = [dict(id="x", slot="0", state="creating", plan=dict(contacts=[]))]
        await self.delete(409)
        self.assertNotIn("delete", self.sent)


class Worker(WorkerCase):
    async def test_running_agent_is_stopped_and_emptied(self):
        await self.run_action("save", self.config())
        self.worker.running = asyncio.create_task(asyncio.sleep(60))
        wrong = await self.run_action("delete", {"confirm": "Other"})
        self.assertEqual(wrong.status_code, 409)
        self.assertIn("name", wrong.json()["detail"])
        self.assertFalse(self.worker.running.done())
        await self.run_action("delete", {"confirm": "Bot"})
        self.assertTrue(self.worker.running.cancelled())
        self.assertIsNone((await self.run_action("status")).json()["name"])
        for table in ("kv", "history", "queue"):
            self.assertEqual(self.worker.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
