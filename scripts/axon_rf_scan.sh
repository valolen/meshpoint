#!/bin/bash
# Explicitly disruptive diagnostic: run in a transient systemd unit, not the SSH session.
set -euo pipefail
cd /opt/meshpoint
[[ $EUID == 0 ]] || { echo "Run as root" >&2; exit 1; }
unit=meshpoint-axon-rf-scan
marker=/run/meshpoint-axon-rf-scan.restore
status_file=/run/meshpoint-axon-rf-scan.json
status() {
    local tmp
    tmp=$(mktemp /run/.axon-rf-scan.XXXXXX)
    printf '{"state":"%s","updated_at":"%s"}\n' "$1" "$(date -u +%FT%TZ)" > "$tmp"
    chmod 644 "$tmp"
    mv -Tf "$tmp" "$status_file"
}
restore() {
    if [[ -f "$marker" ]]; then
        echo "[scan] Restoring Meshpoint service"
        if systemctl start meshpoint; then
            rm -f "$marker"
            echo "[scan] Meshpoint service start requested; verify HAL ready in journal"
        else
            echo "[scan] Restore failed; run systemctl start meshpoint" >&2
            return 1
        fi
    fi
}
action=${1:-}
if [[ $# -gt 0 ]]; then shift; fi
case "$action" in
    start|dashboard)
        # Validate before scheduling any disruption.
        venv/bin/python -c 'from src.cli.axon_rf_scan import parse_args; parse_args()' "$@"
        worker=worker
        if [[ "$action" == dashboard ]]; then
            # Validate web limits in the privileged runner, not only in the API.
            venv/bin/python -c 'from src.cli.axon_rf_scan import parse_args; a=parse_args(); n=len(a.frequencies)*len(a.presets); raise SystemExit(0 if all(p in ("LONG_FAST","LONG_SLOW","LONG_MODERATE","MEDIUM_FAST") for p in a.presets) and n<=40 and n*a.seconds<=7200 else "Dashboard scan limits exceeded")' "$@"
            worker=worker-web
        fi
        exec systemd-run --unit="$unit" --collect \
            --property=Type=exec --property=WorkingDirectory=/opt/meshpoint \
            --property='ExecStopPost=/bin/bash /opt/meshpoint/scripts/axon_rf_scan.sh restore' \
            /bin/bash /opt/meshpoint/scripts/axon_rf_scan.sh "$worker" "$@"
        ;;
    restore)
        exec 8>/run/lock/axon-hal-select.lock
        flock -x 8
        if [[ -f "$marker" ]]; then
            if restore; then status interrupted; else status restore_failed; exit 1; fi
        fi
        ;;
    worker|worker-web)
        [[ -n ${INVOCATION_ID:-} ]] || { echo "Use start" >&2; exit 1; }
        model=$(tr -d '\0' </proc/device-tree/model)
        [[ "$model" == "Bobcat 29x" || "$model" == "Bobcat 285" ]] || {
            echo "Scanner currently supports Bobcat 29X/285 only" >&2; exit 1;
        }
        exec 8>/run/lock/axon-hal-select.lock
        flock -n 8 || { echo "HAL switch or scan already running" >&2; exit 1; }
        [[ ! -e "$marker" ]] || { echo "Previous restore pending" >&2; exit 1; }
        systemctl is-active --quiet meshpoint || { echo "Meshpoint must be running" >&2; exit 1; }
        finish() {
            local rc=$?
            if restore; then
                if [[ $rc == 0 ]]; then status completed; else status failed; fi
            else
                status restore_failed
                return 1
            fi
        }
        trap 'finish' EXIT
        trap 'exit 130' INT TERM HUP
        status scheduled
        if [[ "$action" == worker-web ]]; then sleep 4; fi
        touch "$marker"
        status scanning
        systemctl stop meshpoint
        [[ $(systemctl show meshpoint -p ActiveState --value) == inactive ]] || exit 1
        export AXON_RF_SCAN_EXCLUSIVE=1
        venv/bin/python -m src.cli.axon_rf_scan "$@"
        ;;
    *)
        echo "Usage: $0 start [--frequencies MHz ...] [--presets NAME ...] [--seconds N]" >&2
        exit 2
        ;;
esac
