#!/usr/bin/env bash
# A new Compose project keeps test data separate from a developer's running stack.
set -euo pipefail
cd "$(dirname "$0")/.."
export GRAFANA_PASSWORD
GRAFANA_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export COMPOSE_PROJECT_NAME
COMPOSE_PROJECT_NAME="tailroom-check-$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
export COMPOSE_FILE="$PWD/compose.yaml"
docker compose version
docker compose config -q
if [[ ! -f src/basket.bin ]]; then
  python3 scripts/fetch_model.py
fi
trap 'docker compose down -v --remove-orphans --rmi local' EXIT
docker compose up --build -d
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
python3 scripts/check_panels.py
