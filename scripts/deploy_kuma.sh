#!/usr/bin/env bash
# Standalone host only. Executed by the protected GitHub environment.
set -euo pipefail
[[ $# == 0 && $EUID == 0 ]]
cd /opt/vpnhub
[[ ! -e bot/.env && ! -e /etc/vpnhub/bridge.cfg && ! -e /etc/vpnhub/kuma-node.json ]]
owner=/etc/vpnhub/kuma/owner.json
[[ -f "$owner" && "$(stat -c '%u:%a' "$owner")" == 0:600 ]]
umask 077
exec 9>/run/vpnhub-monitor.lock
flock -n 9
dc() { docker compose -f configs/kuma/compose.yaml "$@"; }
dc config -q
dc pull
dc run --rm --no-deps --entrypoint caddy ingress validate --config /etc/caddy/Caddyfile
dc up -d --wait --wait-timeout 120 kuma
# After provisioning the owner can rotate the password and enable 2FA.
# Do not replay setup on updates, or recreate an empty instance after data loss.
if [[ ! -f /etc/vpnhub/kuma/configured ]]; then
    dc exec -T kuma node /app/vpnhub-seed.cjs < "$owner"
    touch /etc/vpnhub/kuma/configured
else
    dc exec -T kuma node -e '
      const db = new (require("node:sqlite").DatabaseSync)("/app/data/kuma.db", {readOnly: true});
      if (!db.prepare("SELECT count(*) n FROM user").get().n ||
          db.prepare("SELECT count(*) n FROM monitor").get().n < 13) process.exit(1);'
fi
dc up -d --wait --wait-timeout 60 ingress
# One-time opt-in. The normal credential file and existing checks stay unchanged.
if [[ -f /etc/vpnhub/kuma/ru1.json && ! -e /etc/vpnhub/kuma/ru1-configured ]]; then
    [[ "$(stat -c '%u:%a' /etc/vpnhub/kuma/ru1.json)" == 0:600 ]]
    python3 -IB configs/kuma/merge_ru1.py /etc/vpnhub/kuma |
        dc exec -T kuma node /app/vpnhub-seed.cjs --ru1
    touch /etc/vpnhub/kuma/ru1-configured
fi
dc ps
