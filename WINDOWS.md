# Resonance on Windows

Use Docker Desktop in Linux container mode and Python 3.10 or newer available as python. No dual boot or separate Linux installation is needed. Leave Docker Desktop running.

1. Extract the entire ZIP to a folder. Double-click **Start Resonance.cmd** and wait for the browser. The first build needs internet access.
2. Open **First Login.cmd** to read your local bootstrap password in Notepad. Sign in at http://127.0.0.1:8787/ and change the password in **Settings**. Close Notepad after copying. The original password file stays unchanged and no longer logs in after the change. Resonance asks for your name. Email, phone and location are optional and stay in your local Docker data. Select **30 days**, **60 days**, **90 days** or **Forever** at login or in **Settings → General → Stay signed in on this device** if you don't want to sign in again after each restart.
3. Select **Deploy agent** and follow the guided setup, or let it find an OpenClaw or Hermes agent you already have in your user folder, WSL or Docker. Select **Settings** or **Tools** at the top of an agent's page to change it later. Use **Stop Resonance.cmd** when finished. Stopping preserves data. After a reboot start Docker Desktop and run Start Resonance again.

## Connecting a model

Use **Resonance Settings.cmd** to open the configuration in Notepad. Save, close and rerun Start Resonance to apply edits. Do not publish your settings or generated Compose files. No model or weights are bundled.

- MODEL_URL defaults to http://host.docker.internal:8080/v1. To use an existing OpenAI-compatible server on this PC, change the port to match it. For another trusted computer use its LAN address instead. Set MODEL to the exact identifier supplied by the server. Open **Settings → Endpoints** to check available IDs or add more servers. Use Higher and Lower for priority, and Agent assignments to pin an agent to one endpoint. Your endpoint must support tools for ordinary chat and vision for images.
- SLOTS=3 gives new installations room for three agents. When they are all used, **Deploy agent** offers to add more. An existing installation keeps its own number. To use OpenClaw or Hermes leave AGENTS=0, open an agent and select **Runs on**. Start Resonance also starts the helper that installs engines and measures resource use, and Stop Resonance ends it. Its log is %LOCALAPPDATA%\Genesis\.helper.log. Resonance fits requests to the context window of your model server. Reduce settings only after stopping the stack. Additional slot volumes remain stored.
- Leave LAN_IP empty. This launcher binds only to loopback. Use forward slashes for Windows paths, for example `IMAGE_FOLDER=C:/Pictures/Inbox` for a dedicated folder shared read-only with the first slot. Leave GGUF and MMPROJ blank if using an existing model server.

Settings, generated secrets and the Compose file live in %LOCALAPPDATA%\Genesis. Docker Desktop keeps agent data in named volumes under the genesis-win project. All copies of this launcher on this Windows account share the same installation. The Stop launcher targets only genesis-win. Monitor RAM and GPU use before enabling additional engines or running a model locally.
