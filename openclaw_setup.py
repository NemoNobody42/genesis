"""OpenClaw gateway for one agent, with private state and its own settings panel.

Only the settings Resonance needs to reach the gateway are written at each start.
Everything else is a default for the first start and belongs to the owner, who
can change it in the panel. The gateway only accepts the console and the agent's
worker, which prove themselves with the key file. The panel is reached through
panels.py after the owner signs in to Resonance.
"""

import json

IMAGE = "ghcr.io/openclaw/openclaw@sha256:909fb2622dd9aa6bf7f64357ecab1a697e03cf2b708fa61ee47658e7ab4c15ae"
# The same version's source, for its documentation. Change it together with IMAGE.
DOCS = "f21b3e01ff2dac6ced8f08fdf6cff23bbc95c108"
KEY_FILE = "/home/node/.openclaw/genesis-key"
# The console rewrites the browser's origin to this one after checking it.
ORIGIN = "http://genesis.internal"

START = r"""
umask 077
printf '%s' "$GENESIS_KEY" > "$GENESIS_KEY_FILE"
node <<'JS'
const fs = require("fs"), JSON5 = require("/app/node_modules/json5");
const path = process.env.OPENCLAW_CONFIG_PATH, mark = path + ".genesis";
const { always, first } = JSON.parse(process.env.GENESIS_CONFIGURATION);
const plain = (v) => v && typeof v === "object" && !Array.isArray(v);
const put = (to, from) => {
  for (const [k, v] of Object.entries(from))
    if (plain(v) && plain(to[k])) put(to[k], v);
    else to[k] = v;
  return to;
};
let now = {};
if (fs.existsSync(path) && fs.existsSync(mark)) {
  try { now = JSON5.parse(fs.readFileSync(path, "utf8")); if (!plain(now)) throw 0; }
  catch { now = {}; fs.renameSync(path, path + ".broken"); }
}
if (!Object.keys(now).length) now = structuredClone(first);
now.gateway = plain(now.gateway) ? now.gateway : {};
delete now.gateway.auth;
fs.writeFileSync(path + ".new", JSON.stringify(put(now, always), null, 2));
fs.renameSync(path + ".new", path);
fs.writeFileSync(mark, "1");
JS
unset GENESIS_CONFIGURATION GENESIS_KEY
exec node openclaw.mjs gateway
"""


def service(network, token, model_url, model, model_key, tools=None):
    always = {
        "gateway": {
            "mode": "local",
            "bind": "lan",
            "port": 18789,
            "auth": {
                "mode": "trusted-proxy",
                "trustedProxy": {
                    "userHeader": "x-occ-identity",
                    "delegation": {"credentialFile": KEY_FILE},
                },
            },
            # Docker assigns addresses. The key, not the address, is the proof.
            "trustedProxies": ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "198.19.0.0/16"],
            "controlUi": {"enabled": True, "allowedOrigins": [ORIGIN]},
            "http": {
                "endpoints": {
                    "chatCompletions": {"enabled": True, "images": {"allowUrl": False}}
                }
            },
        },
        "models": {
            "providers": {
                "genesis": {
                    "baseUrl": model_url,
                    "apiKey": model_key or "local",
                    "api": "openai-completions",
                    # A shared model server can be slow. Longer than Resonance itself waits, see context.py.
                    "timeoutSeconds": 960,
                    "models": [
                        {
                            "id": model,
                            "name": model,
                            "contextWindow": 32768,
                            "maxTokens": 2048,
                            # Ask the model server to report token counts.
                            "compat": {"supportsUsageInStreaming": True},
                        }
                    ],
                }
            }
        },
        # The owner's connections, with Resonance's permissions. See engine_tools.py.
        "mcp": {
            "servers": {
                "genesis": {
                    "url": tools or f"http://{network}:8000/mcp",
                    "transport": "streamable-http",
                    "headers": {"Authorization": "Bearer " + token},
                }
            }
        },
        "discovery": {"mdns": {"mode": "off"}},
    }
    first = {
        "agents": {
            "defaults": {
                "model": {"primary": "genesis/" + model},
                "heartbeat": {"every": "0m"},
                "skipBootstrap": True,
                "memorySearch": {"enabled": False},
            }
        },
        "tools": {"allow": ["session_status", "genesis__*"], "elevated": {"enabled": False}},
    }
    return dict(
        image=IMAGE,
        networks=[network],
        restart="unless-stopped",
        volumes=["openclaw:/home/node/.openclaw"],
        environment={
            "OPENCLAW_CONFIG_PATH": "/home/node/.openclaw/openclaw.json",
            "GENESIS_KEY": token,
            "GENESIS_KEY_FILE": KEY_FILE,
            "GENESIS_CONFIGURATION": json.dumps(
                dict(always=always, first=first)
            ).replace("$", "$$"),
        },
        entrypoint=["sh", "-ec"],
        command=[START.replace("$", "$$")],
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
        extra_hosts=["host.docker.internal:host-gateway"],
        healthcheck={
            "test": ["CMD", "node", "dist/docker-healthcheck.js"],
            "interval": "15s",
            "timeout": "10s",
            "retries": 5,
            "start_period": "60s",
        },
    )

# Run only on an explicit owner request. Never send engine secrets to the console.
SYNC = ("node", "-e", r"""
const fs = require("fs"), JSON5 = require("/app/node_modules/json5");
const file = process.env.OPENCLAW_CONFIG_PATH;
const {always,first} = JSON.parse(process.env.GENESIS_CONFIGURATION);
const input = fs.readFileSync(file,"utf8");
const cfg = JSON5.parse(input);
function section(parent,key) {
  const value = parent[key] ??= {};
  if(typeof value !== "object" || Array.isArray(value)) throw Error("Invalid config section");
  return value;
}
const defaults = section(section(cfg,"agents"),"defaults");
if(typeof defaults.model === "string") defaults.model = {};
section(defaults,"model").primary = first.agents.defaults.model.primary;
section(section(cfg,"models"),"providers").genesis = always.models.providers.genesis;
section(section(cfg,"mcp"),"servers").genesis = always.mcp.servers.genesis;
const write = (dest,data)=>{
  const tmp = dest + "." + require("crypto").randomUUID();
  fs.writeFileSync(tmp,data,{mode:0o600,flag:"wx"});
  fs.renameSync(tmp,dest);
};
write(file+".before-genesis-sync",input);
if(fs.readFileSync(file,"utf8")!==input) throw Error("Settings changed during sync");
write(file,JSON.stringify(cfg,null,2));
""")
