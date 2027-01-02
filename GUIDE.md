# Genesis user guide

New here? Start with the [README](README.md).

Genesis is a single-owner agent console for Linux. You can also [try it on Windows](WINDOWS.md) with Docker Desktop. Each agent gets its own Docker worker, SQLite database, workspace volume, task schedule, tool list and graph namespace. The console and FalkorDB are shared. An OpenAI-compatible inference server provides Qwen4 chat, vision and function calls. No model weights or cloud subscription are included.

## Install

Use a dedicated Linux x86-64 machine with Python 3.10+, Docker Engine, the Docker Compose v2 plugin, and an account able to run Docker. Initial setup needs internet access to pull images and Python packages. Use a private persistent directory. The installer builds from source and starts a Compose project named genesis. Use one installation per Docker host.

~~~sh
git clone https://github.com/NemoNobody42/genesis.git
cd genesis
python3 setup.py
cat .password
~~~

Open http://127.0.0.1:8787 on the Linux computer. From another computer, run `ssh -N -L 8787:127.0.0.1:8787 user@linux-pc` and visit that same address locally. Change the initial password in **Settings**. The initial password file stops working after a change. Keep a record in a password manager.

### Signing in and your profile

- **Staying signed in.** You are signed out after 12 hours or when the console restarts. Select **30 days**, **60 days**, **90 days** or **Forever** at login or in **Settings → General → Stay signed in on this device** to stay signed in through restarts. Forever renews a one-year browser cookie each time the console loads. Clearing cookies or browser expiry requires another sign-in. Use it only on a device you trust. **Sign out** ends it on that device, and changing the password signs out every device.
- **Your name.** Genesis asks for it the first time you sign in, including after an upgrade. It appears in chats and is shared with the agents you message, so the model server that answers sees it too.
- **Contact details.** Email, phone and location are optional. They are saved only in this installation's Docker volume and are not given to agents. Genesis does not use them for password recovery. Change or clear them under **Settings → Owner profile**.

### Upgrading from Orbit

Back up the existing installation and its named volumes. If LAN access was enabled, run `./lan.sh disable` in the old directory before updating. Copy the Genesis files over the existing installation, keeping the old `orbit` launcher, .env, .keys, .password and any terminal/.env in place. Run `./install.sh`. The installer recognizes the old launcher and keys, records .orbit-upgrade and continues using the original Compose project and volumes. Use `./genesis` for future commands. Sign in again at https://genesis.local if LAN access is enabled. The old .local name is retired.

### Choosing an agent

Every agent can run on Genesis (built in), OpenClaw or Hermes. To change one, open the agent and select **Runs on**, or use **Settings → Agents → Engine**. Choose **Install and switch** and Genesis downloads the pinned official container, starts it for that agent and switches over when it is ready. The first download is about 2.7 GB for OpenClaw and 5.9 GB for Hermes. Each running copy needs roughly 0.5 to 1 GB of memory. If the engine cannot start, the agent keeps its previous engine.

Installing is done by the Genesis helper, a small program on the host that the installer starts. The web app has no Docker access. It can only ask the helper for an engine listed in `engines.py`. If the app says the helper is not running, for example after a reboot, run `python3 engine_host.py start` in the Genesis folder. Use `python3 engine_host.py stop` to turn it off and read `.helper.log` for details.

The setup wizard and `./install.sh --agents` can still prepare both engines in advance on slots 2 and 3.

### Agents on other machines

An agent can run on another laptop or a server, in one of these ways:

- **OpenClaw or Hermes** in Docker on that machine.
- **An agent program that speaks ACP**, such as Codex, Claude Code, Gemini CLI, OpenCode or Goose. It runs directly on the machine with its own account and model.
- **An agent at an address**, over OpenAI-style chat or A2A. It only chats.

