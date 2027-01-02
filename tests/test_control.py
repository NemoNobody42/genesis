"""The overseer changes only what the owner opened, never a key or the link to Resonance, and asks unless told otherwise."""

import asyncio
import io
import json
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from test_boundary import CSRF, ServerCase

import control
import engine_config as rules
import engine_docs
from engines import valid_job


class Rules(unittest.TestCase):
    def test_areas(self):
        for engine, name, area in (
            ("openclaw", "agents.defaults.thinkingDefault", "replies"),
            ("openclaw", "agents.entries.main.thinkingDefault", "replies"),
            ("openclaw", "agents.defaults.models.genesis/genesis.params.maxTokens", "replies"),
            ("openclaw", "agents.defaults.compaction.keepRecentTokens", "memory"),
            ("openclaw", "agents.defaults.sandbox.mode", "tools"),
            ("openclaw", "tools.exec.security", "tools"),
            ("openclaw", "channels.telegram.allowFrom", "channels"),
            ("openclaw", "mcp.servers.files.command", "addons"),
            ("openclaw", "something.new", "other"),
            ("hermes", "agent.reasoning_effort", "replies"),
            ("hermes", "model.max_tokens", "replies"),
            ("hermes", "compression.threshold", "memory"),
            ("hermes", "terminal.backend", "tools"),
            ("hermes", "agent.disabled_toolsets", "tools"),
            ("hermes", "telegram.allowed_users", "channels"),
            # An everyday area never covers what steers an agent or points somewhere.
            ("hermes", "agent.coding_instructions", "other"),
            ("openclaw", "agents.defaults.compaction.memoryFlush.prompt", "other"),
        ):
            self.assertEqual(rules.area(engine, rules.split(name), 1), area, name)

    def test_locked(self):
        for engine, name in (
            ("openclaw", "gateway.auth.mode"), ("openclaw", "gateway"), ("openclaw", "models"), ("openclaw", "models.providers.genesis.baseUrl"),
            ("openclaw", "models.providers.other.apiKey"), ("openclaw", "mcp.servers"), ("openclaw", "mcp.servers.genesis.url"), ("openclaw", "mcp.servers.x.env.HOME"),
            ("openclaw", "mcp.servers.x.headers.X"), ("openclaw", "channels.telegram.botToken"), ("openclaw", "agents.defaults.model.primary"),
            ("openclaw", "agents.defaults"), ("openclaw", "agents.entries.main.model"), ("openclaw", "secrets.providers.a"), ("openclaw", "env.vars.A"),
            ("hermes", "model"), ("hermes", "model.base_url"), ("hermes", "mcp_servers"), ("hermes", "mcp_servers.genesis.url"), ("hermes", "security.redact_secrets"),
            ("hermes", "providers.x.y"), ("hermes", "discord.token"), ("hermes", "stt.openai.api_key"), ("hermes", "terminal.client_env_passthrough"),
        ):
            self.assertEqual(rules.area(engine, rules.split(name), "x"), "locked", name)
            self.assertIn("locked", rules.fault(engine, dict(path=rules.split(name), value="x")), name)

    def test_values(self):
        ok = lambda path, engine="openclaw", **c: rules.fault(engine, dict(path=rules.split(path), **c)) == ""
        self.assertTrue(ok("messages.responsePrefix", value="Hi"))
        self.assertTrue(ok("messages.responsePrefix", remove=True))
        for bad in ("${OPENAI_API_KEY}", "sk-abcdefghijklmnop", "https://me:pass@host/x", "ghp_0123456789", "a1" * 20, float("nan"), 2**60, {"a": 1}):
            self.assertFalse(ok("messages.responsePrefix", value=bad), bad)
        for bad in ({}, dict(value=1, remove=True), dict(remove=False), dict(value=1, more=1)):
            self.assertNotEqual(rules.fault("openclaw", dict(path=["ui"], **bad)), "")
        for path in ("__proto__.x", "ui.constructor", "ui.$include", "", "a..b"):
            self.assertFalse(ok(path, value=1), path)
        self.assertFalse(ok("plugins.entries", value=[{"apiKey": "x"}]))
        # Losing these would cut the agent off from Resonance, or switch every tool on.
        self.assertFalse(ok("tools.allow", value=[]))
        self.assertFalse(ok("tools.allow", value=["exec"]))
        self.assertTrue(ok("tools.allow", value=["exec", "genesis__*"]))
        self.assertFalse(ok("tools.allow", remove=True))
        self.assertFalse(ok("platform_toolsets.api_server", "hermes", value=["terminal"]))
        self.assertFalse(ok("platform_toolsets", "hermes", value=[]))
        self.assertTrue(ok("platform_toolsets.api_server", "hermes", value=["terminal", "genesis"]))

    def test_names_and_objects(self):
        self.assertEqual(rules.split(r"a.qwen3\.5.b"), ["a", "qwen3.5", "b"])
        self.assertEqual(rules.join(["a", "qwen3.5", "b"]), r"a.qwen3\.5.b")
        self.assertEqual(list(rules.expand(["a"], {"b": {"c": 1}, "d": [1]})), [(["a", "b", "c"], 1), (["a", "d"], [1])])

    def test_what_is_shown(self):
        rows = {rules.join(r["path"]): r for r in rules.leaves("openclaw", dict(
            gateway=dict(auth=dict(mode="x")), channels=dict(telegram=dict(botToken="123", allowFrom=["5"])),
            messages=dict(responsePrefix="sk-aaaaaaaaaaaaaaaa", ackReaction="ok")))}
        self.assertEqual(set(rows), {"channels.telegram.allowFrom", "messages.responsePrefix", "messages.ackReaction"})
        self.assertTrue(rows["messages.responsePrefix"]["hidden"])
        self.assertNotIn("sk-", json.dumps(rows))

    def test_helper_requests(self):
        change = dict(path=["messages", "ackReaction"], value="ok")
        job = dict(id="a" * 32, slot="1", engine="openclaw", settings="check", changes=[change], expires=int(time.time()) + 100)
        ok = lambda **c: valid_job({**job, **c}, 3, time.time())
        self.assertTrue(ok())
        self.assertTrue(ok(settings="read", changes=[]))
        self.assertTrue(ok(settings="apply", changes=[dict(change, before={})]))
        for bad in (dict(settings="apply"), dict(settings="restore"), dict(settings="read"), dict(engine=""), dict(engine="other"), dict(changes=[]), dict(changes="x"),
                    dict(changes=[change, change]), dict(changes=[dict(path=["gateway", "port"], value=1)]), dict(sync=True), dict(slot="9")):
            self.assertFalse(ok(**bad), bad)


