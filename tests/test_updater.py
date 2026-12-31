import io
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI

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
            ("../test", TAG),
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


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_approval(self):
        app = FastAPI()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "updates.json"
            updater.install(app, path)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://local"
            ) as client:

                async def post(action, repo=REPO, tag=TAG):
                    return await client.post(
                        "/api/updates",
                        json={"action": action, "repo": repo, "tag": tag},
                    )

                self.assertEqual(
                    (await post("save", "https://example.com/a")).status_code, 400
                )
                self.assertEqual((await post("save")).json()["repo"], REPO)
                release = {
                    "tag": TAG,
                    "version": TAG[1:],
                    "packaged": True,
                    "checked": time.time(),
                }
                with patch.object(updater, "latest", return_value=release):
                    self.assertTrue((await post("check")).json()["newer"])
                self.assertEqual((await post("install")).status_code, 409)
                updater.save(
                    path.with_name("updater-status.json"),
                    {"repo": REPO, "seen": time.time()},
                )
                self.assertEqual((await post("install", tag="v8.0.0")).status_code, 409)
                self.assertTrue((await post("install")).json()["pending"])
                self.assertEqual((await post("install")).status_code, 409)
                self.assertEqual(updater.load(path)["job"]["tag"], TAG)
