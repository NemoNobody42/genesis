"""Read-only host helper. Extract public fields inside the engine container.

No config file, parser error, or arbitrary environment variable is returned.
An absent setting means unknown, never a request to reset it.
"""

import json
import re
import subprocess

from engines import names

_LIST = r"[\w*][\w.*-]{0,47}(?:, [\w*][\w.*-]{0,47}){0,31}"
_FIELDS = {
    "name": r"[\w '-]{1,48}",
    "provider": r"[\w-]{1,48}",
    "model": r"[\w-][\w.:-]*(?:/[\w-][\w.:-]*){0,3}",
    "heartbeat": r"\d{1,7}(?:ms|[smhd])",
    "context_window": r"[1-9]\d{0,7}|100000000",
    "max_tokens": r"[1-9]\d{0,7}|100000000",
    "temperature": r"(?:[0-9](?:\.[0-9]{1,16})?|10(?:\.0)?)",
    "tools": _LIST,
    "channels": _LIST,
    "skills": _LIST,
}
_DENY = r"(?:^|[ /,])(?:sk-|ghp_|github_pat_|xox[baprs]-|bearer )|[a-z0-9]{36}|://|www\.|\.\.|(?:^|[ /,])(?:localhost|[\w.-]+\.[a-z]+|\d+(?:\.\d+){3}):\d+"

# Keep validation identical inside each engine and on the host. Only these
# fixed pattern constants are embedded in the programs, never caller input.
_OPENCLAW = r"""
const fs = require("fs"), JSON5 = require("/app/node_modules/json5");
const file = process.env.OPENCLAW_CONFIG_PATH;
const stat = fs.lstatSync(file);
if (!stat.isFile() || stat.size > 1048576) process.exit(1);
const cfg = JSON5.parse(fs.readFileSync(file, "utf8"));
const plain = x => x && typeof x==="object" && !Array.isArray(x);
if (!plain(cfg)) process.exit(1);
const out = {}, deny = new RegExp(DENY,"i");
function valid(k, v) {
  const pattern = k==="name" ? "[\\p{L}\\p{N}_ '-]{1,48}" : fields[k];
  return typeof v==="string" && !deny.test(v) && !/[\r\n]/.test(v) &&
         new RegExp("^(?:"+pattern+")$","u").test(v);
}
function field(k,v) {
  if (typeof v==="number") v=String(v);
  if (typeof v==="string" && v.length<=128 && valid(k,v)) out[k]=v;
}
function names(k,items) {
  if (!Array.isArray(items)) return;
  const seen = new Set();
  for (const item of items) {
    if (typeof item!=="string" || !/^[\w*][\w.*-]{0,47}$/.test(item) || !valid(k,item)) continue;
    if ([...seen,item].join(", ").length>384 || seen.size>=32) break;
    seen.add(item);
  }
  if (seen.size) out[k]=[...seen].join(", ");
}
function enabled(section) {
  return Object.entries(section||{}).filter(([k,v]) =>
    !["defaults","modelByChannel","modelAllowlist"].includes(k) &&
    plain(v) && v.enabled!==false).map(([k])=>k);
}
const agents = cfg.agents || {}, d = agents.defaults || {};
const list = (Array.isArray(agents.list) ? agents.list : Object.values(plain(agents.entries) ? agents.entries : {})).filter(plain);
const a = list.find(x=>x.default===true) || list[0] || {};
field("name", a.identity?.name || a.name || d.identity?.name);
const m = a.model ?? d.model;
field("model", typeof m==="string" ? m : m?.primary);
const [provider,...rest] = (out.model||"").split("/");
if (rest.length) field("provider", provider);
const models = cfg.models?.providers?.[out.provider]?.models;
const spec = (Array.isArray(models) && models.find(x=>x?.id===rest.join("/"))) || {};
const params = d.models?.[out.model]?.params || {};
field("heartbeat", a.heartbeat?.every ?? d.heartbeat?.every);
names("tools", a.tools?.allow ?? cfg.tools?.allow ?? cfg.tools?.alsoAllow);
names("channels", enabled(cfg.channels));
names("skills", a.skills ?? d.skills ?? enabled(cfg.skills?.entries));
field("context_window", a.contextTokens ?? d.contextTokens ?? spec.contextWindow);
field("max_tokens", params.maxTokens ?? spec.maxTokens);
field("temperature", params.temperature ?? a.temperature ?? d.temperature);
process.stdout.write(JSON.stringify(out));
"""

