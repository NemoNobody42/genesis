"""Interactive Linux installer for users who do not want to edit Compose or .env."""

import os
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
import subprocess


def ask(label, default=""):
    return (
        input(label + (" [" + default + "]" if default else "") + ": ").strip()
        or default
    )


def confirm(label, default=True):
    return ask(label + " (yes/no)", "yes" if default else "no").lower() in ("y", "yes")


def wizard():
    os.chdir(Path(__file__).resolve().parent)
    os.umask(0o077)
    env = Path(".env")
    rows = (env if env.exists() else Path(".env.example")).read_text().splitlines()
    cfg = dict(
        row.split("=", 1)
        for row in rows
        if row and not row.startswith("#") and "=" in row
    )
    print("Resonance setup | Linux\nPress Enter to accept the value in brackets.")
    cfg["AGENTS"] = (
        "1"
        if confirm(
            "Install both OpenClaw and Hermes",
            not env.exists() or cfg.get("AGENTS") == "1",
        )
        else "0"
    )
    if cfg["AGENTS"] == "1":
        cfg["SLOTS"] = str(max(4, int(cfg.get("SLOTS", "4"))))
    if confirm("Use an existing OpenAI-compatible model server", not cfg.get("GGUF")):
        url = ask(
            "Qwen server URL including /v1",
            cfg.get("MODEL_URL", "http://host.docker.internal:8080/v1"),
        )
        p = urlsplit(url)
        if (
            p.scheme not in ("http", "https")
            or not p.hostname
            or p.username
            or p.query
            or p.fragment
        ):
            raise SystemExit("Enter a model URL without credentials or a query string.")
        if p.hostname in ("localhost", "127.0.0.1", "::1"):
            raise SystemExit(
                "Use host.docker.internal for a server on this PC. The server must listen on a Docker-reachable interface."
            )
        if url != cfg.get("MODEL_URL"):
            cfg["MODEL_KEY"] = ""
        cfg.update(
            MODEL_URL=url.rstrip("/"),
            MODEL=ask("Model ID", cfg.get("MODEL", "qwen4")),
            GGUF="",
            MMPROJ="",
        )
        if confirm("Set a new model API key", False):
            import getpass

            cfg["MODEL_KEY"] = getpass.getpass("Key: ")
    else:
        for key, label in [
            ("GGUF", "Qwen GGUF file"),
            ("MMPROJ", "Vision projector file (optional)"),
        ]:
            value = ask(label, cfg.get(key, ""))
            if value or key == "GGUF":
                p = Path(value).expanduser().resolve()
                if not p.is_file():
                    raise SystemExit("File not found: " + str(p))
                cfg[key] = str(p)
        cfg["NVIDIA"] = (
            "1"
            if confirm("Use NVIDIA Container Toolkit", cfg.get("NVIDIA") == "1")
            else "0"
        )
    legacy_folder = cfg.pop("SKYCAM", "")
    images = cfg.get("IMAGE_FOLDER", legacy_folder)
    if confirm("Connect an image folder to the first agent slot", bool(images)):
        path = ask("Image folder", images)
        folder = Path(path).expanduser().resolve()
        if (
            not path
            or not folder.is_dir()
            or folder == Path("/")
            or folder == Path.home()
        ):
            raise SystemExit("Choose a dedicated image directory.")
        cfg["IMAGE_FOLDER"] = str(folder)
    else:
        cfg["IMAGE_FOLDER"] = ""
    if confirm("Enable https://genesis.local on your LAN", bool(cfg.get("LAN_IP"))):
        cfg["LAN_IP"] = str(
            ipaddress.IPv4Address(
                ask("Reserved IPv4 address of this PC", cfg.get("LAN_IP", ""))
            )
        )
    else:
        if cfg.get("LAN_IP"):
            subprocess.run(["sh", "lan.sh", "disable"], check=True)
        cfg["LAN_IP"] = ""
    if any(any(c in v for c in "\r\n$#") for v in cfg.values()):
        raise SystemExit("Use the manual installer for special characters in .env.")
    env.write_text("".join(k + "=" + v + "\n" for k, v in cfg.items()))
    subprocess.run(["sh", "install.sh"], check=True)
    print("Sign in and select Deploy agent. Pick a template and an engine.")


if __name__ == "__main__":
    wizard()
