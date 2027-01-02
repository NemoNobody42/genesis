"""Installing an engine for one agent: console checks, worker switch, host and Compose."""

import ipaddress
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from fastapi import HTTPException
from fastapi.responses import JSONResponse

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.setdefault("LOCALAPPDATA", tempfile.gettempdir())

import engine_host
import engines
from test_boundary import CSRF, ServerCase, WorkerCase

JOB = {"id": "a" * 32, "slot": "0", "engine": "hermes"}


class Rules(unittest.TestCase):
    def test_only_listed_engines_and_existing_slots_are_accepted(self):
        good = {**JOB, "expires": 1100}
        self.assertTrue(engines.valid_job(good, 1, 1000))
        for change in (
            {"engine": "alpine"},
            {"engine": "nousresearch/hermes-agent:latest"},
            {"engine": None},
            {"slot": "1"},
            {"slot": "0; rm"},
            {"slot": "-1"},
            {"slot": 0},
            {"id": "../x"},
            {"expires": 999},
            {"expires": 5000},
            {"expires": "1100"},
        ):
            with self.subTest(change=change):
                self.assertFalse(engines.valid_job({**good, **change}, 1, 1000))
        for value in ({}, [], None, "x"):
            self.assertFalse(engines.valid_job(value, 1, 1000))

    def test_older_installs_keep_their_service_and_volume(self):
        self.assertEqual(engines.names("1", "openclaw"), "openclaw")
        self.assertEqual(engines.names("0", "openclaw"), "openclaw-0")
        self.assertEqual(
            engines.assignments({}, 4, True), {"1": "openclaw", "2": "hermes"}
        )
        self.assertEqual(
            engines.assignments({"1": "", "0": "hermes", "9": "hermes"}, 4, True),
            {"0": "hermes", "2": "hermes"},
        )


class Compose(unittest.TestCase):
    def build(self, env, chosen=None):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder)
            (path / ".env").write_text(env)
            if chosen is not None:
                (path / ".engines").write_text(json.dumps(chosen))
            subprocess.run([sys.executable, str(ROOT / "deploy.py")], cwd=path, check=True)
            return json.loads((path / "compose.yaml").read_text())

    def test_two_agents_can_each_have_their_own_copy(self):
        made = self.build("SLOTS=2\n", {"0": "hermes", "1": "hermes"})
        tokens = set()
        for slot in "01":
            name, bot = "hermes-" + slot, made["services"]["bot" + slot]
            self.assertEqual(made["services"][name]["networks"], ["bot" + slot])
            self.assertEqual(made["services"][name]["volumes"], [name + ":/opt/data"])
            self.assertIn(name, made["volumes"])
            self.assertEqual(bot["environment"]["AGENT"], "hermes")
            self.assertEqual(
                bot["environment"]["AGENT_URL"], f"http://{name}:8642/v1"
            )
            tokens.add(bot["environment"]["AGENT_TOKEN"])
        self.assertEqual(len(tokens), 2)

    def test_agents_setting_still_makes_the_same_services(self):
        made = self.build("SLOTS=4\nAGENTS=1\n")
        self.assertEqual(
            made["services"]["openclaw"]["volumes"],
            ["openclaw:/home/node/.openclaw"],
        )
        self.assertEqual(made["services"]["hermes"]["networks"], ["bot2"])

    def test_kokoro_reaches_only_the_console(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder)
            (path / ".env").write_text("SLOTS=1\n")
            (path / ".kokoro").write_text("1")
            subprocess.run([sys.executable, str(ROOT / "deploy.py")], cwd=path, check=True)
            made = json.loads((path / "compose.yaml").read_text())
        voice = made["services"]["kokoro"]
        self.assertTrue(made["networks"]["voice"]["internal"])
        self.assertEqual([n for n, s in made["services"].items() if "voice" in s["networks"]], ["console", "kokoro"])
        self.assertTrue(voice["read_only"])
        self.assertNotIn("ports", voice)
        self.assertIn("@sha256:", voice["image"])

    def test_no_address_of_a_home_network_is_taken(self):
        made = self.build("SLOTS=32\nLAN_IP=192.168.1.5\n")
        nets = [ipaddress.ip_network(n["ipam"]["config"][0]["subnet"]) for n in made["networks"].values()]
        self.assertEqual(34, len(set(nets)))
        self.assertTrue(all(n.subnet_of(ipaddress.ip_network("198.19.0.0/16")) for n in nets))
        self.assertFalse(any(a.overlaps(b) for a in nets for b in nets if a is not b))
        self.assertEqual(1, len({s["labels"]["resonance.network"] for s in made["services"].values()}))

    def test_nothing_extra_by_default(self):
        made = self.build("SLOTS=1\n")
        self.assertEqual(set(made["services"]), {"console", "graph", "bot0"})


