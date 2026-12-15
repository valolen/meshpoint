#!/bin/bash
# Root-only, fixed arguments. Worker runs outside the Meshpoint cgroup.
set -euo pipefail
LIB=/usr/local/lib
STATE=/run/meshpoint-hal-switch.json
[[ $EUID = 0 && $# = 2 ]] || exit 2
action=$1
mode=$2
[[ "$mode" = single || "$mode" = dual ]] || exit 2
if [[ "$action" = launch ]]; then
    exec /usr/bin/systemd-run --unit=meshpoint-hal-switch --collect /bin/bash /opt/meshpoint/scripts/hal_switch.sh worker "$mode"
fi
[[ "$action" = worker ]] || exit 2
exec 8>/run/lock/axon-hal-select.lock
flock -n 8 || exit 1
state() {
    local tmp
    tmp=$(mktemp /run/.meshpoint-hal.XXXXXX)
    printf '{"state":"%s","requested":"%s"}\n' "$1" "$mode" > "$tmp"
    chmod 644 "$tmp"
    mv -Tf "$tmp" "$STATE"
    echo "[hal-switch] requested=$mode state=$1"
}
link_mode() {
    local tmp
    tmp=$(mktemp -d "$LIB/.axon-switch.XXXXXX")
    ln -s "libloragw-$1.so" "$tmp/link"
    mv -Tf "$tmp/link" "$LIB/libloragw.so"
    rmdir "$tmp"
}
health() {
    local expected=$1 before=$2 invocation
    for ((i=0;i<60;i++)); do
        invocation=$(systemctl show meshpoint -p InvocationID --value || true)
        if [[ -n "$invocation" && "$invocation" != "$before" ]] &&
           systemctl is-active --quiet meshpoint &&
           journalctl --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$invocation" |
             grep -F "AXON HAL ready: $expected" >/dev/null; then
            echo "[hal-switch] confirmed $expected in invocation $invocation"
            return 0
        fi
        sleep 2
    done
    echo "[hal-switch] startup confirmation timed out for $expected" >&2
    return 1
}
state switching
case "$(readlink "$LIB/libloragw.so" || true)" in
    libloragw-single.so) previous=single ;;
    libloragw-dual.so) previous=dual ;;
    *) state rejected; exit 1 ;;
esac
for variant in single dual; do
    if ! python3 - "$LIB/libloragw-$variant.so" "$variant" <<'PY'
import ctypes, sys
f = ctypes.CDLL(sys.argv[1]).axon_multisf_syncword
f.argtypes = []
f.restype = ctypes.c_int
raise SystemExit(f() != {"single": 0, "dual": 0x34}[sys.argv[2]])
PY
    then state rejected; exit 1; fi
done
if [[ "$previous" = "$mode" ]]; then state unchanged; exit 0; fi
before=$(systemctl show meshpoint -p InvocationID --value)
rollback() {
    trap - ERR
    local old
    old=$(systemctl show meshpoint -p InvocationID --value || true)
    if link_mode "$previous" && systemctl restart meshpoint && health "$previous" "$old"; then
        state rolled_back
    else
        state rollback_failed
    fi
}
trap 'rollback' ERR
link_mode "$mode"
if systemctl restart meshpoint && health "$mode" "$before"; then
    trap - ERR
    state applied
else
    rollback
fi
