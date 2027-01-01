import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vitals
from test_boundary import CSRF, ServerCase

GB = 2**30
FINE = dict(failed=False, step="", message="")


class Judging(unittest.TestCase):
    def test_lines(self):
        disk = lambda free, total=930: vitals.judge(dict(disk=dict(name="C:", free=free * GB, total=total * GB)), FINE).get("disk", (0,))[0]
        self.assertEqual([0, 1, 2], [disk(25), disk(19), disk(4)])
        self.assertEqual([0, 1, 2], [disk(4, 32), disk(3, 32), disk(0.9, 32)])  # a small computer
        memory = lambda free, total=15: "memory" in vitals.judge(dict(memory=dict(free=free * GB, total=total * GB)), FINE)
        self.assertEqual([False, True, False], [memory(1.2), memory(0.8), memory(0.5, 8)])
        self.assertEqual({}, vitals.judge({}, FINE))
        self.assertIn("backup", vitals.judge({}, dict(failed=True, step="", message="No drive")))
        self.assertNotIn("backup", vitals.judge({}, dict(failed=True, step="Copying", message="")))

    def test_measures_this_computer(self):
        found = vitals.measure(Path.cwd())
        self.assertGreater(found["disk"]["total"], found["disk"]["free"])
        self.assertGreater(found["memory"]["free"], 0)


class Telling(ServerCase):
    async def test_told_once_and_hidden(self):
        await self.login()
        watch, told = self.server.vitals_state, mock.AsyncMock()
        watch.tell = told
        clock = [time.time()]

        async def look(free, memory=8, later=60):
            clock[0] += later
            watch.path.with_name("engines-status.json").write_text(json.dumps(dict(vitals=dict(t=clock[0], disk=dict(name="C:", free=free * GB, total=900 * GB), memory=dict(free=memory * GB, total=15 * GB)))))
            with mock.patch.object(vitals.time, "time", lambda: clock[0]):
                await watch.look()
            return told.await_count

        self.assertEqual(0, await look(50))
        self.assertEqual(1, await look(19))
        self.assertEqual(1, await look(18))
        self.assertEqual(1, await look(21))  # hovers at the line
        self.assertEqual(1, await look(19))
        self.assertEqual(2, await look(4))  # worse is news
        shown = (await self.http.get("/api/warnings")).json()
        self.assertEqual(["Disk C: is almost full"], [w["title"] for w in shown])
        self.assertEqual([], (await self.http.post("/api/warnings", json=dict(hide="disk"), headers=CSRF)).json())
        await look(4)
        self.assertEqual([], watch.list())
        await look(50)
        self.assertEqual(3, await look(19, later=7 * 3600))
        self.assertEqual(1, len(watch.list()))
        self.assertEqual(404, (await self.http.post("/api/warnings", json=dict(hide="x"), headers=CSRF)).status_code)
        # Memory must be short for a while.
        self.assertEqual(3, await look(19, memory=0.5))
        self.assertEqual(3, await look(19, memory=0.5))
        self.assertEqual(4, await look(19, memory=0.5, later=300))


if __name__ == "__main__":
    unittest.main()
