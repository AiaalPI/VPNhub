#!/usr/bin/env bash
# Run only disposable instances. No request goes to production or Telegram.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
project="kumacheck-$(basename "$tmp" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"
dc() { docker compose -p "$project" -f configs/kuma/compose.yaml -f configs/kuma/smoke.yaml "$@"; }
cleanup() {
    dc down --volumes >/dev/null || true
    rm -f "$tmp"/{owner,hel1,mow2}.json
    rmdir "$tmp"
}
trap cleanup EXIT
python3 configs/kuma/settings.py --smoke-dir "$tmp"
dc up -d --wait --wait-timeout 120
dc exec -T kuma node /app/vpnhub-seed.cjs --smoke < "$tmp/owner.json" | grep '13 created: 13'
dc restart kuma
dc exec -T kuma node /app/vpnhub-seed.cjs --smoke < "$tmp/owner.json" | grep '13 created: 0'
dc cp tests/kuma/gate.cjs kuma:/app/kuma_gate.cjs
dc exec -T kuma node /app/kuma_gate.cjs < "$tmp/owner.json"
