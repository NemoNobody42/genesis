"""Signed release installer. The helper runs it on the Docker host, never in the app."""

import argparse
import base64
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

VERSION = "0.6.0"
REPO = "NemoNobody42/genesis"  # never change this: signatures name it, and GitHub forwards it to the current name
ROOT = Path(__file__).resolve().parent
KEY = ROOT / "publisher.pem"
WINDOWS = os.name == "nt"
LIMIT = 64 * 1024 * 1024


def version(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}", value):
        raise ValueError("Expected a stable X.Y.Z release")
    return tuple(map(int, value.split(".")))


def asset(value):
    return f"genesis-{value}-linux.tar.gz"


def signed_bytes(repo, tag, data):
    # The old name stays: installed copies check exactly this text.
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
    if version(release) <= version(VERSION):
        raise ValueError("Not a newer version")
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


def launch(hidden={}):
    cmd = (
        [sys.executable, "windows_launcher.py", "quiet"]
        if WINDOWS
        else ["sh", "install.sh"]
    )
    # The home network address keeps working. Setting it up again would ask for a password.
    subprocess.run(cmd, cwd=ROOT, check=True, timeout=3600, stdin=subprocess.DEVNULL, env={**os.environ, "GENESIS_UPDATE": "1"}, **hidden)


def deploy(data, release, hidden={}):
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
            launch(hidden)
        except (Exception, KeyboardInterrupt):
            for rel in reversed(replaced):
                if (backup / rel).exists():
                    shutil.copy2(backup / rel, stage / rel)
                    (stage / rel).replace(ROOT / rel)
                else:
                    (ROOT / rel).unlink()
            launch(hidden)
            raise


# Runs in a throwaway container of the installed app, which has the cryptography package.
CHECK = """
import base64,json,sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
d=json.load(sys.stdin)
key=load_pem_public_key(d['pem'].encode())
assert isinstance(key,Ed25519PublicKey)
key.verify(base64.b64decode(d['sig']),base64.b64decode(d['message']))
"""


class Publisher:
    """The public key that came with this version. Only its owner can sign a newer one."""

    def __init__(self, image, hidden):
        self.pem, self.image, self.hidden = KEY.read_text(), image, hidden

    def verify(self, sig, message):
        subprocess.run(
            ["docker", "run", "--rm", "-i", "--network", "none", "--read-only", "--cap-drop", "ALL", self.image, "python", "-c", CHECK],
            input=json.dumps(dict(pem=self.pem, sig=base64.b64encode(sig).decode(), message=base64.b64encode(message).decode())),
            text=True, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **self.hidden,
        )


def blocked():
    """Why this copy cannot update itself, or nothing."""
    if (ROOT / ".git").exists():
        return "This copy came from git. Update it with git pull, then start Resonance again."
    if not KEY.exists():
        return "This version has no update key, so download and install new versions by hand."
    if not os.access(ROOT, os.W_OK) or not os.access(ROOT.parent, os.W_OK):
        return "The Resonance folder cannot be changed by this user, so install new versions by hand."
    return ""


def wanted(job):
    """A request from the console for a newer release, made in the last few minutes."""
    try:
        return (
            bool(re.fullmatch("[a-f0-9]{32}", job["id"]))
            and time.time() < job["expires"] <= time.time() + 310
            and version(job["tag"].removeprefix("v")) > version(VERSION)
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def keygen(private):
    import getpass

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if private.exists() or KEY.exists():
        sys.exit(f"A key already exists. Look at {private} and {KEY}.")
    print("This makes the key that signs Resonance releases. Choose a password for it and keep both safe.")
    secret = getpass.getpass("New password (12 characters or more): ")
    if len(secret) < 12 or secret != getpass.getpass("Same password again: "):
        sys.exit("The passwords differ or are too short. Nothing was created.")
    key = Ed25519PrivateKey.generate()
    private.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(private, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
        file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.BestAvailableEncryption(secret.encode())))
    KEY.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"Private key: {private}\nBack it up somewhere safe and never share it.\nPublic key: {KEY}\nThis one ships with Resonance.")


def sign(private, tag, file):
    import getpass

    from cryptography.hazmat.primitives import serialization

    if tag.removeprefix("v") != VERSION:
        sys.exit(f"The tag must match version {VERSION}")
    key = serialization.load_pem_private_key(private.read_bytes(), getpass.getpass("Signing key password: ").encode())
    data = file.read_bytes()
    message = signed_bytes(REPO, tag, data)
    sig = key.sign(message)
    # What installed copies trust must accept it.
    serialization.load_pem_public_key(KEY.read_bytes()).verify(sig, message)
    Path(str(file) + ".sig").write_bytes(sig)
    print("Signed", file.name)


def main():
    parser = argparse.ArgumentParser(description="For the maintainer: make the signing key, or sign a release.")
    parser.add_argument("action", choices=["keygen", "sign"])
    parser.add_argument("--key", type=Path, default=Path.home() / ".genesis-release/signing_key.pem")
    parser.add_argument("--tag", default="v" + VERSION)
    parser.add_argument("--file", type=Path, default=ROOT / "dist" / asset(VERSION))
    args = parser.parse_args()
    if args.action == "keygen":
        keygen(args.key)
    else:
        sign(args.key, args.tag, args.file)


if __name__ == "__main__":
    main()