class Host(unittest.TestCase):
    """The helper's side, with the engine's own program replaced."""

    def go(self, action, changes, replies, restart=lambda: None):
        sent = []

        def run(*_, input, **__):
            sent.append(json.loads(input)["action"])
            return mock.Mock(stdout=json.dumps(replies.pop(0)).encode())

        with mock.patch.object(rules.subprocess, "run", run):
            return rules.work([], ".", {}, "1", "openclaw", action, changes, lambda text: None, restart), sent

    def test_put_back_when_it_does_not_start(self):
        tries = []

        def restart():
            tries.append(1)
            if len(tries) == 1:
                raise subprocess.CalledProcessError(1, "up")

        change = [dict(path=["messages", "ackReaction"], value="ok", before={})]
        result, sent = self.go("apply", change, [dict(before=[{}]), {}], restart)
        self.assertEqual((sent, len(tries)), (["apply", "restore"], 2))
        self.assertIn("put back", result["problem"])

    def test_a_group_with_a_key_is_not_removed(self):
        change = [dict(path=["channels", "telegram"], remove=True)]
        self.assertIn("only the owner", self.go("check", change, [dict(before=[dict(value=dict(botToken="1"))])])[0]["problem"])
        self.assertEqual(self.go("check", change, [dict(before=[dict(value=dict(enabled=True))])])[0], dict(before=[dict(value=dict(enabled=True))]))

    def test_problems_never_repeat_a_key(self):
        change = [dict(path=["messages", "ackReaction"], value=1)]
        self.assertEqual(self.go("check", change, [dict(problem="bad: sk-abcdefghijk1234")])[0], dict(problem="The engine does not accept this."))
        with self.assertRaises(ValueError):
            self.go("apply", change, [])


class Engines:
    """Stands in for the host helper: answers each request at once."""

    def __init__(self):
        self.sent, self.reply, self.online = [], {}, True

    def state(self):
        return dict(online=self.online, can_configure=True, pending=False)

    def ask(self, **job):
        self.sent.append(job)
        rows = [dict(path=["messages", "ackReaction"], area="replies", value="ok"), dict(path=["tools", "profile"], area="tools", value="x")]
        usual = dict(rows=rows) if job["settings"] == "read" else dict(before=[{} for _ in job["changes"]])
        self.result = self.reply.get(job["settings"], usual)
        return str(len(self.sent))

    def report(self):
        return dict(done=str(len(self.sent)), failed=False, settings=self.result)