In **Settings**, **Manage machines**, **Add a machine**, get a command and run it on the other machine. It needs Python 3.10 or newer, and an https address at which it can reach this Genesis, for example over Tailscale. The connector only calls out. It opens no port. Then choose the agent under **Runs on** or while deploying a new one.

Permissions, approvals, connection keys and the chat stay on the computer with Genesis. A paired machine can use only what was given to the agents that run on it. **Disconnect** ends its access at once. When a machine is off, messages for its agents wait.

Not every program asks before it acts. Use one only in a folder you would trust it with. The handbook page "Agents on other machines" has the details.

### Setting up an agent

**Deploy agent** opens guided setup. It goes through role, engine, internet, tools, connections, other agents and schedule, one page at a time. Confirm each page with **Looks good, next**. Nothing is created until **Create agent** on the last page. You can leave and continue later. There are four ways to start:

- **Tell your overseer what you want.** It asks a few questions in chat, fills in the pages and says why. It can only draft: you confirm every page, and it cannot create an agent or allow anything without asking. To change a draft, tell it in chat or edit the page. This needs an overseer on Genesis with approved instructions (**Settings → Agents**).
- **Deploy a new agent.** There is a button for each kind, such as **Deploy OpenClaw**, and for programs on your connected machines. It opens the same pages, empty, with that engine chosen.
- **Adopt one you already have.** See below.
- **Use the short form**, or a template such as Personal assistant, Research analyst or Data analyst.

If a step fails while the agent is being created, **Try again** continues from that step.

To change an agent later, select **Settings** at the top of its page, or the sliders button beside its name. A recurring task can run every day at a set time or every few minutes, in the time zone you choose.

### Adopting an existing agent

**Look for agents** searches this computer for OpenClaw and Hermes: your home folder, Linux systems under WSL on Windows, and other Docker containers. Select **Adopt** to copy one into Genesis. Its SOUL.md becomes the instructions, which you can edit, and its notes, memory and skills are copied into a new engine of the same kind.

The original is only read. It keeps running and is never changed, so decide yourself whether to turn it off. Passwords, keys, chat accounts, chat history and tool switches are not copied. Files over 1 MB, more than 20 MB in total and files that look like credentials are left out. Notes are copied as they are, so check them if you ever told the agent a password. The search runs only when you ask.

Open **Templates** to create reusable roles or duplicate an existing one. Edit a saved template to change its instructions, engine or recurring task for future deployments. Existing agents retain their own settings. Leave secrets out of templates and set up credentials under **Settings → Connections**.

**Antigravity** is Google's agent and runs on your own Google account, such as a Google AI Pro plan. After it is installed, open the agent, select **Sign in**, sign in on Google's page, and paste the code it shows. Genesis runs Google's official program in a sealed container and never uses your sign-in itself. Messages to it go to Google.

Each installed engine has its own credentials and persistent volume. Switching keeps the chat history. Its connections come along. The overseer must run on Genesis. To free memory, switch back to Genesis and choose **Uninstall**. Do this before deleting the agent, because the engine stays with the slot. Its data volume is kept. A gateway needs a local model server too. **Settings → Endpoints** lists available models. Send a message to test the selected gateway.

**Engine settings.** An agent on OpenClaw or Hermes has an **OpenClaw settings** or **Hermes settings** button. It opens that engine's own panel in a new tab, already signed in, for chat apps, skills and built-in tools. Everyday tool switches are also in Genesis, under **Tools**. The link works once, and signing out of Genesis closes the panel. On this computer each panel has its own address, such as `http://agent-1.localhost:8787`. With network access on, panels use ports 8440 and up on `genesis.local`, so allow those ports in your firewall. Your changes are kept after a restart. Genesis restores only what it needs: the engine's sign-in, its link to your model endpoints and the Genesis tools.

**Who handles what.** Genesis handles anything shared or sensitive: connections, stored credentials, approvals, messages between agents, schedules and model endpoints. The engine's panel handles what only that engine has. Its built-in tools start turned off, except session status in OpenClaw. See [Built-in tools](#built-in-tools-and-internet-access) to turn them on.

