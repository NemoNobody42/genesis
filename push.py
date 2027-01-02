"""Notifications on the owner's own devices, also while Resonance is closed.

Modeled on Noesis. A browser gives Resonance an address at its maker's push service. What is sent there is encrypted to that
one browser (RFC 8291) and signed with this installation's own key (RFC 8292), so the service carries it but cannot read
it. Unless the owner asks for the words, even the encrypted part only says what kind of thing happened.
"""

import asyncio
import base64
import json
import os
import re
import time
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from updater import PAGE, load

# The address comes from a browser. Anything else is refused, so a page cannot make Resonance call a place of its choosing.
SERVICES = ("fcm.googleapis.com", "push.apple.com", "push.services.mozilla.com", "notify.windows.com")
RECORD = 4096
DEVICES = 20
OURS = ("chat", "manage", "draft", "result", "goal", "followup", "scheduled", "manual")  # work an agent does for the owner


def text64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def raw64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key):
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def extract(salt, secret):
    mac = hmac.HMAC(salt, hashes.SHA256())
    mac.update(secret)
    return mac.finalize()


def expand(key, info, length):
    return HKDFExpand(hashes.SHA256(), length, info).derive(key)


def encrypt(plain, p256dh, auth, salt=None, private=None):
    """One encrypted record. `salt` and `private` are only given by the test that repeats the standard's example."""
    browser, secret = raw64(p256dh), raw64(auth)
    if len(browser) != 65 or browser[0] != 4 or len(secret) != 16 or len(plain) > RECORD - 17:
        raise ValueError
    private = private or ec.generate_private_key(ec.SECP256R1())
    mine, salt = point(private.public_key()), salt or os.urandom(16)
    shared = private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), browser))
    start = extract(salt, expand(extract(secret, shared), b"WebPush: info\0" + browser + mine, 32))
    sealed = AESGCM(expand(start, b"Content-Encoding: aes128gcm\0", 16)).encrypt(expand(start, b"Content-Encoding: nonce\0", 12), plain + b"\x02", None)
    return salt + RECORD.to_bytes(4, "big") + bytes([len(mine)]) + mine + sealed


