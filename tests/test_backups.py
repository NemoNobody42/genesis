import io
import json
import os
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backups
from test_boundary import CSRF, ServerCase

ID = "a" * 32
ON = dict(on=True, folder="D:\\Resonance backups", at="03:30", keep=2, asked="")


class RuleTests(unittest.TestCase):
    def test_folders(self):
        for good in ("D:\\Resonance backups", "D:/b", "/mnt/usb/genesis"):
            self.assertTrue(backups.folder_ok(good), good)
        for bad in ("\\\\server\\share", "//server/share", "backups", "D:", "D:\\", "D:\\a\\..\\b", "/", "D:\\a\nb", "D:\\a:b", "\\\\?\\C:\\x", "/mnt/../etc"):
            self.assertFalse(backups.folder_ok(bad), bad)
        self.assertFalse(backups.valid({**ON, "extra": 1}))
        self.assertFalse(backups.valid({**ON, "folder": ""}))
        self.assertTrue(backups.valid(backups.DEFAULT))

    def test_due(self):
        at = lambda *t: datetime(2027, 1, *t).timestamp()
        self.assertTrue(backups.due(ON, {}, at(5, 1, 0)))  # missed while it was off
        self.assertFalse(backups.due(ON, dict(good=at(4, 3, 31)), at(5, 3, 29)))
        self.assertTrue(backups.due(ON, dict(good=at(4, 3, 31)), at(5, 3, 30)))
        failed = dict(good=at(3, 3, 31), failed=True, tried=at(5, 3, 30))
        self.assertFalse(backups.due(ON, failed, at(5, 4, 0)))
        self.assertTrue(backups.due(ON, failed, at(5, 4, 31)))
        self.assertTrue(backups.due({**ON, "on": False, "asked": ID}, failed, at(5, 4, 0)))
        self.assertFalse(backups.due({**ON, "on": False, "asked": ID}, dict(asked=ID), at(5, 4, 0)))
        self.assertFalse(backups.due(None, {}, at(5, 4, 0)))


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.data, self.volume, self.to = root / "data", root / "volume", root / "to"
        self.data.mkdir()
        self.volume.mkdir()
        (self.data / ".keys").write_text("secret")
        (self.volume / "deep").mkdir()
        (self.volume / "deep" / "note.txt").write_text("hello")
        self.db = sqlite3.connect(self.volume / "bot.db")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE t(x)")
        self.db.execute("INSERT INTO t VALUES('kept in the log')")
        self.db.commit()

    name = ""

    def make(self, script=backups.PACK, **options):
        pack = lambda volume, *skip: subprocess.Popen([sys.executable, "-c", script, str(self.volume), *skip], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with patch.object(backups, "volumes", return_value={self.name: "x", "console": "x"} if self.name else {"console": "x_console"}), patch.object(backups, "SPARE", 0):
            return backups.make(self.to, self.data, "x", "image", {}, "1.0", pack=pack, **options)

    def test_whole_copy(self):
        made = self.make()
        self.assertEqual([], made["problems"])
        path = self.to / made["name"]
        self.assertEqual({"settings/.keys", "volumes/console.tar"}, set(backups.check(path)["files"]))
        import zipfile

        with zipfile.ZipFile(path) as box, tarfile.open(fileobj=io.BytesIO(box.read("volumes/console.tar"))) as tar:
            self.assertEqual({"deep", "deep/note.txt", "bot.db"}, set(tar.getnames()))  # no -wal beside it
            back = self.to / "back.db"
            back.write_bytes(tar.extractfile("bot.db").read())
        with sqlite3.connect(back) as db:
            self.assertEqual("kept in the log", db.execute("SELECT x FROM t").fetchone()[0])
        db.close()

    def test_program_that_can_be_fetched_again_is_left_out(self):
        self.name = "antigravity-1"
        (self.volume / "bin").mkdir()
        (self.volume / "bin" / "agy").write_text("big")
        import zipfile

        with zipfile.ZipFile(self.to / self.make()["name"]) as box:
            for name, there in (("antigravity-1", False), ("console", True)):
                with tarfile.open(fileobj=io.BytesIO(box.read(f"volumes/{name}.tar"))) as tar:
                    self.assertEqual(there, "bin/agy" in tar.getnames())

    def test_unpack_replaces(self):
        made = self.make()
        import zipfile

        target = Path(self.tmp.name) / "target"
        (target / "old").mkdir(parents=True)
        with zipfile.ZipFile(self.to / made["name"]) as box:
            subprocess.run([sys.executable, "-c", backups.UNPACK, str(target)], input=box.read("volumes/console.tar"), check=True)
        self.assertEqual({"deep", "bot.db"}, set(os.listdir(target)))

    def test_damage_is_found(self):
        path = self.to / self.make()["name"]
        raw = bytearray(path.read_bytes())
        raw[len(raw) // 3] ^= 255
        path.write_bytes(raw)
        with self.assertRaises(backups.Failed):
            backups.check(path)

    def test_failure_leaves_nothing(self):
        with self.assertRaises(backups.Failed):
            self.make("import sys; print('half'); sys.exit(1)")
        self.assertEqual([], list(self.to.iterdir()))

    def test_own_folder_refused(self):
        with self.assertRaises(backups.Failed):
            backups.make(self.data / "backups", self.data, "x", "image", {})

    def test_keeper(self):
        self.to.mkdir()
        mine = self.to / "my holiday.zip"
        mine.write_text("x")
        safe = self.to / "genesis-backup-20260101-000000-before-restore.zip"
        safe.write_text("x")
        for day in range(1, 5):
            (self.to / f"genesis-backup-2026010{day}-033000.zip").write_text("x")
        settings, result = {**ON, "folder": str(self.to)}, dict(problems=["bot0/bot.db: damaged"])
        keeper = backups.Keeper(self.data / ".last", lambda folder, say: result)
        self.assertTrue(keeper.turn(settings, print))
        self.assertTrue(keeper.status["failed"])
        self.assertEqual(4, len(backups.listed(self.to)))  # an incomplete one pushes nothing out
        self.assertFalse(keeper.turn(settings, print))
        result["problems"] = []
        keeper.status["tried"] = 0
        self.assertTrue(keeper.turn(settings, print))
        self.assertFalse(keeper.status["failed"])
        self.assertEqual(["genesis-backup-20260104-033000.zip", "genesis-backup-20260103-033000.zip"], [p.name for p in backups.listed(self.to)])
        self.assertTrue(mine.exists() and safe.exists())
        self.assertFalse(backups.Keeper(self.data / ".last", None).turn(settings, print))

        def broken(folder, say):
            raise backups.Failed("There is too little room on that drive.")

        keeper.work = broken
        keeper.turn({**settings, "asked": ID}, print)
        self.assertIn("too little room", keeper.status["message"])


class ConsoleTests(ServerCase):
    async def test_settings(self):
        await self.login()
        url, state = "/api/backups", self.server.updates_state.path.parent

        async def post(body):
            return await self.http.post(url, json=body, headers=CSRF)

        self.assertFalse((await self.http.get(url)).json()["on"])
        save = dict(action="save", on=True, folder=" D:\\Backups ", at="04:00", keep=5)
        self.assertEqual("D:\\Backups", (await post(save)).json()["folder"])
        for wrong in (dict(folder="\\\\nas\\x"), dict(folder=""), dict(at="25:00"), dict(keep=0), dict(on=1), dict(folder=None)):
            self.assertEqual(400, (await post({**save, **wrong})).status_code, wrong)
        self.assertEqual(409, (await post(dict(action="now"))).status_code)
        (state / "engines-status.json").write_text(json.dumps(dict(seen=time.time(), backup={})))
        self.assertTrue((await post(dict(action="now"))).json()["waiting"])
        self.assertTrue(backups.valid(json.loads((state / "backups.json").read_text())))


if __name__ == "__main__":
    unittest.main()
