# Resonance 0.6.0 architecture

Resonance runs one Docker Compose project per installation. A single owner signs in to a FastAPI console. Every deployed agent occupies a worker slot with its own conversation, SQLite state, persistent volume, connection credentials and schedule. The owner can chat directly with any agent. See the [user guide](GUIDE.md) for setup and [Windows notes](WINDOWS.md) for the Docker Desktop launcher.

## Request paths

| Input | Processing |
| --- | --- |
| Owner chat | The console authenticates the session and forwards the turn to the selected worker. Resonance can recall facts and call permitted tools. Optional OpenClaw and Hermes gateways handle text with separate sessions, and reach the agent's connections through its worker. |
| Standing instructions | The agent can propose a role in chat. The owner reviews changes before adoption. Saved templates supply defaults for new deployments. |
| Protocol | An approved Resonance agent can define a list of steps with an optional interval or cron schedule. The worker schedules the work. Steps are model instructions and remain subject to the agent’s tool permissions. |
| Delegation | The owner selects one Resonance overseer. Its `list_agents` and `delegate_task` tools use the console to coordinate other workers. Each recipient executes under its own permissions. Task text and replies cross agent boundaries. |
| Agents elsewhere | `machines.py` in the console pairs machines and keeps addresses. The worker sends the turn to `/outside/{slot}`. A paired machine's connector (`connector.py`, served as `/connector.pyz`) long-polls `/machine/poll` for it, runs OpenClaw or Hermes in Docker or an ACP program, and reports through `/machine/event`. Chat and A2A addresses are called by the console itself (`speak.py`). |
| Overseer access | `control.py` keeps who may be changed and every request. `engine_config.py` sorts each setting into an area or locks it. The console and the host helper both apply those rules. The helper reads settings inside the engine, removes secrets, tests a change with the engine's own check, keeps the old file and puts it back if the engine does not start. |
| Engine documentation | `engine_docs.py` downloads each maker's documentation from fixed addresses into a search file under `/state/docs`. Agents get it as reference text, never as instructions. |
| Antigravity | `antigravity_setup.py` describes its container, which uses the Resonance image. `antigravity_box.py` runs inside it: it downloads Google's program once against a fixed sum, carries the sign-in link and code between the owner and that program, and turns chat into ACP. The program always starts in its asking mode, and its questions reach the owner through the worker and the console. |
| Files | The worker extracts bounded text and visual samples and uses a file-enabled inference endpoint directly. These turns run without connections. An optional read-only image directory is mounted only in the first slot. OpenCV filters candidates for vision review. |

## Storage and inference

The console owns the endpoint registry and routes model requests by agent assignment or fallback priority. A pinned agent has no fallback. Every eligible endpoint must be trusted with the content it may receive. Keep processing local by configuring only local endpoints and reviewing the data sent by connections.

FalkorDB shares a private network with the console. Workers access their own graph through the console using per-worker credentials. Graph memory consists of subject, relationship and object triples with recent-fact recall. Conversation history and activity live separately in the worker. The optional gateways retain their own persistent volumes. Back up the project settings, keys and volumes together.

The owner profile (`/state/profile.json`) stays in the console. Only the name is passed to workers, so it can reach the model endpoint. Sessions live in memory for 12 hours. A persistent sign-in also stores a hash of its token in `/state/remembered.json`, tied to the current password hash, so a password change or host reset ends it.

## Action boundaries

`connections.py` keeps the owner's connections in the console and gives each worker only its own, limited to the tools or devices the owner chose for that agent. Editing a connection never widens such a choice. OpenClaw and Hermes use them through two fixed tools on the worker's `/mcp` address (`engine_tools.py`), which checks permission and holds approvals on every call. `panels.py` serves each engine's own panel on a separate origin, using a one-time link, a cookie tied to the owner's session and an origin check. The engine's key is added on the server and never reaches the browser.

Paired machines hold two kinds of keys, and the console stores only their hashes. The machine's key opens `/machine/*` and nothing else. Each agent there has its own key, which opens `/agent-link/{slot}/mcp` for that one agent, and its model route if it runs in Docker. Pairing codes work once, last 10 minutes and end after 5 wrong tries. The console can name only an agent that the machine offered. It cannot send a command, image or file name, and it cannot update the connector. An ACP program's permission requests wait in Approvals, and only a one-time yes is ever passed on. Disconnecting a machine voids all of its keys at once.

