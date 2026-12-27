#!/usr/bin/env bash
# Called only by the canonical deployment, after an explicit host opt-in.
set -euo pipefail
[[ -f /etc/vpnhub/ops-reports.enabled ]] || exit 0
cd /opt/vpnhub
umask 077
install -d -m 700 ops-observations /var/lib/vpnhub-ops /var/lib/vpnhub-ops/public
install -m 644 configs/ops/vpnhub-ops.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl start vpnhub-ops.service
systemctl enable --now vpnhub-ops.timer
# Use the same Compose project as the running bot. Only explicitly listed
# variables are passed to the reporter. Never print the expanded configuration.
ops_compose() {
    docker compose --env-file bot/.env --profile ops "$@"
}
ops_compose build ops-reporter
ops_compose run --rm --no-deps ops-reporter python -m ops_reporter --validate
ops_compose up -d --no-deps --wait --wait-timeout 160 ops-reporter

if [[ -f /etc/vpnhub/kuma-node.json ]]; then
    bash scripts/install_kuma_node.sh hel1
fi