def allowed(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 1000 or not endpoint.isascii() or not endpoint.isprintable():
        return False
    try:
        at = urlsplit(endpoint)
        return at.scheme == "https" and at.port in (None, 443) and at.username is None and any((at.hostname or "").endswith("." + s) or at.hostname == s for s in SERVICES)
    except ValueError:
        return False


def start_of(text, most=140):
    text = re.sub(r"\s+", " ", re.sub(r"[*_`#>|]", "", re.sub(r"```.*?```", " ", str(text or ""), flags=re.S))).strip()
    return text if len(text) <= most else text[: most - 1].rsplit(" ", 1)[0] + "…"


class Push:
    def __init__(self, folder, signed_in, bots):
        self.file, self.key_file = folder / "push.json", folder / "push_key.pem"
        self.signed_in, self.bots = signed_in, bots
        self.devices = {k: v for k, v in load(self.file).items() if allowed(k)}
        self.key, self.before, self.task = None, {}, None

    def save(self):
        temp = self.file.with_suffix(".new")
        temp.write_text(json.dumps(self.devices))
        temp.chmod(0o600)
        temp.replace(self.file)

    def signer(self):
        if self.key is None:
            if self.key_file.exists():
                self.key = serialization.load_pem_private_key(self.key_file.read_bytes(), None)
            else:
                self.key = ec.generate_private_key(ec.SECP256R1())
                fd = os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as out:
                    out.write(self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return self.key

    def public(self):
        return text64(point(self.signer().public_key()))

    def add(self, who, body):
        endpoint, keys = body.get("endpoint"), body.get("keys")
        if not allowed(endpoint):
            raise HTTPException(400, "Resonance does not know this browser's push service.")
        if type(body.get("words")) is not bool or type(body.get("replies")) is not bool:
            raise HTTPException(400, "Choose what to be told.")
        try:
            encrypt(b"", keys["p256dh"], keys["auth"])
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(400, "This browser gave an unusable key.") from None
        if endpoint not in self.devices and len(self.devices) >= DEVICES:
            raise HTTPException(409, f"{DEVICES} devices are the most.")
        self.devices[endpoint] = dict(who=who, p256dh=keys["p256dh"], auth=keys["auth"], words=body["words"], replies=body["replies"])
        self.save()

    def remove(self, endpoint):
        if self.devices.pop(endpoint, None):
            self.save()

    async def tell(self, kind, title, text="", place="", only=None):
        """Tell every signed-in device. Returns how many services took it. Never raises."""
        gone = [e for e, d in self.devices.items() if not self.signed_in(d["who"])]
        for endpoint in gone:
            self.remove(endpoint)
        taken = 0
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            for endpoint, d in list(self.devices.items()):
                if only not in (None, endpoint) or kind == "reply" and not d["replies"]:
                    continue
                message = dict(title=title if d["words"] else {"reply": "An agent replied", "approval": "An approval is waiting", "question": "An agent has a question", "test": "Notifications work"}.get(kind, "Resonance needs a look"),
                               body=start_of(text) if d["words"] else "", place=place, tag=f"{kind}:{place}")
                at = urlsplit(endpoint)
                token = jwt.encode(dict(aud=f"https://{at.netloc}", exp=int(time.time()) + 12 * 3600, sub=PAGE), self.signer(), algorithm="ES256")
                try:
                    r = await client.post(endpoint, content=encrypt(json.dumps(message, ensure_ascii=False).encode(), d["p256dh"], d["auth"]), headers={
                        "Authorization": f"vapid t={token}, k={self.public()}", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                        "TTL": "86400", "Urgency": "normal" if kind == "reply" else "high"})
                except httpx.HTTPError as exc:
                    print("Notification not sent:", type(exc).__name__, flush=True)
                    continue
                if r.status_code in (404, 410):
                    self.remove(endpoint)
                elif r.is_success:
                    taken += 1
                else:
                    print("The push service answered", r.status_code, flush=True)
        return taken

    async def look(self):
        """Tell about what is new since the last look. The first look only learns how things stand."""
        for bot in await self.bots():
            if not bot.get("name"):
                self.before.pop(bot["id"], None)
                continue
            said, now = bot.get("answer") or {}, (bot.get("pending") or 0)
            was = self.before.get(bot["id"])
            self.before[bot["id"]] = (said.get("id", 0), now)
            if was is None:
                continue
            if now > was[1]:
                await self.tell("approval", bot["name"] + " needs your approval", bot.get("activity") or "", "approvals")
            elif said.get("id", 0) > was[0] and said.get("origin") in OURS:
                asks = said.get("asks")
                await self.tell("question" if asks else "reply", bot["name"] + " has a question" if asks else bot["name"], said["text"], f"agent/{bot['id']}/Chat")

    def wake(self):
        async def loop():
            while True:
                await asyncio.sleep(5)
                if not self.devices:
                    self.before = {}
                    continue
                try:
                    await self.look()
                except Exception as exc:
                    print("Notifications failed:", type(exc).__name__, flush=True)

        self.task = asyncio.create_task(loop())


def install(app, folder, digest, signed_in, bots):
    push = Push(folder, signed_in, bots)

    @app.get("/sw.js")
    async def service_worker():
        return FileResponse("static/sw.js", media_type="text/javascript")

    @app.get("/api/push")
    async def read():
        return dict(key=push.public(), devices=len(push.devices))

    @app.post("/api/push")
    async def change(req: Request, body: dict):
        action = body.get("action")
        if action == "on":
            push.add(digest(req.cookies["genesis"]), body)
        elif action == "off":
            push.remove(body.get("endpoint"))
        elif action == "test":
            if not isinstance(body.get("endpoint"), str) or not await push.tell("test", "Notifications work", "This is how Resonance reaches you here.", "settings", only=body["endpoint"]):
                raise HTTPException(502, "The browser's push service did not take it. Turn notifications off and on again.")
        else:
            raise HTTPException(400, "Unknown action.")
        return dict(devices=len(push.devices))

    return push
