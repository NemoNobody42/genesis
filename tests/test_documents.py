"""Agents can show pictures and documents in their chat, and nothing they show leaves it."""

import base64
import io
import json
import time
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi import FastAPI
from PIL import Image

import attachments
import documents
import integrations
from firewall import Refused
from test_boundary import HA, WorkerCase, fake_http


def png(color="red", size=(60, 40), mode="RGB"):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


DONE = {"role": "assistant", "content": "Here it is."}


class Shown(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.run_action("save", self.config())
        self.w = self.worker
        for k, v in (("approved", True), ("onboarding", False), ("active", True)):
            self.w.put(k, v)
        self.shelf = self.w.shelf

    async def chat(self, *replies, text="Show me"):
        with self.model(*replies):
            self.requests.clear()
            await self.run_action("chat", {"text": text})
            await self.w.running
        return (await self.run_action("state")).json()["messages"]

    async def test_a_written_document_comes_with_the_reply(self):
        rows = await self.chat(self.tool_call("write_document", {"name": "../plans/Garden plan.md", "content": "# Plan\n\n- Dig"}), DONE)
        self.assertEqual([(d["name"], d["size"]) for d in rows[-1]["documents"]], [("Garden plan.md", 13)])
        self.assertEqual((rows[-1]["text"], rows[0]["documents"]), ("Here it is.", []))
        self.assertEqual((await self.run_action("documents", {"command": "view", "id": 1})).json()["text"], "# Plan\n\n- Dig")
        got = (await self.run_action("documents", {"command": "get", "id": 1})).json()
        self.assertEqual(base64.b64decode(got["data"]), b"# Plan\n\n- Dig")
        # Shown once. The next reply starts empty, and the old one can be found, read and shown again.
        rows = await self.chat(self.tool_call("find_documents", {"query": "garden"}), self.tool_call("read_document", {"id": 1}), self.tool_call("show_in_chat", {"documents": [1]}), DONE)
        self.assertIn("- Dig", self.requests[-2]["messages"][-1]["content"])
        self.assertEqual([d["id"] for d in rows[-1]["documents"]], [1])
        self.assertEqual((await self.chat(DONE))[-1]["documents"], [])

    async def test_what_cannot_be_shown_is_refused_in_words(self):
        for name, args, why in (
            ("write_document", dict(name="run.exe", content="x"), "ending"), ("write_document", dict(name="noending", content="x"), "ending"),
            ("show_in_chat", dict(documents=[9]), "no document 9"), ("show_in_chat", dict(pictures=[9]), "no picture 9"),
        ):
            with self.assertRaises(Refused) as caught:
                await self.shelf.use(name, args)
            self.assertIn(why, str(caught.exception))
        for name, args in (("write_document", dict(name="a.md", content=" ")), ("show_in_chat", {}), ("show_in_chat", dict(documents=list(range(9)))), ("show_in_chat", dict(pictures="1"))):
            with self.assertRaises(ValueError):
                await self.shelf.use(name, args)
        self.assertEqual((self.shelf.waiting, self.shelf.size()), ([], (0, 0)))
        for body, code in (({"command": "get", "id": 4}, 404), ({"command": "get", "id": "1 OR 1"}, 404), ({"command": "x"}, 404)):
            self.assertEqual((await self.run_action("documents", body)).status_code, code)

    async def test_names_are_safe(self):
        for given, name in (("C:\\x\\a.md", "a.md"), ("/etc/b.txt", "b.txt"), ('q"<i>.csv', "qi.csv"), ("\u202egnp.md", "gnp.md"), (None, ""), (".env", ""), ("x" * 300 + ".md", "x" * 100 + ".md")):
            self.assertEqual(documents.proper(given), name)

    async def test_camera_picture_and_files_from_a_service(self):
        cam = dict(HA, ref="a", name="House", policy="allow", allow=["camera.door", "light.desk"], write=False)
        spec = (await integrations.call(cam))[0]["function"]
        self.assertEqual(spec["parameters"]["properties"]["action"]["enum"], ["state", "picture"])
        self.assertEqual((await integrations.call(dict(cam, allow=["light.desk"])))[0]["function"]["parameters"]["properties"]["action"]["enum"], ["state"])
        self.assertTrue(integrations.reads(cam, "home", dict(action="picture")))
        asked = []

        def house(req):
            asked.append(req.url.path)
            return httpx.Response(200, content=png(), headers={"content-type": "image/png"})

        with fake_http(integrations, house):
            text = await self.w.fetch(cam, "home", dict(entity="camera.door", action="picture"))
            with self.assertRaises(PermissionError):
                await self.w.fetch(cam, "home", dict(entity="light.desk", action="picture"))
            with self.assertRaises(PermissionError):
                await self.w.fetch(cam, "home", dict(entity="camera.other", action="picture"))
        self.assertEqual(asked, ["/api/camera_proxy/camera.door"])
        self.assertIn("Saved as picture 1", text)
        self.assertEqual(self.w.db.execute("SELECT count(*) FROM history").fetchone()[0], 0)  # not shown until it asks
        rows = await self.chat(self.tool_call("show_in_chat", {"pictures": [1]}), DONE)
        self.assertEqual([p["id"] for p in rows[-1]["pictures"]], [1])
        self.assertNotIn("Pictures with this message", json.dumps(self.w.rolling()))

        box = []
        integrations.brought.set(box)
        part = lambda **k: SimpleNamespace(**k)
        b64 = lambda b: base64.b64encode(b).decode()
        said = integrations.readable(SimpleNamespace(isError=False, structuredContent=None, content=[
            part(type="text", text="A chart"), part(type="image", data=b64(png()), mimeType="image/png"),
            part(type="resource", resource=part(uri="file:///out/report.pdf?x=1", blob=b64(b"%PDF"), mimeType="application/pdf")),
            part(type="image", data="not base64!", mimeType="image/png"), part(type="audio", data=b64(b"x"), mimeType="audio/odd")]))
        self.assertEqual([n for n, _ in box], ["image.png", "report.pdf"])
        self.assertEqual(said.count("saved"), 2)
        self.assertEqual(said.count("not shown"), 2)

    async def test_an_engine_sends_a_file_once(self):
        self.w.agent = "hermes"
        await self.run_action("engine", {"engine": "hermes"})
        app = FastAPI()
        self.w.engine_tools.install(app, lambda: "k", self.w.engine_ready, self.w.engine_listing, self.w.engine_use, None, self.shelf)
        self.w.comms.message_tools = mock.AsyncMock(return_value=([], {}))
        self.assertIn("send_file", {i["name"] for i in await self.w.engine_listing()})
        path = lambda text: text.split("http://bot0:8000", 1)[1].split("\n")[0]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://w") as web:
            self.assertEqual((await web.post("/send/guess", content=b"x")).status_code, 404)
            first = path(await self.w.engine_use("send_file", {"name": "chart.png"}))
            self.assertEqual((await web.post(first, content=png())).status_code, 200)
            self.assertEqual((await web.post(first, content=png("blue"))).status_code, 404)
            self.assertEqual((await web.post(path(await self.w.engine_use("send_file", {"name": "bad.png"})), content=b"no picture")).status_code, 422)
            notes = path(await self.w.engine_use("send_file", {"name": "notes.txt"}))
            self.assertEqual((await web.post(notes, content=b"hello")).status_code, 200)
            late = path(await self.w.engine_use("send_file", {"name": "late.txt"}))
            self.shelf.links = {k: (n, 1) for k, (n, _) in self.shelf.links.items()}
            self.assertEqual((await web.post(late, content=b"hello")).status_code, 404)
        with self.assertRaises(Refused):
            await self.w.engine_use("send_file", {"name": "tool.exe"})
        rows = (await self.run_action("state")).json()["messages"]  # nothing was being written, so each came by itself
        self.assertEqual([(len(r["pictures"]), [d["name"] for d in r["documents"]]) for r in rows], [(1, []), (0, ["notes.txt"])])
        # An engine on another machine cannot reach this address.
        self.w.put("config", {**self.w.get("config"), "engine": "outside"})
        self.assertNotIn("send_file", {i["name"] for i in await self.w.engine_listing()})

    async def test_files_from_the_owner_are_kept(self):
        with self.model(DONE):
            r = await self.http.post("/run/upload", files=[("files", ("list.csv", b"a,b\n1,2", "text/csv")), ("files", ("p.png", png(), "image/png"))], data={"text": "Read"})
            self.assertEqual(r.status_code, 200)
            await self.w.running
        row = (await self.run_action("state")).json()["messages"][0]
        self.assertEqual(([d["name"] for d in row["documents"]], len(row["pictures"])), (["list.csv"], 1))
        self.assertIn('"by": "the owner"', self.shelf.find({"query": "list"}))

    async def test_deleting_and_room(self):
        for i in range(3):
            self.shelf.keep(f"n{i}.txt", b"x" * 10)
        self.assertTrue((await self.run_action("documents", {"command": "delete", "id": 2})).json())
        listed = (await self.run_action("documents", {"command": "list", "query": ""})).json()
        self.assertEqual(([r["id"] for r in listed["rows"]], listed["count"]), ([3, 1], 2))
        with mock.patch.object(documents, "ROOM", 25):
            self.shelf.keep("n3.txt", b"x" * 10)
        self.assertEqual([r["id"] for r in self.shelf.search()], [4, 3])
        self.shelf.search("'); DROP TABLE documents; --")
        await self.run_action("delete", {"confirm": "Bot"})
        self.assertEqual(self.shelf.size(), (0, 0))

    async def test_a_chart_without_a_background_gets_a_white_one(self):
        (p,) = attachments.squeeze([png((0, 0, 0, 0), mode="RGBA")])
        with Image.open(io.BytesIO(base64.b64decode(p["data"]))) as im:
            self.assertGreater(min(im.convert("RGB").getpixel((5, 5))), 245)
