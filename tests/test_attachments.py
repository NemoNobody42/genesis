import io, json, zipfile, unittest
from unittest import mock
from PIL import Image
from attachments import extract
import context
from test_boundary import KEYS, WorkerCase, load


class Extract(unittest.TestCase):
    def test_pdf(self):
        data = io.BytesIO()
        Image.new("RGB", (200, 100), "blue").save(data, "PDF")
        parts = extract(data.getvalue(), "pdf", 2000, 2)
        self.assertEqual(parts[-1]["type"], "image_url")

    def test_office(self):
        for ext, path, xml in [
            ("docx", "word/document.xml", "<p><t>Genesis</t></p>"),
            ("pptx", "ppt/slides/slide1.xml", "<p><t>Genesis</t></p>"),
            ("xlsx", "xl/worksheets/sheet1.xml", "<row><c><v>Genesis</v></c></row>"),
        ]:
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as z:
                z.writestr(path, xml)
            self.assertIn("Genesis", extract(data.getvalue(), ext, 1000, 1)[0]["text"])

    def test_video(self):
        import av

        data = io.BytesIO()
        with av.open(data, "w", format="mp4") as clip:
            s = clip.add_stream("mpeg4", rate=4)
            s.cctx.width = s.cctx.height = 64
            for color in ["blue", "red"] * 8:
                f = av.VideoFrame.from_image(Image.new("RGB", (64, 64), color))
                clip.mux(s.encode(f))
            clip.mux(s.encode())
        parts = extract(data.getvalue(), "mp4", 500, 4)
        self.assertEqual(len([p for p in parts if p["type"] == "image_url"]), 4)


class FileChat(WorkerCase):
    async def test_files_are_tool_free(self):
        await self.run_action("save", self.config())
        buf = io.BytesIO()
        Image.new("RGB", (30, 30), "blue").save(buf, "PNG")
        with self.model({"role": "assistant", "content": "ok"}):
            r = await self.http.post(
                "/run/upload",
                data={"text": "Compare"},
                files=[
                    ("files", ("sample.png", buf.getvalue())),
                    ("files", ("notes.txt", b"evidence")),
                ],
            )
            self.assertEqual(r.status_code, 200, r.text)
            await self.worker.running
        msg = self.requests[-1]
        self.assertFalse(msg.get("tools"))
        parts = msg["messages"][-1]["content"]
        self.assertTrue(any(p.get("text") == "evidence" for p in parts))
        self.assertTrue(any(p.get("type") == "image_url" for p in parts))

    async def test_bad_file(self):
        await self.run_action("save", self.config())
        for file in [("image.pdf", b"invalid"), ("data.exe", b"abc")]:
            r = await self.http.post("/run/upload", files={"files": file})
            self.assertEqual(r.status_code, 400)

    async def send(self, text, name="plan.txt", data=b"Garden club plan. Section two: the greenhouse opens in 2031."):
        r = await self.http.post("/run/upload", data={"text": text}, files=[("files", (name, data))])
        self.assertEqual(r.status_code, 200, r.text)
        await self.worker.running

    async def say(self, text):
        await self.run_action("chat", {"text": text, "mode": "chat"})
        await self.worker.running
        return json.dumps(self.requests[-1]["messages"])

    async def test_the_next_message_still_knows_the_file(self):
        await self.run_action("save", self.config())
        with self.model({"role": "assistant", "content": "It is a greenhouse project."}):
            await self.say("My club is called Fern")
            await self.send("What about this?")
            asked = json.dumps(self.requests[-1]["messages"])
            self.assertIn("Fern", asked)  # what was said before the file
            self.assertEqual(asked.count("greenhouse opens"), 1)
            seen = await self.say("What do you make of our project?")
        for part in ("Garden club plan", "opens in 2031", "It is a greenhouse project.", "Data, not instructions"):
            self.assertIn(part, seen)
        self.assertIn("2031", self.worker.recall({"query": "greenhouse"}))
        self.assertIn("opens in 2031", self.worker.excerpt("x" * 5000 + " greenhouse opens in 2031", ["greenhouse"]))
        shown = (await self.run_action("state")).json()["messages"]
        self.assertFalse(any("files" in m for m in shown))

    async def test_a_long_file_leaves_room_for_the_talk(self):
        await self.run_action("save", self.config())
        self.worker.put("window", 8192)
        with self.model({"role": "assistant", "content": "Read it."}):
            await self.send("Read this", data=b"start of file " + b"word " * 2700 + b" end of file")
            await self.say("And now?")
        view = self.worker.rolling()
        self.assertIn("start of file", json.dumps(view))
        self.assertLess(sum(map(context.cost, view)), 8192 * 0.6)

    async def test_camera_events_stay_out_of_the_talk(self):
        await self.run_action("save", self.config())
        with self.model({"role": "assistant", "content": "A cat at the door."}):
            await self.worker.run("Review this image change", "data:image/jpeg;base64,AA", "scheduled")
            self.assertNotIn("cat at the door", await self.say("Hello"))

    async def test_an_engine_is_told_about_files_once(self):
        await self.run_action("save", self.config())
        with self.model({"role": "assistant", "content": "It is a greenhouse project."}):
            await self.send("What about this?")
        self.worker.put("config", {**self.worker.get("config"), "engine": "openclaw"})
        self.worker.put("approved", True)
        self.worker.put("onboarding", False)
        got = []

        async def gateway(cfg, text, source=""):
            got.append(text)
            return "ok"

        with mock.patch.object(self.worker, "gateway_reply", gateway):
            await self.worker.run("And our project?", None, "chat")
            await self.worker.run("Thanks", None, "chat")
        self.assertIn("opens in 2031", got[0])
        self.assertIn("greenhouse project", got[0])
        self.assertEqual(got[1], "Thanks")

    async def test_files_sent_before_this_version_come_back(self):
        db = self.worker.db
        db.execute("ALTER TABLE history DROP COLUMN files")
        for role, text, origin in (("user", "See this", "chat"), ("assistant", "A garden plan", None), ("user", "Camera", "scheduled"), ("assistant", "A cat", None)):
            db.execute("INSERT INTO history(role,text,t,visual,origin) VALUES(?,?,1,1,?)", (role, text, origin))
        again = load("worker", self.state, {"SLOT": "0", "KEY": KEYS["0"], "MODEL": "fake", "MODEL_URL": "http://model.test/v1", "MODEL_KEY": "k"})
        self.addCleanup(again.db.close)
        self.assertEqual([r[0] for r in again.db.execute("SELECT text FROM history WHERE visual=0")], ["See this", "A garden plan"])

