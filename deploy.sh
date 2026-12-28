#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ "${1:-}" == "ru1" ]]; then
    shift
    exec bash "$ROOT/scripts/deploy_ru1.sh" "$@"
fi

if [[ "${1:-}" == "kuma" ]]; then
    shift
    exec bash "$ROOT/scripts/deploy_kuma.sh" "$@"
fi

if [[ "${1:-}" == "bridge" ]]; then
    shift
    exec bash "$ROOT/scripts/deploy_bridge.sh" "$@"
fi

exec "$ROOT/server/deploy.sh"
