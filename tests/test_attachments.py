import io, zipfile, unittest
from PIL import Image
from attachments import extract
from test_boundary import WorkerCase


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
