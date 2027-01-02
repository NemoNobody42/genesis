import base64
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key
from fastapi import FastAPI

import engine_host
import update_host as host
import updater

REPO = "test/genesis"
TAG = "v9.0.0"


def package(extra="README.md"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in [
            "install.sh",
            "genesis",
            "windows_launcher.py",
            "Dockerfile",
            "server.py",
            "updater.py",
            "update_host.py",
            extra,
        ]:
            entry = tarfile.TarInfo("genesis-9.0.0/" + name)
            data = b'VERSION = "9.0.0"\n'
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return buf.getvalue()


LATEST = updater.latest


class HostTests(unittest.TestCase):
    def test_verification(self):
        key = Ed25519PrivateKey.generate()
        blob = package()
        sig = key.sign(host.signed_bytes(REPO, TAG, blob))
        for repo, tag, data in [
            (REPO, TAG, blob),
            ("test/other", TAG, blob),
            (REPO, "v9.1.0", blob),
            (REPO, TAG, blob + b"."),
        ]:
            with patch.object(host, "fetch", side_effect=[sig, data]):
                if (repo, tag, data) == (REPO, TAG, blob):
                    self.assertEqual(blob, host.download(repo, tag, key.public_key()))
                else:
                    with self.assertRaises(InvalidSignature):
                        host.download(repo, tag, key.public_key())

    def test_preflight(self):
        for repo, tag in [
            (REPO, host.VERSION),
            (REPO, "0.0.1"),
            (REPO, "v9"),
            (REPO, "v9.0.0/evil"),
        ]:
            with patch.object(host, "fetch") as fetch, self.assertRaises(ValueError):
                host.download(repo, tag, None)
            fetch.assert_not_called()

    def test_bad_archive(self):
        for entry in ["../config", "a\\..\\b", ".keys", "bad:stream", "CON.txt"]:
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                host.unpack(package(entry), "9.0.0", Path(tmp))

    def test_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            root.mkdir()
            (root / "server.py").write_text("old")
            (root / ".env").write_text("secret")
            with (
                patch.object(host, "ROOT", root),
                patch.object(
                    host, "launch", side_effect=[RuntimeError, None]
                ) as launch,
            ):
                with self.assertRaises(RuntimeError):
                    host.deploy(package(), "9.0.0")
                self.assertEqual(launch.call_count, 2)
            self.assertEqual((root / "server.py").read_text(), "old")
            self.assertEqual((root / ".env").read_text(), "secret")
            self.assertFalse((root / "README.md").exists())


class HelperTests(unittest.TestCase):
    """The helper installs only a newer release that the shipped key accepts."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Ed25519PrivateKey.generate()
        self.job = dict(id="a" * 32, tag=TAG, expires=time.time() + 200)
        for name in ("RECEIPT", "UPDATED"):
            self.enterContext(patch.object(engine_host, name, self.tmp / name))
        self.sent = []
        self.enterContext(patch.object(engine_host, "exchange", side_effect=lambda s: self.sent.append(s)))
        self.enterContext(patch.object(host, "Publisher", return_value=self.key.public_key()))
        self.blob = package()

    def update(self, data, **launch):
        sig = self.key.sign(host.signed_bytes(host.REPO, TAG, self.blob))
        root = self.tmp / "app"
        root.mkdir()
        (root / "server.py").write_text("old")
        with patch.object(host, "ROOT", root), patch.object(host, "fetch", side_effect=[sig, data]), \
                patch.object(host, "launch", **launch) as started:
            report = engine_host.Reporter()
            report.update(self.job)
        # A helper started by the new version reads the same result.
        self.assertEqual(engine_host.Reporter().updates, report.updates)
        self.assertEqual(report.updates["done"], self.job["id"])
        return report.updates, (root / "server.py").read_text(), started.call_count

    def test_installs(self):
        result, text, starts = self.update(self.blob)
        self.assertEqual((result["failed"], result["message"], starts), (False, "Installed " + TAG, 1))
        self.assertIn("9.0.0", text)
        self.assertTrue(any(s["updates"].get("busy") for s in self.sent))
        self.assertFalse(self.sent[-1]["updates"].get("busy"))

    def test_changed_file_is_refused(self):
        with patch.object(engine_host.subprocess, "SubprocessError", InvalidSignature):  # what the container check raises
            result, text, starts = self.update(self.blob + b".")
        self.assertEqual((result["failed"], text, starts), (True, "old", 0))

    def test_failed_start_restores(self):
        result, text, starts = self.update(self.blob, side_effect=[OSError, None])
        self.assertEqual((result["failed"], text, starts), (True, "old", 2))

    def test_requests(self):
        self.assertTrue(host.wanted(self.job))
        for change in (dict(id="x"), dict(tag="v0.0.1"), dict(tag="v" + host.VERSION), dict(tag="v9.0.0/../x"), dict(tag=9),
                       dict(expires=time.time() - 1), dict(expires=time.time() + 9999)):
            self.assertFalse(host.wanted({**self.job, **change}), change)
        for junk in (None, [], {}, "x"):
            self.assertFalse(host.wanted(junk))

    def test_blocked(self):
        with patch.object(host, "ROOT", self.tmp), patch.object(host, "KEY", self.tmp / "publisher.pem"):
            self.assertIn("no update key", host.blocked())
            (self.tmp / "publisher.pem").write_text("x")
            self.assertEqual(host.blocked(), "")
            (self.tmp / ".git").mkdir()
            self.assertIn("git pull", host.blocked())

    def test_check_program(self):
        """The program that runs in the container accepts the right signature and nothing else."""
        pem = self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
        encode = lambda b: base64.b64encode(b).decode()
        for message, good in ((b"release", True), (b"changed", False)):
            text = json.dumps(dict(pem=pem, sig=encode(self.key.sign(b"release")), message=encode(message)))
            run = subprocess.run([sys.executable, "-c", host.CHECK], input=text, text=True, capture_output=True)
            self.assertEqual(run.returncode == 0, good)

    def test_signing(self):
        """A key made here signs a release that the public half accepts, and is never replaced."""
        file = self.tmp / host.asset(host.VERSION)
        file.write_bytes(self.blob)
        private, public = self.tmp / "keys/signing.pem", self.tmp / "publisher.pem"
        with patch.object(host, "KEY", public), patch("getpass.getpass", return_value="a long test password"), patch("builtins.print"):
            host.keygen(private)
            self.assertIn(b"ENCRYPTED", private.read_bytes())
            self.assertNotIn(b"PRIVATE", public.read_bytes())
            host.sign(private, "v" + host.VERSION, file)
            with self.assertRaises(SystemExit):
                host.keygen(private)
            with self.assertRaises(SystemExit):
                host.sign(private, "v9.9.9", file)
        load_pem_public_key(public.read_bytes()).verify(
            Path(str(file) + ".sig").read_bytes(), host.signed_bytes(host.REPO, "v" + host.VERSION, self.blob))


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "updates.json"
        self.busy = False

        async def working():
            return self.busy

        app = FastAPI()
        self.updates = updater.install(app, self.path, working)
        self.http = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local"))
        self.release = dict(tag=TAG, version="9.0.0", notes="Better", packaged=True, checked=int(time.time()))
        self.latest = self.enterContext(patch.object(updater, "latest", side_effect=lambda: self.release))

    async def post(self, action, **body):
        return await self.http.post("/api/updates", json={"action": action, **body})

    def helper(self, **values):
        updater.save(self.path.with_name("updater-status.json"), {"seen": time.time(), "blocked": "", **values})

    async def test_a_renamed_repository_is_still_found(self):
        self.latest.side_effect = None
        name = updater.asset("9.0.0")
        found = dict(tag_name="v9.0.0", draft=False, prerelease=False, body="Better", assets=[dict(name=n, state="uploaded") for n in (name, name + ".sig")])

        def github(request):
            if "/repos/" in request.url.path:
                return httpx.Response(301, headers={"location": "https://api.github.com/repositories/1/releases/latest"})
            return httpx.Response(200, json=found)

        real = httpx.AsyncClient
        with patch.object(updater.httpx, "AsyncClient", lambda **kw: real(**kw, transport=httpx.MockTransport(github))):
            got = await LATEST()
        self.assertEqual((got["version"], got["packaged"]), ("9.0.0", True))

    async def test_owner_installs(self):
        state = (await self.post("check")).json()
        self.assertTrue(state["newer"] and state["notice"])
        self.assertIn("helper is not running", state["blocked"])
        self.assertEqual((await self.post("install", tag=TAG)).status_code, 409)
        self.helper(blocked="This copy came from git.")
        self.assertEqual((await self.post("install", tag=TAG)).status_code, 409)
        self.helper()
        self.assertEqual((await self.post("install", tag="v8.0.0")).status_code, 409)
        self.busy = True
        self.assertIn("agent is working", (await self.post("install", tag=TAG)).json()["detail"])
        self.busy = False
        self.release["packaged"] = False
        self.assertIn("not signed", (await self.post("install", tag=TAG)).json()["detail"])
        self.release["packaged"] = True
        self.assertTrue((await self.post("install", tag=TAG)).json()["busy"])
        self.assertTrue(host.wanted(updater.load(self.path)["job"]))
        self.assertEqual((await self.post("install", tag=TAG)).status_code, 409)
        self.helper(done=updater.load(self.path)["job"]["id"], failed=True, message="It did not work")
        state = (await self.http.get("/api/updates")).json()
        self.assertEqual((state["busy"], state["failed"], state["message"]), (False, True, "It did not work"))

    async def test_later_hides_only_this_version(self):
        await self.post("check")
        self.assertFalse((await self.post("later")).json()["notice"])
        self.release = {**self.release, "tag": "v9.1.0", "version": "9.1.0"}
        self.assertTrue((await self.post("check")).json()["notice"])

    async def test_automatic_checks(self):
        await self.updates.due()
        await self.updates.due()
        self.assertEqual(self.latest.call_count, 1)  # not again until the hours have passed
        for bad in (-1, 169, 1.5, "6", None, True):
            self.assertEqual((await self.post("hours", hours=bad)).status_code, 400, bad)
        self.assertEqual((await self.post("hours", hours=2)).json()["hours"], 2)
        self.updates.change(tried=int(time.time()) - 7100)
        await self.updates.due()
        self.assertEqual(self.latest.call_count, 1)
        self.updates.change(tried=int(time.time()) - 7300)
        await self.updates.due()
        self.assertEqual(self.latest.call_count, 2)
        await self.post("hours", hours=0)
        self.updates.change(tried=0)
        await self.updates.due()
        self.assertEqual(self.latest.call_count, 2)

    async def test_failed_check_is_recorded(self):
        await self.post("check")
        self.updates.change(tried=0)
        self.latest.side_effect = updater.HTTPException(502, "Could not reach GitHub")
        await self.updates.due()
        state = self.updates.state()
        self.assertEqual((state["problem"], state["newer"]), ("Could not reach GitHub", True))
        self.assertLess(time.time() - self.updates.data()["tried"], 5)

    async def test_overseer_can_only_look(self):
        report = await self.updates.report()
        self.assertEqual((report["update_available"], report["latest"], report["release_notes"]), (True, "9.0.0", "Better"))
        await self.updates.report()
        self.assertEqual(self.latest.call_count, 1)  # asking repeatedly does not flood GitHub
        self.assertNotIn("job", updater.load(self.path))
        self.release = {"empty": True, "checked": 1}
        self.updates.change(tried=0)
        self.assertEqual((await self.updates.report())["latest"], "nothing released yet")


if __name__ == "__main__":
    unittest.main()
