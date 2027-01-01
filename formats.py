"""Reads documents, tables, slides, books, mail, archives and data as text. Adapted from Noesis.

Everything comes out as light Markdown, which both a model and the document window can use. What cannot be read
raises Unreadable with words the owner can act on. Files are untrusted: `attachments` runs this in its limited
process, XML goes through defusedxml, and nothing is unpacked beyond a fixed size.
"""
import bz2
import email
import email.policy
import gzip
import io
import json
import lzma
import posixpath
import re
import sqlite3
import tarfile
import zipfile
from datetime import datetime, timedelta
from html.parser import HTMLParser

MOST = 3_000_000  # characters taken from one file
UNPACKED = 60_000_000  # bytes taken out of anything compressed
WORD, SHEET, SLIDES = "docx docm dotx dotm".split(), "xlsx xlsm xltx xltm".split(), "pptx pptm ppsx ppsm potx".split()
OPEN = "odt ott ods ots odp otp".split()
PACKED, TARS = "gz tgz bz2 tbz2 xz txz".split(), ["tar"]
ARCHIVES = ["zip", *TARS, *PACKED]
DATA = "db sqlite sqlite3".split()
OTHER = ["rtf", "epub", "eml", "ipynb"]
OLD = dict(doc="docx", dot="docx", xls="xlsx", xlsb="xlsx", ppt="pptx", pps="pptx", pages="pdf", numbers="xlsx", key="pdf", msg="eml", mobi="epub", wpd="docx")
READS = WORD + SHEET + SLIDES + OPEN + OTHER + DATA + ARCHIVES


class Unreadable(ValueError):
    """Why a file cannot be read, for the owner and the agent."""


class Out:
    """Collects text up to the limit."""

    def __init__(self):
        self.parts, self.size = [], 0

    def add(self, text):
        if self.size > MOST:
            return False
        self.parts.append(text[: MOST - self.size + 1])
        self.size += len(text) + 1
        return True

    def text(self):
        return "\n".join(self.parts).strip() + (f"\n\n[Reading stopped after {MOST:,} characters]" if self.size > MOST else "")


# What a file is

MAGIC = [
    (b"%PDF", "a PDF"), (b"PK\x03\x04", "a zip archive"), (b"7z\xbc\xaf\x27\x1c", "a 7-Zip archive"), (b"Rar!", "a RAR archive"),
    (b"\xd0\xcf\x11\xe0", "an old Microsoft Office file"), (b"MZ", "a Windows program"), (b"\x7fELF", "a Linux program"), (b"\xcf\xfa\xed\xfe", "a macOS program"),
    (b"PAR1", "a Parquet data file"), (b"\x93NUMPY", "a NumPy array"), (b"\x89HDF", "an HDF5 data file"), (b"wOF", "a font"), (b"\x00\x01\x00\x00", "a font"), (b"OTTO", "a font"),
    (b"\x80\x04", "a Python pickle"), (b"\x80\x05", "a Python pickle"), (b"AC10", "an AutoCAD drawing"), (b"glTF", "a 3D model"), (b"8BPS", "a Photoshop file"),
]


def sniff(raw):
    """The ending that fits the contents, or "" when they do not say."""
    for start, ending in ((b"%PDF", "pdf"), (b"SQLite format 3\x00", "sqlite"), (b"{\\rtf", "rtf"), (b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"),
                          (b"II*\x00", "tif"), (b"MM\x00*", "tif"), (b"\x1f\x8b", "gz"), (b"BZh", "bz2"), (b"\xfd7zXZ\x00", "xz"), (b"\x1aE\xdf\xa3", "mkv"),
                          (b"ID3", "mp3"), (b"OggS", "ogg"), (b"fLaC", "flac")):
        if raw.startswith(start):
            return ending
    if raw[:4] == b"RIFF":
        return {b"WAVE": "wav", b"AVI ": "avi", b"WEBP": "webp"}.get(raw[8:12], "")
    if raw[4:8] == b"ftyp":
        return "" if raw[8:12] in (b"heic", b"heix", b"mif1", b"avif") else "m4a" if raw[8:11] == b"M4A" else "mp4"
    if raw[257:262] == b"ustar":
        return "tar"
    if raw.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = set(z.namelist())
                for key, ending in (("word/document.xml", "docx"), ("xl/workbook.xml", "xlsx"), ("ppt/presentation.xml", "pptx"), ("META-INF/container.xml", "epub")):
                    if key in names:
                        return ending
                if "content.xml" in names and "mimetype" in names:
                    kind = z.open("mimetype").read(200)
                    return "ods" if b"spreadsheet" in kind else "odp" if b"presentation" in kind else "odt"
                return "zip"
        except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError):
            return ""
    return ""


