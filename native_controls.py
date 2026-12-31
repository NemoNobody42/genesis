"""Allowlisted settings edits inside a pinned engine, never on its host copy.

Only typed options travel over stdin/stdout. Each edit reads fresh settings,
checks for concurrent changes and saves the previous bytes with mode 0600.
The caller handles restarting the service.
"""

import json
import re
import subprocess

import native_tools
from engines import names, valid_controls

_OPENCLAW = r"""
const fs = require("fs"), JSON5 = require("/app/node_modules/json5");
const path = process.env.OPENCLAW_CONFIG_PATH;
const {tools:wanted={}, ...changes} = JSON.parse(fs.readFileSync(0,"utf8"));
const check = ok => { if (!ok) throw Error("Cannot safely edit these settings"); };
const obj = x => x && typeof x==="object" && !Array.isArray(x);
const stat = fs.lstatSync(path);
check(stat.isFile() && stat.size<=1048576);
const original = fs.readFileSync(path);
const cfg = JSON5.parse(original.toString("utf8"));
check(obj(cfg));
const out = {};
function simple(x) {
  // Avoid rewriting includes, lossy JSON5 values, or integer precision.
  if (typeof x==="number") return Number.isFinite(x) && (!Number.isInteger(x)||Number.isSafeInteger(x));
  if (Array.isArray(x)) return x.every(simple);
  if (!obj(x)) return true;
  return !Object.hasOwn(x,"$include") && Object.values(x).every(simple);
}
check(simple(cfg));
const agents=cfg.agents||{}, d=agents.defaults;
// Agents are stored by name. Older settings used a list.
const raw = agents.entries || agents.list || {};
const entries = obj(raw) ? Object.values(raw) : raw;
const single = Array.isArray(entries) && entries.length<=1 && entries.every(obj);
const a = single ? entries[0]||{} : {};
const tools=cfg.tools;
const allow=tools?.allow;
const toggles={web_fetch:"fetch", web_search:"search"};
// Full browser access can expose CDP or another user's profile. The default
// image has no browser. Only offer an isolated built-in installation.
if (["/usr/bin/chromium","/usr/bin/google-chrome"].some(p=>fs.existsSync(p)) &&
    Object.keys(cfg.browser??{}).every(k=>["enabled","evaluateEnabled","headless"].includes(k)) &&
    cfg.browser?.evaluateEnabled!==true && cfg.browser?.headless!==false &&
    cfg.nodes===undefined && cfg.gateway?.nodes===undefined) toggles.browser="browser";

// Never turn an implicit policy into a new allowlist or clear the last
// allowlist entry (some versions interpret an empty list as unrestricted).
const simplePolicy=single && !a.tools && !d?.tools && obj(tools) &&
  Array.isArray(allow) && allow.every(s=>typeof s==="string" &&
    (/^[a-z0-9_.-]+$/.test(s) || s==="genesis__*")) &&
  !tools.profile && !tools.alsoAllow && !tools.byProvider &&
  !cfg.gateway?.tools && (!tools.deny || (Array.isArray(tools.deny) &&
    tools.deny.every(s=>typeof s==="string" && /^[a-z0-9_.-]+$/.test(s))));
if (simplePolicy) {
  for (const [key,sub] of Object.entries(toggles)) {
    if (tools.deny?.includes(key)) continue;
    const browser = key==="browser";
    if (!browser && tools.web!==undefined && !obj(tools.web)) continue;
    let section = browser ? cfg.browser : tools.web?.[sub];
    if (section!==undefined && (!obj(section) || (section.enabled!==undefined &&
        typeof section.enabled!=="boolean"))) continue;
    if (Object.hasOwn(changes,key)) {
      const enable=changes[key];
      check(typeof enable==="boolean");
      if (enable && !allow.includes(key)) allow.push(key);
      if (!enable) tools.allow=tools.allow.filter(x=>x!==key);
      if (browser) {
        section=cfg.browser??={};
        if (enable) { section.evaluateEnabled=false; section.headless=true; }
      } else {
        tools.web??={};
        section=tools.web[sub]??={};
      }
      section.enabled=enable;
    }
    out[key]=!tools.allow.includes(key) ? false : section?.enabled ?? null;
  }
}

// Every other built-in tool is an entry in the same list. "write" also grants
// apply_patch unless that is denied, so the two are always shown as they act.
const alias={exec:["bash"], automations:["cron"]}, files=["ls","read","write","edit","apply_patch"];
const spellings=id=>[id,...(alias[id]||[])];
function granted(id) {
  if (spellings(id).some(x=>tools.deny?.includes(x))) return false;
  return spellings(id).some(x=>tools.allow.includes(x)) || (id==="apply_patch" && granted("write"));
}
const known=simplePolicy ? ids.filter(id=>!["web_fetch","web_search","browser"].includes(id)) : [];
if (Object.keys(wanted).length) {
  const goal=Object.fromEntries(known.map(id=>[id,granted(id)]));
  for (const [id,on] of Object.entries(wanted)) {
    check(known.includes(id) && typeof on==="boolean");
    goal[id]=on;
  }
  for (const id of [...Object.keys(wanted),"apply_patch"]) {
    const on=goal[id];
    if (on===granted(id)) continue;
    if (on) {
      if (tools.deny) tools.deny=tools.deny.filter(x=>!spellings(id).includes(x));
      if (!granted(id)) tools.allow.push(id);
    } else {
      tools.allow=tools.allow.filter(x=>!spellings(id).includes(x));
      if (granted(id)) tools.deny=[...(tools.deny||[]),id];
    }
  }
  if (tools.deny && !tools.deny.length) delete tools.deny;
  // Its settings and keys are outside the workspace. Keep file tools away from them.
  if (tools.fs===undefined && files.some(id=>wanted[id]===true)) tools.fs={workspaceOnly:true};
  check(known.every(id=>granted(id)===goal[id]));
}
// Some versions read an empty list as "everything".
if (simplePolicy) check(tools.allow.length>0 || !allow.length);
const state=Object.fromEntries(known.map(id=>[id,granted(id)]));

const ref=typeof d?.model==="string" ? d.model : d?.model?.primary;
if (single && !a.model && !a.models && !a.params && typeof ref==="string" &&
    /^[\w-]+\/[\w.:-]+(?:\/[\w.:-]+)*$/.test(ref) &&
    (d.models===undefined||obj(d.models))) {
  const entry=d.models?.[ref];
  if ((entry===undefined||obj(entry)) && (entry?.params===undefined||obj(entry.params))) {
    const params=entry?.params||{};
    function numeric(key,aliases,valid) {
      const keys=aliases.filter(k=>Object.hasOwn(params,k));
      if (keys.length>1) return;
      const k=keys[0]||aliases[0];
      if (keys.length && !valid(params[k])) return;
      if (Object.hasOwn(changes,key)) {
        check(valid(changes[key]));
        d.models??={};
        d.models[ref]??={};
        d.models[ref].params=params;
        params[k]=changes[key];
      }
      out[key]=params[k]??null;
    }
    numeric("temperature",["temperature"],n=>typeof n==="number" && n>=0 && n<=2);
    numeric("max_tokens",["maxTokens","max_completion_tokens","max_tokens"],
      n=>Number.isInteger(n)&&n>=128&&n<=32768);
  }
}
function save(dest,bytes) {
  const tmp=dest+"."+require("crypto").randomUUID();
  const fd=fs.openSync(tmp,"wx",0o600);
  try {
    try { fs.writeFileSync(fd,bytes); fs.fsyncSync(fd); }
    finally { fs.closeSync(fd); }
    if (dest===path) check(fs.readFileSync(path).equals(original));
    fs.renameSync(tmp,dest);
  } finally { fs.rmSync(tmp,{force:true}); }
}
if (Object.keys(changes).length || Object.keys(wanted).length) {
  check(Object.entries(changes).every(([k,v])=>Object.hasOwn(out,k)&&out[k]===v));
  const updated=JSON.stringify(cfg,null,2)+"\n";
  check(Buffer.byteLength(updated)<=1048576);
  save(path+".before-genesis-controls",original);
  save(path,updated);
}
process.stdout.write(JSON.stringify({...out,tools:state}));
"""

