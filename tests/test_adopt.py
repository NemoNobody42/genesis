"""Adopting an agent that already runs here: read only, no secrets, and nothing outside its own notes."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import adopt
import engines


class Found(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for patch in (mock.patch.object(adopt, "homes", lambda: [self.home]), mock.patch.object(adopt, "containers", lambda hidden: iter(()))):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, name, text):
        file = self.home / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf8")

    def openclaw(self):
        self.put(".openclaw/openclaw.json", '''{ // mine
          "agents": {"defaults": {"workspace": "~/none"}, "list": [
            {"id": "main", "workspace": "workspace"}, {"id": "work", "identity": {"name": "Work \\u202e Bot"}},],},
          "gateway": {"auth": {"token": "top-secret"}}, /* end */ }''')
        for name, text in {
            "SOUL.md": "Be kind // not a comment", "IDENTITY.md": "- **Name:** Molty\n", "MEMORY.md": "Likes tea", "memory/2026-12-01.md": "Rain",
            "skills/garden/SKILL.md": "Water", "skills/garden/.env": "KEY=top-secret", "skills/garden/credentials.json": "top-secret",
            "skills/garden/node_modules/x/index.js": "x", "notes.db": "top-secret", "big.md": "x",
        }.items():
            self.put(".openclaw/workspace/" + name, text)
        self.put(".openclaw/workspace-work/SOUL.md", "x" * 20000)
        self.put(".openclaw/credentials/chat.json", "top-secret")

    def test_openclaw(self):
        self.openclaw()
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.home.rglob("*") if p.is_file()}
        main, work = adopt.find({})
        self.assertEqual((main["name"], main["instructions"], main["memory"], main["skills"]), ("Molty", "Be kind // not a comment", 3, 1))
        self.assertEqual((work["name"], len(work["instructions"])), ("Work  Bot", 12000))
        self.assertNotIn("top-secret", json.dumps([main, work]))
        self.assertNotEqual(main["id"], work["id"])
        self.assertEqual(adopt.find({})[0]["id"], main["id"])
        (_, _, space), _ = adopt.candidates({})
        files = adopt.gather("openclaw", space)
        self.assertEqual(set(files), {"IDENTITY.md", "MEMORY.md", "memory/2026-12-01.md", "skills/garden/SKILL.md"})
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.home.rglob("*") if p.is_file()})

    def test_hermes_and_its_profiles(self):
        for name, text in {
            "SOUL.md": "You are Ada", ".env": "K=top-secret", "auth.json": "top-secret", "memories/MEMORY.md": "Fact", "memories/USER.md": "Owner",
            "skills/.bundled_manifest": "maps:abc\n", "skills/travel/maps/SKILL.md": "Shipped", "skills/travel/mine/SKILL.md": "Mine",
            "profiles/coder/SOUL.md": "You code",
        }.items():
            self.put(".hermes/" + name, text)
        main, coder = adopt.find({})
        self.assertEqual((main["name"], main["memory"], main["skills"]), ("Hermes", 2, 1))
        self.assertEqual((coder["name"], coder["instructions"]), ("coder", "You code"))

    def test_nothing_and_damaged(self):
        self.assertEqual(adopt.find({}), [])
        self.put(".openclaw/openclaw.json", "{agents: broken")
        self.assertEqual([f["name"] for f in adopt.find({})], ["OpenClaw"])
        self.put(".openclaw/openclaw.json", '{"agents": {"list": [{"id": "a", "workspace": 5}, 7]}}')
        self.assertEqual(adopt.find({}), [])

    @unittest.skipIf(os.name == "nt", "Links need extra rights on Windows")
    def test_links_are_not_followed(self):
        self.openclaw()
        (self.home / "private").mkdir()
        self.put("private/diary.md", "top-secret")
        (self.home / ".openclaw/workspace/memory/diary.md").symlink_to(self.home / "private/diary.md")
        (self.home / ".openclaw/workspace/skills/all").symlink_to(self.home / "private")
        (_, _, space), _ = adopt.candidates({})
        self.assertFalse([f for f in adopt.gather("openclaw", space) if "diary" in f])

    def test_size_limits(self):
        self.openclaw()
        self.put(".openclaw/workspace/memory/huge.md", "x" * (adopt.FILE + 1))
        (_, _, space), _ = adopt.candidates({})
        with mock.patch.object(adopt, "LIMIT", 20):
            files = adopt.gather("openclaw", space)
        self.assertLessEqual(sum(map(len, files.values())), 20)
        self.assertNotIn("memory/huge.md", files)

    def test_copy_only_what_was_found(self):
        self.openclaw()
        ident = adopt.find({})[0]["id"]
        with mock.patch.object(adopt.subprocess, "run") as run:
            for engine, key in (("openclaw", "0" * 32), ("hermes", ident)):
                with self.assertRaises(ValueError):
                    adopt.copy(["docker"], self.home, {}, "3", engine, key)
            run.assert_not_called()
            adopt.copy(["docker"], self.home, {}, "3", "openclaw", ident)
        self.assertIn("openclaw-3", run.call_args.args[0])
        self.assertNotIn(b"top-secret", run.call_args.kwargs["input"])


class Requests(unittest.TestCase):
    def test_shape(self):
        now = time.time()
        find = dict(id="a" * 32, find=True, expires=int(now) + 60)
        self.assertTrue(engines.valid_find(find, 3, now))
        for bad in ({"find": "C:/"}, {"path": "/etc"}, {"expires": int(now) - 1}, {"id": "x"}):
            self.assertFalse(engines.valid_find({**find, **bad}, 3, now), bad)
        copy = dict(id="a" * 32, slot="1", engine="hermes", adopt="b" * 32, expires=int(now) + 60)
        self.assertTrue(engines.valid_job(copy, 3, now))
        for bad in ({"adopt": "../x"}, {"adopt": None}, {"engine": ""}, {"sync": True}, {"slot": "9"}):
            self.assertFalse(engines.valid_job({**copy, **bad}, 3, now), bad)


if __name__ == "__main__":
    unittest.main()