def binary(raw):
    sample = raw[:8192]
    return b"\x00" in sample or sum(b < 32 and b not in (8, 9, 10, 12, 13, 27) for b in sample) > len(sample) / 10


def decode(raw):
    """Text in the encodings that turn up, or None when it is not text."""
    for mark, codec in ((b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if raw.startswith(mark):
            return raw[len(mark) :].decode(codec, "replace")
    even, odd = raw[:4096:2], raw[1:4096:2]
    if len(odd) >= 4:  # Windows tools often leave the mark out
        if odd.count(0) > 0.9 * len(odd) and even.count(0) < 0.05 * len(even):
            return raw.decode("utf-16-le", "replace")
        if even.count(0) > 0.9 * len(even) and odd.count(0) < 0.05 * len(odd):
            return raw.decode("utf-16-be", "replace")
    if binary(raw):
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def describe(raw, ending=""):
    """Why nothing here reads it, with a way on where there is one."""
    if ending in OLD:
        return f"it is in the old or closed .{ending} format. Save it as .{OLD[ending]} and send that"
    if raw[4:8] == b"ftyp":
        return "it is a HEIC or AVIF picture. Save it as JPEG or PNG and send that"
    what = next((words for start, words in MAGIC if raw.startswith(start)), "")
    if what.endswith("archive"):
        return f"it is {what}, damaged or of a kind that is not read. Send a .zip"
    return f"it is {what}" if what else "its contents are not text or any format read here"


def clip(data):
    if len(data) > UNPACKED:
        raise Unreadable(f"it unpacks to more than {UNPACKED // 1_000_000} MB")
    return data


def unpack(raw, ending):
    opener = gzip.open if ending in ("gz", "tgz") else bz2.BZ2File if ending in ("bz2", "tbz2") else lzma.LZMAFile
    try:
        with opener(io.BytesIO(raw)) as f:
            return clip(f.read(UNPACKED + 1))
    except (OSError, EOFError, lzma.LZMAError):
        raise Unreadable("the compressed file is damaged") from None


# Parts of Office, OpenDocument and book files

def tag(el):
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def attr(el, name, default=None):
    return next((v for k, v in el.items() if k.rsplit("}", 1)[-1] == name), default)


def kids(el, name):
    return [c for c in el if tag(c) == name]


def first(el, name):
    return next((c for c in el.iter() if tag(c) == name), None)


class Box:
    """A zip that holds one document."""

    def __init__(self, raw):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            raise Unreadable("it is damaged or has a password") from None
        self.names = set(self.zip.namelist())
        if len(self.names) > 5000 or sum(i.file_size for i in self.zip.infolist()) > 4 * UNPACKED:
            raise Unreadable("it unpacks to too much")

    def bytes(self, name):
        try:
            with self.zip.open(name) as f:
                return clip(f.read(UNPACKED + 1))
        except (KeyError, RuntimeError, zipfile.BadZipFile, NotImplementedError, OSError, EOFError):
            raise Unreadable("it is damaged or has a password") from None

    def xml(self, name):
        from defusedxml.common import DefusedXmlException
        from defusedxml.ElementTree import ParseError, fromstring

        data = self.bytes(name)
        if len(data) > 25_000_000:
            raise Unreadable("one of its parts is too large")
        try:
            return fromstring(data)
        except (ParseError, DefusedXmlException):
            raise Unreadable("it is damaged") from None

    def links(self, part):
        """The parts this one refers to, by reference."""
        folder, name = posixpath.split(part)
        rels = f"{folder}/_rels/{name}.rels"
        if rels not in self.names:
            return {}
        return {r.get("Id"): r.get("Target", "").lstrip("/") if r.get("Target", "").startswith("/") else posixpath.normpath(posixpath.join(folder, r.get("Target", "")))
                for r in self.xml(rels) if r.get("TargetMode") != "External"}

    def numbered(self, pattern):
        found = [(int(m[1]), n) for n in self.names if (m := re.fullmatch(pattern, n))]
        return [n for _, n in sorted(found)]


def cell(text):
    return " ".join(str(text).split()).replace("|", "/")


def grid(rows, out, head=None):
    """A Markdown table. The first row is its head unless one is given."""
    width = max(map(len, [*rows, head or []]), default=0)
    if not width:
        return
    if head is None:
        head, rows = rows[0], rows[1:]
    for row in [head, ["---"] * width, *rows]:
        if not out.add("| " + " | ".join(cell(c) for c in [*row, *[""] * (width - len(row))]) + " |"):
            return
    out.add("")


def letters(index):
    text = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        text = chr(65 + rest) + text
    return text


def sheet(name, rows, out):
    """Rows as (number, cells), with the letters and numbers a spreadsheet shows, so a cell can be named."""
    rows = [(n, cells) for n, cells in rows if any(str(c).strip() for c in cells)]
    out.add(f"## Sheet: {name}\n")
    if not rows:
        out.add("(empty)\n")
        return
    grid([[str(n), *cells] for n, cells in rows], out, ["", *(letters(i) for i in range(max(len(c) for _, c in rows)))])


# Word

def sentence(p):
    parts = []

    def walk(el):
        for c in el:
            kind = tag(c)
            if kind in ("Fallback", "del", "instrText"):  # a second copy, a tracked deletion, a field's code
                continue
            if kind == "t":
                parts.append(c.text or "")
            elif kind in ("tab", "br", "cr", "noBreakHyphen"):
                parts.append({"tab": "\t", "noBreakHyphen": "-"}.get(kind, "\n"))
            elif kind != "pPr":
                walk(c)

    walk(p)
    return "".join(parts)


def paragraph(el, out):
    kind = tag(el)
    if kind == "p":
        text, about = sentence(el), next(iter(kids(el, "pPr")), None)
        style = next((attr(s, "val", "") for s in about if tag(s) == "pStyle"), "") if about is not None else ""
        level = re.match(r"(?i)heading\s*(\d)", style)
        if text.strip():
            if level or style.lower() == "title":
                text = "#" * min(int(level[1]) if level else 1, 4) + " " + text
            elif style.lower().startswith("list") or about is not None and kids(about, "numPr"):
                text = "- " + text
            out.add(text + ("" if text.startswith("- ") else "\n"))
    elif kind == "tbl":
        grid([[" ".join(sentence(p) for p in c.iter() if tag(p) == "p") for c in kids(row, "tc")] for row in kids(el, "tr")], out)
    elif kind in ("sdt", "sdtContent", "body", "document", "ins"):
        for c in el:
            paragraph(c, out)


def word(raw):
    box, out = Box(raw), Out()
    paragraph(box.xml("word/document.xml"), out)
    for part, title in (("footnotes", "Footnotes"), ("endnotes", "Endnotes"), ("comments", "Comments")):
        if f"word/{part}.xml" in box.names:
            notes = [t for p in box.xml(f"word/{part}.xml").iter() if tag(p) == "p" and (t := sentence(p).strip())]
            if notes:
                out.add(f"\n## {title}\n\n" + "\n".join("- " + n for n in notes))
    return out.text()


# Excel

def dated(code):
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
    return bool(re.search(r"[dmyhs]", code)) and "general" not in code


def number(text):
    try:
        value = float(text)
    except ValueError:
        return text
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def moment(serial, since1904):
    value = (datetime(1904, 1, 1) if since1904 else datetime(1899, 12, 30)) + timedelta(seconds=round(serial * 86400))
    return value.date().isoformat() if serial == int(serial) else value.isoformat(sep=" ", timespec="seconds")


def excel(raw):
    box, out, shared, dates, old = Box(raw), Out(), [], set(), False
    if "xl/sharedStrings.xml" in box.names:
        for item in kids(box.xml("xl/sharedStrings.xml"), "si"):
            shared.append("".join(t.text or "" for part in [item, *kids(item, "r")] for t in kids(part, "t")))
    if "xl/styles.xml" in box.names:
        styles = box.xml("xl/styles.xml")
        own = {f.get("numFmtId"): f.get("formatCode", "") for f in styles.iter() if tag(f) == "numFmt"}
        for i, xf in enumerate(first(styles, "cellXfs") if first(styles, "cellXfs") is not None else []):
            code = xf.get("numFmtId", "0")
            if dated(own[code]) if code in own else code in {*map(str, range(14, 23)), "45", "46", "47"}:
                dates.add(str(i))
    if "xl/workbook.xml" in box.names:
        book, links = box.xml("xl/workbook.xml"), box.links("xl/workbook.xml")
        about = first(book, "workbookPr")
        old = about is not None and about.get("date1904") in ("1", "true")
        sheets = [(s.get("name", "?") + (" (hidden)" if "idden" in s.get("state", "") else ""), links.get(attr(s, "id"))) for s in book.iter() if tag(s) == "sheet"]
    else:
        sheets = [(posixpath.basename(n)[:-4], n) for n in box.numbered(r"xl/worksheets/sheet(\d+)\.xml")]
    for name, part in sheets:
        if part not in box.names or "/worksheets/" not in part:
            out.add(f"## Sheet: {name}\n\n(a chart, without cells)\n")
            continue
        rows = []
        for row in (r for r in box.xml(part).iter() if tag(r) == "row"):
            cells = {}
            for place, c in enumerate(kids(row, "c")):
                ref, kind = re.match(r"[A-Z]{1,3}", c.get("r", "")), c.get("t")
                column = place
                if ref:
                    column = 0
                    for ch in ref[0]:
                        column = column * 26 + ord(ch) - 64
                    column -= 1
                value = next((v.text or "" for v in kids(c, "v")), "")
                if kind == "s":
                    value = shared[int(value)] if value.isdigit() and int(value) < len(shared) else ""
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter() if tag(t) == "t")
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
                elif kind in (None, "n") and value:
                    try:
                        value = moment(float(value), old) if c.get("s") in dates else number(value)
                    except (ValueError, OverflowError):
                        pass
                formula = next((f.text for f in kids(c, "f") if f.text), None)
                cells[column] = f"{value} (={formula})".strip() if formula else value
            used = [k for k, v in cells.items() if v]
            if used:
                rows.append((int(row.get("r") or len(rows) + 1), [cells.get(i, "") for i in range(max(used) + 1)]))
        sheet(name, rows, out)
    return out.text()


# PowerPoint

def drawn(root):
    lines = ["".join(t.text or "" for t in p.iter() if tag(t) == "t") for p in root.iter() if tag(p) == "p"]
    return [line for line in lines if line.strip()]


def slides(raw):
    box, out = Box(raw), Out()
    parts = []
    if "ppt/presentation.xml" in box.names:
        links = box.links("ppt/presentation.xml")
        parts = [links.get(next((v for k, v in s.items() if k.endswith("}id")), None)) for s in box.xml("ppt/presentation.xml").iter() if tag(s) == "sldId"]
    parts = [p for p in parts if p in box.names] or box.numbered(r"ppt/slides/slide(\d+)\.xml")
    for n, part in enumerate(parts, 1):
        out.add(f"## Slide {n}\n\n" + ("\n\n".join(drawn(box.xml(part))) or "(no text)") + "\n")
        for notes in (v for v in box.links(part).values() if "notesSlide" in v and v in box.names):
            said = [line for line in drawn(box.xml(notes)) if not line.strip().isdigit()]  # its page number
            if said:
                out.add("Speaker notes: " + " ".join(said) + "\n")
    return out.text()


# OpenDocument

def spoken(el):
    parts = [el.text or ""]
    for c in el:
        kind = tag(c)
        if kind == "s":
            parts.append(" " * min(int(attr(c, "c", 1)), 100))
        elif kind in ("tab", "line-break"):
            parts.append("\t" if kind == "tab" else "\n")
        elif kind not in ("note", "annotation"):
            parts.append(spoken(c))
        parts.append(c.tail or "")
    return "".join(parts)


def lattice(table):
    rows, n = [], 0
    for row in (r for r in table.iter() if tag(r) == "table-row"):
        cells = []
        for c in row:
            if tag(c) in ("table-cell", "covered-table-cell"):
                text = "\n".join(spoken(p) for p in c.iter() if tag(p) == "p") or attr(c, "value", "")
                cells += [text] * min(int(attr(c, "number-columns-repeated", 1)), 200 if text else 1000)
        while cells and not cells[-1].strip():
            cells.pop()
        again = int(attr(row, "number-rows-repeated", 1))
        for i in range(min(again, 200) if cells else 0):
            rows.append((n + i + 1, cells))
        n += again
    return rows


def open_block(el, out):
    kind = tag(el)
    if kind == "h":
        out.add("#" * min(int(attr(el, "outline-level", 1)), 4) + " " + spoken(el) + "\n")
    elif kind == "p":
        if (text := spoken(el)).strip():
            out.add(text + "\n")
    elif kind == "list":
        for p in el.iter():
            if tag(p) in ("p", "h"):
                out.add("- " + spoken(p))
        out.add("")
    elif kind == "table":
        grid([cells for _, cells in lattice(el)], out)
    elif kind in ("text", "section", "index-body", "table-of-content"):
        for c in el:
            open_block(c, out)


def opened(raw):
    box, out = Box(raw), Out()
    body = first(box.xml("content.xml"), "body")
    for part in body if body is not None else []:
        if tag(part) == "spreadsheet":
            for table in kids(part, "table"):
                sheet(attr(table, "name", "?"), lattice(table), out)
        elif tag(part) in ("presentation", "drawing"):
            for n, page in enumerate(kids(part, "page"), 1):
                out.add(f"## Slide {n}\n\n" + ("\n\n".join(t for p in page.iter() if tag(p) == "p" and (t := spoken(p)).strip()) or "(no text)") + "\n")
        else:
            open_block(part, out)
    return out.text()


# Rich text

RTF = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)", re.I | re.S)
RTF_SKIP = set("fonttbl colortbl stylesheet info pict object header footer headerl headerr footerl footerr xmlnstbl themedata colorschememapping latentstyles datastore "
    "listtable listoverridetable rsidtbl generator fldinst filetbl revtbl mmathPr pgdsctbl listtext pntext bkmkstart bkmkend nonshppict shpinst userprops wgrffmtfilter "
    "panose falt operator author title".split())