_HERMES = r"""
import io,json,os,pathlib,sys,tempfile,yaml
from ruamel.yaml import YAML
def check(ok):
    if not ok:
        raise ValueError("Cannot safely edit these settings")
path = pathlib.Path("/opt/data/config.yaml")
changes=json.load(sys.stdin)
check(not path.is_symlink() and path.is_file() and path.stat().st_size<=1048576)
original=path.read_bytes()
cfg=yaml.safe_load(original)
check(isinstance(cfg,dict))
platforms=cfg.get("platform_toolsets") or {}
tools=platforms.get("api_server")
disabled=(cfg.get("agent") or {}).get("disabled_toolsets") or []
servers=cfg.get("mcp_servers") or {}
# Each id is one of Hermes' own tool groups. Reject inherited bundles, MCP collisions and API lists that could enable
# implicit MCP access when toggled. Other surfaces remain untouched.
# A group switched off for all of Hermes is left to its own panel.
known=set(ids)
supported=(isinstance(tools,list) and all(isinstance(x,str) for x in tools)
    and set(tools)<=known|{"genesis","no_mcp"} and isinstance(servers,dict) and not known&set(servers)
    and isinstance(disabled,list) and all(isinstance(x,str) for x in disabled) and set(disabled)<=known
    and (not tools or "no_mcp" in tools or ("genesis" in tools and "genesis" in servers)))
state={x:x in tools for x in ids if x not in disabled} if supported else {}
def save(dest,content):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            tmp=pathlib.Path(f.name)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if dest==path:
            check(path.read_bytes()==original)
        tmp.replace(dest)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
if changes:
    wanted={**changes.pop("tools",{}),**changes}
    check(supported and set(wanted)<=set(state) and all(type(v) is bool for v in wanted.values()))
    rt=YAML(typ="rt")
    rt.preserve_quotes=True
    doc=rt.load(original.decode("utf8"))
    new=[x for x in tools if x not in wanted]+[x for x in ids if wanted.get(x)]
    # Without a marker, Hermes would add every tool server to a list that names tools.
    if new and not tools:
        new.append("no_mcp")
    doc["platform_toolsets"]["api_server"]=new
    platforms["api_server"]=new
    output=io.StringIO()
    rt.dump(doc,output)
    updated=output.getvalue().encode()
    check(len(updated)<=1048576 and yaml.safe_load(updated)==cfg)
    save(path.with_suffix(".yaml.before-genesis-controls"),original)
    save(path,updated)
    state.update(wanted)
web=state.pop("web",None)
print(json.dumps({**({} if web is None else {"web":web}),"tools":state}))
"""

