"""Generate a Compose project with isolated, reusable bot slots."""

import importlib, json, os, pathlib, secrets, sys

from engines import CATALOG, assignments, names

P = pathlib.Path
os.umask(0o077)


def setting(key, default):
    f = P(".env")
    return (
        next(
            (
                v.split("=", 1)[1]
                for v in f.read_text().splitlines()
                if v.startswith(key + "=")
            ),
            default,
        )
        if f.exists()
        else default
    )


count = int(setting("SLOTS", "4"))
if not 1 <= count <= 32:
    sys.exit("Choose 1 to 32 slots")
agents = setting("AGENTS", "0") == "1"
if agents and count < 3:
    sys.exit("AGENTS=1 requires at least three worker slots.")
saved = json.loads(P(".engines").read_text()) if P(".engines").exists() else {}
chosen = assignments(saved, count, agents)
keyfile = P(".keys")
keys = json.loads(keyfile.read_text()) if keyfile.exists() else {}
keys.setdefault("graph", secrets.token_hex(32))
for engine in ("hermes", "openclaw"):
    keys.setdefault(engine, secrets.token_hex(32))
for i in range(count):
    keys.setdefault(str(i), secrets.token_hex(32))
    keys.setdefault("inference" + str(i), secrets.token_hex(32))
keyfile.write_text(json.dumps(keys))
if not P(".password").exists():
    P(".password").write_text(secrets.token_urlsafe(20))
base = dict(
    image="genesis:local",
    restart="unless-stopped",
    read_only=True,
    tmpfs=["/tmp:size=128m"],
    cap_drop=["ALL"],
    security_opt=["no-new-privileges:true"],
    pids_limit=128,
)
services = {
    "console": dict(
        base,
        ports=["127.0.0.1:${PORT:-8787}:8000"],
        volumes=["console:/state"],
        environment={"KEYS": json.dumps({str(i): keys[str(i)] for i in range(count)})},
        networks=["memory"],
    )
}
services["console"]["environment"]["INITIAL_PASSWORD"] = (
    P(".password").read_text().strip()
)
services["console"]["environment"]["GRAPH_PASSWORD"] = keys["graph"]
graph = "falkordb/falkordb@sha256:0fb85036662ce3d1206530a38fdf7df5a92b1fb31ad23087f8d4e89038ce0812"
services["graph"] = dict(
    image=graph,
    restart="unless-stopped",
    networks=["memory"],
    user="999:999",
    cap_drop=["ALL"],
    security_opt=["no-new-privileges:true"],
    entrypoint=[
        "redis-server",
        "--loadmodule",
        "/var/lib/falkordb/bin/falkordb.so",
        "--dir",
        "/data",
        "--appendonly",
        "yes",
        "--requirepass",
        keys["graph"],
    ],
    volumes=["graph:/var/lib/falkordb/data"],
)
networks = {"memory": {"internal": True}}
volumes = {"console": {}, "graph": {}}
for i in range(count):
    n = "bot" + str(i)
    volumes[n] = {}
    networks[n] = {}
    services["console"]["networks"].append(n)
    mounts = [n + ":/state"]
    if i == 0 and setting("IMAGE_FOLDER",setting("SKYCAM", "")):
        mounts.append(("${IMAGE_FOLDER}" if setting("IMAGE_FOLDER","") else "${SKYCAM}")+":/sky:ro")
    services[n] = dict(
        base,
        volumes=mounts,
        networks=[n],
        mem_limit="1g",
        extra_hosts=["host.docker.internal:host-gateway"],
        environment={
            "SLOT": str(i),
            "TEAM_ENABLED":"1",
            "KEY": keys[str(i)],
            "MODEL": "${MODEL:-qwen4}",
            "MODEL_URL": "${MODEL_URL:-http://host.docker.internal:8080/v1}",
            "MODEL_KEY": "${MODEL_KEY:-}",
        },
    )
