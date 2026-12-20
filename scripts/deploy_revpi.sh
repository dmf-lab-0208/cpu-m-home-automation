#!/usr/bin/env bash
# Deploy a checked-out cpu_m ref onto the RevPi production tree.
# Does not install packages and does not rewrite git history.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SOURCE_ROOT="${GITHUB_WORKSPACE:-$ROOT}"
PRODUCTION_ROOT="${REVPI_PRODUCTION_ROOT:-/home/pi/revpi-melissano}"
BACKUP_PARENT="${REVPI_BACKUP_PARENT:-/home/pi}"
SERVICES="${DEPLOY_SERVICES:-}"
DRY_RUN="${DRY_RUN:-true}"
LOT="${DEPLOY_LOT:-}"
CONFIG_PATH="${PRODUCTION_ROOT}/config.yaml"

export REVPI_PRODUCTION_ROOT="$PRODUCTION_ROOT"
export REVPI_BACKUP_PARENT="$BACKUP_PARENT"
export DRY_RUN

refuse() {
  echo "GUARD: $*" >&2
  exit 2
}

echo "cpu_m RevPi deploy"
echo "source: $SOURCE_ROOT"
echo "production: $PRODUCTION_ROOT"
echo "dry_run: $DRY_RUN"
echo "services: ${SERVICES:-"(none)"}"

python3 "$ROOT/deploy/validate_services.py" \
  --services "$SERVICES" \
  --repo "$ROOT" \
  --check-blackout

python3 "$ROOT/deploy/python_import_check.py" --root "$SOURCE_ROOT"

if [[ ! -d "$PRODUCTION_ROOT" ]]; then
  refuse "production directory $PRODUCTION_ROOT does not exist"
fi

# Coil check uses production config.yaml and the published Modbus reader.
# Protected files are never opened.
python3 "$ROOT/deploy/check_irrigation_coils.py" --config "$CONFIG_PATH"

if [[ -z "$LOT" ]]; then
  LOT="${GITHUB_RUN_ID:-$(date +%Y%m%d-%H%M%S)}"
fi

if [[ "$DRY_RUN" == "true" ]]; then
  python3 "$ROOT/deploy/file_sync.py" deploy \
    --source "$SOURCE_ROOT" \
    --dest "$PRODUCTION_ROOT" \
    --lot "$LOT" \
    --dry-run
  echo "dry-run complete: no files copied, no services restarted"
  exit 0
fi

python3 "$ROOT/deploy/file_sync.py" deploy \
  --source "$SOURCE_ROOT" \
  --dest "$PRODUCTION_ROOT" \
  --lot "$LOT"

python3 "$ROOT/deploy/python_import_check.py" --root "$PRODUCTION_ROOT"

IFS=',' read -r -a UNIT_LIST <<< "$SERVICES"
for raw in "${UNIT_LIST[@]+"${UNIT_LIST[@]}"}"; do
  UNIT="$(echo "$raw" | xargs)"
  [[ -z "$UNIT" ]] && continue

  OLD_PID="$(systemctl show -p MainPID --value "$UNIT" || true)"
  RESTART_TS="$(date --iso-8601=seconds)"
  bash "$ROOT/scripts/revpi_restart_unit.sh" "$UNIT"

  sleep 2
  STATE="$(systemctl is-active "$UNIT" || true)"
  NEW_PID="$(systemctl show -p MainPID --value "$UNIT" || true)"
  if [[ "$STATE" != "active" ]]; then
    refuse "service $UNIT is not active after restart (state=$STATE)"
  fi
  if [[ -z "$NEW_PID" || "$NEW_PID" == "0" ]]; then
    refuse "service $UNIT has no MainPID after restart"
  fi
  if [[ -n "$OLD_PID" && "$OLD_PID" != "0" && "$NEW_PID" == "$OLD_PID" ]]; then
    refuse "service $UNIT kept the same PID $NEW_PID after restart"
  fi

  JOURNAL="$(journalctl -u "$UNIT" --since "$RESTART_TS" --no-pager -o cat || true)"
  if echo "$JOURNAL" | grep -E -q 'Traceback \(most recent call last\)|Failed with result|Main process exited'; then
    echo "$JOURNAL" >&2
    refuse "service $UNIT journal is not clean after restart"
  fi
  echo "service $UNIT active with new PID $NEW_PID"
done

echo "deploy complete; backup is under ${BACKUP_PARENT}/bak-${LOT}"
echo "rollback: bash scripts/rollback_revpi.sh  (set BACKUP_DIR=${BACKUP_PARENT}/bak-${LOT})"
