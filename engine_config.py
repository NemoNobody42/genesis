"""An engine's own settings file, read and changed for the overseer.

The top half is rules without side effects, used by the console and again by the
host helper, which trusts nothing the console sends. Every setting belongs to one
area. Anything not listed is "other", which counts as powerful. Locked settings
hold keys, security, or the engine's link to Resonance. They are never shown or changed.

The bottom half runs on the host. Secrets are removed there, before anything is
sent to the console. Each change is tried on a copy with the engine's own check,
the old file is kept, and it is put back if the engine does not start.
"""

import json
import re
import subprocess

from engines import CATALOG, names

AREAS = [
    dict(id="replies", title="Replies and thinking", risky=False, about="Style, length, reasoning, limits per reply and display."),
    dict(id="memory", title="Memory and context", risky=False, about="What it remembers and how long chats are shortened."),
    dict(id="work", title="Schedules", risky=False, about="Timed work in the engine itself."),
    dict(id="tools", title="Tools and terminal", risky=True, about="What it can run, open and change, and what needs approval."),
    dict(id="channels", title="Channels and contacts", risky=True, about="Where it can be reached, by whom, and its voice services."),
    dict(id="addons", title="Connections, plugins and skills", risky=True, about="Tool servers and add-ons of its own."),
    dict(id="other", title="Everything else", risky=True, about="Model services, logging and settings not listed above."),
]
IDS = [a["id"] for a in AREAS]
RISKY = {a["id"] for a in AREAS if a["risky"]}
TITLES = {a["id"]: a["title"] for a in AREAS}
LOCKED = "locked"

_D = "agents.defaults."
# The longest matching start decides.
_MAP = {
    "openclaw": {
        "replies": ["messages", "ui", *(_D + k for k in (
            "params", "thinkingDefault", "fastModeDefault", "verboseDefault", "reasoningDefault", "toolProgressDetail",
            "blockStreamingDefault", "blockStreamingBreak", "blockStreamingChunk", "blockStreamingCoalesce", "humanDelay",
            "typingMode", "typingIntervalSeconds", "silentReply", "userTimezone", "timeoutSeconds", "name", "identity"))],
        "memory": ["memory.citations", "memory.search.enabled", "session.reset", "session.resetByType", "session.resetTriggers", "session.maintenance",
                   *(_D + k for k in ("compaction", "contextPruning", "contextInjection", "contextLimits", "contextHandoff", "startupContext",
                                      "bootstrapMaxChars", "bootstrapTotalMaxChars", "promptCacheKeepWarm", "skipBootstrap"))],
        "work": ["cron.enabled", "cron.skipMissedJobs", "cron.sessionRetention", "cron.labelResults"],
        "tools": ["tools", "browser", "approvals", "commands", "nodeHost", "acp", "attachments",
                  *(_D + k for k in ("tools", "sandbox", "elevatedDefault", "subagents"))],
        "channels": ["channels", "bindings", "broadcast", "talk", "tts", "accessGroups", "session", "messages.groupChat", _D + "tts", _D + "groupChat"],
        "addons": ["mcp", "plugins", "skills", "hooks", _D + "skills"],
        LOCKED: ["gateway", "discovery", "secrets", "auth", "env", "security", "meta", "wizard", "proxy", "$schema", "models.providers.genesis",
                 "mcp.servers.genesis", _D + "model", _D + "authInheritance", _D + "nativeRuntimeConsent"],
    },
    "hermes": {
        "replies": ["agent", "display", "streaming", "timezone", "human_delay", "model.max_tokens", "model.temperature", "model.context_length"],
        "memory": ["memory", "compression", "context", "prompt_caching", "session", "sessions"],
        "work": ["cron", "goals", "loops"],
        "tools": ["platform_toolsets", "toolsets", "tools", "terminal", "browser", "code_execution", "delegation", "approvals", "command_allowlist",
                  "tool_loop_guardrails", "tool_output", "computer_use", "web", "x_search", "vision", "hooks_auto_accept", "quick_commands",
                  "bot_desktop", "agent.disabled_toolsets"],
        "channels": ["telegram", "discord", "slack", "whatsapp", "signal", "matrix", "mattermost", "bluebubbles", "email", "sms", "platforms", "gateway",
                     "webhook", "stt", "tts", "voice", "wake_word", "group_sessions_per_user", "platform_hints", "channel_prompts", "hosted_rooms"],
        "addons": ["mcp_servers", "mcp", "plugins", "skills", "hooks"],
        LOCKED: ["_config_version", "auth", "secrets", "vault", "security", "privacy", "network", "proxy", "dashboard", "providers", "custom_providers",
                 "credential_pool_strategies", "onboarding", "nous", "model", "mcp_servers.genesis"],
    },
}
_RULES = {e: sorted(((tuple(p.split(".")), a) for a, rows in areas.items() for p in rows), key=lambda r: -len(r[0])) for e, areas in _MAP.items()}
# A name made of any of these holds a secret.
_SECRET = {"key", "keys", "apikey", "token", "secret", "secrets", "password", "passwords", "passwd", "passphrase", "credential", "credentials", "auth",
           "authorization", "cookie", "cookies", "header", "headers", "env", "bearer", "dsn", "pat", "private"}
