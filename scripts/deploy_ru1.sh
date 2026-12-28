#!/usr/bin/env bash
# Dedicated measurement host. Do not install on the application or Kuma machines.
set -euo pipefail
[[ $# == 0 && $EUID == 0 ]]
cd /opt/vpnhub
[[ ! -e bot/.env && ! -e /etc/vpnhub/bridge.cfg && ! -e /etc/vpnhub/kuma-node.json && ! -d /etc/vpnhub/kuma ]]
umask 077
exec 9>/run/vpnhub-ru1.lock
flock -n 9
[[ -x /usr/local/bin/xray && -x /usr/bin/curl ]]
for role in host vpn; do
    file="/etc/vpnhub/ru1/$role.json"
    [[ -f "$file" && ! -L "$file" && "$(stat -c '%u:%a' "$file")" == 0:600 ]]
done
python3 -IB - <<'PY'
import json, runpy
from pathlib import Path
probe = runpy.run_path("configs/ru1/probe.py")
tokens = set()
try:
    for role in ("host", "vpn"):
        cfg = json.loads(Path("/etc/vpnhub/ru1", role + ".json").read_text())
        probe["validate"](role, cfg)
        tokens.add(cfg["token"])
    if len(tokens) != 2:
        raise ValueError()
except Exception:
    raise SystemExit("Invalid private RU1 settings")
PY
systemd-analyze verify --man=no configs/ru1/vpnhub-ru1@.service configs/ru1/*.timer
install -m 644 configs/ru1/vpnhub-ru1@.service configs/ru1/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl start vpnhub-ru1@host.service vpnhub-ru1@vpn.service
for role in host vpn; do
    systemctl enable --now "vpnhub-ru1-$role.timer"
    systemctl is-active --quiet "vpnhub-ru1-$role.timer"
done