if setting("GGUF", ""):
    args = [
        "-m",
        "/models/model.gguf",
        "--alias",
        "qwen4",
        "--host",
        "0.0.0.0",
        "--port",
        "8080",
        "--jinja",
        "-c",
        "65536" if chosen else "16384",
        "--parallel",
        "1",
    ]
    files = ["${GGUF}:/models/model.gguf:ro"]
    if setting("MMPROJ", ""):
        files.append("${MMPROJ}:/models/vision.gguf:ro")
        args.extend(["--mmproj", "/models/vision.gguf"])
    gpu = setting("NVIDIA", "0") == "1"
    inference = dict(
        image="ghcr.io/ggml-org/llama.cpp:server" + ("-cuda" if gpu else ""),
        volumes=files,
        command=args,
        restart="unless-stopped",
        networks=["bot" + str(i) for i in range(count)],
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
    )
    if gpu:
        inference.update(gpus="all")
        args.extend(["-ngl", "99"])
    services["inference"] = inference
    for i in range(count):
        services["bot" + str(i)]["environment"].update(
            MODEL_URL="http://inference:8080/v1", MODEL="qwen4", MODEL_KEY=""
        )
console = services["console"]
console["extra_hosts"] = ["host.docker.internal:host-gateway"]
console["environment"].update(
    {k: services["bot0"]["environment"][k] for k in ("MODEL", "MODEL_URL", "MODEL_KEY")}
)
console["environment"]["ROUTE_KEYS"] = json.dumps(
    {str(i): keys["inference" + str(i)] for i in range(count)}
)
for i in range(count):
    services["bot" + str(i)]["environment"].update(
        MODEL_URL=f"http://console:8000/inference/{i}/v1",
        MODEL="genesis",
        MODEL_KEY=keys["inference" + str(i)],
    )
if P(".browser").exists():
    # Agents' web browser. Its only neighbour is the console, and the network has no way out. See browser.py.
    networks["browser"] = {"internal": True}
    services["console"]["networks"].append("browser")
    services["browser"] = dict(
        image="genesis-browser:local",
        build=str(P(__file__).resolve().parent / "chromium"),
        restart="unless-stopped",
        networks=["browser"],
        read_only=True,
        tmpfs=["/tmp:size=512m,mode=1777"],
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
        pids_limit=512,
        mem_limit="1536m",
    )
for slot, engine in chosen.items():
    entry = CATALOG[engine]
    name = names(slot, engine)
    keys.setdefault(name, secrets.token_hex(32))
    volumes[name] = {}
    n = "bot" + slot
    service = importlib.import_module(entry["module"]).service(
        n,
        keys[name],
        f"http://console:8000/inference/{slot}/v1",
        "genesis",
        keys["inference" + slot],
    )
    service["volumes"] = [
        name + v[len(engine) :] if v.startswith(engine + ":") else v
        for v in service["volumes"]
    ]
    services[name] = service
    services[n]["environment"].update(
        AGENT=engine,
        AGENT_URL=f"http://{name}:{entry['port']}/v1",
        AGENT_TOKEN=keys[name],
    )
keyfile.write_text(json.dumps(keys))
lan = setting("LAN_IP", "")
if lan:
    import ipaddress

    address = ipaddress.IPv4Address(lan)
    if not any(
        address in ipaddress.ip_network(net)
        for net in ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8")
    ):
        sys.exit("LAN_IP must be a private IPv4 address")
    networks["edge"] = {}
    volumes["tls"] = {}
    services["console"]["networks"].append("edge")
    services["gateway"] = dict(
        image="caddy:2-alpine",
        restart="unless-stopped",
        ports=[f"{address}:443:443", f"{address}:8440-{8439 + count}:8440-{8439 + count}"],
        # One more address for each agent's engine settings. See panels.py.
        environment={
            "PANELS": "".join(f", https://genesis.local:{8440 + i}" for i in range(count))
        },
        networks=["edge"],
        volumes=["tls:/data", "./Caddyfile:/etc/caddy/Caddyfile:ro"],
        security_opt=["no-new-privileges:true"],
    )
P("compose.yaml").write_text(
    json.dumps(dict(services=services, volumes=volumes, networks=networks), indent=2)
)
