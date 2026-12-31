"""Signed release installer. Run on the trusted Docker host, never in the app."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "0.4.0"
ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
LIMIT = 64 * 1024 * 1024


def valid_repo(repo):
    return isinstance(repo, str) and bool(
        re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99}", repo
        )
    )


def version(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}", value):
        raise ValueError("Expected a stable X.Y.Z release")
    return tuple(map(int, value.split(".")))


def asset(value):
    return f"genesis-{value}-linux.tar.gz"


def signed_bytes(repo, tag, data):
    return (
        f"Genesis release\n{repo}\n{tag}\n{hashlib.sha256(data).hexdigest()}\n".encode()
    )


class GithubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        if dest.scheme != "https" or dest.hostname not in {
            "github.com",
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        }:
            raise ValueError("Unexpected release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    client = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), GithubRedirect()
    )
    with client.open(url, timeout=45) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversize download")
        return data


def download(repo, tag, key):
    release = tag.removeprefix("v")
    if not valid_repo(repo) or version(release) <= version(VERSION):
        raise ValueError("Invalid repository or downgrade")
    url = f"https://github.com/{repo}/releases/download/{tag}/{asset(release)}"
    sig = fetch(url + ".sig", 64)
    data = fetch(url, LIMIT)
    key.verify(sig, signed_bytes(repo, tag, data))
    return data


def unpack(data, release, stage):
    total = 0
    files = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for item in archive:
            parts = item.name.split("/")
            if (
                not item.isfile()
                or item.issparse()
                or len(parts) < 2
                or parts[0] != "genesis-" + release
                or any(
                    not re.fullmatch(r"[a-zA-Z0-9_. -]+", p)
                    or p.endswith((".", " "))
                    or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d) *(\..*)?", p)
                    or (
                        p.startswith(".")
                        and p not in {".gitignore", ".dockerignore", ".env.example"}
                    )
                    for p in parts
                )
            ):
                raise ValueError("Unsafe archive entry")
            total += item.size
            if total > LIMIT or len(files) >= 3000 or item.size < 0:
                raise ValueError("Oversize release")
            rel = Path(*parts[1:])
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                shutil.copyfileobj(archive.extractfile(item), out)
            if rel.name in ("genesis", "install.sh", "lan.sh"):
                target.chmod(0o755)
            files.append(rel)
    for name in (
        "install.sh",
        "genesis",
        "windows_launcher.py",
        "Dockerfile",
        "server.py",
        "updater.py",
        "update_host.py",
    ):
        if Path(name) not in files:
            raise ValueError("Incomplete release")
    if (
        f'VERSION = "{release}"'
        not in (stage / "update_host.py").read_text("utf8").splitlines()
    ):
        raise ValueError("Unexpected package version")
    return files


def launch():
    cmd = (
        [sys.executable, "windows_launcher.py", "quiet"]
        if WINDOWS
        else ["sh", "install.sh"]
    )
    subprocess.run(cmd, cwd=ROOT, check=True)


def deploy(data, release):
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp:
        stage = Path(tmp)
        files = unpack(data, release, stage)
        backup = Path(tempfile.mkdtemp(prefix="genesis-backup-", dir=ROOT.parent))
        print("Backup directory", backup, flush=True)
        for rel in files:
            dest = ROOT / rel
            if dest.resolve() != dest or dest.is_symlink():
                raise ValueError("Linked installation path")
            if dest.exists():
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup / rel)
        replaced = []
        try:
            for rel in files:
                dest = ROOT / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                (stage / rel).replace(dest)
                replaced.append(rel)
            launch()
        except (Exception, KeyboardInterrupt):
            for rel in reversed(replaced):
                if (backup / rel).exists():
                    shutil.copy2(backup / rel, stage / rel)
                    (stage / rel).replace(ROOT / rel)
                else:
                    (ROOT / rel).unlink()
            launch()
            raise


# Keep all Docker access on the host. Never interpret console-provided commands.
EXCHANGE = """
from pathlib import Path
import json,sys
p=Path('/state/updates.json')
tmp=p.with_name('updater-status.tmp')
tmp.write_text(sys.stdin.read())
tmp.replace(p.with_name('updater-status.json'))
print(json.dumps(json.loads(p.read_text()).get('job',{}) if p.exists() else {}))
"""


def exchange(status):
    directory = Path(os.environ["LOCALAPPDATA"]) / "Genesis" if WINDOWS else ROOT
    cmd = (
        ["docker", "compose", "-p", "genesis-win", "-f", "compose.yaml"]
        if WINDOWS
        else ["./genesis"]
    )
    result = subprocess.run(
        [*cmd, "exec", "-T", "console", "python", "-c", EXCHANGE],
        cwd=directory,
        input=json.dumps({"seen": int(time.time()), **status}),
        text=True,
        stdout=subprocess.PIPE,
        timeout=30,
        check=True,
    )
    return json.loads(result.stdout)


def watch(repo, key):
    from cryptography.exceptions import InvalidSignature

    state = {"repo": repo, "message": "Listening for approvals"}
    while True:
        try:
            job = exchange(state)
            if (
                not job
                or job["repo"] != repo
                or not time.time() < job["expires"] <= time.time() + 310
                or not re.fullmatch("[a-f0-9]{32}", job["id"])
                or job["id"] == state.get("done")
            ):
                time.sleep(15)
                continue
            tag = job["tag"]
            release = tag.removeprefix("v")
            if version(release) <= version(VERSION):
                time.sleep(15)
                continue
            receipt = ROOT / (".update-" + job["id"])
            try:
                receipt.touch(exist_ok=False)
            except FileExistsError:
                time.sleep(15)
                continue
            state.update(done=job["id"], busy=True, message="Verifying " + tag)
            try:
                exchange(state)
                data = download(repo, tag, key)
                state.update(message="Installing " + tag)
                exchange(state)
                deploy(data, release)
            except (
                OSError,
                ValueError,
                InvalidSignature,
                subprocess.SubprocessError,
                tarfile.TarError,
            ) as exc:
                print("Update failed", type(exc).__name__, str(exc), flush=True)
                state.update(
                    busy=False,
                    message="Update failed. Inspect the host terminal and backup.",
                )
                continue
            state.update(
                busy=False,
                seen=0,
                message="Installed " + tag + ". Restart the host updater.",
            )
            try:
                exchange(state)
            except (OSError, ValueError, subprocess.SubprocessError):
                print("Installed. Could not report status to the console.", flush=True)
            return
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            print(
                "Console unavailable or invalid request", type(exc).__name__, flush=True
            )
            time.sleep(15)


def main():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
        Ed25519PublicKey,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["watch", "sign"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--tag")
    args = parser.parse_args()
    if not valid_repo(args.repo):
        parser.error("Use owner/name")
    pem = args.key.read_bytes()
    if args.action == "sign":
        import getpass

        if not args.tag or args.tag.removeprefix("v") != VERSION:
            parser.error("Supply the current release --tag")
        private = serialization.load_pem_private_key(
            pem, getpass.getpass("Signing key password: ").encode()
        )
        if not isinstance(private, Ed25519PrivateKey):
            parser.error("Expected encrypted Ed25519 signing key")
        file = ROOT / "dist" / asset(VERSION)
        Path(str(file) + ".sig").write_bytes(
            private.sign(signed_bytes(args.repo, args.tag, file.read_bytes()))
        )
    else:
        key = serialization.load_pem_public_key(pem)
        if not isinstance(key, Ed25519PublicKey):
            parser.error("Expected a trusted Ed25519 public key")
        watch(args.repo, key)


if __name__ == "__main__":
    main()