RTF_CHARS = dict(par="\n\n", sect="\n\n", page="\n\n", line="\n", tab="\t", emdash="\u2014", endash="\u2013", bullet="\u2022", lquote="\u2018", rquote="\u2019",
    ldblquote="\u201c", rdblquote="\u201d", cell=" | ", row="\n", nestcell=" | ")


def rich(raw):
    text = raw.decode("latin-1")
    page = re.search(r"\\ansicpg(\d+)", text[:2000])
    page = "cp" + page[1] if page else "cp1252"
    try:
        b"a".decode(page)
    except LookupError:
        page = "cp1252"
    stack, hidden, width, skip, out = [], False, 1, 0, []
    for m in RTF.finditer(text):
        name, arg, code, char, brace, plain = m.groups()
        if brace:
            skip = 0
            if brace == "{":
                stack.append((width, hidden))
            elif stack:
                width, hidden = stack.pop()
        elif char:
            skip = 0
            if char == "*":
                hidden = True
            elif not hidden:
                out.append({"~": " ", "_": "-", "-": "", "\r": "\n"}.get(char, char))
        elif name:
            skip = 0
            if name in RTF_SKIP:
                hidden = True
            elif not hidden:
                if name in RTF_CHARS:
                    out.append(RTF_CHARS[name])
                elif name == "uc":
                    width = int(arg or 1)
                elif name == "u" and arg:
                    out.append(chr(int(arg) % 0x10000))
                    skip = width
        elif code or plain:
            if skip:
                skip -= 1
            elif not hidden:
                out.append(bytes([int(code, 16)]).decode(page, "replace") if code else plain)
    # Two halves of one character come as two codes.
    text = "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:MOST]