_HERMES = r"""
import json, os, pathlib, re, yaml
path = pathlib.Path("/opt/data/config.yaml")
if path.is_symlink() or not path.is_file() or path.stat().st_size > 1048576:
    raise SystemExit(1)
cfg = yaml.safe_load(path.read_bytes())
if not isinstance(cfg, dict):
    raise SystemExit(1)
out = {}
def section(x):
    return x if isinstance(x,dict) else {}
def field(k,v):
    if type(v) in (int,float):
        v = str(v)
    if isinstance(v,str) and len(v)<=128 and re.fullmatch(fields[k],v) and not re.search(DENY,v,re.I):
        out[k] = v
def names(k,items):
    if not isinstance(items,list):
        return
    seen = []
    for item in items:
        if (not isinstance(item,str) or not re.fullmatch(r"[\w*][\w.*-]{0,47}",item)
                or re.search(DENY,item,re.I) or item in seen):
            continue
        if len(", ".join(seen+[item]))>384 or len(seen)>=32:
            break
        seen.append(item)
    if seen:
        out[k] = ", ".join(seen)
def enabled(x):
    return [k for k,v in section(x).items() if isinstance(v,dict) and v.get("enabled") is not False]
agent = section(cfg.get("agent"))
model = section(cfg.get("model"))
field("name",agent.get("name") or cfg.get("agent_name"))
primary = model.get("default") or model.get("model") or cfg.get("model")
if primary in ("${GENESIS_MODEL}", "$GENESIS_MODEL"):
    primary = os.getenv("GENESIS_MODEL")
    if primary == "genesis":
        primary = "genesis/genesis"
field("model",primary)
field("provider",model.get("provider"))
field("heartbeat",section(cfg.get("heartbeat")).get("every"))
names("tools", section(cfg.get("platform_toolsets")).get("api_server",cfg.get("toolsets")))
names("channels", enabled(cfg.get("platforms") or cfg.get("channels")))
skills = cfg.get("skills")
names("skills", skills if isinstance(skills,list) else section(skills).get("enabled",enabled(section(skills).get("entries"))))
field("context_window",model.get("context_length") or model.get("context_window"))
field("max_tokens",model.get("max_tokens",agent.get("max_tokens")))
field("temperature",model.get("temperature",agent.get("temperature",cfg.get("temperature"))))
print(json.dumps(out))
"""

_JS = "const fields=" + json.dumps(_FIELDS) + ", DENY=" + json.dumps(_DENY) + ";\n"
_PY = f"fields={_FIELDS!r}\nDENY={_DENY!r}\n"
READERS = {
    "openclaw": ("node", "-e", _JS + _OPENCLAW),
    "hermes": ("/opt/hermes/.venv/bin/python", "-I", "-B", "-c", _PY + _HERMES),
}


def snapshot(compose, data, hidden, slot, engine):
    """Return a flat dict of display strings, or {} if the read failed."""
    if not isinstance(slot, str) or not re.fullmatch(r"[0-9]|[12][0-9]|3[01]", slot):
        return {}
    if not isinstance(engine, str) or engine not in READERS:
        return {}
    try:
        result = subprocess.run(
            [*compose, "exec", "-T", names(slot, engine), *READERS[engine]],
            cwd=data,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=12,
            check=True,
            **hidden,
        )
        if len(result.stdout) > 8192:
            return {}
        values = json.loads(result.stdout)
        if not isinstance(values, dict):
            return {}
        for key, value in values.items():
            if (
                key not in _FIELDS
                or not isinstance(value, str)
                or len(value) > (384 if _FIELDS[key] == _LIST else 128)
                or not re.fullmatch(_FIELDS[key], value)
                or re.search(_DENY, value, re.IGNORECASE)
            ):
                return {}
        return values
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return {}
