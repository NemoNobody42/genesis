"""Compose service for one agent's Antigravity, Google's own agent program.

It uses Resonance's own image with antigravity_box.py, which downloads Google's program
once, checks it, and talks to it. The owner signs in on Google's page. The program keeps
that sign-in in its own volume, and Resonance never reads or reuses it: Google allows its
program to have another interface, but not its sign-ins to be used by other software.

It gets no address or key of the owner's other models. It thinks at Google.
"""

IMAGE = "genesis:local"  # the Windows launcher puts its own name here
PORT = 8000
HEALTH = f'import urllib.request as u; u.urlopen("http://127.0.0.1:{PORT}/health", timeout=4)'


def sealed(network, token, tools, volume, command, **more):
    """A container for a program that thinks at its maker, on the owner's own account."""
    if not isinstance(network, str) or not network.strip():
        raise ValueError("network is required")
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or not token.isalnum():
        raise ValueError("token must be at least 32 letters and digits, for example secrets.token_hex(32)")
    return {
        "image": IMAGE,
        "restart": "unless-stopped",
        "command": command,
        "environment": {
            "HOME": "/data",
            "BOX_TOKEN": token,
            "GENESIS_TOOLS": tools or f"http://{network}:8000/mcp",
            **more,
        },
        "volumes": [volume + ":/data"],
        "networks": [network],
        "read_only": True,
        "tmpfs": ["/tmp:size=256m,mode=1777"],
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "pids_limit": 256,
        "mem_limit": "1536m",
        "healthcheck": {"test": ["CMD", "python", "-c", HEALTH], "interval": "15s", "timeout": "6s", "retries": 5, "start_period": "30s"},
    }


def service(network, token, model_url=None, model=None, model_key=None, tools=None):
    """Return the service. Clients use http://<service name>:8000 with `token`."""
    return sealed(network, token, tools, "antigravity", ["python", "antigravity_box.py"],
                  AGY_CLI_DISABLE_AUTO_UPDATE="true")  # Resonance brings a checked version instead