# Books and mail

class Words(HTMLParser):
    """The words of a page, without its scripts and styles."""

    HIDDEN = ("script", "style", "head", "template")

    def __init__(self):
        super().__init__()
        self.out, self.depth = [], 0

    def handle_starttag(self, name, attrs):
        if name in self.HIDDEN:
            self.depth += 1
        elif re.fullmatch("h[1-4]", name):
            self.out.append("\n\n" + "#" * int(name[1]) + " ")
        elif name == "li":
            self.out.append("\n- ")
        elif name in ("p", "div", "tr", "table", "ul", "ol", "blockquote", "section"):
            self.out.append("\n\n")
        elif name == "br":
            self.out.append("\n")
        elif name in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, name):
        if name in self.HIDDEN:
            self.depth = max(0, self.depth - 1)
        elif re.fullmatch("h[1-4]|p|div|table", name):
            self.out.append("\n\n")

    def handle_data(self, data):
        if not self.depth:
            self.out.append(re.sub(r"\s+", " ", data))


def page(markup):
    reader = Words()
    reader.feed(markup if isinstance(markup, str) else decode(markup) or "")
    reader.close()
    return re.sub(r"[ \t]*\n[ \t]*(\n[ \t]*)+", "\n\n", "".join(reader.out)).strip()


