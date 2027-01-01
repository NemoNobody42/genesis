"""Bounded local file extraction. Invoked as a short-lived process without credentials."""

import asyncio
import os
import base64, io, json, re, sys, zipfile

TEXT = "txt md csv tsv json jsonl log yaml yml xml html css js ts py sh ini toml sql srt vtt".split()
IMAGE = "png jpg jpeg gif webp bmp tif tiff".split()
MOVIE = "mp4 m4v mov avi webm mkv".split()
OFFICE = "docx pptx xlsx".split()
FORMATS = TEXT + IMAGE + MOVIE + OFFICE + ["pdf"]


def picture(im, width):
    if im.width * im.height > 40000000:
        raise ValueError
    im.thumbnail((width, width))
    dst = io.BytesIO()
    im.convert("RGB").save(dst, "JPEG", quality=84)
    return dict(
        type="image_url",
        image_url={
            "url": "data:image/jpeg;base64," + base64.b64encode(dst.getvalue()).decode()
        },
    )


def office(data, ext):
    from defusedxml.ElementTree import fromstring

    def tag(n):
        return n.tag.split("}")[-1]

    def strings(n):
        return "".join(el.text or "" for el in n.iter() if tag(el) == "t")

    with zipfile.ZipFile(data) as z:
        if (
            len(z.infolist()) > 2000
            or sum(i.file_size for i in z.infolist()) > 60000000
        ):
            raise ValueError

        def root(key):
            if z.getinfo(key).file_size > 8000000:
                raise ValueError
            return fromstring(z.read(key))

        if ext == "docx":
            for p in root("word/document.xml").iter():
                if tag(p) == "p":
                    yield strings(p)
            return
        prefix = "ppt/slides/slide" if ext == "pptx" else "xl/worksheets/sheet"
        names = [k for k in z.namelist() if re.fullmatch(prefix + r"\d+\.xml", k)]
        shared = []
        if ext == "xlsx" and "xl/sharedStrings.xml" in z.namelist():
            shared = [strings(i) for i in root("xl/sharedStrings.xml")]
        for key in sorted(names, key=lambda k: int(k[len(prefix) : -4])):
            yield key.split("/")[-1]
            for el in root(key).iter():
                if ext == "pptx" and tag(el) == "p":
                    yield strings(el)
                if ext == "xlsx" and tag(el) == "row":
                    row = []
                    for cell in el:
                        v = next((x.text for x in cell if tag(x) == "v"), None)
                        if v is not None and cell.get("t") == "s":
                            v = shared[int(v)]
                        row.append(cell.get("r", "") + "=" + (v or strings(cell)))
                    yield "\t".join(row)


def extract(raw, ext, budget, frames):
    data = io.BytesIO(raw)
    result = []

    def label(s):
        result.append({"type": "text", "text": s})

    if ext in TEXT:
        text = raw.decode("utf-8-sig")
        if "\x00" in text:
            raise ValueError
        label(text[:budget] + ("\n[Text truncated]" if len(text) > budget else ""))
    elif ext in OFFICE:
        text = ""
        for line in office(data, ext):
            text += line + "\n"
            if len(text) > budget:
                text = text[:budget] + "\n[Document truncated]"
                break
        if text.strip():
            label(text)
    elif ext in IMAGE:
        from PIL import Image, ImageOps

        with Image.open(
            data, formats=["JPEG", "PNG", "GIF", "WEBP", "BMP", "TIFF"]
        ) as im:
            if im.width * im.height > 40000000:
                raise ValueError
            label("Still image (first frame)")
            result.append(picture(ImageOps.exif_transpose(im), 1280))
    elif ext == "pdf":
        import pypdfium2 as pdf

        doc = pdf.PdfDocument(raw)
        pages = min(len(doc), 40)
        label(
            f"PDF: {len(doc)} pages. Text from up to {pages} pages; previews of first {min(pages, frames)}."
        )
        for i in range(pages):
            page = doc[i]
            text = page.get_textpage().get_text_bounded()
            if budget and text.strip():
                label(f"Page {i + 1}: " + text[:budget])
                budget = max(0, budget - len(text))
                if not budget:
                    label("[PDF text limit reached]")
            if i < frames:
                label(f"Page {i + 1} preview")
                result.append(
                    picture(page.render(scale=960 / max(page.get_size())).to_pil(), 960)
                )
            page.close()
        doc.close()
    elif ext in MOVIE:
        import av

        fmt = {"webm": "matroska", "mkv": "matroska", "avi": "avi"}.get(ext, "mov")
        with av.open(
            data,
            format=fmt,
            options={"protocol_whitelist": "none", "enable_drefs": "0"},
        ) as clip:
            stream = clip.streams.video[0]
            stream.cctx.thread_count = 2
            duration = (
                float(stream.duration * stream.time_base)
                if stream.duration
                else (clip.duration or 0) / av.time_base
            )
            if duration <= 0 or stream.cctx.width * stream.cctx.height > 16777216:
                raise ValueError
            seen = set()
            for i in range(frames):
                t = duration * i / frames
                clip.seek(
                    int(t / stream.time_base) + (stream.start_time or 0), stream=stream
                )
                for frame in clip.decode(stream):
                    if frame.time is None:
                        continue
                    when = frame.time - float(
                        (stream.start_time or 0) * stream.time_base
                    )
                    if when + 0.03 < t:
                        continue
                    if frame.pts not in seen:
                        label(
                            f"Sample at {when:.2f}s of {duration:.2f}s. Visual frames only; no audio."
                        )
                        result.append(picture(frame.to_image(), 768))
                        seen.add(frame.pts)
                    break
    if not result:
        raise ValueError
    return result


def squeeze(raws):
    """Pictures for the archive: at most 1280 pixels wide or high, as WebP. None for one that cannot be read."""
    from PIL import Image, ImageOps

    out = []
    for raw in raws:
        try:
            with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
                if im.width * im.height > 40000000:
                    raise ValueError
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA") or "transparency" in im.info:  # a chart without a background is meant for paper
                    im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im.convert("RGBA"))
                im = im.convert("RGB")
                im.thumbnail((1280, 1280))
                dst = io.BytesIO()
                im.save(dst, "WEBP", quality=78, method=4)
            out.append(dict(data=base64.b64encode(dst.getvalue()).decode(), width=im.width, height=im.height))
        except Exception:
            out.append(None)
    return out


async def pack(raws):
    """`squeeze` in the same kind of process as `unpack`."""
    done = await limited(json.dumps([base64.b64encode(r).decode() for r in raws]).encode(), "squeeze")
    return done or [None] * len(raws)


async def unpack(raw, ext, budget, frames):
    """`extract`, or None if it cannot be read."""
    return await limited(raw, ext, str(budget), str(frames))


async def limited(raw, *args):
    """A separate, limited process, because files can be made to break what opens them."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", __file__, *args,
        env={k: v for k, v in os.environ.items() if k in ("SystemRoot", "SYSTEMROOT", "PATH", "TEMP", "TMP")},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await proc.communicate(raw)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    return None if proc.returncode else json.loads(output)


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (18, 20))
        resource.setrlimit(resource.RLIMIT_AS, (720 * 1024**2, 720 * 1024**2))
    try:
        given = sys.stdin.buffer.read()
        if sys.argv[1] == "squeeze":
            found = squeeze([base64.b64decode(p) for p in json.loads(given)])
        else:
            found = extract(given, sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
        print(json.dumps(found))
    except Exception:
        sys.exit(2)
