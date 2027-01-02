"""Token counts per agent, and the latest resource sample from the host helper."""

import json
import time

HOUR = 3600
KEEP = 7 * 24  # hourly detail; totals are kept until the agent is deleted


def count(value):
    return value if type(value) is int and 0 <= value < 10**9 else 0


def reported(data):
    """Tokens from an OpenAI-compatible reply, or None if the server gave none."""
    use = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(use, dict):
        return None
    tokens = count(use.get("prompt_tokens")), count(use.get("completion_tokens"))
    return tokens if any(tokens) else None


def plain(pair):
    """Two counts an agent's own program reported, or None."""
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return None
    tokens = count(pair[0]), count(pair[1])
    return tokens if any(tokens) else None


class Stream:
    """Finds the usage event in a passing event stream without holding the stream."""

    LIMIT = 200_000

    def __init__(self):
        self.rest = b""
        self.tokens = None

    def feed(self, chunk):
        *lines, self.rest = (self.rest + chunk).split(b"\n")
        if len(self.rest) > self.LIMIT:
            self.rest = b""
        for line in lines:
            self.line(line)

    def line(self, line):
        if line.startswith(b"data:") and b'"usage"' in line:
            try:
                self.tokens = reported(json.loads(line[5:])) or self.tokens
            except (ValueError, RecursionError):
                pass

    def finish(self):
        self.line(self.rest)
        return self.tokens


class Meter:
    def __init__(self, path):
        self.path = path
        try:
            self.data = json.loads(path.read_text()) if path.exists() else {}
        except ValueError:
            self.data = {}

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data))
        temp.replace(self.path)

    def add(self, slot, tokens):
        now = int(time.time() // HOUR)
        item = self.data.setdefault(
            slot, dict(since=int(time.time()), total=[0, 0, 0, 0], hours={})
        )
        row = [*(tokens or (0, 0)), 1, 0 if tokens else 1]
        hour = item["hours"].setdefault(str(now), [0, 0, 0, 0])
        for target in (item["total"], hour):
            for i, value in enumerate(row):
                target[i] += value
        item["hours"] = {k: v for k, v in item["hours"].items() if int(k) > now - KEEP}
        try:
            self.save()
        except OSError:
            pass  # a full disk must not stop an agent's reply

    def clear(self, slot):
        if self.data.pop(slot, None):
            self.save()

    def read(self, slot):
        item = self.data.get(slot)
        if not item:
            return dict(day=named([0] * 4), total=named([0] * 4), since=None)
        now = int(time.time() // HOUR)
        day = [v for k, v in item["hours"].items() if int(k) > now - 24]
        return dict(
            day=named([sum(c) for c in zip(*day)] or [0] * 4),
            total=named(item["total"]),
            since=item["since"],
        )


def named(row):
    return dict(zip(("input", "output", "calls", "unreported"), row))


def install(app, path, keys, meter):
    @app.get("/api/usage")
    async def usage():
        # The helper only measures while someone is looking.
        path.with_name("usage-watch").touch()
        host = path.with_name("engines-status.json")
        status = json.loads(host.read_text(encoding="utf8")) if host.exists() else {}
        sample = status.get("usage") or {}
        now = time.time()
        fresh = sample.get("time", 0) > now - 45
        used = sample.get("agents", {}) if fresh else {}
        return dict(
            online=status.get("seen", 0) > now - 45,
            system=sample.get("system") if fresh else None,
            other=sample.get("other") if fresh else None,
            agents={slot: dict(meter.read(slot), **used.get(slot, {})) for slot in keys},
        )