def book(raw):
    box, out = Box(raw), Out()
    root = first(box.xml("META-INF/container.xml"), "rootfile")
    path = attr(root, "full-path", "") if root is not None else ""
    opf = box.xml(path)
    items = {i.get("id"): posixpath.normpath(posixpath.join(posixpath.dirname(path), i.get("href", ""))) for i in opf.iter() if tag(i) == "item"}
    title = first(opf, "title")
    if title is not None and title.text:
        out.add(f"# {title.text}\n")
    for ref in (r for r in opf.iter() if tag(r) == "itemref"):
        part = items.get(ref.get("idref"))
        if part in box.names and (text := page(box.bytes(part))) and not out.add(text + "\n"):
            break
    return out.text()


def letter(raw):
    message = email.message_from_bytes(raw, policy=email.policy.default)
    lines = [f"- {h}: {cell(message[h])}" for h in ("From", "To", "Cc", "Date", "Subject") if message[h]]
    body = message.get_body(("plain", "html"))
    if not lines and body is None:
        raise Unreadable("it is not a mail message")
    if body is not None:
        text = body.get_content()
        lines += ["", page(text) if body.get_content_type() == "text/html" else text.strip()]
    files = [p.get_filename() for p in message.iter_attachments() if p.get_filename()]
    if files:
        lines += ["", "## Files with this mail", "", *("- " + cell(f) for f in files)]
    return "\n".join(lines).strip()[:MOST]


