# Genesis

**Run your own AI agents, on your own computer, with you in charge.**

Genesis is a private control panel for independent AI agents. Each one gets its own chat, instructions, memory, tools and schedule. You choose what every agent may touch, and it can ask you before it acts. It works with the local model server you already have.

![The Genesis overview: three agents running, a command bar, activity, and the overseer's chat on the right](docs/overview.jpg)

## What it does

- **Independent agents.** Give each one a role, let it work on a schedule, and pause or stop it at any time. A guided setup walks you through it, or an overseer agent can draft it for you.
- **Your choice of engine.** Run agents on the built-in Genesis engine, or install [OpenClaw](https://docs.openclaw.ai), [Hermes](https://hermesagent.com/docs) or Google's Antigravity with one button. Adopt agents you already have, or bring in agents that run on your other machines.
- **Your models.** Works with any OpenAI-compatible server, such as Ollama, llama.cpp, LM Studio or vLLM. Add several, set their order, or pin an agent to one. Long chats are fitted to the model's window.
- **Connections you control.** Home Assistant, MCP servers, web APIs, Google and Microsoft accounts, given to agents one device or tool at a time. Large lists are sorted into groups, everyday things first.
- **Approvals.** Set anything to ask first, and it waits for your yes.
- **Teamwork.** Agents can message each other, but only along the routes you allow.
- **A web browser.** Agents can look things up and work on sites in a sealed browser. Looking is free, clicking and typing ask you first.
- **Files and pictures.** Agents read and edit many kinds of documents, and show pictures and files in the chat.
- **Starts by itself.** On a schedule, when a file arrives in a folder, or on a signal from another program.
- **Voice and notifications.** Dictate, talk hands-free, and get a notification when an agent needs you.
- **Graph memory.** Agents on the Genesis engine remember facts in a local FalkorDB graph that you can read and edit.
- **Your look.** Glass panels in dark or light, and sliders that recolor everything, the same on all your devices.

| Choose devices from sorted groups | Light theme |
| --- | --- |
| ![Choosing Home Assistant devices, sorted into groups](docs/devices.jpg) | ![The agent map and who may message whom, in the light theme](docs/light.jpg) |

## Get started

You need **Docker**, **Python 3.10 or newer**, and a model server with an OpenAI-compatible API. Genesis does not include a model. Use one that supports tool calls, and vision if you want agents to read images.

### Linux

Needs an x86-64 machine with Docker Engine and the Compose v2 plugin.

```sh
curl -LO https://github.com/NemoNobody42/genesis/releases/download/v0.5.0/genesis-0.5.0-linux.tar.gz
tar xzf genesis-0.5.0-linux.tar.gz
cd genesis-0.5.0
python3 setup.py
cat .password
```

Open http://127.0.0.1:8787 and sign in with that password.

### Windows

Needs Docker Desktop, running in Linux container mode.

1. Download `Genesis-0.5.0-Windows.zip` from the [latest release](https://github.com/NemoNobody42/genesis/releases/latest) and extract it.
2. Double-click **Start Genesis.cmd** and wait for your browser to open. The first build takes a few minutes.
3. Open **First Login.cmd** to see your first password, then sign in.

More in the [Windows notes](WINDOWS.md).

### Then

1. Change your password in **Settings**.
2. Open **Settings → Endpoints** and check that your model is connected. From inside Docker, a server on the same computer is at `host.docker.internal`, not `localhost`.
3. Select **Deploy agent** and say hello.

## Privacy and safety

- Genesis runs on your computer and has no cloud service or account of its own. The page listens only on that computer unless you turn on home network access.
- It asks GitHub for new versions every 6 hours. Change that or turn it off in **Settings → Software updates**.
- What leaves your computer depends on what you connect. A cloud model, a web search or an outside service sees what is sent to it.
- Agents run in separate containers. The web app has no access to Docker.
- Connection tokens are stored on your computer without extra encryption, so protect the computer and its backups.
- Genesis is made for one trusted owner. **Do not put it on the public internet.** It has had no outside security audit.

Found a security problem? Please report it privately under this repository's **Security** tab if that option is shown. Otherwise open an issue that asks for a private contact, without the details.

## Status

Genesis is young, at version 0.5.0, and changes quickly. Back up before you update. Updates install from **Settings** with one click, or with `git pull` if you cloned the repository. To report a bug, use **Settings → Report a problem**, which fills in the technical details for you, or open an issue here.

## Learn more

- [User guide](GUIDE.md): every feature, settings, home network access and backups
- [Windows notes](WINDOWS.md)
- [Updates](UPDATES.md)
- [Architecture](ARCHITECTURE.md): how it is built and where the trust boundaries are

To run the tests, use Python 3.13 with `requirements.txt` installed: `python -m unittest discover -s tests`

## License

[MIT](LICENSE). The bundled Sora font is under the [SIL Open Font License](static/fonts/SORA-LICENSE.txt).