_ENDS = ("token", "secret", "password", "apikey", "credential", "credentials")
# These steer an agent or point somewhere, so they are never an everyday setting.
_STEERS = {"prompt", "prompts", "instruction", "instructions", "hint", "hints", "command", "commands", "script", "url", "urls", "uri", "endpoint", "host",
           "path", "paths", "dir", "file", "files", "hook", "hooks", "exec", "webhook", "provider", "providers", "model", "models"}
_HIDDEN = re.compile(r"(?:^|[^a-z0-9])(?:sk-|ghp_|gho_|github_pat_|xox[baprs]-|bearer\s|eyj[a-z0-9_-]{10})|://[^/\s:@]+:[^/\s@]+@|-----BEGIN|\b\d{8,10}:[a-z0-9_-]{30,}|(?=[a-z0-9_+/=-]{32,})(?=[^\s]*\d)(?=[^\s]*[a-z])[a-z0-9_+/=-]{32,}", re.I)
_PLAIN = re.compile(r"[^\x00-\x1f\x7f]{1,200}")
MOST = 20  # settings in one request


def _words(name):
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


def secret_name(name, value=None):
    words = _words(name)
    if words and words[-1] == "tokens":  # a count, unless it holds text
        return not (value is None or type(value) in (int, float))
    return any(w in _SECRET or w.endswith(_ENDS) for w in words)


def secret_value(value):
    """Whether any text inside looks like a key."""
    if isinstance(value, str):
        return _HIDDEN.search(value) is not None
    if isinstance(value, list):
        return any(secret_value(v) for v in value)
    if isinstance(value, dict):
        return any(secret_name(k, v) or secret_value(v) for k, v in value.items())
    return False


def area(engine, path, value=None):
    """The area a setting belongs to, or "locked"."""
    if any(secret_name(p, value if i == len(path) - 1 else 0) for i, p in enumerate(path)):
        return LOCKED
    where = list(path)
    if engine == "openclaw" and where[:2] == ["agents", "entries"] and len(where) > 3:
        where = ["agents", "defaults", *where[3:]]  # one agent's own version of a default
    if engine == "openclaw" and where[:3] == ["agents", "defaults", "models"] and len(where) > 5 and where[4] == "params":
        return "replies"
    found = next((a for start, a in _RULES[engine] if tuple(where[: len(start)]) == start), "other")
    # A whole section cannot be replaced when part of it is locked.
    if found != LOCKED and any(a == LOCKED and len(s) > len(where) and s[: len(where)] == tuple(where) for s, a in _RULES[engine]):
        return LOCKED
    if found not in RISKY | {LOCKED} and any(w in _STEERS for p in where[1:] for w in _words(p)):
        return "other"
    return found


def split(name):
    """"a.b.c" to its parts. A backslash keeps a dot that is part of a name."""
    return [p.replace("\\.", ".") for p in re.split(r"(?<!\\)\.", name)]


def join(path):
    return ".".join(p.replace(".", "\\.") for p in path)


def valid_path(path):
    return (isinstance(path, list) and 1 <= len(path) <= 12
            and all(isinstance(p, str) and _PLAIN.fullmatch(p) and p not in ("__proto__", "constructor", "prototype", "$include") for p in path))


def _plain(value, depth=0):
    """Ordinary settings data. "${NAME}" could put a key somewhere it can be read."""
    if value is None or type(value) in (bool, int):
        return value is None or abs(value) < 2**53
    if type(value) is float:
        return value == value and abs(value) < 1e300
    if isinstance(value, str):
        return len(value) <= 4000 and "${" not in value and "\0" not in value
    if depth > 4:
        return False
    if isinstance(value, list):
        return len(value) <= 200 and all(_plain(v, depth + 1) for v in value)
    return (isinstance(value, dict) and len(value) <= 100
            and all(isinstance(k, str) and valid_path([k]) and _plain(v, depth + 1) for k, v in value.items()))


