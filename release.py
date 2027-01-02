"""Build both installers from the same explicit, credential-free file list."""

import gzip
import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

from update_host import VERSION, asset

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
FILES = """
README.md GUIDE.md LICENSE docs/overview.jpg docs/light.jpg docs/devices.jpg WINDOWS.md ARCHITECTURE.md UPDATES.md Dockerfile .dockerignore .env.example .gitignore
setup.py backups.py recollection.py push.py questions.py reactions.py vitals.py mcp_login.py folders.py wakeups.py replies.py claims.py browser.py hangup.py chromium/Dockerfile chromium/start.py static/browser.js static/wakeups.js attachments.py formats.py openclaw_setup.py hermes_setup.py antigravity_setup.py antigravity_box.py requirements.txt deploy.py
server.py worker.py routing.py integrations.py genesis install.sh lan.sh Caddyfile
agency.py protocols.py agent_templates.py team.py windows_launcher.py release.py update_host.py updater.py reports.py channels.py firewall.py oversight.py cloud.py voice.py goals.py pictures.py documents.py machines.py speak.py connector.py engine_config.py engine_docs.py control.py engines.py engine_host.py adopt.py native_controls.py native_tools.py guided.py handbook.py handbook.md access_settings.py internet.py engine_snapshot.py sync_config.py usage.py host_usage.py context.py comms.py panels.py connections.py sorting.py engine_tools.py
static/index.html static/ui.css static/ui.js static/settings.js static/preferences.js
static/folders.js static/rooms.js static/rooms.css static/tools.css static/insights.js static/cloud.js static/voice.js static/character.js static/voice.css static/goals.js static/goals.css static/timeline.js static/timeline.css static/pictures.js static/documents.js static/pictures.css static/machines.js static/machines.css static/control.js static/control.css static/insights.css static/updates.js static/backups.js static/facts.js static/imports.js past.py tests/test_past.py slack.py tests/test_slack.py tests/test_sender.py tests/test_far_lead.py tests/test_shown_files.py static/push.js static/sw.js static/manifest.json static/favicon.svg static/icon-192.png static/icon-512.png static/report.js static/console.js static/sync.js static/engines.js static/account.js static/drafts.js static/between.js static/between.css static/reactions.js static/reactions.css static/companion.js static/companion.css tests/test_look_sync.py tests/test_search_key.py tests/test_character.py static/layout.js static/network.js static/comms.js static/access.js static/access.css static/guided.js static/handbook.js static/handbook.css static/guided.css static/glass.css static/fonts/sora.woff2 static/fonts/sora-ext.woff2 static/fonts/SORA-LICENSE.txt static/connections.js static/picker.js static/templates.js
terminal/README.md terminal/Dockerfile terminal/requirements.txt terminal/.dockerignore
terminal/compose.terminal.yaml terminal/terminal_service.py terminal/test_terminal.py
tests/agent_fixture.py tests/test_attachments.py tests/test_formats.py tests/test_layout.py tests/test_engines.py tests/test_antigravity.py tests/test_hermes_setup.py
tests/test_routing_review.py tests/test_boundary.py tests/test_claude.py tests/smoke.py tests/ui.py
tests/model_fixture.py tests/fixture_smoke.py tests/test_skycam.py tests/test_profile.py tests/test_native_controls.py tests/test_guided.py tests/test_reactions.py tests/test_handbook.py tests/test_delete.py tests/test_adopt.py tests/test_internet.py tests/test_web_worker.py tests/test_access_settings.py tests/test_snapshot.py tests/test_sync.py tests/test_sender.py tests/test_rooms.py tests/test_team.py tests/test_updater.py tests/test_backups.py tests/test_push.py tests/test_mcp_login.py tests/test_wakeups.py tests/test_claims.py tests/test_browser.py tests/test_vitals.py tests/test_questions.py tests/test_recollection.py tests/test_console.py tests/test_engine_install.py tests/test_usage.py tests/test_context.py tests/test_comms.py tests/test_panels.py tests/test_connections.py tests/test_sorting.py tests/test_look.py tests/test_reports.py tests/test_channels.py tests/test_replies.py tests/test_firewall.py tests/test_oversight.py tests/test_cloud.py tests/test_voice.py tests/test_goals.py tests/test_pictures.py tests/test_documents.py tests/test_machines.py tests/test_control.py tests/acp_fixture.py tests/agy_fixture.py
""".split() + ["First Login.cmd", "Start Resonance.cmd", "Stop Resonance.cmd", "Resonance Settings.cmd"]
EXECUTABLES = {"install.sh", "genesis", "lan.sh"}


if (ROOT / "publisher.pem").exists():
    FILES.append("publisher.pem")  # lets installed copies check later releases


def build():
    # Read everything first so a missing source cannot truncate a previous release.
    sources = {}
    for filename in FILES:
        path = ROOT / filename
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected source path {filename}")
        data = path.read_bytes()
        if b"\0" not in data:  # text only: a picture or font is broken by changed line ends
            data = data.replace(b"\r\n", b"\n")
        sources[filename] = data.replace(b"\n", b"\r\n") if filename.endswith(".cmd") else data

    DIST.mkdir(exist_ok=True)
    linux = DIST / asset(VERSION)
    windows = DIST / f"Resonance-{VERSION}-Windows.zip"
    with gzip.GzipFile(filename=linux, mode="wb", mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w") as tar, \
            zipfile.ZipFile(windows, "w") as archive:
        for filename, data in sources.items():
            info = tarfile.TarInfo(f"genesis-{VERSION}/{filename}")
            info.size = len(data)
            info.mode = 0o755 if filename in EXECUTABLES else 0o644
            tar.addfile(info, io.BytesIO(data))
            entry = zipfile.ZipInfo("Resonance/" + filename)
            entry.create_system = 3
            entry.external_attr = (0o100000 | info.mode) << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)

    with tarfile.open(linux) as tar, zipfile.ZipFile(windows) as archive:
        for filename, data in sources.items():
            member = tar.getmember(f"genesis-{VERSION}/{filename}")
            if (tar.extractfile(member).read() != data or archive.read("Resonance/" + filename) != data
                    or (filename in EXECUTABLES and member.mode != 0o755)):
                raise ValueError(f"Failed to verify {filename}")

    for dest in (linux, windows):
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        Path(str(dest) + ".sha256").write_bytes((digest + "  " + dest.name + "\n").encode())
        print(dest, digest)


if __name__ == "__main__":
    build()
