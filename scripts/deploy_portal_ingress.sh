#!/usr/bin/env bash
# Called ONLY by /opt/vpnhub/deploy.sh after a reviewed GitHub Actions deployment.
set -euo pipefail
cd /opt/vpnhub
[[ $EUID == 0 ]] || { echo 'Portal ingress requires root'; exit 1; }
exec 9>/run/vpnhub-portal-ingress.lock
flock -n 9 || exit 1
umask 077
state=/var/lib/vpnhub-portal
mkdir -p "$state" "$state/acme"
chmod 755 "$state/acme"
config_dir="$PWD/configs/portal"
public_ipv4=89.125.145.65
# Opt-in per-host addresses allow restoring the same revision on a new VPS.
if [[ -f /etc/vpnhub/portal-ingress.env ]]; then
    config_dir="$state/ingress"
    public_ipv4=$(python3 scripts/render_portal_ingress.py \
        --template configs/portal/nginx-shared.conf \
        --env /etc/vpnhub/portal-ingress.env \
        --output "$config_dir/nginx-shared.conf")
fi
# A running container keeps its bind mounts; do not silently reload another path.
if docker inspect vpnhub-portal-ingress >/dev/null 2>&1; then
    mounted_config=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/etc/nginx/portal"}}{{.Source}}{{end}}{{end}}' vpnhub-portal-ingress)
    [[ "$mounted_config" == "$config_dir" ]] || {
        echo 'Ingress mount differs; recreate only during an approved maintenance window'
        exit 1
    }
fi
# Nginx resolves this Docker service at startup. Recreating the bot changes its IP.
# Restore/start the proxy on a fresh host after the bot health gate.
# --no-deps keeps application startup under the canonical deploy script.
docker compose up -d --no-deps subscriptions-proxy
# Reload the unchanged subscription proxy config after the bot health gate.
docker compose exec -T subscriptions-proxy nginx -t
docker compose exec -T subscriptions-proxy nginx -s reload
curl --fail --silent --show-error --retry 5 --retry-all-errors --retry-delay 1 \
    --connect-timeout 3 --max-time 10 --resolve "sub.kynnet.space:8443:$public_ipv4" \
    https://sub.kynnet.space:8443/healthz -o /dev/null
certs=vpnhub_subscription-certbot-etc
image=nginx:1.27-alpine
# Issue the certificate before touching the VPN listener; reuse the existing ACME account.
if ! docker run --rm -v "$certs:/etc/letsencrypt:ro" --entrypoint sh "$image" -c 'test -s /etc/letsencrypt/live/kynnet.space/fullchain.pem'; then
    docker run -d --name vpnhub-portal-acme --network host \
        -v "$PWD/configs/portal/nginx-acme.conf:/etc/nginx/nginx.conf:ro" \
        -v "$state/acme:/var/www/certbot:ro" "$image"
    trap 'docker rm -f vpnhub-portal-acme >/dev/null 2>&1 || true' EXIT
    docker run --rm --network host -v "$certs:/etc/letsencrypt" \
        -v "$state/acme:/var/www/certbot" certbot/certbot:latest certonly \
        --webroot -w /var/www/certbot --non-interactive --cert-name kynnet.space -d kynnet.space
    docker rm -f vpnhub-portal-acme >/dev/null
    trap - EXIT
fi
args=(--network host --memory 128m --cpus .5
      --log-opt max-size=10m --log-opt max-file=3
      -v "$config_dir:/etc/nginx/portal:ro"
      -v "$certs:/etc/letsencrypt:ro" -v "$state/acme:/var/www/certbot:ro")
docker run --rm "${args[@]}" "$image" nginx -t -c /etc/nginx/portal/nginx-shared.conf
# Keep a consistent SQLite backup; only listener fields are restored on failed bootstrap.
backup="$state/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$backup"
python3 - "$backup/x-ui.db" <<'PY'
import sqlite3,sys
with sqlite3.connect('/etc/x-ui/x-ui.db') as src, sqlite3.connect(sys.argv[1]) as dst:
    src.backup(dst)
PY
if docker inspect vpnhub-portal-ingress >/dev/null 2>&1; then
    docker exec vpnhub-portal-ingress nginx -t -c /etc/nginx/portal/nginx-shared.conf
    docker exec vpnhub-portal-ingress nginx -c /etc/nginx/portal/nginx-shared.conf -s reload
else
    rollback() {
        docker rm -f vpnhub-portal-ingress >/dev/null 2>&1 || true
        if [[ -f "$backup/listener.json" ]]; then
            systemctl stop x-ui
            python3 scripts/portal_ingress.py "$backup/listener.json" --restore
        fi
        systemctl start x-ui
    }
    trap 'rollback' ERR
    systemctl stop x-ui
    python3 scripts/portal_ingress.py "$backup/listener.json"
    systemctl start x-ui
    docker run -d --restart unless-stopped --name vpnhub-portal-ingress "${args[@]}" "$image" nginx -c /etc/nginx/portal/nginx-shared.conf -g "daemon off;"
    # Validate HTTPS and the unchanged REALITY camouflage SNI through the public listener.
    curl --fail --silent --show-error --retry 8 --retry-all-errors --retry-delay 1 \
        --connect-timeout 3 --max-time 10 --resolve "kynnet.space:443:$public_ipv4" \
        https://kynnet.space/web/ -o /dev/null
    curl --silent --show-error --retry 5 --retry-all-errors --retry-delay 1 \
        --connect-timeout 3 --max-time 10 --connect-to "www.stackoverflow.com:443:$public_ipv4:443" \
        https://www.stackoverflow.com/ -o /dev/null
    trap - ERR
fi
install -m 644 configs/portal/vpnhub-portal-renew.service /etc/systemd/system/
install -m 644 configs/portal/vpnhub-portal-renew.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now vpnhub-portal-renew.timer
install -m 644 configs/subscriptions/vpnhub-subscriptions-renew.service /etc/systemd/system/
install -m 644 configs/subscriptions/vpnhub-subscriptions-renew.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now vpnhub-subscriptions-renew.timer

# The installed deploy wrapper may predate the fast-forward in this release.
# Its last step on portal hosts is always this newly fetched script.
bash scripts/deploy_ops_reports.sh
