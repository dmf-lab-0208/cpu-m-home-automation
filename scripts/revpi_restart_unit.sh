#!/usr/bin/env bash
# Restart one allowlisted systemd unit. energy_web is always refused.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 <unit>" >&2
  exit 2
fi

UNIT="$1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

python3 "$ROOT/deploy/validate_services.py" --services "$UNIT" --repo "$ROOT" --check-blackout

if [[ "$UNIT" == "energy_web" ]]; then
  echo "GUARD: energy_web is hard-blocked" >&2
  exit 2
fi

if [[ "${DRY_RUN:-true}" == "true" ]]; then
  echo "dry-run: would restart $UNIT"
  exit 0
fi

sudo -n /bin/systemctl restart "$UNIT"
