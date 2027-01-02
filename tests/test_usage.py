"""Token counting in the router and resource samples from the host helper."""

import asyncio
import json
import pathlib
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi import HTTPException

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import host_usage
import usage
from test_boundary import ServerCase, fake_http

USE = {"prompt_tokens": 120, "completion_tokens": 7}


class Counting(unittest.TestCase):
    def test_usage_is_found_when_split_across_chunks(self):
        body = (
            b'data: {"choices":[{"delta":{"content":"hi"}}],"usage":null}\n\n'
            b"data: " + json.dumps({"choices": [], "usage": USE}).encode()
            + b"\n\ndata: [DONE]\n\n"
        )
        for step in (1, 7, 10000):
            found = usage.Stream()
            for i in range(0, len(body), step):
                found.feed(body[i : i + step])
            self.assertEqual(found.finish(), (120, 7))

    def test_bad_values_are_ignored(self):
        for data in ([], {}, {"usage": 3}, {"usage": {"prompt_tokens": "9"}},
                     {"usage": {"prompt_tokens": -4}}, {"usage": {"prompt_tokens": True}}):
            self.assertIsNone(usage.reported(data))

    def test_day_total_restart_and_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "usage.json")
            meter = usage.Meter(path)
            meter.add("0", (100, 5))
            meter.add("0", None)
            hour = int(time.time() // 3600)
            meter.data["0"]["hours"][str(hour - 30)] = [50, 0, 1, 0]
            meter.data["0"]["total"][0] += 50
            meter.save()
            again = usage.Meter(path).read("0")
            self.assertEqual(
                again["day"], dict(input=100, output=5, calls=2, unreported=1)
            )
            self.assertEqual(again["total"]["input"], 150)
            meter.clear("0")
            self.assertEqual(usage.Meter(path).read("0")["total"]["calls"], 0)
            path.write_text("{broken")
            self.assertEqual(usage.Meter(path).data, {})


class Host(unittest.TestCase):
    def test_engine_usage_is_added_to_its_agent(self):
        rows = [
            ("p-win-bot0-1", "8.00%", "100MiB / 1GiB"),
            ("p-win-hermes-0-1", "4.00%", "1GiB / 2GiB"),
            ("p-win-bot1-1", "--", "-- / --"),
            ("p-win-openclaw-1", "2.00%", "10MiB / 1GiB"),
            ("p-win-graph-1", "1.00%", "1.5GiB / 7GiB"),
            ("stranger-1", "99.00%", "1GiB / 2GiB"),
        ]
        text = "\n".join(
            json.dumps(dict(Name=n, CPUPerc=c, MemUsage=m)) for n, c, m in rows
        )
        agents, other = host_usage.containers(
            text, ["console", "graph", "bot0", "bot1", "hermes-0", "openclaw"], 4
        )
        self.assertEqual(agents["0"], dict(cpu=3.0, memory=100 * 2**20 + 2**30))
        self.assertEqual(agents["1"], dict(cpu=0.5, memory=10 * 2**20))
        self.assertEqual(other["memory"], 3 * 2**29)

    def test_this_computer_can_be_read(self):
        idle, total = host_usage.cpu_times()
        self.assertTrue(0 < idle < total)
        used, full = host_usage.memory()
        self.assertTrue(0 < used < full)


class Api(ServerCase):
    def setUp(self):
        super().setUp()
        self.server.sessions["owner"] = time.time() + 600
        self.state = self.server.password.parent
        self.server.router.meter.path = self.state / "usage.json"
        self.server.router.meter.data = {}

    async def test_relay_counts_plain_and_streamed_replies(self):
        router = self.server.router
        choice = {"choices": [{"message": {"content": "x"}}]}
        event = b"data: " + json.dumps({"choices": [], "usage": USE}).encode() + b"\n\n"
        for stream, reply in (
            (False, httpx.Response(200, json={**choice, "usage": USE})),
            (True, httpx.Response(200, content=event)),
            (False, httpx.Response(200, json=choice)),
            (False, httpx.Response(500)),
        ):
            with self.subTest(stream=stream, status=reply.status_code):
                request = mock.Mock(method="POST", headers={}, body=mock.AsyncMock(), receive=mock.AsyncMock(side_effect=asyncio.Event().wait))
                request.json = mock.AsyncMock(
                    return_value={"messages": [], "stream": stream}
                )
                with fake_http(sys.modules["routing"], lambda r: reply):
                    try:
                        out = await router.relay("0", request, "chat/completions")
                    except HTTPException:
                        continue
                    if stream:
                        got = b"".join([c async for c in out.body_iterator])
                        self.assertEqual(got, event)
        day = router.meter.read("0")["day"]
        self.assertEqual(day, dict(input=240, output=14, calls=3, unreported=1))

    async def test_needs_a_session(self):
        self.assertEqual((await self.http.get("/api/usage")).status_code, 401)

    async def test_stale_sample_is_not_shown(self):
        meter = self.server.router.meter
        meter.add("0", (10, 2))
        for age, shown in ((0, True), (300, False)):
            sample = dict(
                time=time.time() - age,
                system={"cpu": 1},
                agents={"0": {"cpu": 2.0, "memory": 5}},
            )
            (self.state / "engines-status.json").write_text(
                json.dumps(dict(seen=time.time(), usage=sample))
            )
            r = await self.http.get("/api/usage", headers={"cookie": "genesis=owner"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(bool(r.json()["system"]), shown)
            self.assertEqual("cpu" in r.json()["agents"]["0"], shown)
            self.assertEqual(r.json()["agents"]["0"]["day"]["input"], 10)



class Disks(unittest.TestCase):
    def test_every_real_disk_once(self):
        text = """/dev/nvme0n1p2 / ext4 rw 0 0
/dev/nvme0n1p1 /boot/efi vfat rw 0 0
/dev/nvme0n1p2 /var/lib/docker ext4 rw 0 0
/dev/loop3 /snap/core/1 squashfs ro 0 0
tmpfs /run tmpfs rw 0 0
overlay /var/lib/docker/overlay2/x/merged overlay rw 0 0
/dev/sdb1 /mnt/My\\040Files btrfs rw 0 0
nas:/share /mnt/nas nfs4 rw 0 0
tank/home /tank/home zfs rw 0 0
tank /tank zfs rw 0 0
"""
        self.assertEqual([path for _, path in host_usage.mounts(text)], ["/", "/mnt/My Files", "/tank"])

    def test_unreadable_drive_is_skipped(self):
        def space(path):
            if path == "E":
                raise OSError
            return SimpleNamespace(used=1, total=2)

        with mock.patch.object(host_usage, "_disks", (0, [])), mock.patch.object(host_usage, "drives", return_value=[("C:", "C"), ("E:", "E")]), \
                mock.patch.object(host_usage.shutil, "disk_usage", side_effect=space) as read:
            self.assertEqual(host_usage.disks(), [dict(name="C:", used=1, total=2)])
            host_usage.disks()
            self.assertEqual(read.call_count, 2)  # the second call used what was just read


if __name__ == "__main__":
    unittest.main()
