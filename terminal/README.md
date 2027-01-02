# Resonance terminal plugin

An optional MCP service that lets one agent run a few approved, read-only diagnostics. It has no shell, and no tool accepts arguments. Each command is a separate tool, so Resonance's allowed-tools field approves commands one at a time.

| Tool | Runs | Shows |
| --- | --- | --- |
| `disk_usage` | `df -hP` | Space on filesystems the container can see. `/` normally reflects Docker's storage disk |
| `memory` | `cat /proc/meminfo` | Memory of the machine (or of the Docker VM on Docker Desktop) |
| `load` | `cat /proc/loadavg /proc/uptime` | Load averages, then uptime in seconds |
| `kernel` | `uname -srm` | Kernel and architecture |
| `cpu_count` | `nproc` | Available processors |

The commands run inside the container. They cannot see host processes, logs, services or other disks, and cannot change the host.

## Set up

Run from the project root, after `deploy.py` has created `compose.yaml` with at least two agent slots.

1. Create the token. This overwrites any existing `terminal/.env`.

   ```sh
   (umask 077; python3 -c 'import secrets; print("TERMINAL_TOKEN=" + secrets.token_urlsafe(32))' > terminal/.env)
   ```

2. Start the service. This recreates `bot1` to join the new network, which interrupts anything it is doing.

   ```sh
   ./genesis up -d --build terminal bot1
   ```

3. In Resonance, edit that agent and add a connector:
   - Type: MCP · Streamable HTTP
   - URL: `http://terminal:8000/mcp`
   - Bearer token: the value after `TERMINAL_TOKEN=` in `terminal/.env`
   - Allowed tool names: only those you want, for example `disk_usage, memory`

Use ./genesis for later requests. It includes the terminal overlay whenever terminal/.env exists.

To use another agent, change both occurrences of `bot1` under `services` in `compose.terminal.yaml`. Keep terminal access separate from agents that review untrusted files.

## Remove

Remove the connector in Resonance, then:

```sh
./genesis rm -sf terminal
mv terminal/.env terminal/.disabled-secret
./genesis up -d bot1
```

## Security

- The service sits on its own internal network with one agent. It has no published ports and no internet access. Other agents and the console are not on that network.
- Every HTTP request needs the bearer token. Unexpected Host headers and all browser origins are refused. The service will not start with a missing or short token, an empty command list or an unknown command.
- The container runs as UID 10002 with a read-only filesystem, no capabilities, no privilege escalation, and process, memory and CPU limits. It has no host mounts and no Docker socket.
- Commands stop after 8 seconds and 6,000 bytes, two at a time, and never receive the token. Failures return an exit code without the command's output.
- The token travels over plain HTTP inside that private network, and anyone who controls Docker on the host can read it.

## Add a command

Add an entry to `COMMANDS` in `terminal_service.py`, add its name to `TERMINAL_COMMANDS` in `compose.terminal.yaml`, and rebuild. Use an absolute path and literal arguments. Never add a shell or interpreter, or pass caller input. If a command needs host data, mount only that path, read-only.

## Test

From `terminal/`, using the project's Python environment:

```sh
python -m unittest -v
```
