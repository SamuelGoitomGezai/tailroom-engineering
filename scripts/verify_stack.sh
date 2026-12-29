#!/usr/bin/env bash
# Use a disposable Compose project. No production or external traffic.
set -euo pipefail
export GRAFANA_PASSWORD="$(openssl rand -hex 24)"
export COMPOSE_PROJECT_NAME="tailroom-check-$$"
trap 'docker compose down -v --remove-orphans' EXIT
docker compose config -q
docker compose up --build -d
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
retry() {
  for attempt in {1..50}; do
    if "$@"; then return 0; fi
    sleep 2
  done
  docker compose ps
  return 1
}
ready() {
  curl -fsS localhost:8000/ready | jq -e '.catalog == 1024' >/dev/null
}
dashboard() {
  curl -fsS localhost:3000/api/dashboards/uid/tailroom |
    jq -e '.dashboard.panels | length == 4' >/dev/null
}
sample() {
  curl -fsSG localhost:3000/api/datasources/proxy/uid/tailroom/api/v1/query \
    --data-urlencode 'query=tailroom_requests_total{outcome="ok"}' |
    jq -e '.data.result[0].value[1] | tonumber >= 1' >/dev/null
}
retry ready
curl -fsS localhost:8000/v1/recommend -H 'Content-Type: application/json' -d '{"seen":[2,10,11]}' |
  jq -e '.top10 == [19,8,17,4,3,22,23,27,30,0]'
retry dashboard
retry sample
echo "Model, API, Prometheus scrape and Grafana dashboard/data source verified."