Each worker has a separate network joined by the console. Workers can reach external services. Home Assistant permissions cover selected entities and optional switch or light operations. MCP uses a tool allowlist over Streamable HTTP. For servers that want a sign-in, the console holds it (`mcp_login.py`), bound to the server's address, and lends a worker only the short-lived access token for connections that agent was given. API connections use a fixed GET or POST destination. The optional [terminal service](terminal/README.md) exposes fixed read-only diagnostics on a separate internal network.

Actions requiring owner review wait in Approvals for up to 15 minutes. A decision applies to one pending action. Permissions that allow unattended execution apply during scheduled work as well. Treat files, tool responses and delegated messages as untrusted input. Keep consequential operations behind review and limit permissions at the destination service.

The console has no Docker access. To install an engine it records a slot number and an engine name. `engine_host.py`, running on the host, polls for that request, checks it against `engines.py`, and applies it through the normal deployment script, restoring the previous choice if the engine does not become healthy. The same helper samples resource use, and adds agent slots on request. It never removes them.

`context.py` fits each request to the model's window as it passes through the router, so the limit applies equally to Resonance, OpenClaw and Hermes. It shortens a copy: old tool results first, then the oldest turns, which leave one-line notes. The worker keeps a rolling start point for its own history.

`comms.py` holds agent messaging. Workers can only ask to send. The console identifies the sender by its worker key, checks the owner's permission when a message is sent and again when it is delivered, counts the length of each exchange itself, and keeps the record in `/state/comms.db`. `network.js` draws the permissions and new messages in the browser on a plain canvas, without outside scripts.

Workers save the origin and sender of each incoming message. Both come from the authenticated route, not the text, and tell the model whether the owner, another agent or an automation is speaking. Permission checks do not depend on this label.

`guided.py` keeps setup drafts in `/state/guided.json`. The overseer's two tools can read what is available and write a draft, always with "ask" permissions. Only the owner's session can confirm pages or create. Creation runs in recorded steps, because installing an engine or adding a slot can restart the console partway, and it continues afterwards. A Brave key entered there is held until creation ends and is never returned.

`browser.py` gives agents a web browser. Chromium runs in a container whose only network leads to the console. A small proxy in the console accepts that container alone and opens encrypted connections to public addresses only, resolved and checked by `internet.py`, so a page cannot reach the home network, another container or the browser's control port. The console drives it over the DevTools protocol, with a separate cookie store for each agent, and decides what needs the owner. A held step carries the page's address and the element's name, and runs only if both are still the same. Chromium's own sandbox is off, because it needs rights the container does not have.

`wakeups.py` starts agents on a file or a signal, for a task only the owner can write. `folders.py` runs in the host helper, looks at the owner's folders, and hands over only new or changed documents and pictures through the console. It refuses system folders, hidden folders, links and Resonance's own data by itself, because the console is not trusted with the host's files. `/signal/{secret}` is the one address without a session: the console stores the secret's hash and limits how often it may be used.

`handbook.py` serves one public text, `handbook.md`, to the owner's page and to a read-only lookup tool in every worker and on its `/mcp` address. It holds no installation data.

`native_tools.py` lists each engine's built-in tools, and `native_controls.py` changes only those switches and a few limits inside the engine's own container, through the helper. Unknown names are refused, and custom tool rules are left alone. An engine holds a key for its own tools only, so a tool that runs commands there cannot reach the console's or another worker's API.

`adopt.py` runs in the helper. The console can ask it to look for agents, then name one by an id from that list, never by a path. It reads a fixed set of note, memory and skill files, does not follow links, and skips anything that looks like a credential.

Stop cancels the worker's request. OpenClaw ends its run when the connection closes. Hermes does so only for streamed replies, so the worker always streams those.

The console binds to loopback by default. Optional Linux LAN access uses Caddy and Avahi. Docker administrators can read service credentials and stored data. Agent separation assumes a trusted host and a single trusted owner.
