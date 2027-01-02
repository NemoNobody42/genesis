"""Compose service for one agent's Hermes gateway, with its own settings panel.

Hermes gives its API server every tool, including a terminal, unless told
otherwise. The first start therefore turns off everything except the owner's
Resonance connections. After that the
settings belong to the owner, who can change them in the panel. A surface that
is missing from the settings goes back to that, so nothing gets every tool by
accident, and startup stops if that cannot be written. A small managed policy,
which the panel cannot change, stays in force.

Values are ordinary Compose strings, so "${MODEL:-qwen4}" works and a literal
dollar sign must be doubled. The caller declares the named volume "hermes" and
the network.
"""
import json

IMAGE = 'nousresearch/hermes-agent@sha256:9f8dd7b15c93167a77a9fc0b72eca822d1ff35c322f5cdd0381c3bb18ca3d312'
# The same version's source, for its documentation. Change it together with IMAGE.
DOCS = 'd8778557'
PORT = 8642
PANEL_PORT = 9119
# Surfaces that can start an agent. An explicit empty list means no tools or MCP servers.
SURFACES = ('api_server', 'cron', 'cli', 'webhook', 'telegram', 'discord', 'whatsapp', 'slack',
            'signal', 'teams', 'google_chat')
# Hermes expands these variables itself, so no value can break the syntax.
DEFAULTS = {
    'model': {'provider': 'custom', 'default': '${GENESIS_MODEL}', 'base_url': '${GENESIS_MODEL_URL}',
              'api_key': '${GENESIS_MODEL_KEY}'},
    # Only the owner's Resonance connections, and only for chat and schedules.
    'platform_toolsets': {name: ['genesis'] if name in ('api_server', 'cron') else [] for name in SURFACES},
}
POLICY = {'security': {'allow_lazy_installs': False, 'redact_secrets': True}}
SEED = r'''
import json, os, pathlib, yaml
home = pathlib.Path("/opt/data")
path, mark = home / "config.yaml", home / ".genesis-defaults"
first = json.loads(os.environ["GENESIS_DEFAULTS"])
now = None
if path.exists() and mark.exists():
    try:
        now = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        pass
    if not isinstance(now, dict):
        now = None
        path.replace(home / "config.yaml.broken")
if now is None:
    now = yaml.safe_load(pathlib.Path("/opt/hermes/cli-config.yaml.example").read_text(encoding="utf-8")) or {}
    now.update(first)
tools = now.get("platform_toolsets")
now["platform_toolsets"] = {**first["platform_toolsets"], **(tools if isinstance(tools, dict) else {})}
servers = now.get("mcp_servers")
now["mcp_servers"] = {**(servers if isinstance(servers, dict) else {}), "genesis": {
    "url": os.environ["GENESIS_TOOLS"], "headers": {"Authorization": "Bearer ${API_SERVER_KEY}"}}}
if not now.get("model"):
    now["model"] = first["model"]
new = home / "config.yaml.new"
new.write_text(yaml.safe_dump(now, sort_keys=False, allow_unicode=True), encoding="utf-8")
new.chmod(0o600)
new.replace(path)
mark.touch()
'''
START = (
    'mkdir -p "$$HERMES_MANAGED_DIR" && '
    'printf %s "$$GENESIS_POLICY" > "$$HERMES_MANAGED_DIR/config.yaml" && '
    'test -s "$$HERMES_MANAGED_DIR/config.yaml" && '
    '/opt/hermes/.venv/bin/python -c "$$GENESIS_SEED" && '
    'export GENESIS_MODEL_KEY="$${GENESIS_MODEL_KEY:-no-key-required}" && '
    'exec /opt/hermes/docker/entrypoint-dispatch.sh gateway run'
)
HEALTH = f'import urllib.request as u; u.urlopen("http://127.0.0.1:{PORT}/health", timeout=4)'


def service(network, token, model_url, model, model_key, tools=None):
    """Return the service. Clients use http://<service name>:8642/v1 with `token`."""
    for name, value in (('network', network), ('model_url', model_url), ('model', model)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(name + ' is required')
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or not token.isalnum():
        raise ValueError('token must be at least 32 letters and digits, for example secrets.token_hex(32)')
    return {
        'image': IMAGE,
        'restart': 'unless-stopped',
        'user': '10000:10000',
        'entrypoint': ['/bin/sh', '-ec', START],
        'environment': {
            'API_SERVER_ENABLED': 'true',
            'API_SERVER_HOST': '0.0.0.0',
            'API_SERVER_PORT': str(PORT),
            'API_SERVER_KEY': token,
            # The panel. Resonance signs the owner in with the session token.
            'HERMES_DASHBOARD': '1',
            'HERMES_DASHBOARD_HOST': '0.0.0.0',
            'HERMES_DASHBOARD_PORT': str(PANEL_PORT),
            'HERMES_DASHBOARD_SESSION_TOKEN': token,
            'HERMES_MANAGED_DIR': '/run/genesis-policy',
            'GENESIS_POLICY': json.dumps(POLICY).replace('$', '$$'),
            'GENESIS_DEFAULTS': json.dumps(DEFAULTS).replace('$', '$$'),
            'GENESIS_SEED': SEED.replace('$', '$$'),
            'GENESIS_TOOLS': tools or f'http://{network}:8000/mcp',
            'GENESIS_MODEL_URL': model_url,
            'GENESIS_MODEL': model,
            'GENESIS_MODEL_KEY': model_key or '',
        },
        'volumes': ['hermes:/opt/data'],
        'networks': [network],
        'extra_hosts': ['host.docker.internal:host-gateway'],
        'read_only': True,
        'tmpfs': ['/tmp:size=256m,mode=1777', '/run:size=32m,exec,uid=10000,gid=10000,mode=0755'],
        'cap_drop': ['ALL'],
        'security_opt': ['no-new-privileges:true'],
        'pids_limit': 256,
        'mem_limit': '2g',
        'healthcheck': {'test': ['CMD', '/opt/hermes/.venv/bin/python', '-c', HEALTH],
                        'interval': '15s', 'timeout': '6s', 'retries': 5, 'start_period': '60s'},
    }

SYNC = ("/opt/hermes/.venv/bin/python", "-c", r"""
import json, os, pathlib, tempfile, yaml
path = pathlib.Path("/opt/data/config.yaml")
original = path.read_bytes()
cfg = yaml.safe_load(original)
model = cfg.get("model")
if model is None or isinstance(model, str):
    model = {}
model.update(json.loads(os.environ["GENESIS_DEFAULTS"])["model"])
cfg["model"] = model
cfg.setdefault("mcp_servers", {})["genesis"] = {
    "url": os.environ["GENESIS_TOOLS"], "headers": {"Authorization": "Bearer ${API_SERVER_KEY}"}}
def save(target, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    pathlib.Path(tmp.name).replace(target)
save(path.with_suffix(".yaml.before-genesis-sync"), original)
if path.read_bytes() != original:
    raise ValueError("Settings changed during sync")
save(path, yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True).encode())
""")