def expand(path, value):
    """One change per setting, so an object never hides what it replaces."""
    if isinstance(value, dict) and value:
        for key, inner in value.items():
            yield from expand([*path, key], inner)
    else:
        yield path, value


def fault(engine, change):
    """Why this single change is not allowed for anyone, or nothing."""
    if not isinstance(change, dict) or not set(change) <= {"path", "value", "remove", "before"} or not valid_path(change.get("path")):
        return "Use an exact setting name"
    name = join(change["path"])
    if ("remove" in change) == ("value" in change) or change.get("remove", True) is not True:
        return f"{name} needs a value, or remove"
    value = change.get("value")
    if not _plain(value) or (isinstance(value, dict) and value):
        return f"{name} has a value that cannot be used"
    if area(engine, change["path"], value) == LOCKED:
        return f"{name} is locked. It holds a key, security, or the link to Resonance"
    if secret_value(value):
        return f"{name} would hold something that looks like a key. The owner enters keys in the engine's own panel"
    # Without these, the engine loses its Resonance tools, or an empty list means every tool.
    if "value" in change and engine == "openclaw" and change["path"] == ["tools", "allow"] and (not isinstance(value, list) or "genesis__*" not in value):
        return "tools.allow must keep genesis__*"
    if "value" in change and engine == "hermes" and change["path"][0] == "platform_toolsets" and (
            not isinstance(value, list) or len(change["path"]) != 2 or not (set(value) & {"genesis", "no_mcp"} or not value)
            or (change["path"][1] in ("api_server", "cron") and "genesis" not in value)):
        return f"{name} must be a list that keeps genesis"
    if "remove" in change and (change["path"] in (["tools"], ["tools", "allow"]) or change["path"][0] == "platform_toolsets"):
        return f"{name} cannot be removed"
    return ""


def valid_settings(action, changes, engine):
    """The part of a helper request that is about settings. Checked again on the host."""
    if engine not in _MAP or action not in ("read", "check", "apply") or not isinstance(changes, list):
        return False
    if action == "read":
        return changes == []
    return (1 <= len(changes) <= MOST and len({join(c["path"]) for c in changes if isinstance(c, dict) and valid_path(c.get("path"))}) == len(changes)
            and not any(fault(engine, c) for c in changes)
            and (action == "check" or all(isinstance(c.get("before"), dict) and set(c["before"]) <= {"value"} for c in changes)))


# On the host

_OPENCLAW = r"""
const fs=require("fs"), os=require("os"), p=require("path"), JSON5=require("/app/node_modules/json5"), {spawnSync}=require("child_process");
const file=process.env.OPENCLAW_CONFIG_PATH, kept=file+".before-overseer";
const {action,changes}=JSON.parse(fs.readFileSync(0,"utf8"));
const check=ok=>{ if(!ok) throw Error("Cannot safely edit these settings"); };
const obj=x=>x&&typeof x==="object"&&!Array.isArray(x);
const say=x=>process.stdout.write(JSON.stringify(x));
const same=(a,b)=>{ const o=x=>Array.isArray(x)?x.map(o):obj(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,o(x[k])])):x; return JSON.stringify(o(a))===JSON.stringify(o(b)); };
function save(dest,bytes,was) {
  const tmp=dest+"."+require("crypto").randomUUID(), fd=fs.openSync(tmp,"wx",0o600);
  try {
    try { fs.writeFileSync(fd,bytes); fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
    if(was) check(fs.readFileSync(dest).equals(was));
    fs.renameSync(tmp,dest);
  } finally { fs.rmSync(tmp,{force:true}); }
}
function main() {
  const stat=fs.lstatSync(file);
  check(stat.isFile()&&stat.size<=1048576);
  if(action==="restore") { check(fs.lstatSync(kept).isFile()); save(file,fs.readFileSync(kept)); return say({}); }
  const original=fs.readFileSync(file), cfg=JSON5.parse(original.toString("utf8"));
  const simple=x=>typeof x==="number"?Number.isFinite(x)&&(!Number.isInteger(x)||Number.isSafeInteger(x)):Array.isArray(x)?x.every(simple):!obj(x)||(!Object.hasOwn(x,"$include")&&Object.values(x).every(simple));
  check(obj(cfg)&&simple(cfg));
  if(action==="read") return say({config:cfg});
  const before=[];
  for(const c of changes) {
    const path=[...c.path], last=path.pop();
    let at=cfg;
    for(const k of path) {
      if(!Object.hasOwn(at,k)) { if(c.remove) { at=null; break; } at[k]={}; }
      at=at[k];
      if(!obj(at)) return say({problem:c.path.join(".")+" is not inside a group of settings"});
    }
    const has=at!==null&&Object.hasOwn(at,last);
    before.push(has?{value:at[last]}:{});
    if(c.before&&!same(c.before,before.at(-1))) return say({problem:"The settings changed since this was asked"});
    if(!c.remove&&has&&obj(at[last])&&!obj(c.value)) return say({problem:c.path.join(".")+" is a group of settings. Name one inside it"});
    if(c.remove) { if(has) delete at[last]; } else if(!(has&&obj(at[last]))) at[last]=c.value;
  }
  const text=JSON.stringify(cfg,null,2)+"\n";
  check(Buffer.byteLength(text)<=1048576);
  const dir=fs.mkdtempSync(p.join(os.tmpdir(),"settings-"));
  try {
    const copy=p.join(dir,"openclaw.json");
    fs.writeFileSync(copy,text,{mode:0o600});
    const r=spawnSync("node",["/app/openclaw.mjs","config","validate","--json"],{env:{...process.env,OPENCLAW_CONFIG_PATH:copy},encoding:"utf8",timeout:40000});
    let v={}; try { v=JSON.parse(r.stdout); } catch {}
    if(r.status!==0||v.valid!==true) return say({problem:(v.issues||[]).slice(0,4).map(i=>i.path+": "+i.message).join(". ")||"OpenClaw does not accept this"});
  } finally { fs.rmSync(dir,{recursive:true,force:true}); }
  if(action==="apply") { save(kept,original); save(file,text,original); }
  say({before});
}
main();
"""

