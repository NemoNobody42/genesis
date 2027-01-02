"""Local-only Windows launcher for Docker Desktop Linux containers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
# The old name stays, so an update finds its settings.
DATA = Path(os.environ["LOCALAPPDATA"]) / "Genesis"
DATA.mkdir(exist_ok=True)
# The two overrides let a test copy run beside the real installation.
IMAGE = os.getenv("GENESIS_IMAGE", "genesis-windows:local")
COMPOSE = ["docker", "compose", "-p", os.getenv("GENESIS_PROJECT", "genesis-win"), "-f", "compose.yaml"]
CONFIG = DATA / ".env"


def run(*args):
    subprocess.run(args, cwd=DATA, check=True)


def main(action):
    if action == "stop":
        run(sys.executable, str(ROOT/"engine_host.py"), "stop")
        if (DATA / "compose.yaml").exists():
            run(*COMPOSE, "stop")
        return
    if not CONFIG.exists():
        CONFIG.write_text((ROOT / ".env.example").read_text().replace("SLOTS=4","SLOTS=3").replace("absolute Linux paths","absolute paths with forward slashes"))
    if action == "settings":
        os.startfile("notepad.exe", arguments='"'+str(CONFIG)+'"')
        return
    if action == "password":
        os.startfile("notepad.exe", arguments='"'+str(DATA / ".password")+'"')
        return
    if subprocess.check_output(["docker","info","--format","{{.OSType}}"],text=True).strip() != "linux":
        sys.exit("Switch Docker Desktop to Linux containers.")
    cfg=dict(s.split("=",1) for s in CONFIG.read_text().splitlines() if s and not s.startswith("#") and "=" in s)
    if cfg.get("LAN_IP"):
        sys.exit("Windows testing is local only. Leave LAN_IP blank.")
    port=int(cfg.get("PORT","8787"))
    if not 1024<=port<=65535:
        sys.exit("Choose a port from 1024 to 65535.")
    # Do not inherit other projects' inference settings or secrets.
    for name in ("PORT","MODEL","MODEL_KEY","MODEL_URL","GGUF","MMPROJ","IMAGE_FOLDER","SKYCAM","COMPOSE_PROFILES"):
        os.environ.pop(name,None)
    run(sys.executable, str(ROOT/"deploy.py"))
    path=DATA/"compose.yaml"
    project=json.loads(path.read_text())
    for name,service in project["services"].items():
        if service.get("image")=="genesis:local":
            service["image"]=IMAGE
        service["restart"]="no"
    path.write_text(json.dumps(project,indent=2))
    run(*COMPOSE,"config","--quiet")
    if action == "apply":
        # The helper changed an engine. The application image stays as it is.
        run(*COMPOSE,"up","-d","--remove-orphans")
        return
    run("docker","build","-t",IMAGE,str(ROOT))
    run(*COMPOSE,"up","-d","--remove-orphans")
    url=f"http://127.0.0.1:{port}/"
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(60):
        try:
            with client.open(url,timeout=2) as r:
                if b"Resonance" in r.read(4096):
                    print("Resonance is available at "+url)
                    run(sys.executable, str(ROOT/"engine_host.py"), "start")
                    if action!="quiet":
                        webbrowser.open(url)
                    return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("Dashboard did not start. Inspect genesis-win in Docker Desktop.")


if __name__=="__main__":
    try:
        main(sys.argv[1] if len(sys.argv)>1 else "start")
    except (OSError,subprocess.CalledProcessError) as err:
        sys.exit(f"{err}\nCheck that Docker Desktop is running and the chosen port is available.")
