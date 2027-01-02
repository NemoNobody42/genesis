import asyncio, collections, contextlib, hashlib, json, os, re, secrets, time
from pathlib import Path
from urllib.parse import quote

import context
import httpx
from argon2 import PasswordHasher
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from redis.asyncio import Redis

slot = os.getenv("SLOT")
if slot is not None:
    from worker import app
else:
    from routing import Router
    from agent_templates import Library
    import reports
    problems = reports.Reports()
    library = Library(Path("/state/templates.json"))

    @contextlib.asynccontextmanager
    async def lifespan(_):
        comms_state.wake()  # deliver what was queued before a restart
        guided_state.wake()  # and finish an agent that was being created
        updates_state.wake()
        push_state.wake()
        vitals_state.wake()
        wakeups_state.wake()
        replies_state.wake()
        browser_state.wake()
        yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    keys = json.loads(os.environ["KEYS"])
    route_keys = json.loads(os.getenv("ROUTE_KEYS", "{}"))
    router = Router(Path("/state/endpoints.json"), keys)
    graph = Redis(
        host="graph",
        password=os.getenv("GRAPH_PASSWORD"),
        decode_responses=True,
        socket_timeout=5,
    )
    from recollection import Recollection
    recollections = Recollection(lambda: graph)
    ph = PasswordHasher()
    password = Path("/state/password")
    if not password.exists():
        password.write_text(ph.hash(os.environ.pop("INITIAL_PASSWORD")))
    sessions = {}
    remember_file = Path("/state/remembered.json")
    profile_file = Path("/state/profile.json")
    durations = {"session": 43200, "30": 30*86400, "60": 60*86400, "90": 90*86400, "forever": 365*86400}
    indefinite = 253402300799  # No application deadline. Browsers still cap cookie lifetimes.
    modes = {}

    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def private_json(path, data):
        temp = path.with_suffix(".new")
        with temp.open("w", encoding="utf-8") as stream:
            temp.chmod(0o600)
            json.dump(data, stream)
        temp.replace(path)

    # Keep bearer tokens out of persistent storage. A host password reset
    # replaces the password hash and invalidates all saved sessions too.
    def restore_sessions():
        try:
            data = json.loads(remember_file.read_text())
            if data["credential"] == digest(password.read_text()):
                valid = {}
                for key, expires in data["tokens"].items():
                    mode = data.get("modes", {}).get(key, "30")
                    if mode not in durations or mode == "session":
                        continue
                    if (expires == indefinite if mode == "forever" else
                            time.time() < expires <= time.time() + durations[mode]):
                        valid[key] = expires
                        modes[key] = mode
                return valid
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return {}

    remembered = restore_sessions()

    def persist_sessions():
        private_json(remember_file, {
            "credential": digest(password.read_text()),
            "tokens": remembered, "modes": modes,
        })

    def revoke(token):
        sessions.pop(token, None)
        if token and remembered.pop(digest(token), None) is not None:
            modes.pop(digest(token), None)
            persist_sessions()

    profile = json.loads(profile_file.read_text()) if profile_file.exists() else {}

    def owner_headers():
        return {"x-genesis-owner": quote(profile["name"], safe="")} if profile else {}
    failures = collections.defaultdict(collections.deque)
    app.mount("/static", StaticFiles(directory="static"))
    SHIELDS = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=(), display-capture=(), microphone=(self)",
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    }

    @app.middleware("http")
    async def protect(req, nxt):
        res = await guard(req, nxt)
        res.headers.update(SHIELDS)
        path = req.scope["path"]
        # The page's own files are kept, and checked for a newer version each time. Everything else is never stored.
        kept = path.startswith("/static/") and res.status_code in (200, 304)
        res.headers["Cache-Control"] = "public, max-age=2592000" if kept and path.startswith("/static/fonts/") else "no-cache" if kept else "no-store"
        return res

    async def guard(req, nxt):
        if req.scope["path"].startswith("/inference/"):
            i = req.scope["path"].split("/")[2]
            bearer = req.headers.get("authorization", "")
            if (
                i not in route_keys
                or not bearer.isascii()
                or not secrets.compare_digest(bearer, "Bearer " + route_keys[i])
            ):
                return JSONResponse({}, 401)
            length = req.headers.get("content-length", "0")
            if not length.isdecimal() or len(length) > 12 or int(length) > 40000000:
                return JSONResponse({}, 413)
            data = bytearray()
            async for chunk in req.stream():
                if len(data) + len(chunk) > 40000000:
                    return JSONResponse({}, 413)
                data.extend(chunk)
            req._body = bytes(data)
            return await nxt(req)
        linked = req.scope["path"].startswith("/agent-link/")
        if linked and not machine_state.link(req.scope["path"] + "/", req.headers.get("authorization", "")):
            return JSONResponse({}, 401)
        signal = req.method == "POST" and req.scope["path"].startswith("/signal/")  # its address is its key
        if req.method != "GET" and not linked and not signal and req.headers.get("x-genesis") != "1":
            return JSONResponse({}, 403)
        # Coming back from signing in to Google is the one visit that starts on another site.
        # It proves itself with a single-use code, and is answered without looking at the session.
        if req.headers.get("sec-fetch-site") == "cross-site" and req.scope["path"] != "/oauth/callback":
            return JSONResponse({}, 403)
        upload = req.scope["path"].endswith("/upload") and req.scope["path"].startswith(
            "/api/"
        )
        limit = (
            50500000
            if upload
            else 40000000 if linked
            else (12000000 if req.scope["path"].endswith(("/chat", "/past")) else 2000000 if req.scope["path"].startswith(("/outside/", "/machine/event")) else 14000000 if req.scope["path"].startswith("/cloud/") and req.headers.get("x-key") in keys.values() else 128000)
        )
        length = req.headers.get("content-length", "0")
        if not length.isdecimal() or len(length) > 12:
            return JSONResponse({}, 400)
        if int(length) > limit:
            return JSONResponse({}, 413)
        if req.scope["path"].startswith("/api/") and req.scope["path"] != "/api/login":
            token = req.cookies.get("genesis", "")
            if token not in sessions and remembered.get(digest(token), 0) > time.time():
                sessions[token] = remembered[digest(token)]
            if sessions.get(token, 0) <= time.time():
                return JSONResponse({}, 401)
        sent = None
        if req.method == "POST":
            data = bytearray()
            async for chunk in req.stream():
                if len(data) + len(chunk) > limit:
                    return JSONResponse({}, 413)
                data.extend(chunk)
            try:
                if not upload and not signal and req.scope["path"] != "/api/logout":
                    sent = json.loads(data)
                    if not isinstance(sent, dict):
                        return JSONResponse({}, 400)
            except (ValueError, RecursionError):
                return JSONResponse({}, 400)
            req._body = bytes(data)
        try:
            res = await nxt(req)
        except Exception as exc:
            problems.note(req.method, req.scope["path"], exc)
            raise
        if res.status_code >= 500:
            problems.note(req.method, req.scope["path"], res.status_code)
        if req.method == "GET" and req.scope["path"] == "/api/profile" and res.status_code == 200:
            if sessions.get(token) == indefinite:
                session_cookie(res, req, token, "forever")
        if req.method == "POST" and req.scope["path"].startswith("/api/"):
            oversight_state.deed(req.scope["path"], sent, res.status_code)
        return res

    @app.get("/signed-in")
    async def signed_in(req: Request):
        token = req.cookies.get("genesis", "")
        return bool(token and max(sessions.get(token, 0), remembered.get(digest(token), 0)) > time.time())

    @app.get("/")
    async def home():
        return FileResponse("static/index.html")

    @app.post("/api/login")
    async def login(req: Request):
        now = time.time()
        attempts = failures[req.client.host]
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= 8:
            raise HTTPException(429, "Wait a minute before trying again")
        attempts.append(now)
        body = await req.json()
        try:
            credential = password.read_text()
            await asyncio.to_thread(ph.verify, credential, body["password"])
            if password.read_text() != credential:
                raise ValueError
        except Exception:
            raise HTTPException(401, "Incorrect password")
        attempts.clear()
        mode = body.get("duration", "30" if body.get("remember") is True else "session")
        return issue(req, mode, True)

    def session_cookie(res, req, key, mode):
        res.set_cookie(
            "genesis", key, httponly=True, samesite="strict",
            max_age=None if mode == "session" else durations[mode],
            secure=req.url.scheme == "https" or req.headers.get("x-forwarded-proto") == "https",
        )

    def issue(req, mode, result):
        if not isinstance(mode, str) or mode not in durations:
            raise HTTPException(400, "Choose a sign-in duration")
        now = time.time()
        previous = req.cookies.get("genesis")
        revoke(previous)
        for token, expires in list(sessions.items()):
            if expires <= now:
                sessions.pop(token)
        key = secrets.token_urlsafe(40)
        sessions[key] = indefinite if mode == "forever" else now + durations[mode]
        if req.scope["path"] == "/api/session":
            for panel in panel_state.open.values():
                if panel["owner"] == previous:
                    panel["owner"] = key
        if mode != "session":
            for token_hash, expires in list(remembered.items()):
                if expires <= now:
                    remembered.pop(token_hash)
                    modes.pop(token_hash, None)
            modes[digest(key)] = mode
            remembered[digest(key)] = sessions[key]
            persist_sessions()
        res = JSONResponse(result)
        session_cookie(res, req, key, mode)
        return res

    @app.get("/api/session")
    async def current_session(req: Request):
        key = req.cookies["genesis"]
        mode = modes.get(digest(key), "session")
        return {"duration": mode, "expires": None if mode == "forever" else sessions[key]}

    @app.post("/api/session")
    async def change_session(req: Request, body: dict):
        return issue(req, body.get("duration"), True)

    @app.post("/api/logout")
    async def logout(req: Request):
        revoke(req.cookies.get("genesis"))
        r = JSONResponse(True)
        r.delete_cookie("genesis")
        return r

    @app.post("/api/password")
    async def change(req: Request):
        body = await req.json()
        value = body.get("password")
        if not isinstance(value, str) or len(value) < 14:
            raise HTTPException(400, "Minimum 14 characters")
        if value != body.get("confirm"):
            raise HTTPException(400, "New passwords do not match")
        try:
            await asyncio.to_thread(ph.verify, password.read_text(), body["current"])
        except Exception:
            raise HTTPException(403, "Incorrect current password")
        temp = password.with_suffix(".new")
        temp.write_text(await asyncio.to_thread(ph.hash, value))
        temp.chmod(0o600)
        temp.replace(password)
        sessions.clear()
        remembered.clear()
        modes.clear()
        remember_file.unlink(missing_ok=True)
        return True

    @app.get("/api/profile")
    async def owner_profile():
        return profile

    @app.post("/api/profile")
    async def save_profile(req: Request):
        data = await req.json()
        limits = {"name": 80, "email": 254, "phone": 40, "location": 160}
        if data.keys() - limits.keys():
            raise HTTPException(400, "Unknown profile field")
        values = {}
        for field, limit in limits.items():
            value = data.get(field, "")
            if not isinstance(value, str) or len(value) > limit or not value.isprintable():
                raise HTTPException(400, f"Check your {field}")
            values[field] = value.strip()
        if not values["name"]:
            raise HTTPException(400, "Enter your name")
        if values["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+", values["email"]):
            raise HTTPException(400, "Check your email address")
        private_json(profile_file, values)
        profile.update(values)
        return profile

    # How Resonance looks: the same on every device the owner signs in on.
    look_file = Path("/state/look.json")

    @app.get("/api/look")
    async def owner_look():
        return json.loads(look_file.read_text()) if look_file.exists() else {}

    @app.post("/api/look")
    async def save_look(body: dict):
        number = lambda v, most: v is None or type(v) in (int, float) and 0 <= v <= most
        if (body.keys() != {"theme", "hue", "vivid", "motion"} or body["theme"] not in ("light", "dark", None)
                or body["motion"] not in ("limited", None) or not number(body["hue"], 360) or not number(body["vivid"], 150)):
            raise HTTPException(400, "Check the look settings")
        private_json(look_file, {k: body[k] for k in ("theme", "hue", "vivid", "motion")})
        return True

    @app.post("/memory/{i}")
    async def memory(i: str, req: Request):
        given = req.headers.get("x-key", "")
        if i not in keys or not given.isascii() or not secrets.compare_digest(given, keys[i]):
            raise HTTPException(403)
        body = await req.json()
        if body == {"reset": True}:
            await graph.delete("bot" + i)
            return True
        return await recollections.use(i, body)

    async def forward(i, action, body):
        if i not in keys:
            raise HTTPException(404)
        try:
            async with httpx.AsyncClient(timeout=context.TASK + 10 if action == "delegate" else context.TASK + 60 + comms.RULES["wait"][2] if action == "inbox" else context.PATIENCE + 10 if action == "blend" else 35, trust_env=False, verify=comms.TLS) as client:
                r = await client.post(
                    f"http://bot{i}:8000/run/" + action,
                    json=body,
                    headers={"x-key": keys[i], "x-genesis-shield": oversight_state.level, **(owner_headers() if action in ("chat", "past") else {})},
                )
                return JSONResponse(r.json(), r.status_code)
        except Exception:
            return JSONResponse({"detail": "Worker unavailable"}, 503)

    import comms, oversight, team, updater
    oversight_state=oversight.install(app,Path("/state/oversight.json"),keys,forward)
    router.call=oversight_state.call
    async def working():
        replies = await asyncio.gather(*(forward(i, "status", {}) for i in keys))
        return any(r.status_code == 200 and json.loads(r.body).get("busy") for r in replies)
    updates_state=updater.install(app,Path("/state/updates.json"),working)
    team_state=team.install(app,Path("/state/team.json"),keys,forward)
    team_state.updates=updates_state
    import backups
    backup_state=backups.install(app,Path("/state/backups.json"))
    import folders
    folders.install(app,Path("/state/browse.json"))
    reports.install(app,problems,Path("/state"),keys,forward)
    import engines
    import usage
    usage.install(app,Path("/state/usage.json"),keys,router.meter)
    engine_state=engines.install(app,Path("/state/engines.json"),keys,forward,team_state)
    import panels
    panel_state=panels.install(app,keys,sessions,forward)
    import access_settings
    access_state=access_settings.install(app,Path("/state"),keys,forward)
    import sync_config
    reviews=sync_config.install(app,Path("/state"),keys,forward,router)
    import connections
    library_state=connections.install(app,Path("/state/connections.json"),keys,forward)
    import cloud
    import voice
    voice_state=voice.install(app,Path("/state/voice.json"),keys)
    voice_state.engines=engine_state
    cloud.install(app,Path("/state/cloud.json"),keys,library_state)
    comms_state=comms.install(app,Path("/state/comms.db"),keys,forward,team_state)
    team_state.record=comms_state.record
    import guided,handbook
    handbook.install(app)
    guided_state=guided.install(app,Path("/state/guided.json"),keys,forward,engines=engine_state,access=access_state,
        connections=library_state,comms=comms_state,team=team_state,router=router)
    guided_state.voices=voice_state
    team_state.guided=guided_state

    import machines
    machine_state=machines.install(app,Path("/state/machines.json"),keys,forward,team_state,lambda i,req: inference(i,req))
    def own_usage(slot, title, tokens, ms):
        router.meter.add(slot, tokens)
        oversight_state.call(slot, dict(model=title, name=oversight.OWN), tokens, ms)
    machine_state.spent = own_usage
    guided_state.machines=team_state.machines=machine_state
    team_state.feed=comms_state.feed
    import control,engine_docs
    control_state=control.install(app,Path("/state/control.json"),keys,forward,engine_state,team_state,engine_docs.Docs(Path("/state/docs")),oversight_state.write)
    team_state.control=control_state

    @app.get("/api/bots")
    async def bots():
        replies = await asyncio.gather(*(forward(i, "status", {}) for i in keys))
        result = []
        for i, r in zip(keys, replies):
            data = json.loads(r.body)
            if not isinstance(data, dict) or "id" in data:
                data = {"detail": "Worker unavailable"}
            if i == team_state.overseer and data.get("name"):
                asks, changes = team_state.waiting(), control_state.waiting()
                data = {**data, "removals": asks, "changes": changes,
                        "pending": (data.get("pending") or 0) + len(asks) + sum(c["state"] == "asked" for c in changes)}
            if data.get("name") and (where := machine_state.about(i)):
                data = {**data, "outside": where, "pending": (data.get("pending") or 0) + len(where["permits"])}
            elif data.get("name") and (asked := machine_state.waiting(i)):
                data = {**data, "permits": asked, "pending": (data.get("pending") or 0) + len(asked)}
            result.append(dict(id=i, **data, trust=machine_state.data["trust"].get(i, "ask")))
        return result

    import push

    def still_signed_in(who):
        return remembered.get(who, 0) > time.time() or any(digest(t) == who and end > time.time() for t, end in sessions.items())

    push_state = push.install(app, Path("/state"), digest, still_signed_in, bots)
    import vitals
    vitals_state = vitals.install(app, Path("/state/vitals.json"), backup_state, push_state.tell)

    import browser
    browser_state = library_state.browser = browser.install(app, Path("/state"), keys, library_state, engine_state)
    import replies
    replies_state = library_state.replies = replies.Replies(Path("/state/replies.json"), library_state, forward, bots, team_state,
                                                            lambda i: len(machine_state.waiting(i)))
    import wakeups
    wakeups_state = wakeups.install(app, Path("/state"), keys, forward)

    @app.get("/api/templates")
    async def templates():
        return library.list()

    @app.post("/api/templates")
    async def edit_templates(req: Request):
        return library.update(await req.json())

    @app.get("/api/endpoints")
    async def endpoint_list():
        return router.public()

    @app.post("/api/endpoints")
    async def endpoint_action(req: Request):
        try:
            return await router.update(await req.json())
        except (TypeError, ValueError, KeyError, AttributeError):
            raise HTTPException(400, "Check endpoint settings")

    @app.get("/inference/{i}/props")
    @app.get("/inference/{i}/v1/props")
    @app.get("/inference/{i}/v1/models")
    @app.post("/inference/{i}/v1/chat/completions")
    async def inference(i: str, req: Request):
        op = (
            "chat/completions"
            if req.method == "POST"
            else req.scope["path"].split("/")[-1]
        )
        await req.body()
        if op == "chat/completions":
            oversight_state.check(i)
        task = asyncio.create_task(router.relay(i, req, op))

        async def disconnected():
            while (await req.receive())["type"] != "http.disconnect":
                pass

        watch = asyncio.create_task(disconnected())
        try:
            await asyncio.wait([task, watch], return_when=asyncio.FIRST_COMPLETED)
            if not task.done():
                return JSONResponse({}, 499)
            return task.result()
        finally:
            for pending in (task, watch):
                if not pending.done():
                    pending.cancel()
            await asyncio.gather(task, watch, return_exceptions=True)

    @app.post("/api/{i}/{action}")
    async def proxy(i: str, action: str, req: Request):
        if action in ("wake","delegate","engine","inbox","panel","connections","sync-name","web-settings","own-tools","hand","reacted"):
            raise HTTPException(403)
        if action == "upload":
            if i not in keys:
                raise HTTPException(404)
            mime = req.headers.get("content-type", "")
            if not mime.startswith("multipart/form-data;"):
                raise HTTPException(400)
            async with httpx.AsyncClient(trust_env=False, timeout=60, verify=comms.TLS) as client:
                r = await client.post(
                    f"http://bot{i}:8000/run/upload",
                    content=await req.body(),
                    headers={"x-key": keys[i], "content-type": mime, **owner_headers()},
                )
                return JSONResponse(r.json(), r.status_code)
        body = await req.json()
        body.pop("_owner", None)
        body.pop("about", None)  # only the guided setup tells an agent what the owner is looking at
        if action == "save" and body.get("endpoint"):
            router.find(body["endpoint"])
        if action == "delete":
            if "request" in body:
                team_state.confirmed(i, body.pop("request"), body.get("confirm"))
            await engine_state.can_delete(i)
            guided_state.can_delete(i)
        result = await forward(i, action, body)
        if result.status_code==200 and action=="delete":
            engine_state.wipe(i)
            machine_state.clear(i)
            await machine_state.act(dict(action="trust", slot=i, trust="ask"))
            control_state.clear(i)
            guided_state.clear(i)
            reviews.clear(i)
            team_state.clear(i)
            router.meter.clear(i)
            oversight_state.clear(i)
            voice_state.clear(i)
            comms_state.clear(i)
            library_state.clear(i)
            wakeups_state.clear(i)
            browser_state.clear(i)
        if result.status_code == 200 and (
            action == "delete" or (action == "save" and "endpoint" in body)
        ):
            router.bind(i, body.get("endpoint", "") if action == "save" else "")
        return result