**Sync an engine.** Open the agent, click **Runs on** and choose **Sync settings**. This restores the OpenClaw or Hermes default model route through Genesis and the Genesis tool connection. The helper keeps one backup beside the engine configuration and restarts that engine. Only sync when the engine is idle. Native channels, skills and tool permissions stay separate. When you return from the engine panel, Genesis checks for changes to supported settings. Review the differences, then choose **Accept changes** or **Later**. To revisit a change, select **Runs on → Review engine settings**. Settings that Genesis put there itself are not listed, and tool switches are shown live under **Tools** instead. The changes are already in use in the engine. Accepting only notes them in Genesis so you are not asked again. It changes nothing in the engine and gives no extra permissions. A changed engine name updates the Genesis agent name. If exactly one configured endpoint matches the model, you can also select it. Keys and service addresses stay out of the review. Native settings remain in the engine even if you decline. If an engine tab loses its login, reopen it from Genesis or use **Reconnect** after signing in. Standing instructions travel with each Genesis chat request.

**Engine limits.** Genesis uses the [OpenClaw Chat Completions gateway](https://docs.openclaw.ai/gateway/openai-http-api) and [Hermes API server](https://hermesagent.com/docs/user-guide/docker) for text chat and scheduled prompts. File reviews and automatic graph recall need Genesis. Genesis handles the schedule to avoid duplicate jobs. Removing an agent clears its Genesis records and starts a new session on reuse. It does not erase the engine's volume or its own memories. Reserve each engine for the same trusted owner. See [Pause and Stop](#pause-and-stop) for ending work in progress.

**Model sizing.** Genesis fits every request to the model server's context window, for its own agents and for OpenClaw and Hermes, so a long chat gets shortened rather than refused. OpenClaw and Hermes were tested with Qwen on a 32,768-token Ollama server. A larger window keeps more of the conversation in full. The bundled server uses 65,536 tokens when a gateway is installed and 16,384 otherwise, so check GPU and RAM capacity first.

## Long conversations

An agent sees its recent conversation in full, plus short notes about what came before. When the conversation passes half the window, the oldest turns move into the notes. Nothing is deleted from the stored history, and Genesis agents can search all of it with `recall_conversation`. Genesis asks the model server for its window. If it guesses wrong, set **Context size in tokens** on the endpoint. If a server still refuses a request as too long, Genesis shortens it and tries again.

## Finding your way

The Genesis logo opens Overview from any page. The chat on the right is with your overseer wherever you are. Select its name to talk to another agent instead, or × to hide it. On phones and narrow windows a button with the agent's name opens it.

Your theme, color, vibrancy and motion choices are kept in Genesis, so every device you sign in on looks the same.

## Overview at a glance

Each agent has its own color, used in the sidebar, chat, Overview and the network map. The glow around its dot is its status: green when running, stronger green while working, amber when it needs you, and no glow when paused. The status is also written beside it.

The dots orbiting the center of **Overview** are your agents, and move faster while agents work. Each one has its own ring in its color. The rings turn in every direction and line up as one every few minutes. A paused agent waits still beside the center until you resume it. To stop the moving background, the rings and every pulse, choose **Settings → Limit motion**. This is saved in each browser. It is already on if your system is set to reduce motion.

## Agents talking to each other

**Communications → Add channel** lets agents reach people outside Genesis by Telegram, Discord, Slack, email or a phone notification (ntfy). You choose who can be written to and which agents may use it. With **Ask me each time**, you see the full message before it goes. Messages only go out; answers do not come back to the agent.

Open **Communications** to choose who can message whom. Permission goes one way unless you select **Both ways**. **Ask me each time** holds each message until you deliver or deny it. **Send freely** delivers it when the other agent is idle. The answer always returns to the sender, and both are kept on that screen, along with tasks the overseer hands out. Each conversation shows its last message; the button below it opens the rest. A message waiting for your decision is always shown in full.

The **Agent network** map shows these permissions. Genesis arranges the agents by itself, so that lines cross as little as possible and never run behind another agent. It does so again when permissions change. Two agents share one line, with an arrow at each end when both may write. Arrows point to the agent that receives. A solid line means **Send freely**, a dashed line means **Ask first**, and a dotted line means the overseer can hand out tasks. The overseer can do that with every agent, so the dotted line shows only where there is no other. Drag from one agent to another to let the first message the second; drag back for the other direction. A new line starts as **Ask me each time**. It glows for a few seconds, on the map and in the list. Click a line, near the arrow you mean, to find its row under **Who can talk**, where you change or remove it. Choose an agent from the menu to highlight its lines, read them as text and open its settings with **Configure**. A light in the sender's color travels along the line when a message is sent or answered while the page is open. The overseer has a double ring.

- An agent that receives a message cannot see your private chat with it, but it can use its own connections and permissions while answering.
- One request can set off at most 16 messages, and an agent can send 40 an hour. Undelivered messages lapse after a day.
- Agents on Genesis, OpenClaw and Hermes can all start and answer messages.
- Removing a permission also stops messages that are still waiting.
- Each chat message shows who sent it: you, another agent, the overseer or an automation. Genesis sets this from the signed-in session or the agent's own key, never from the message text. An agent is told to treat another agent's message as information, not as your approval.

### Adding another engine

An engine must offer an OpenAI-compatible chat API in a container. Write `<name>_setup.py` with a pinned `IMAGE` and a `service()` function, following `hermes_setup.py`, then add one entry to `CATALOG` in `engines.py`, and list the new file in `release.py`. The buttons, templates and helper pick it up from there.

### Resources and tokens

**Overview → Resources** shows CPU, memory, NVIDIA GPU use and every fixed or plugged-in disk of the computer, and CPU, memory and tokens for each agent. An agent's numbers include its engine. The helper measures only while Overview is open. For history, costs and limits open **Insights**. Token counts start when this version is installed and cover replies whose model server reports usage. Deleting an agent clears its count.

### Inference endpoints

Open **Settings → Endpoints**. Settings also contains the theme and password controls. Use **Find local servers** to check common ports on the Docker host (11434, 1234, 8080, 8000, 3900 and 11435). This is an on-demand check of /v1/models without API keys. No LAN scan is performed. To connect to a different machine, use **Add endpoint**. Enter a friendly name, an OpenAI-compatible base URL and an optional bearer key. Test the connection, select a model and save. Localhost in the form maps to host.docker.internal. Use HTTPS on untrusted networks.

The installation default follows the model configuration from .env until you edit it in the dashboard. Saved changes, priorities and agent assignments take effect on subsequent requests without restarting. The console stores keys in its private Docker volume. They are masked in the UI, but accessible to the Docker administrator. Changing the URL requires clearing or replacing the key.

- **Connected** means the models API listed the selected model. It does not verify tool use, vision or generation speed. Refresh to retest. Health checks run every 30 seconds on the page when idle.
- **Higher** and **Lower** change the automatic order. Connection errors, timeouts, missing models, rejected keys, rate limits and transient server errors can trigger a retry on the next enabled endpoint. Unavailable servers briefly cool down. Streaming responses are never switched midstream.
- **Agent assignments** lets you pin an agent to one endpoint, without fallback. You can also select the server during deployment. A disabled or unavailable pinned server stops inference for that agent.
- Only enable endpoints trusted with the conversation and tool output. New endpoints require opt-in for files and folder images. The original installation default retains file access. Pin an agent to prevent sending its data to a fallback. The same router handles Genesis, OpenClaw and Hermes.

### Voice

**Settings → Set up voice** chooses how speech becomes text and how answers are read. Each side can use the browser, or a server with OpenAI's `/audio/transcriptions` and `/audio/speech` addresses, such as a local Whisper or Kokoro server. The console calls that server, keeps its key in `voice.json`, and stores no recordings. The voice list comes from `/audio/voices` where a server offers it. Browser speech recognition may use its maker's servers. The microphone needs localhost or HTTPS.

### Files in chat

Use the **+** button (**Attach files**), drag files onto chat, or paste an image into the message box. Add a question and send. Up to six files and 50 MB total per message are accepted. A message with files goes to the configured model directly, and that one answer cannot use tools. The earlier chat comes along. Only enable file access on local endpoints if files must stay on the PC. The text read from a file stays with the chat, so you can ask about it later. Pictures are kept in the agent's archive, made smaller (at most 1280 pixels, WebP), so it can search them and look again later. See them under **Memory**. Each agent keeps up to 300 MB; then the oldest leave. While idle, the agent describes new pictures for its search, which uses some tokens.

- JPEG, PNG, WebP, GIF, TIFF and BMP use the first frame.
- MP4, M4V, MOV, AVI, MKV and WebM use up to eight sampled frames with timestamps. The audio track is not transcribed. Short events between samples may be missed.
- PDF uses text plus previews of the first few pages. Only previewed pages of scanned PDFs are visible to the model.
- Word, Excel, PowerPoint, OpenDocument, RTF, EPUB, EML, notebooks and SQLite are turned into text with headings and tables. Excel gives values, dates and formulas. Layout and embedded pictures are left out. Text and code are read in UTF-8, UTF-16 and Windows encodings.
- ZIP, TAR, GZ, BZ2 and XZ archives are listed. The agent can read the files inside.
- The contents decide what a file is, not its name. What cannot be read is refused with the reason.
- A message shares a budget of 14,000 characters and eight video frames or PDF previews. Files up to 20 MB are kept, and the agent reads on in them with `read_document`, 12,000 characters at a time.

### Optional home network address

For **https://genesis.local** on Debian or Ubuntu with systemd, reserve the PC's IPv4 address in your router and run:

~~~sh
sudo apt install avahi-daemon avahi-utils curl
~~~

Set LAN_IP in .env to that address (for example LAN_IP=192.168.1.40) and run ./install.sh. This requests sudo for an Avahi service that publishes an extra mDNS name without renaming the computer. Caddy listens on TCP 443 at that address only. Leave that port free and allow HTTPS and mDNS (UDP 5353) on the trusted LAN. Do not forward the port on your router. Use the full https://genesis.local URL. Clients need mDNS support on the same local network.

Before signing in, copy only genesis-root.crt from the installation directory over a trusted channel, check the SHA-256 value printed during installation and import it as a trusted certificate authority on each client. This grants trust to certificates issued by this installation. Protect the TLS volume and never export its private key. Remove that trust when retiring Genesis. The default loopback URL and SSH tunnel remain available without certificate installation.

To disable LAN access run ./lan.sh disable, clear LAN_IP and rerun ./install.sh. If the IP changes, update LAN_IP and rerun the installer. On upgrades keep the same project directory and existing .env and keys. Do not replace .env with the example.

### Choose one inference setup in .env

1. For an existing local server, leave GGUF blank. Set MODEL_URL to its container-reachable base ending in /v1, MODEL to its exact model ID, and MODEL_KEY if required. The default host.docker.internal maps to the Linux host gateway. A service listening only on host loopback is unreachable from Docker. Restrict the inference port to trusted clients. Use Endpoints to list models, then send a chat to verify generation.
2. For the optional bundled llama.cpp service, set GGUF to an absolute path to a compatible single-file Qwen4 GGUF. For vision, set MMPROJ to its matching projector file. Set NVIDIA=1 only with a configured NVIDIA container runtime and recent Compose GPU support. The CPU default may be slow. The installer mounts these files read-only and starts a private server with alias qwen4. This option overrides MODEL_URL and MODEL. No files are downloaded automatically. Verify model format, tool template, GPU memory, and vision with the chosen build and hardware. See the [Qwen4 model card](https://huggingface.co/Qwen/Qwen4-35B-A3B).

The interface, graph editor and agent configuration work without a running model. Chat and automated model work require working inference. Enter plain unquoted paths and values in .env. Rerun ./install.sh after changing it.

### Insights and the activity log

**Insights** shows tokens by agent over 24 hours, 7, 30 or 90 days, with tables for agents, models and tools. Set prices per million tokens on an endpoint to see costs. **Limit for 24 hours** stops an agent's model calls once it used that many tokens in the last 24 hours. The **Activity log** below can be searched, filtered and saved as CSV. It holds tasks, tool calls, approvals, firewall findings, sign-ins and owner changes, never message text. The console keeps model-call counts for 90 days in `insights.db` in its volume. Each worker keeps its newest 20,000 log entries.

## Working with agents

Four workers are provisioned by default on Linux. Set `SLOTS` between 1 and 32 and reinstall to expand. Each worker has a 1 GiB memory limit. Reducing the slot count does not remove stored data. When every slot is used, **Deploy agent** offers to add more, up to 12, through the Genesis helper.

### Goals, follow-ups and notes

A Genesis agent with approved instructions can take on a goal, from chat or with **New goal** under **Protocols**. It works through the steps over several sittings, 12 unless changed, and stops when the outcome is reached, when it needs you, when the sittings run out or when nothing moved in three of them. **Stop** during a sitting pauses the goal. Goals have the same permissions, approvals and token limits as chat. An agent can also be started by a wake-up: a new file in a folder you choose, or a signal another program sends to a secret address. The agent can also follow up once later, such as for a reminder, keep notes (listed under **Memory**) and calculate exactly. Each of these can be switched off under **Tools**. After reading text that looks like a trick, an agent cannot start goals, set follow-ups or write notes for the rest of that task.

### Chat, instructions and protocols

1. Open a Genesis agent and describe what you want. Try “Help me plan my week. Ask about my priorities, then propose standing instructions for me to review.”
2. Read the proposed instructions before approving them. You can keep chatting and refine the role. A model needs tool support to submit a proposal.
3. Once the role is approved, the agent can create protocols within its permissions. A protocol is a sequence of instructions that can run on demand or on a schedule. For example, ask “Every Monday at 9, summarize my open priorities and ask me to pick three.” Confirm the schedule and time zone. For five-field cron schedules, use named weekdays such as `0 9 * * mon`.
4. Check Chat for results and Activity for tool attempts. **Activity** is a timeline with one stop for each piece of work, from oldest to Now. Choose **Newest first** to turn it around. Review **Approvals** for actions that need your decision. Check the agent, destination and arguments before approving. A pending action waits for a day, and the agent works on other things meanwhile. After your decision it continues where it left off. Approval covers that request only.
5. You can send another message while the agent works. It waits above the message box, where you can take it back, and is read next.

### Pause and Stop

**Pause** lets the agent finish its current step and then holds it. It shows **Pausing** until then, and **Cancel pause** calls it off. **Stop**, the red square beside the message box while an agent works, ends the work right away and leaves the agent running. Hermes can take up to 10 seconds to end a running command. Steps already completed are not undone.

Pause before removing an agent. Actions already sent to external services cannot be recalled. Removing an agent clears its Genesis history, configuration, queue and graph after name confirmation.

### Coordinating agents

Select one Genesis agent as overseer. Ask it to list the team and delegate a specific task, such as “Have the writing partner draft a short project update using these notes.” The receiving agent uses its own permissions. You can still open each conversation directly. Only delegate information that the recipient and its inference endpoint may receive.

The overseer can also read each engine's own documentation and change other agents' OpenClaw and Hermes settings. Open **Settings**, then **Manage access**, and choose per agent: **No access**, **Partial** or **Full**. Changes wait for you under Approvals unless you choose **Allow list** or **Allow all**. Keys, security and the link to Genesis are always locked. A change that stops the engine from starting is put back, and **Undo this change** reverses any other.

### Memory

Graph memory stores subject, relationship and object triples. Add them directly in Memory or ask the agent to remember something. With each message a Genesis agent also gets up to 35 recent facts. See [Long conversations](#long-conversations) for how much chat it sees. The graph draws the latest ten relationships and lists up to 100. The chat shows 40 messages. Each agent retains up to 1,000 messages, inline images for the last 12 messages, and 300 activity entries.

### Deleting an agent

Open the agent's **Settings** and select **Delete agent**, then type its name. This removes its chat, instructions, memory, schedule, protocols and access. For OpenClaw and Hermes the Genesis helper also removes the engine's container and stored notes, including those of an engine the agent used before, so the next agent in that slot starts clean. It must be running for that. Deleting cannot be undone.

### The handbook

**Handbook** in the sidebar explains setup, engines, tools, connections, schedules and common problems. Every agent can look things up in the same text with its own `handbook` tool, on any engine, so you can ask one instead of reading. It is one file, `handbook.md`. An engine sees the tool from its next new session after an update.

### Built-in tools and internet access

An agent's **Tools** tab has a switch for everything it can do.

- **Internet access** works on every engine. **Read web pages** fetches public HTTPS pages and needs no key. **Search the web** uses Brave Search with your own key, and Brave may charge for it. Use **Test** to check either one. Each site sees the address requested and your internet address.
- **Built-in tools** lists every tool its engine offers, by group, with a search box. Turn on what the agent needs, then save. OpenClaw and Hermes restart to apply it. Some tools also need setup or a key in the engine's own panel, and the list says so. If you made your own tool rules in OpenClaw, Genesis shows them but does not change them.

An OpenClaw or Hermes tool acts without Genesis approvals. **Run shell commands** in particular lets the agent change its own engine's settings and tools. It stays inside that engine's container and cannot approve Genesis requests. Web pages can contain text written to mislead an agent, so think twice before combining internet access with powerful tools.

### Pictures and documents from agents

Agents can show pictures, camera views, tables, drawings, documents and files under their replies. Select one to open or download it. All of them are listed under **Memory**. Cameras come from the Home Assistant connection, one by one. The handbook page "Pictures and documents from agents" has the details.

### Connections

Open **Settings → Connections** to set up a service once, then select **Give access** beside an agent. Tick the tools or devices that agent may use, and choose **Ask me each time** or **Allowed**. Nothing is ticked until you choose it, and two agents can have different tools from the same connection. A web API is a single address, so there is only the permission to choose.

The agent's **Tools** tab has the same controls, and **Add connection** there sets up a new service for that agent. Select **Edit access** to change what the agent may use and whether it asks first, or to remove its access. If you remove a tool from the connection itself, agents lose it too, and an agent left with nothing loses access. Access given in an earlier version covers the whole connection until you choose specific items.

This works on every engine, and applies from the next message. Credentials stay in Genesis, and engines never receive them. Changing or removing a connection withdraws requests that are waiting for approval.

Grant only the capabilities an agent needs. Actions allowed without review can run autonomously, including during scheduled work. Review service responses as potentially untrusted data. Tool outputs or external pages may attempt to steer a model. Keep privileged actions outside this deployment.

- Home Assistant takes a base URL, a dedicated account's access token and the devices you tick after **Load list**. Reads are filtered. Writes are off by default. Enabling writes allows turn_on and turn_off only for listed lights and switches. Generic MCP connections to Home Assistant rely on server-side entity permissions instead.
- The web browser is a connection too. It runs in its own container, reaches public https sites only through the console, and never types passwords or payment details: you do that in its live view. Final steps, such as buying or sending, always ask.
- MCP supports Streamable HTTP with an optional access token and the tools you tick. Servers that want a sign-in (OAuth) open their own page, and the console keeps and renews it. Legacy SSE and stdio servers require a separate bridge. See the [Home Assistant MCP server](https://www.home-assistant.io/integrations/mcp_server/).
- Google and Microsoft use an app you register yourself, so no third party sits in between. Google signs in through your browser with PKCE and a Desktop app client. Microsoft uses a device code with a public client. Genesis asks only for the permissions behind the tools you tick. The handbook lists the steps. The console keeps the sign-in in `cloud.json` in its volume, renews it, and carries out each request after checking the agent's grant again. Workers and engines never receive it. Files are opened in the worker's limited process, up to 10 MB.
- API connects to one fixed endpoint with GET or a JSON POST body. Describe the permitted operation and request shape. Query strings and URL credentials are rejected. Use the access token field. Redirects are disabled. When changing an address, enter the token again.
- The [optional terminal plugin](terminal/README.md) offers five fixed read-only diagnostics to the second slot. No host shell, SSH access or Docker socket is supplied. Install it only if needed.

### Prompt firewall

Text from web pages, connected services and files can be written to steer a model. **Settings → Prompt firewall** decides what happens. **Standard** wraps outside text in random markers, removes hidden characters and looks for typical tricks. After a finding, every change needs your approval for the rest of that task, and the agent cannot save memories, message other agents or open addresses that carry data. **Strict** withholds suspicious text and asks before every change once anything from outside was read. **Off** only labels. At every level, saved credentials are kept from leaving through a tool, and tools with descriptions that give orders are left out.

These are heuristics and can miss an attack or flag a harmless page. They cover tools that run through Genesis, not the native tools of OpenClaw and Hermes.

## Optional image folder

Set `IMAGE_FOLDER` to a dedicated, readable absolute directory of still images before installing. Only the first slot gets this read-only mount. Enable scanning on that agent. An existing legacy path remains in use until you specify `IMAGE_FOLDER`. Set it to an empty value and reinstall to disable the mount. You can still attach individual images in any chat.

The scanner samples the latest JPEG or PNG every five seconds. It checks bright differences, straight lines and broad flashes with OpenCV and queues up to 50 candidates for vision review. It can miss frames, mistake noise for motion, or miss slow events. The first exposure can trigger. The queue keeps the newest candidates on overflow. Original files stay in your source archive. Use a small rolling directory. There is no continuous video recorder, guaranteed event identification, external alert delivery or deduplicated event catalog in this release. Check results against known examples before relying on detections.

## Operation and trust boundaries

~~~sh
./genesis ps
./genesis logs --tail 50
./genesis restart bot0
./genesis stop
./genesis start
~~~

Back up the installation's .env, .keys, .password and Docker volumes together while stopped. Protect these with filesystem permissions and encrypted backups. Compose configuration includes credentials. Avoid publishing `docker compose config` output. The dashboard password is hashed with Argon2id. The bootstrap secret and service credentials remain readable by the Docker administrator. Connection credentials are stored without separate encryption in the console's volume and in the SQLite volume of each agent that has access. Your profile is stored in the console's volume the same way. Saved sign-ins are stored only as hashes. Use HTTPS to trusted destinations. The app binds to loopback and has no built-in public TLS endpoint. Outbound network access is available to workers. No external security audit has been performed.

Reinstalling preserves named volumes. To stop and remove containers while retaining data, run `./genesis down`. Avoid the volume-removal option unless you intend to destroy stored data. After disabling the optional terminal plugin, keep its token out of version control.

## Validation

The repository includes unittest suites in tests/ and terminal/. Run `python -m unittest discover -s tests` and `python -m unittest discover -s terminal` in a Python 3.13 environment with requirements.txt installed. tests/smoke.py, tests/fixture_smoke.py and tests/ui.py modify disposable fixtures on port 18787 and must never target a real installation. See [architecture](ARCHITECTURE.md) for data flows and trust boundaries.