# Data

def notebook(raw):
    try:
        found = json.loads(decode(raw) or "")
        cells, language = found["cells"], found.get("metadata", {}).get("kernelspec", {}).get("language", "")
        out = Out()
        for c in cells:
            text = "".join(c.get("source") or [])
            if text.strip():
                out.add((f"```{language}\n{text}\n```" if c.get("cell_type") == "code" else text) + "\n")
            for o in c.get("outputs") or []:
                said = o.get("text") or (o.get("data") or {}).get("text/plain") or ""
                if "".join(said).strip():
                    out.add("Output:\n```\n" + "".join(said)[:4000] + "\n```\n")
        return out.text()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Unreadable("it is not a complete notebook") from None


def database(raw):
    if raw[18:20] == b"\x02\x02":
        raw = raw[:18] + b"\x01\x01" + raw[20:]  # a copy in memory has no log beside it
    db, out = sqlite3.connect(":memory:"), Out()
    try:
        db.deserialize(raw)
        db.execute("PRAGMA trusted_schema=OFF")
        tables = db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 100").fetchall()
        out.add(f"Database with {len(tables)} tables. Each shows its first five rows.\n")
        for name, sql in tables:
            quoted = '"' + name.replace('"', '""') + '"'
            out.add(f"## {cell(name)}\n\n```\n{sql}\n```\n")
            try:
                rows = db.execute(f"SELECT * FROM {quoted} LIMIT 5")
                grid([["(bytes)" if isinstance(v, bytes) else str(v)[:200] for v in r] for r in rows], out, [d[0] for d in rows.description])
                out.add(f"Rows: {db.execute(f'SELECT count(*) FROM {quoted}').fetchone()[0]}\n")
            except sqlite3.Error:
                out.add("(its rows cannot be read)\n")
        return out.text()
    except sqlite3.Error:
        raise Unreadable("the database is damaged or has a password") from None
    finally:
        db.close()