class Host(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = pathlib.Path(temp.name, ".engines")
        self.calls = []
        self.fail = None

        def run(*args, **kw):
            self.calls.append(args)
            if self.fail and self.fail in args:
                raise subprocess.CalledProcessError(1, args)

        for name, value in (
            ("CHOICES", self.file),
            ("RECEIPT", self.file.with_name("last")),
            ("VOICE", self.file.with_name(".kokoro")),
            ("run", run),
            ("apply", lambda: run("apply", self.file.read_text())),
        ):
            patch = mock.patch.object(engine_host, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(engine_host.subprocess, "run")
        patch.start().return_value.returncode = 1
        self.addCleanup(patch.stop)

    def test_pulls_only_the_pinned_image(self):
        engine_host.perform(JOB, lambda text: None)
        self.assertEqual(self.calls[0][:2], ("docker", "pull"))
        self.assertRegex(self.calls[0][-1], r"^nousresearch/hermes-agent@sha256:[0-9a-f]{64}$")
        self.assertEqual(json.loads(self.file.read_text()), {"0": "hermes"})
        self.assertEqual(self.calls[-1][-1], "hermes-0")

    def test_failed_start_restores_the_previous_choice(self):
        self.file.write_text('{"0": "openclaw"}')
        self.fail = "--wait"
        with self.assertRaises(subprocess.CalledProcessError):
            engine_host.perform(JOB, lambda text: None)
        self.assertEqual(json.loads(self.file.read_text()), {"0": "openclaw"})
        self.assertEqual(self.calls[-1], ("apply", '{"0": "openclaw"}'))

    def test_kokoro_comes_and_goes(self):
        self.file.write_text("{}")
        voice = self.file.with_name(".kokoro")
        add = lambda wanted: engine_host.perform(dict(id="a" * 32, kokoro=wanted, expires=1), lambda text: None)
        self.fail = "pull"
        with self.assertRaises(subprocess.CalledProcessError):
            add(True)
        self.assertFalse(voice.exists())
        self.assertEqual(1, len(self.calls))  # a failed download restarts nothing
        self.fail = None
        add(True)
        self.assertTrue(voice.exists())
        self.assertEqual([("docker", "pull", engine_host.KOKORO), ("apply", "{}")], self.calls[1:])
        add(False)
        self.assertFalse(voice.exists())
        self.assertEqual(("docker", "image", "rm", engine_host.KOKORO), self.calls[-1])

    def test_restarted_helper_remembers_the_last_request(self):
        engine_host.Reporter().record(JOB["id"], True, "The helper stopped")
        again = engine_host.Reporter().state
        self.assertEqual((again["done"], again["failed"]), (JOB["id"], True))

    def test_failed_download_changes_nothing(self):
        self.fail = "pull"
        with self.assertRaises(subprocess.CalledProcessError):
            engine_host.perform(JOB, lambda text: None)
        self.assertFalse(self.file.exists())


class Console(ServerCase):
    def setUp(self):
        super().setUp()
        self.server.sessions["owner"] = time.time() + 600
        self.bot = dict(name="A", engine="genesis", gateway="", busy=False)
        self.sent = []
        self.state = self.server.password.parent
        self.server.engines.time  # the module is loaded by the server

        async def forward(slot, action, body):
            self.sent.append((slot, action, body))
            return JSONResponse(self.bot if action == "status" else True)

        app = self.server.app
        for route in list(app.router.routes):
            if getattr(route, "path", "") == "/api/engines":
                app.router.routes.remove(route)
        self.team = mock.Mock(overseer=None)
        engines.install(
            app, self.state / "engines.json", {"0": "k", "1": "k"}, forward, self.team
        )
        added = app.router.routes[-2:]
        del app.router.routes[-2:]
        app.router.routes[:0] = added

    def helper(self, **extra):
        (self.state / "engines-status.json").write_text(
            json.dumps({"seen": time.time(), **extra})
        )

    async def choose(self, **body):
        return await self.http.post(
            "/api/engines", json=body, headers={**CSRF, "cookie": "genesis=owner"}
        )

    def job(self):
        path = self.state / "engines.json"
        return json.loads(path.read_text()) if path.exists() else None

    async def test_sync_requires_matching_idle_gateway_and_support(self):
        self.bot.update(engine="openclaw", gateway="openclaw")
        self.helper()
        async def sync():
            return await self.choose(slot="0",engine="openclaw",sync=True)
        self.assertEqual((await sync()).status_code,409)
        self.helper(can_sync=True)
        self.bot["busy"]=True
        self.assertEqual((await sync()).status_code,409)
        self.bot["busy"]=False
        self.assertEqual((await self.choose(slot="0",engine="hermes",sync=True)).status_code,409)
        self.assertIsNone(self.job())
        self.assertEqual((await sync()).status_code,200)
        self.assertTrue(self.job()["sync"])
        self.assertTrue(engines.valid_job(self.job(),2,time.time()))
        self.assertTrue(all(call[1]=="status" for call in self.sent))

    async def test_needs_a_session(self):
        r = await self.http.post(
            "/api/engines", json={"slot": "0", "engine": "hermes"}, headers=CSRF
        )
        self.assertEqual(r.status_code, 401)

    async def test_install_files_a_request_the_host_accepts(self):
        self.helper()
        r = await self.choose(slot="0", engine="hermes")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["pending"])
        self.assertTrue(engines.valid_job(self.job(), 2, time.time()))
        self.assertIn(("0", "engine", {"engine": "hermes", "later": True}), self.sent)
        self.assertEqual((await self.choose(slot="1", engine="hermes")).status_code, 409)

    async def test_refusals_leave_no_request(self):
        for label, setup, body in (
            ("helper off", lambda: None, dict(slot="0", engine="hermes")),
            ("unknown", self.helper, dict(slot="0", engine="alpine")),
            ("bad slot", self.helper, dict(slot="7", engine="hermes")),
            ("busy", lambda: self.bot.update(busy=True), dict(slot="0", engine="hermes")),
        ):
            with self.subTest(label):
                setup()
                r = await self.choose(**body)
                self.assertIn(r.status_code, (400, 409))
                self.assertIsNone(self.job())

    async def test_overseer_must_stay_on_genesis(self):
        self.helper()
        self.team.overseer = "0"
        self.assertEqual((await self.choose(slot="0", engine="hermes")).status_code, 409)

    async def test_ready_engine_switches_without_the_host(self):
        self.bot["gateway"] = "hermes"
        r = await self.choose(slot="0", engine="hermes")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.job())
        self.team.machines.revoke.assert_called_once_with("0")  # a tools key was for the agent at an address

    async def test_failure_is_reported(self):
        self.helper()
        await self.choose(slot="0", engine="hermes")
        ident = self.job()["id"]
        self.helper(job=ident, done=ident, failed=True, message="Could not install it.")
        r = await self.http.get("/api/engines", headers={"cookie": "genesis=owner"})
        self.assertEqual((r.json()["pending"], r.json()["failed"]), (False, True))

    async def test_browser_cannot_reach_the_worker_switch_directly(self):
        r = await self.http.post(
            "/api/0/engine", json={"engine": "hermes"},
            headers={**CSRF, "cookie": "genesis=owner"},
        )
        self.assertEqual(r.status_code, 403)


