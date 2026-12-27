#!/usr/bin/env bash
# Optional post-deploy step on HEL1 or MOW2. No credentials in the repository.
set -euo pipefail
cd /opt/vpnhub
[[ -f /etc/vpnhub/kuma-node.json ]] || exit 0
python3 -IB - "$1" <<'PY'
import os, json, sys
p = "/etc/vpnhub/kuma-node.json"
if os.stat(p).st_mode & 0o077 or os.stat(p).st_uid != 0:
    raise SystemExit("Require owner root and mode 600")
with open(p) as src:
    if json.load(src)["role"] != sys.argv[1]:
        raise SystemExit("Incorrect node configuration")
PY
install -m 644 configs/kuma/vpnhub-pulse.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now vpnhub-pulse.timer
systemctl is-active --quiet vpnhub-pulse.timer