# Archives

def inner(raw, ending):
    """What an archive or a mail holds, as {name: (size, reader)}."""
    try:
        if ending == "eml":
            parts = [p for p in email.message_from_bytes(raw, policy=email.policy.default).iter_attachments() if p.get_filename()]
            return {p.get_filename(): (None, lambda p=p: p.get_payload(decode=True) or b"") for p in parts}
        if ending == "tar":
            tar = tarfile.open(fileobj=io.BytesIO(raw))
            return {m.name: (m.size, lambda m=m: clip(tar.extractfile(m).read(UNPACKED + 1))) for m in tar if m.isfile()}
        z = zipfile.ZipFile(io.BytesIO(raw))
        return {i.filename: (i.file_size, lambda i=i: clip(z.open(i).read(UNPACKED + 1))) for i in z.infolist() if not i.is_dir()}
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError):
        raise Unreadable("the archive is damaged") from None


def contents(raw, ending):
    found = inner(raw, ending)
    return "\n".join([f"Archive with {len(found)} files:\n", *(f"- {cell(n)} ({size:,} bytes)" for n, (size, _) in list(found.items())[:300]), *(["- and more"] if len(found) > 300 else [])])


def settle(raw, ending):
    """The contents and the ending they are read as. What a file is counts for more than what it is called."""
    found = sniff(raw)
    if found in PACKED or (ending in PACKED and not found):
        raw = unpack(raw, found or ending)
        return raw, sniff(raw)
    if found == "zip" and ending and ending not in OLD:
        found = ending if ending in WORD + SHEET + SLIDES + OPEN + ["epub"] else "zip"
    return raw, found or ending


READERS = {**dict.fromkeys(WORD, word), **dict.fromkeys(SHEET, excel), **dict.fromkeys(SLIDES, slides), **dict.fromkeys(OPEN, opened), **dict.fromkeys(DATA, database),
    "rtf": rich, "epub": book, "eml": letter, "ipynb": notebook}


def text(raw, ending):
    """All the text in a file, for an ending that `settle` gave. Plain text comes back as it is."""
    if ending in ("zip", "tar"):
        return contents(raw, ending)
    if ending in READERS:
        try:
            return READERS[ending](raw)
        except Unreadable:
            raise
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, LookupError, OverflowError, RecursionError, zipfile.BadZipFile):
            raise Unreadable("it is damaged") from None
    plain = None if ending in OLD and raw.startswith(b"\xd0\xcf") else decode(raw)
    if plain is None:
        raise Unreadable(describe(raw, ending))
    return plain[:MOST]


def faulty(raw, ending):
    """Why this would not open as what its name says, or "". For files an agent hands to the owner."""
    from attachments import IMAGE, MOVIE, SOUND

    if not raw:
        return "it is empty"
    found = sniff(raw)
    if ending == "pdf":
        return "" if found == "pdf" and b"%%EOF" in raw[-2048:] else "it is not a complete PDF"
    if ending in WORD + SHEET + SLIDES + OPEN + ["epub", "zip"]:
        family = next((f for f in (WORD, SHEET, SLIDES, OPEN) if ending in f), [ending])
        if found not in family and ending != "zip":
            return f"it is not a real .{ending} file"
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(i.file_size for i in z.infolist()) < 4 * UNPACKED and z.testzip():
                    return "a part of it is damaged"
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
            return f"it is not a complete .{ending} file"
    elif ending in ("json", "ipynb"):
        try:
            json.loads(decode(raw) or "")
        except ValueError as exc:
            return "it is not valid JSON" + (f" (line {exc.lineno}: {exc.msg})" if isinstance(exc, json.JSONDecodeError) else "")
    elif ending == "svg":
        from defusedxml.common import DefusedXmlException
        from defusedxml.ElementTree import ParseError, fromstring

        try:
            return "" if tag(fromstring(raw)) == "svg" else "it is not a drawing"
        except (ParseError, DefusedXmlException) as exc:
            return f"it is not a valid drawing ({str(exc)[:80]})"
    elif ending in IMAGE + MOVIE + SOUND:
        return "it holds text and not what its name says" if not found and not binary(raw) else ""
    elif ending not in READS and decode(raw) is None:
        return "it is not text, as its name says"
    return ""