# The ids are fixed constants from native_tools.py, never caller input.
_IDS = {engine: json.dumps(native_tools.ids(engine)) for engine in ("openclaw", "hermes")}
_PROGRAMS = {
    "openclaw": (("node", "-e", f"const ids={_IDS['openclaw']};\n" + _OPENCLAW), {"web_fetch", "web_search", "browser", "temperature", "max_tokens"}),
    "hermes": (("/opt/hermes/.venv/bin/python", "-I", "-B", "-c", f"ids={_IDS['hermes']}\n" + _HERMES), {"web"}),
}


def _run(compose, data, hidden, slot, engine, changes):
    if (not isinstance(slot, str) or not re.fullmatch(r"[0-9]|[12][0-9]|3[01]",slot)
            or not isinstance(engine, str) or engine not in _PROGRAMS):
        raise ValueError("Invalid engine")
    program, allowed = _PROGRAMS[engine]
    if not set(changes)<=allowed|{"tools"}:
        raise ValueError("Unsupported engine controls")
    result=subprocess.run(
        [*compose,"exec","-T",names(slot,engine),*program],
        input=json.dumps(changes).encode(),
        cwd=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=15,
        **hidden,
    )
    if len(result.stdout)>8192:
        raise ValueError("Invalid response")
    values=json.loads(result.stdout)
    tools=values.pop("tools",None) if isinstance(values,dict) else None
    wanted={k:v for k,v in changes.items() if k!="tools"}
    if (not isinstance(tools,dict) or (tools and not native_tools.valid(tools,engine))
            or not changes.get("tools",{}).items()<=tools.items()
            or not set(values)<=allowed
            or any(v is not None and not valid_controls("apply",{k:v},engine) for k,v in values.items())
            or not wanted.items()<=values.items()):
        raise ValueError("Invalid settings")
    # Quick settings are drawn by the page itself, so the list leaves them out.
    rows=[row for row in native_tools.catalog(engine,tools) if row["id"] not in values]
    return {**values,"catalog":rows}


def read(compose, data, hidden, slot, engine):
    """Unsupported controls are absent. None means the engine supplies a default."""
    return _run(compose,data,hidden,slot,engine,{})


def apply(compose,data,hidden,slot,engine,changes):
    if not valid_controls("apply",changes,engine):
        raise ValueError("Invalid settings")
    return _run(compose,data,hidden,slot,engine,changes)