_HERMES = r"""
import contextlib,copy,io,json,os,pathlib,sys,tempfile
sys.path.insert(0,"/opt/hermes")
import yaml
from ruamel.yaml import YAML
path=pathlib.Path("/opt/data/config.yaml")
kept=path.with_suffix(".yaml.before-overseer")
ask=json.load(sys.stdin)
action=ask["action"]
def check(ok):
    if not ok:
        raise ValueError("Cannot safely edit these settings")
def save(dest,content,was=None):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
            tmp=pathlib.Path(f.name); f.write(content); f.flush(); os.fsync(f.fileno())
        if was is not None:
            check(path.read_bytes()==was)
        tmp.replace(dest)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
def same(a,b):
    return json.dumps(a,sort_keys=True,default=str)==json.dumps(b,sort_keys=True,default=str)
def main():
    check(not path.is_symlink() and path.is_file() and path.stat().st_size<=1048576)
    if action=="restore":
        check(kept.is_file() and not kept.is_symlink())
        save(path,kept.read_bytes())
        return {}
    original=path.read_bytes()
    cfg=yaml.safe_load(original)
    check(isinstance(cfg,dict))
    if action=="read":
        return dict(config=cfg)
    with contextlib.redirect_stdout(sys.stderr):
        from hermes_cli import config as own
        old={str(i) for i in own.validate_config_structure(copy.deepcopy(cfg))}
    # Hermes' own list leaves out some settings that its example and its file use.
    shown=yaml.safe_load(pathlib.Path("/opt/hermes/cli-config.yaml.example").read_text(encoding="utf-8")) or {}
    def inside(tree,parts):
        for p in parts:
            if not isinstance(tree,dict) or p not in tree:
                return False,None
            tree=tree[p]
        return True,tree
    start=copy.deepcopy(cfg)
    rt=YAML(typ="rt")
    rt.preserve_quotes=True
    rt.width=4096
    doc=rt.load(original.decode("utf8"))
    before=[]
    for c in ask["changes"]:
        name=".".join(c["path"])
        if not c.get("remove"):
            key=".".join(p.replace(".","\\.") for p in c["path"])
            known,near=own._validate_config_key(key)
            seen=[inside(shown,c["path"]),inside(start,c["path"])]
            known=known or any(s[0] for s in seen)
            if not known:
                return dict(problem=f"Hermes has no setting {name}."+(f" Did you mean {near}?" if near else ""))
            usual=next((v for v in (own._default_value_for_key(key),seen[0][1],seen[1][1]) if v is not None),None)
            for kind,word in ((bool,"true or false"),((int,float),"a number"),(str,"text"),(list,"a list")):
                if isinstance(usual,kind):
                    if c["value"] is not None and (not isinstance(c["value"],kind) or isinstance(c["value"],bool)!=isinstance(usual,bool)):
                        return dict(problem=f"{name} must be {word}")
                    break
        for tree in (cfg,doc):
            at=tree
            for k in c["path"][:-1]:
                if at.get(k) is None:
                    if c.get("remove"):
                        at=None
                        break
                    at[k]={}
                at=at[k]
                if not isinstance(at,dict):
                    return dict(problem=f"{name} is not inside a group of settings")
            last=c["path"][-1]
            has=at is not None and last in at
            if tree is cfg:
                before.append(dict(value=copy.deepcopy(at[last])) if has else {})
                if "before" in c and not same(c["before"],before[-1]):
                    return dict(problem="The settings changed since this was asked")
                if not c.get("remove") and has and isinstance(at[last],dict) and not isinstance(c["value"],dict):
                    return dict(problem=f"{name} is a group of settings. Name one inside it")
            if c.get("remove"):
                if has:
                    del at[last]
            elif not (has and isinstance(at[last],dict)):
                at[last]=copy.deepcopy(c["value"])
    out=io.StringIO()
    rt.dump(doc,out)
    updated=out.getvalue().encode()
    check(len(updated)<=1048576 and same(yaml.safe_load(updated),cfg))
    with contextlib.redirect_stdout(sys.stderr):
        new=[i for i in own.validate_config_structure(copy.deepcopy(cfg)) if str(i) not in old and getattr(i,"severity","error")=="error"]
    if new:
        return dict(problem=". ".join(str(getattr(i,"message",i)) for i in new[:4]))
    if action=="apply":
        save(kept,original)
        save(path,updated,original)
    return dict(before=before)
print(json.dumps(main(),default=str))
"""

