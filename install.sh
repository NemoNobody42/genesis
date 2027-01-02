#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
test "$(uname -s)" = Linux || { echo "Run this installer on Linux."; exit 1; }
command -v python3 >/dev/null
docker info >/dev/null
docker compose version >/dev/null
if [ ! -f .env ]; then cp .env.example .env; fi
chmod 600 .env
if [ "${1:-}" = "--agents" ]; then
    sed -i '/^AGENTS=/d' .env
    printf '\nAGENTS=1\n' >> .env
fi
python3 - <<'PY'
from pathlib import Path
s=dict(x.split('=',1) for x in Path('.env').read_text().splitlines() if '=' in x and not x.startswith('#'))
s.setdefault('IMAGE_FOLDER',s.get('SKYCAM',''))
for name in ('GGUF','MMPROJ','IMAGE_FOLDER'):
    if s.get(name):
        p=Path(s[name])
        if not p.is_absolute() or not (p.is_dir() if name=='IMAGE_FOLDER' else p.is_file()):
            raise SystemExit('Invalid path for '+name)
PY
if [ -f .keys ] && [ -f orbit ] && [ ! -f .genesis-installed ]; then
    touch .orbit-upgrade
fi
touch .genesis-installed
first=0
if [ ! -f .password ]; then first=1; fi
python3 deploy.py
chmod 600 .password .keys compose.yaml
chmod +x genesis
./genesis config --quiet
docker build -t genesis:local .
./genesis up -d
python3 - <<'PY'
import time,urllib.request,urllib.error
from pathlib import Path
port=next((s[5:] for s in Path('.env').read_text().splitlines() if s.startswith('PORT=')), '8787')
url='http://127.0.0.1:'+port
for _ in range(60):
    try:
        if urllib.request.urlopen(url,timeout=2).status==200:
            print('Resonance is listening at '+url)
            break
    except OSError:
        pass
    time.sleep(1)
else:
    raise SystemExit('Console unavailable. Check ./genesis logs --tail 50')
PY
if [ "$first" = 1 ]; then echo "Read the initial owner password with cat .password and change it after signing in."; fi
echo "Use Endpoints in the dashboard to verify inference."
python3 engine_host.py start
if [ -z "${GENESIS_UPDATE:-}" ] && grep -q '^LAN_IP=.' .env; then
    ./lan.sh
fi
