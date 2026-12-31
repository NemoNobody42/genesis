"""Owner update settings. Only the local host companion can install code."""

import json
import time
import uuid
from pathlib import Path

import httpx
from fastapi import HTTPException

from update_host import VERSION, asset, valid_repo, version

DEFAULT_REPO = "NemoNobody42/genesis"


def load(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf8")
    temp.replace(path)


async def latest(repo):
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            response = await client.get(
                f"https://api.github.com/repos/{repo}/releases/latest",
                headers={"Accept": "application/vnd.github+json"},
            )
            if response.status_code == 404:
                repo_info = await client.get(f"https://api.github.com/repos/{repo}")
                repo_info.raise_for_status()
                return {"empty": True, "checked": int(time.time())}
            response.raise_for_status()
            data = response.json()
        tag = data["tag_name"]
        release = tag.removeprefix("v")
        version(release)
        if data["draft"] or data["prerelease"]:
            raise ValueError
        files = {a["name"] for a in data["assets"] if a["state"] == "uploaded"}
        name = asset(release)
        return {
            "tag": tag,
            "version": release,
            "notes": str(data.get("body") or "")[:6000],
            "packaged": {name, name + ".sig"} <= files,
            "checked": int(time.time()),
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        raise HTTPException(
            502,
            "Cannot read a stable GitHub release. Check the public repository, tag and GitHub rate limit.",
        ) from None


def install(app, path: Path):
    @app.get("/api/updates")
    async def status():
        data = load(path)
        data.setdefault("repo", DEFAULT_REPO)
        host = load(path.with_name("updater-status.json"))
        job = data.get("job", {})
        release = data.get("release", {})
        online = host.get("seen", 0) > time.time() - 90
        ready = online and host.get("repo") == data.get("repo")
        pending = bool(
            job and job["expires"] > time.time() and job["id"] != host.get("done")
        )
        return dict(
            **data,
            installed=VERSION,
            host=host,
            online=online,
            ready=ready,
            pending=pending,
            newer=version(release.get("version", VERSION)) > version(VERSION),
        )

    @app.post("/api/updates")
    async def change(body: dict):
        data = load(path)
        action = body.get("action")
        repo = body.get("repo")
        if not valid_repo(repo):
            raise HTTPException(400, "Use a GitHub repository in owner/name format.")
        state = await status()
        if state["pending"] or (state["online"] and state["host"].get("busy")):
            raise HTTPException(409, "An update is pending.")
        if action == "save":
            if repo != data.get("repo"):
                data = {"repo": repo}
        elif action == "check":
            result = await latest(repo)
            if data != load(path):
                raise HTTPException(409, "Settings changed. Refresh and retry.")
            data = {"repo": repo, "release": result}
        elif action == "install":
            release = data.get("release", {})
            if not (
                state["ready"]
                and state["newer"]
                and release.get("packaged")
                and data["repo"] == repo
                and body.get("tag") == release["tag"]
                and release["checked"] > time.time() - 3600
            ):
                raise HTTPException(
                    409, "Check releases again and connect the matching host updater."
                )
            data["job"] = {
                "id": uuid.uuid4().hex,
                "repo": repo,
                "tag": release["tag"],
                "expires": int(time.time()) + 300,
            }
        else:
            raise HTTPException(400, "Unknown action.")
        save(path, data)
        return await status()
