#!/bin/sh
# Publish an extra mDNS record without changing the machine's own name.
set -eu
cd "$(dirname "$0")"
unit=/etc/systemd/system/genesis-mdns.service
if [ "${1:-}" = disable ]; then
    sudo systemctl disable --now genesis-mdns.service
    exit 0
fi
addr=$(sed -n 's/^LAN_IP=//p' .env | head -n1)
python3 - "$addr" <<'PY'
import ipaddress, socket, sys
ip = ipaddress.IPv4Address(sys.argv[1])
if not any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
    raise SystemExit("Set LAN_IP to a private IPv4 address in .env")
with socket.socket() as s:
    s.bind((str(ip),0))
PY
if [ ! -x /usr/bin/avahi-publish ]; then
    echo "Install avahi-daemon and avahi-utils, then run ./lan.sh again." >&2
    exit 1
fi
if [ -e "$unit" ] && ! grep -qx '# Managed by Genesis' "$unit"; then
    echo "Existing unmanaged unit at $unit" >&2
    exit 1
fi
sudo systemctl enable --now avahi-daemon
sudo tee "$unit" >/dev/null <<EOF
# Managed by Genesis
[Unit]
Description=Publish genesis.local on the local network
After=network-online.target avahi-daemon.service
Wants=network-online.target avahi-daemon.service
[Service]
ExecStart=/usr/bin/avahi-publish -a -R genesis.local $addr
Restart=always
RestartSec=10
DynamicUser=yes
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable genesis-mdns.service
sudo systemctl restart genesis-mdns.service
for n in 1 2 3 4 5 6 7 8 9 10; do
    if ./genesis exec -T gateway cat /data/caddy/pki/authorities/local/root.crt > genesis-root.crt &&
       curl --noproxy '*' -fsS --cacert genesis-root.crt --resolve "genesis.local:443:$addr" https://genesis.local/ -o /dev/null &&
       avahi-resolve -4 -n genesis.local | grep -Fq "$addr"; then
        echo "https://genesis.local is ready. Trust genesis-root.crt on your devices."
        sha256sum genesis-root.crt
        exit 0
    fi
    sleep 2
done
echo "Check ./genesis logs gateway and systemctl status genesis-mdns.service for address conflicts." >&2
exit 1
