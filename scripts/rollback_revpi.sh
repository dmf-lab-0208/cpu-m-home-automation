#!/usr/bin/env bash
# Restore files from /home/pi/bak-<lot-or-timestamp>/ onto the production tree.
# Does not install packages and does not rewrite git history.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PRODUCTION_ROOT="${REVPI_PRODUCTION_ROOT:-/home/pi/revpi-melissano}"
BACKUP_DIR="${BACKUP_DIR:-}"
SERVICES="${DEPLOY_SERVICES:-}"
DRY_RUN="${DRY_RUN:-true}"
CONFIG_PATH="${PRODUCTION_ROOT}/config.yaml"

export REVPI_PRODUCTION_ROOT="$PRODUCTION_ROOT"
export DRY_RUN

refuse() {
  echo "GUARD: $*" >&2
  exit 2
}

if [[ -z "$BACKUP_DIR" ]]; then
  refuse "BACKUP_DIR is required (example: /home/pi/bak-20261220-101500)"
fi

case "$BACKUP_DIR" in
  /home/pi/bak-*) ;;
  "${REVPI_BACKUP_PARENT:-/home/pi}"/bak-*) ;;
  *)
    refuse "BACKUP_DIR must be a /home/pi/bak-<lot-or-timestamp>/ directory"
    ;;
esac

echo "cpu_m RevPi rollback"
echo "backup: $BACKUP_DIR"
echo "production: $PRODUCTION_ROOT"
echo "dry_run: $DRY_RUN"

python3 "$ROOT/deploy/validate_services.py" \
  --services "$SERVICES" \
  --repo "$ROOT" \
  --check-blackout

python3 "$ROOT/deploy/check_irrigation_coils.py" --config "$CONFIG_PATH"

if [[ "$DRY_RUN" == "true" ]]; then
  python3 "$ROOT/deploy/file_sync.py" rollback \
    --backup "$BACKUP_DIR" \
    --dest "$PRODUCTION_ROOT" \
    --dry-run
  echo "dry-run complete: no files restored, no services restarted"
  exit 0
fi

python3 "$ROOT/deploy/file_sync.py" rollback \
  --backup "$BACKUP_DIR" \
  --dest "$PRODUCTION_ROOT"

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
    refuse "service $UNIT is not active after rollback restart (state=$STATE)"
  fi
  if [[ -z "$NEW_PID" || "$NEW_PID" == "0" ]]; then
    refuse "service $UNIT has no MainPID after rollback restart"
  fi
  if [[ -n "$OLD_PID" && "$OLD_PID" != "0" && "$NEW_PID" == "$OLD_PID" ]]; then
    refuse "service $UNIT kept the same PID $NEW_PID after rollback restart"
  fi

  JOURNAL="$(journalctl -u "$UNIT" --since "$RESTART_TS" --no-pager -o cat || true)"
  if echo "$JOURNAL" | grep -E -q 'Traceback \(most recent call last\)|Failed with result|Main process exited'; then
    echo "$JOURNAL" >&2
    refuse "service $UNIT journal is not clean after rollback restart"
  fi
  echo "service $UNIT active with new PID $NEW_PID"
done

echo "rollback complete from $BACKUP_DIR"