class Switch(WorkerCase):
    async def test_connections_stay_across_engines(self):
        link = dict(kind="api", url="https://x.test/a", token="fake-secret")
        await self.run_action("save", self.config(connectors=[link]))
        early = await self.run_action("engine", {"engine": "hermes"})
        self.assertEqual(early.status_code, 409)
        self.worker.agent = "hermes"
        self.assertEqual(
            (await self.run_action("engine", {"engine": "hermes"})).status_code, 200
        )
        cfg = self.worker.get("config")
        self.assertEqual((cfg["engine"], len(cfg["connectors"])), ("hermes", 1))
        self.assertNotIn("fake-secret", (await self.run_action("state")).text)
        await self.run_action("engine", {"engine": "genesis"})
        cfg = self.worker.get("config")
        self.assertEqual(cfg["engine"], "genesis")
        self.assertEqual(cfg["connectors"][0]["token"], "fake-secret")

    async def test_requested_engine_waits_for_install(self):
        await self.run_action("save", self.config())
        r = await self.run_action("engine", {"engine": "openclaw", "later": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.worker.get("config")["engine"], "genesis")
        self.assertEqual((await self.run_action("status")).json()["want"], "openclaw")

    async def test_unknown_engine(self):
        await self.run_action("save", self.config())
        r = await self.run_action("engine", {"engine": "alpine", "later": True})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