_PROGRAMS = {
    "openclaw": ("node", "-e", _OPENCLAW),
    "hermes": ("/opt/hermes/.venv/bin/python", "-I", "-B", "-c", _HERMES),
}


def leaves(engine, config, path=()):
    """Every setting that may be shown, without the locked ones."""
    for key, value in config.items():
        here = [*path, str(key)]
        if isinstance(value, dict) and value:
            yield from leaves(engine, value, here)
            continue
        where = area(engine, here, value)
        if where == LOCKED or not valid_path(here):
            continue
        row = dict(path=here, area=where)
        if secret_value(value) or not _plain(value):
            yield {**row, "hidden": True}
        else:
            yield {**row, "value": value}


def _run(compose, data, hidden, slot, engine, action, changes):
    if not re.fullmatch(r"[0-9]|[12][0-9]|3[01]", slot) or engine not in _PROGRAMS:
        raise ValueError("Invalid engine")
    done = subprocess.run(
        [*compose, "exec", "-T", names(slot, engine), *_PROGRAMS[engine]],
        input=json.dumps(dict(action=action, changes=changes)).encode(), cwd=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=70, **hidden)
    result = json.loads(done.stdout)
    if not isinstance(result, dict):
        raise ValueError("Invalid response")
    return result


def work(compose, data, hidden, slot, engine, action, changes, say, restart):
    """One checked request. A "problem" is for the overseer to read. Anything else unexpected is an error."""
    if not isinstance(slot, str) or not valid_settings(action, changes, engine):
        raise ValueError("Invalid settings")
    args = (compose, data, hidden, slot, engine)
    say("Reading settings" if action == "read" else "Checking settings" if action == "check" else "Changing settings")
    if action == "read":
        rows = list(leaves(engine, _run(*args, "read", [])["config"]))
        return dict(rows=rows[:1500])
    result = _run(*args, action, changes)
    if "problem" in result:
        text = str(result["problem"])[:600]
        return dict(problem="The engine does not accept this." if secret_value(text) else text)
    before = result["before"]
    if len(before) != len(changes):
        raise ValueError("Invalid response")
    if action == "check":
        for c, was in zip(changes, before):
            # Never replace or show something that holds a key.
            inside = was.get("value")
            parts = expand([], inside) if isinstance(inside, dict) and inside else ()
            if secret_value(inside) or not _plain(inside) or any(area(engine, [*c["path"], *p], v) == LOCKED for p, v in parts):
                return dict(problem=f"{join(c['path'])} holds a key or something locked, so only the owner can change it")
        return dict(before=before)
    try:
        restart()
    except (OSError, subprocess.SubprocessError):
        say("Putting the old settings back")
        _run(*args, "restore", [])
        restart()
        return dict(problem=f"{CATALOG[engine]['title']} did not start with this change, so the old settings were put back.")
    return dict(before=before)
