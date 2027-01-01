"""Bounded local file extraction. Invoked as a short-lived process without credentials."""

import asyncio
import os
import base64, io, json, re, sys

if __name__ == "__main__":  # started apart from everything else, so Python does not look beside this file by itself
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import formats
from formats import Unreadable

TEXT = ("txt md csv tsv json jsonl log yaml yml xml html htm css js jsx ts tsx py sh ps1 bat ini toml conf sql srt vtt ics vcf rst tex diff "
    "go rs java kt swift c h cpp hpp cs rb php lua r pl").split()
IMAGE = "png jpg jpeg gif webp bmp tif tiff".split()
MOVIE = "mp4 m4v mov avi webm mkv".split()
SOUND = "mp3 wav ogg m4a flac".split()
OFFICE = formats.READS  # everything `formats` turns into text
FORMATS = TEXT + IMAGE + MOVIE + OFFICE + ["pdf", "svg"]
CUT = "\n[There is more. This is where it was cut.]"
PAGE = 12000  # characters in one answer of `read_document`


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


def extract(raw, ext, budget, frames):
    raw, ext = formats.settle(raw, ext)
    data = io.BytesIO(raw)
    result = []

    def label(s):
        result.append({"type": "text", "text": s})

    if ext in SOUND:
        raise Unreadable("sound cannot be listened to here")
    if ext in IMAGE:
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

        doc = pdf_open(pdf, raw)
        pages = min(len(doc), 40)
        label(
            f"PDF: {len(doc)} pages. Text from up to {pages} pages; previews of first {min(pages, frames)}."
        )
        read, cut = False, len(doc) > pages
        for i in range(pages):
            page = doc[i]
            text = page.get_textpage().get_text_bounded()
            read = read or bool(text.strip())
            if budget and text.strip():
                label(f"Page {i + 1}: " + text[:budget])
                cut = cut or len(text) > budget
                budget = max(0, budget - len(text))
            elif text.strip():
                cut = True
            if i < frames:
                label(f"Page {i + 1} preview")
                result.append(
                    picture(page.render(scale=960 / max(page.get_size())).to_pil(), 960)
                )
            page.close()
        doc.close()
        if not read:
            result.insert(1, {"type": "text", "text": "[This PDF holds no text. It is most likely a scan, so only the page previews show what it says.]"})
        elif cut:
            label(CUT.strip())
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
    else:
        text = formats.text(raw, ext)
        if text.strip():
            label(text[:budget] + (CUT if len(text) > budget else ""))
        else:
            raise Unreadable("there is no text in it")
    if not result:
        raise ValueError
    return result


def pdf_open(pdf, raw):
    try:
        return pdf.PdfDocument(raw)
    except pdf.PdfiumError as exc:
        raise Unreadable("it has a password" if "assword" in str(exc) else "it is damaged, or not a PDF") from None


def read(raw, ext, start, inside):
    """One stretch of everything a file says, and how long it is in all. `inside` names a file in an archive or a mail."""
    raw, ext = formats.settle(raw, ext)
    if inside:
        if ext not in ("zip", "tar", "eml"):
            raise Unreadable("there are no files inside it")
        files = formats.inner(raw, ext)
        if inside not in files:
            raise Unreadable("it holds no file with exactly that name. Read it without `inside` for the names")
        try:
            raw = files[inside][1]()
        except Unreadable:
            raise
        except Exception:
            raise Unreadable("that file is damaged or has a password") from None
        raw, ext = formats.settle(raw, inside.rsplit(".", 1)[-1].lower() if "." in inside else "")
    if ext in IMAGE + MOVIE + SOUND:
        raise Unreadable("it is a picture, video or sound, which has no text")
    if ext == "pdf":
        import pypdfium2 as pdf

        doc, parts, size = pdf_open(pdf, raw), [], 0
        for i in range(len(doc)):
            page = doc[i]
            said = page.get_textpage().get_text_bounded()
            page.close()
            if said.strip():
                parts.append(f"Page {i + 1}: {said}\n")
                size += len(said)
            if size > formats.MOST:
                break
        text = "".join(parts)
        if not text:
            raise Unreadable("it holds no text and is most likely a scan. Its page previews may be among the pictures")
    else:
        text = formats.text(raw, ext)
    return dict(text=text[start : start + PAGE], end=min(len(text), start + PAGE), total=len(text))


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
    try:
        return await opened(raw, ext, budget, frames)
    except Unreadable:
        return None


async def opened(raw, ext, budget, frames):
    """`extract`. Says why with Unreadable when it cannot be read."""
    return reason(await limited(raw, "extract", ext, str(budget), str(frames)))


async def pages(raw, ext, start=0, inside=""):
    """`read`, in the same kind of process."""
    return reason(await limited(raw, "read", ext, str(start), inside))


async def faulty(raw, ext):
    """Why a file would not open as what its name says, or ""."""
    return reason(await limited(raw, "check", ext))


def reason(found):
    if found is None:
        raise Unreadable("it is damaged, too large or takes too long to read")
    if isinstance(found, dict) and "why" in found:
        raise Unreadable(found["why"])
    return found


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
            kind, *args = sys.argv[1:]
            try:
                found = (extract(given, args[0], int(args[1]), int(args[2])) if kind == "extract"
                    else read(given, args[0], int(args[1]), args[2]) if kind == "read" else formats.faulty(given, args[0]))
            except Unreadable as exc:
                found = dict(why=str(exc))
        print(json.dumps(found))
    except Exception:
        sys.exit(2)