class Access(ServerCase):
    def setUp(self):
        super().setUp()
        self.bots = {"0": dict(name="Cain", engine="genesis", gateway="", busy=False, active=True), "1": dict(name="Beau", engine="openclaw", gateway="openclaw", busy=False),
                     "2": dict(name="Ada", engine="genesis", gateway="", busy=False), "3": dict(name="Zed", engine="outside", gateway="", busy=False)}

        async def forward(slot, action, body):
            return JSONResponse(self.bots[slot])

        self.engines, self.notes = Engines(), []
        self.team = mock.Mock(overseer="0", addressed=lambda slot: slot == "7")
        self.path = self.server.password.parent / "control.json"
        app = self.server.app
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/api/control"]
        before = len(app.router.routes)
        Real = control.Control
        self.make = lambda: Real(self.path, list(self.bots), forward, self.engines, self.team, engine_docs.Docs(self.path.parent / "docs"),
                                            lambda *a: self.notes.append(a))
        with mock.patch.object(control, "Control", lambda *a: self.make()):
            self.control = control.install(app, self.path, list(self.bots), forward, self.engines, self.team, None, None)
        added = app.router.routes[before:]
        del app.router.routes[before:]
        app.router.routes[:0] = added
        nap = asyncio.sleep
        quick = mock.patch.object(control.asyncio, "sleep", lambda _: nap(0))
        quick.start()
        self.addCleanup(quick.stop)

    async def post(self, **body):
        return await self.http.post("/api/control", headers=CSRF, json=body)

    async def ask(self, setting="messages.ackReaction", value="hi", slot="1", **more):
        return (await self.control.propose("0", dict(slot=slot, reason="Because", changes=[dict(setting=setting, value=value)], **more)))["status"]

    async def settle(self):
        while self.control.runner and not self.control.runner.done():
            await asyncio.sleep(0)

    async def test_owner_only(self):
        self.assertEqual((await self.http.get("/api/control")).status_code, 401)
        self.assertEqual((await self.post(action="mode", mode="all", confirm=True)).status_code, 401)
        self.assertEqual(self.control.mode, "ask")

    async def test_closed_until_the_owner_opens_it(self):
        await self.login()
        self.assertIn("has not let you", await self.ask())
        self.assertIn("has not let you", (await self.control.look("0", dict(slot="1")))["status"])
        self.assertEqual(self.engines.sent, [])
        for slot, why in (("2", "runs on Resonance"), ("3", "another machine"), ("0", "different"), ("9", "different")):
            self.assertIn(why, await self.ask(slot=slot))

        self.assertEqual((await self.post(action="access", slot="1", access="partial", areas=["replies"])).status_code, 200)
        seen = await self.control.look("0", dict(slot="1"))
        self.assertEqual(seen["settings"], {"messages.ackReaction": "ok"})
        self.assertIn("not opened this area", await self.ask("tools.profile", "full"))
        self.assertIn("locked", await self.ask("gateway.port", 1))
        self.assertIn("looks like a key", await self.ask(value="sk-abcdefghijklmnop"))
        self.assertIn("owner decides", await self.ask())

        for bad in (dict(slot="0", access="full"), dict(slot="1", access="root"), dict(slot="1", access="partial", areas=["x"]), dict(slot="9", access="full")):
            self.assertIn((await self.post(action="access", **bad)).status_code, (400, 409))

    async def test_asks_then_applies_when_free(self):
        await self.login()
        await self.post(action="access", slot="1", access="full")
        self.assertIn("owner decides", await self.ask())
        old = self.control.waiting()[0]
        self.assertIn("owner decides", await self.ask())
        self.assertEqual(len(self.control.waiting()), 1)
        self.assertEqual((await self.post(action="decide", id=old["id"], approve=True)).status_code, 409)  # replaced
        self.assertEqual([j["settings"] for j in self.engines.sent], ["check", "check"])
        item = self.control.waiting()[0]
        self.bots["1"]["busy"] = True
        self.assertEqual((await self.post(action="decide", id=item["id"], approve=True)).status_code, 200)
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(self.control.requests[0]["state"], "approved")  # waits for the agent, not for the owner
        self.assertIn("being applied", await self.ask())
        self.bots["1"]["busy"] = False
        await self.settle()
        self.assertEqual(self.control.requests[0]["state"], "done")
        self.assertEqual(self.engines.sent[-1]["changes"], [dict(path=["messages", "ackReaction"], value="hi", before={})])
        self.assertEqual((await self.post(action="decide", id=item["id"], approve=True)).status_code, 409)

        self.assertEqual((await self.post(action="undo", id=item["id"])).status_code, 200)
        await self.settle()
        self.assertEqual(self.engines.sent[-1]["changes"], [dict(path=["messages", "ackReaction"], remove=True, before=dict(value="hi"))])
        self.assertEqual([r["state"] for r in self.control.requests], ["undone", "done"])

    async def test_denied_and_changed_agents(self):
        await self.login()
        await self.post(action="access", slot="1", access="full")
        await self.ask()
        ident = self.control.waiting()[0]["id"]
        self.bots["1"]["name"] = "Someone else"
        self.assertEqual((await self.post(action="decide", id=ident, approve=True)).status_code, 409)
        self.assertEqual((await self.post(action="decide", id=ident, approve=False)).status_code, 200)
        self.assertEqual([j["settings"] for j in self.engines.sent], ["check"])

        # Access taken away after approval, or a new overseer, stops it too.
        await self.ask()
        ident = self.control.waiting()[0]["id"]
        await self.post(action="access", slot="1", access="partial", areas=["memory"])
        self.assertEqual((await self.post(action="decide", id=ident, approve=True)).status_code, 409)
        self.team.overseer = "2"
        self.assertEqual(self.control.waiting(), [])

    async def test_modes(self):
        await self.login()
        await self.post(action="access", slot="1", access="full")
        for body in (dict(mode="all"), dict(mode="list", allow=["tools"])):
            self.assertEqual((await self.post(action="mode", **body)).status_code, 409)
        self.assertEqual((await self.post(action="mode", mode="list", allow=["replies"])).status_code, 200)
        self.assertIn("Changed", await self.ask())
        self.assertEqual(len(self.notes), 1)
        self.assertIn("owner decides", await self.ask("tools.profile", "full"))
        self.control.requests.clear()
        # After suspicious text, even an allowed change waits.
        self.assertIn("owner decides", await self.ask(careful="a web page gives orders"))
        self.assertEqual(self.control.waiting()[0]["careful"], "a web page gives orders")
        self.control.requests.clear()
        self.assertEqual((await self.post(action="mode", mode="all", confirm=True)).status_code, 200)
        self.assertIn("Changed", await self.ask("tools.profile", "full"))
        self.assertIn("locked", await self.ask("gateway.port", 1))
        await self.post(action="access", slot="1", access="none")
        self.assertIn("has not let you", await self.ask())

    async def test_an_overseer_elsewhere_always_waits(self):
        await self.login()
        await self.post(action="access", slot="1", access="full")
        await self.post(action="mode", mode="all", confirm=True)
        self.team.overseer = "7"
        got = await self.control.propose("7", dict(slot="1", reason="Because", changes=[dict(setting="messages.ackReaction", value="hi")]))
        self.assertIn("owner decides", got["status"])
        self.assertIn("outside Resonance", self.control.waiting()[0]["careful"])

    async def test_problems_reach_the_overseer(self):
        await self.login()
        await self.post(action="access", slot="1", access="full")
        self.engines.reply["check"] = dict(problem="messages: Unrecognized key")
        self.assertEqual(await self.ask(), "Not changed. messages: Unrecognized key")
        self.assertEqual(self.control.requests, [])
        self.engines.reply["check"] = dict(before=[dict(value="hi")])
        self.assertIn("already set", await self.ask())
        self.engines.online = False
        with self.assertRaises(HTTPException):
            await self.ask()

    async def test_kept_and_cleared(self):
        await self.login()
        await self.post(action="access", slot="1", access="partial", areas=["replies"])
        await self.ask()
        self.control.requests[0]["state"] = "applying"
        self.control.save()
        again = self.make()
        self.assertEqual((again.areas("1"), again.requests[0]["state"]), (["replies"], "failed"))
        again.clear("1")
        self.assertEqual((self.make().areas("1"), self.make().requests), ([], []))


