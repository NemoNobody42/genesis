"""Speaking with agents: what turns speech into text, and what reads answers aloud.

The browser can do both itself, or the owner names servers with OpenAI's audio
addresses, such as a local Whisper or Kokoro. The console calls those, so their
keys stay here. Recordings and speech pass through and are never stored.
"""

import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Request, Response

from connections import reachable

TLS = httpx.create_ssl_context()
HIDDEN = "********"
MODES = ("off", "browser", "server")
AUDIO = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3", "audio/wav": "wav", "video/webm": "webm"}
SPOKEN = ("audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/wave", "audio/ogg", "audio/opus", "audio/aac", "audio/flac", "audio/mp4", "audio/webm")
MOST = 12_000_000
START = dict(
    listen=dict(mode="off", url="", model="whisper-1", token="", language=""),
    speak=dict(mode="off", url="", model="tts-1", token="", voice="", speed=1.0),
    send=True, aloud=False, agents={},
)


class Voice:
    def __init__(self, path, keys):
        self.path, self.keys = path, keys
        saved = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.now = {k: {**v, **saved.get(k, {})} if k in ("listen", "speak") else saved.get(k, v) for k, v in START.items()}

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.now), encoding="utf8")
        temp.chmod(0o600)
        temp.replace(self.path)

    def public(self):
        side = lambda k: {**self.now[k], "token": HIDDEN if self.now[k]["token"] else ""}
        return {**self.now, "listen": side("listen"), "speak": side("speak")}

    def side(self, name, new):
        """One half of the settings, checked. A stored key never follows a changed address."""
        old = self.now[name]
        if not isinstance(new, dict) or new.get("mode") not in MODES:
            raise HTTPException(400, "Choose how agents listen and speak")
        text = lambda key, most: str(new.get(key) or "").strip()[:most]
        out = dict(mode=new["mode"], url=reachable(text("url", 500)).rstrip("/") if text("url", 500) else "", model=text("model", 120), token=text("token", 500))
        if out["mode"] == "server":
            u = urlsplit(out["url"])
            if u.scheme not in ("http", "https") or not u.hostname or u.username or u.query or u.fragment:
                raise HTTPException(400, "Enter the server's address, such as http://localhost:8880/v1")
            if not out["model"]:
                raise HTTPException(400, "Enter the model's name")
        if out["token"] == HIDDEN:
            if out["url"] != old["url"]:
                raise HTTPException(400, "The address changed. Enter its key again, or empty the box.")
            out["token"] = old["token"]
        if not re.fullmatch("[!-~]*", out["token"]):
            raise HTTPException(400, "Check the key")
        if name == "listen":
            out["language"] = text("language", 12)
            if not re.fullmatch(r"([a-z]{2,3}(-[A-Za-z]{2,4})?)?", out["language"]):
                raise HTTPException(400, "Enter a language code such as en or de, or leave it empty")
        else:
            out["voice"], out["speed"] = text("voice", 120), self.pace(new.get("speed"))
        return out

    @staticmethod
    def pace(value):
        if type(value) not in (int, float) or not 0.5 <= value <= 2:
            raise HTTPException(400, "The speed is between 0.5 and 2")
        return round(float(value), 2)

    def change(self, body):
        agents = {}
        for slot, own in (body.get("agents") or {}).items():
            if slot not in self.keys or not isinstance(own, dict):
                raise HTTPException(400, "Choose an agent")
            voice = str(own.get("voice") or "").strip()[:120]
            if voice:
                agents[slot] = dict(voice=voice)
        self.now = dict(listen=self.side("listen", body.get("listen")), speak=self.side("speak", body.get("speak")), send=body.get("send") is True, aloud=body.get("aloud") is True, agents=agents)
        self.save()

    def clear(self, slot):
        if self.now["agents"].pop(slot, None):
            self.save()

    async def ask(self, name, method, path, **more):
        s = self.now[name]
        if s["mode"] != "server":
            raise HTTPException(409, "No server is set up for this")
        headers = {"Authorization": "Bearer " + s["token"]} if s["token"] else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=6), trust_env=False, verify=TLS, headers=headers) as client:
                async with client.stream(method, s["url"] + path, **more) as r:
                    data = bytearray()
                    async for chunk in r.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > MOST:
                            raise HTTPException(502, "The voice server sent too much")
                    if r.status_code != 200:
                        raise HTTPException(502, {401: "The voice server refused the key", 403: "The voice server refused the key", 404: "The voice server has no such address or model. The address usually ends in /v1"}
                                            .get(r.status_code, f"The voice server answered with error {r.status_code}"))
                    return bytes(data), r.headers.get("content-type", "").split(";")[0].strip().lower()
        except httpx.HTTPError:
            raise HTTPException(502, "The voice server could not be reached. Check its address, and that it accepts connections from other machines")

    async def hear(self, audio, kind):
        if kind not in AUDIO or not audio:
            raise HTTPException(400, "This browser's recording format is not supported")
        s = self.now["listen"]
        form = dict(model=s["model"], response_format="json", **({"language": s["language"].split("-")[0]} if s["language"] else {}))
        data, _ = await self.ask("listen", "POST", "/audio/transcriptions", data=form, files={"file": ("speech." + AUDIO[kind], audio, kind)})
        try:
            return dict(text=str(json.loads(data)["text"]).strip()[:16000])
        except (ValueError, KeyError, TypeError):
            raise HTTPException(502, "The voice server's answer was not readable")

    async def say(self, text, slot):
        s = self.now["speak"]
        text = str(text or "").strip()[:4000]
        if not text:
            raise HTTPException(400, "There is nothing to read")
        voice = self.now["agents"].get(slot, {}).get("voice") or s["voice"]
        data, kind = await self.ask("speak", "POST", "/audio/speech", json=dict(model=s["model"], input=text, speed=s["speed"], response_format="mp3", **({"voice": voice} if voice else {})))
        # Whatever the server claims, the browser only ever gets a sound.
        return Response(data, media_type=kind if kind in SPOKEN else "audio/mpeg")

    async def voices(self):
        """Names to choose from, where a server lists them. OpenAI itself does not."""
        try:
            data, _ = await self.ask("speak", "GET", "/audio/voices")
            found = json.loads(data)
            found = found.get("voices", found.get("data", [])) if isinstance(found, dict) else found
            names = [v if isinstance(v, str) else str(v.get("id") or v.get("name") or "") for v in found]
            return sorted({n[:120] for n in names if n})[:400]
        except (HTTPException, ValueError, AttributeError, TypeError):
            return []


def install(app, path, keys):
    voice = Voice(path, keys)

    @app.get("/api/voice")
    async def read():
        return voice.public()

    @app.post("/api/voice")
    async def change(body: dict):
        voice.change(body)
        return voice.public()

    @app.get("/api/voice/voices")
    async def voices():
        return await voice.voices()

    @app.post("/api/voice/speak")
    async def speak(body: dict):
        return await voice.say(body.get("text"), str(body.get("slot")))

    @app.post("/api/voice/upload")
    async def listen(req: Request):
        audio = await req.body()
        if len(audio) > MOST:
            raise HTTPException(413, "This recording is too long")
        return await voice.hear(audio, req.headers.get("content-type", "").split(";")[0].strip().lower())

    return voice
