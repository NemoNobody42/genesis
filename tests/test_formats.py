"""Files become text by what they are, and a file that cannot be read says why."""

import asyncio
import gzip
import io
import json
import sqlite3
import tarfile
import unittest
import zipfile

import attachments
import documents
import formats
from firewall import Refused
from formats import Unreadable
from test_boundary import WorkerCase


def zipped(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
DOCX = zipped({"word/document.xml": '<w:document xmlns:w="w"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Plan</w:t></w:r></w:p>'
    '<w:p><w:pPr><w:numPr/></w:pPr><w:r><w:t>Dig</w:t></w:r><w:del><w:r><w:t>GONE</w:t></w:r></w:del></w:p><w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>Rake</w:t></w:r></w:p>'
    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Item</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Count</w:t></w:r></w:p></w:tc></w:tr>'
    '<w:tr><w:tc><w:p><w:r><w:t>Spade</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>2</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>',
    "word/comments.xml": '<w:comments xmlns:w="w"><w:comment><w:p><w:r><w:t>Check this</w:t></w:r></w:p></w:comment></w:comments>'})
XLSX = zipped({"xl/workbook.xml": f'<workbook {REL}><sheets><sheet name="Costs" sheetId="1" r:id="rId1"/><sheet name="Old" state="hidden" r:id="rId2"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>',
    "xl/sharedStrings.xml": "<sst><si><t>Seeds</t></si></sst>", "xl/styles.xml": '<styleSheet><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
    "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="2"><c r="A2" t="s"><v>0</v></c><c r="C2"><f>SUM(1,2)</f><v>3.0</v></c><c r="D2" s="1"><v>45000</v></c><c r="E2" s="1" t="n"><v>45000.60416666666</v></c></row></sheetData></worksheet>',
    "xl/worksheets/sheet2.xml": "<worksheet><sheetData/></worksheet>"})
PPTX = zipped({"ppt/presentation.xml": f'<p {REL}><sldIdLst><sldId id="256" r:id="b"/><sldId id="257" r:id="a"/></sldIdLst></p>',
    "ppt/_rels/presentation.xml.rels": '<Relationships><Relationship Id="a" Target="slides/slide1.xml"/><Relationship Id="b" Target="slides/slide2.xml"/></Relationships>',
    "ppt/slides/slide1.xml": "<s><p><t>Second</t></p></s>", "ppt/slides/slide2.xml": "<s><p><t>First</t></p></s>",
    "ppt/slides/_rels/slide2.xml.rels": '<Relationships><Relationship Id="n" Target="../notesSlides/notesSlide1.xml"/></Relationships>',
    "ppt/notesSlides/notesSlide1.xml": "<s><p><t>Say hello</t></p><p><t>1</t></p></s>"})
ODS = zipped({"mimetype": "application/vnd.oasis.opendocument.spreadsheet", "content.xml": '<d xmlns:t="t" xmlns:o="o"><o:body><o:spreadsheet><t:table t:name="One"><t:table-row>'
    '<t:table-cell><t:p>A</t:p></t:table-cell><t:table-cell t:number-columns-repeated="16000"/></t:table-row><t:table-row t:number-rows-repeated="1000000"><t:table-cell/></t:table-row></t:table></o:spreadsheet></o:body></d>'})
EPUB = zipped({"META-INF/container.xml": '<c><rootfile full-path="o/b.opf"/></c>', "o/b.opf": '<p><title>Ferns</title><item id="x" href="1.html"/><itemref idref="x"/></p>',
    "o/1.html": "<head><style>no{}</style></head><h1>One</h1><p>Green<script>bad()</script> leaves</p>"})
MAIL = b'From: a@x.test\nSubject: Hi\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary="q"\n\n--q\nContent-Type: text/html\n\n<p>See <b>this</b></p>\n--q\nContent-Type: text/plain\nContent-Disposition: attachment; filename="n.txt"\n\ninside\n--q--\n'
BOOK = json.dumps(dict(cells=[dict(cell_type="markdown", source=["# Title"]), dict(cell_type="code", source=["print(1)"], outputs=[dict(text=["1\n"])])], metadata={})).encode()


def base():
    db = sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE tools(name,n); INSERT INTO tools VALUES('rake',4)")
    return db.serialize()


def tar():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        info = tarfile.TarInfo("a/b.txt")
        info.size = 5
        t.addfile(info, io.BytesIO(b"hello"))
    return out.getvalue()


def said(raw, ending):
    return formats.text(*formats.settle(raw, ending))


class Readers(unittest.TestCase):
    def test_each_kind(self):
        for raw, ending, parts in (
            (DOCX, "docx", ("# Plan", "- Dig", "- Rake", "| Item | Count |\n| --- | --- |\n| Spade | 2 |", "## Comments", "Check this")),
            (XLSX, "xlsx", ("## Sheet: Costs", "|  | A | B | C | D | E |", "| 2 | Seeds |  | 3 (=SUM(1,2)) | 2023-03-15 | 2023-03-15 14:30:00 |", "## Sheet: Old (hidden)")),
            (PPTX, "pptx", ("## Slide 1\n\nFirst", "Speaker notes: Say hello\n", "## Slide 2\n\nSecond")),
            (ODS, "ods", ("## Sheet: One", "| 1 | A |")),
            (EPUB, "epub", ("# Ferns", "# One", "Green leaves")),
            (MAIL, "eml", ("- From: a@x.test", "See this", "- n.txt")),
            (BOOK, "ipynb", ("# Title", "print(1)", "Output:")),
            (base(), "db", ("## tools", "| rake | 4 |", "Rows: 1")),
            (rb"{\rtf1\ansi{\fonttbl{\f0 Arial;}}Caf\'e9 \u8364?\par Next}", "rtf", ("Caf\u00e9 \u20ac", "Next")),
            (tar(), "tgz", ("a/b.txt (5 bytes)",)),
            (gzip.compress(b"plain"), "gz", ("plain",)),
            ("caf\u00e9".encode("utf-16"), "txt", ("caf\u00e9",)), ("Windows".encode("utf-16-le"), "log", ("Windows",)), (b"caf\xe9", "txt", ("caf\u00e9",)),
        ):
            with self.subTest(ending):
                text = said(raw, ending)
                for part in parts:
                    self.assertIn(part, text)
                self.assertNotIn("GONE", text)
                self.assertNotIn("bad()", text)

    def test_the_contents_count_and_not_the_name(self):
        for raw, name, kind in ((DOCX, "pdf", "docx"), (XLSX, "", "xlsx"), (b"%PDF-1.4", "txt", "pdf"), (base(), "bin", "sqlite"), (PPTX, "ppt", "pptx"), (ODS, "ods", "ods"), (b"hello", "", "")):
            self.assertEqual(formats.settle(raw, name)[1], kind)
        self.assertIn("plain words", said(b"plain words", "doc"))

    def test_why_not(self):
        bomb = gzip.compress(bytes(formats.UNPACKED + 10))
        for raw, ending, why in ((b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\0", "xls", "Save it as .xlsx"), (b"7z\xbc\xaf\x27\x1c\0", "7z", "7-Zip"), (b"MZ\0\1", "exe", "Windows program"),
                                 (b"PK\x03\x04broken", "docx", "damaged"), (bomb, "gz", "more than 60 MB"), (b"SQLite format 3\0bad", "db", "damaged"), (b"{}", "ipynb", "notebook"),
                                 (zipped({"word/document.xml": '<!DOCTYPE x [<!ENTITY a "b">]><w>&a;</w>'}), "docx", "damaged"), (b"\0\1\2\3", "dat", "not text")):
            with self.subTest(why), self.assertRaises(Unreadable) as caught:
                said(raw, ending)
            self.assertIn(why, str(caught.exception))

    def test_a_file_must_open_before_the_owner_gets_it(self):
        for raw, ending, good in ((DOCX, "docx", 1), (XLSX, "docx", 0), (DOCX[:-40], "docx", 0), (b"<html>Error 500</html>", "pdf", 0), (b"%PDF-1.7 cut", "pdf", 0), (b"{\"a\": 1}", "json", 1),
                                  (b"{\"a\": }", "json", 0), (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "svg", 1), (b"<svg><g></svg>", "svg", 0), (b"Not found", "mp3", 0), (b"", "md", 0), (b"# Hi", "md", 1), (b"\0\1", "md", 0)):
            self.assertEqual(not formats.faulty(raw, ending), bool(good), (raw[:20], ending, formats.faulty(raw, ending)))

    def test_apart_from_everything_else(self):
        async def go():
            parts = await attachments.opened(DOCX, "", 1000, 1)
            self.assertIn("Spade", parts[0]["text"])
            bundle = zipped({"in/plan.docx": DOCX, "x.bin": b"\0\1"})
            self.assertIn("in/plan.docx", (await attachments.pages(bundle, "zip"))["text"])
            self.assertIn("Spade", (await attachments.pages(bundle, "zip", 0, "in/plan.docx"))["text"])
            self.assertIn("inside", (await attachments.pages(MAIL, "eml", 0, "n.txt"))["text"])
            self.assertEqual(await attachments.faulty(b"x", "pdf"), "it is not a complete PDF")
            for inside in ("x.bin", "../etc/passwd"):
                with self.assertRaises(Unreadable):
                    await attachments.pages(bundle, "zip", 0, inside)

        asyncio.run(go())


class Changes(WorkerCase):
    async def test_an_edit_keeps_the_one_before(self):
        shelf = self.worker.shelf
        ident = shelf.keep("plan.md", b"One\r\nTwo\r\nTwo\r\nFour", False)
        for edits, why in (([dict(old="Two", new="x")], "occurs 2 times"), ([dict(old="One", new="1"), dict(old="Nine", new="9")], "edit 2 is not in")):
            with self.assertRaises(Refused) as caught:
                await shelf.use("edit_document", dict(id=ident, edits=edits))
            self.assertIn(why, str(caught.exception))
        self.assertIn("already says that", await shelf.use("edit_document", dict(id=ident, edits=[dict(old="One", new="One")])))
        self.assertEqual(shelf.size()[0], 1)
        self.assertIn("document 2", await shelf.use("edit_document", dict(id=ident, edits=[dict(old="Two\nFour", new="Three\nFour")])))
        self.assertEqual((shelf.one(1)["data"], shelf.one(2)["data"]), (b"One\r\nTwo\r\nTwo\r\nFour", b"One\r\nTwo\r\nThree\r\nFour"))
        sheet = shelf.keep("a.xlsx", XLSX, False)
        with self.assertRaises(Refused):
            await shelf.use("edit_document", dict(id=sheet, edits=[dict(old="a", new="b")]))
        self.assertIn("Seeds", await shelf.use("read_document", dict(id=sheet)))
        with self.assertRaises(Refused) as caught:
            await shelf.use("write_document", dict(name="a.json", content="{oops"))
        self.assertIn("line 1", str(caught.exception))

    async def test_long_text_is_read_in_stretches(self):
        shelf = self.worker.shelf
        ident = shelf.keep("long.txt", ("\u00e9" * 20000).encode(), False)
        text = await shelf.use("read_document", dict(id=ident))
        self.assertIn(f"Read on with start {attachments.PAGE}", text)
        self.assertIn("the end of it", await shelf.use("read_document", dict(id=ident, start=attachments.PAGE)))
        with self.assertRaises(Refused):
            await shelf.use("read_document", dict(id=ident, start=20000))
        self.assertEqual(documents.ending("a.tar.gz"), "gz")