class Docs(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.docs = engine_docs.Docs(Path(box.name))

    def build(self, engine, pages):
        with mock.patch.object(engine_docs, "_pages", lambda source: iter(pages)):
            engine_docs.build(self.docs.file(engine), engine_docs.SOURCES[engine])

    def test_search_and_read(self):
        self.build("hermes", [("user/config", "---\ntitle: Configuration\ndescription: All settings\n---\n## Reasoning effort\nSet `agent.reasoning_effort`.\n```\n# not a heading\n```\n"),
                              ("user/voice", "# Voice\nTalk. <Note>Hi</Note>\n" + "long text here\n" * 1500)])
        found = engine_docs.search(self.docs.file("hermes"), "Hermes", "reasoning_effort", "", 1)
        self.assertIn("Configuration: Reasoning effort", found)
        self.assertIn("(page: user/config)", found)
        self.assertIn("# not a heading", found)
        page = engine_docs.search(self.docs.file("hermes"), "Hermes", "", "user/voice", 1)
        self.assertIn("Ask for part 2", page)
        self.assertNotIn("<Note>", page)
        self.assertIn("No page", engine_docs.search(self.docs.file("hermes"), "Hermes", "", "nope", 1))
        for odd in ('" OR *', "a" * 5000, "NEAR(", "'; DROP TABLE docs"):
            self.assertIsInstance(engine_docs.search(self.docs.file("hermes"), "Hermes", odd, "", 1), str)
        self.assertTrue(self.docs.current("hermes"))

    def test_version_and_age(self):
        self.build("hermes", [("a", "# A\nb")])
        self.build("codex", [("a", "# A\nb")])
        with mock.patch.dict(engine_docs.SOURCES["hermes"], version="new"):
            self.assertFalse(self.docs.current("hermes"))
        with mock.patch.object(engine_docs.time, "time", lambda: time.time_ns() / 1e9 + 8 * 86400):
            self.assertFalse(self.docs.current("codex"))

    def test_a_failed_download_keeps_the_old_copy(self):
        self.build("codex", [("a", "# A\nb")])
        with self.assertRaises(ValueError):
            self.build("codex", [])
        self.assertEqual(self.docs.about("codex")["pages"], 1)
        self.assertEqual([p.name for p in self.docs.folder.iterdir()], ["codex.db"])

    def test_sources(self):
        text = "# One\na\n```\n# no\n```\n# Two\nb"
        self.assertEqual([p for p, _ in engine_docs._combined(text)], ["one", "two"])
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as box:
            for name in ("x/docs/a.md", "x/docs/changelog/b.md", "x/src/c.md", "x/docs/d.png"):
                info = tarfile.TarInfo(name)
                info.size = 3
                box.addfile(info, io.BytesIO(b"# A"))
        reply = mock.MagicMock()
        reply.iter_bytes.return_value = iter([raw.getvalue()[i:i + 50] for i in range(0, len(raw.getvalue()), 50)])
        with mock.patch.object(engine_docs.httpx, "Client") as client:
            client.return_value.__enter__.return_value.stream.return_value.__enter__.return_value = reply
            self.assertEqual(list(engine_docs._pages(dict(url="x", folder="docs/"))), [("a", "# A")])
        self.assertTrue(all(s["url"].startswith("https://") for s in engine_docs.SOURCES.values()))

    def test_every_agent_offered_has_documentation(self):
        from connector import PROGRAMS
        from engines import CATALOG
        self.assertEqual(set(PROGRAMS) | set(CATALOG), set(engine_docs.SOURCES))

    def test_linked_pages(self):
        pages = {"https://a.b/docs/x.md": "# X", "https://raw/q.md": "# Q"}
        client = mock.Mock(get=lambda u: mock.Mock(status_code=200 if u in pages else 404, text=pages.get(u, ""), content=b"", headers={}))
        index = "- [X](/docs/x.md)\n- [X](https://a.b/docs/x.md#part)\n- [Evil](https://evil.example/docs/x.md)"
        self.assertEqual(list(engine_docs._linked(client, dict(take=r"https://a\.b/docs/(.+)\.md"), "https://a.b/llms.txt", index)), [("x", "# X")])
        self.assertEqual(list(engine_docs._linked(client, dict(take=r"https://a\.b/en/(q)", swap="https://raw/{}.md"), "https://a.b/en/list", '{"path":"q","x":1},{"path": "other"}')), [("q", "# Q")])
        with self.assertRaises(ValueError):
            list(engine_docs._linked(client, dict(take=r"https://a\.b/docs/(.+)\.md"), "https://a.b/llms.txt", "[a](/docs/a.md) [b](/docs/b.md)"))

    def test_agents_name_only_listed_engines(self):
        answer = asyncio.run(self.docs.look(dict(engine="../etc", topic="x")))
        self.assertTrue(answer.startswith("Choose one of"))
        from engine_tools import DOCS_FIELDS
        self.assertEqual(set(DOCS_FIELDS["engine"]["enum"]), set(engine_docs.SOURCES))


if __name__ == "__main__":
    unittest.main()
