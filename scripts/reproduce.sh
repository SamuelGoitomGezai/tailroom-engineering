#!/usr/bin/env bash
# Local only. Never starts cloud jobs or writes to the archived recordings.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-verify}" in
  verify|replay|data) ;;
  *) echo "Choose verify, replay or data" >&2; exit 2 ;;
esac
if [[ ! -f src/basket.bin ]]; then python scripts/fetch_model.py; fi
python -m pytest -q serving
python scripts/skills_check.py --reference
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
python -m scripts.tail_stats > "$scratch/stats.json"
cmp src/t4-stats.json "$scratch/stats.json"
if [[ "${1:-}" == replay ]]; then
  python -m serving.open_loop --seconds 20
elif [[ "${1:-}" == data ]]; then
  if [[ ! -e data/baskets.json ]]; then python scripts/prepare.py; fi
  for pair in drift_replay:drift quality:quality; do
    python -m "scripts.${pair%:*}" > "$scratch/current.json"
    cmp "$scratch/current.json" "src/${pair#*:}.json"
  done
fi
echo "Checks passed."
