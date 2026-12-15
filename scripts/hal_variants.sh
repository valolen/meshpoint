#!/bin/bash
# Provision two variants and migrate the default path without replacing the active inode.
set -euo pipefail
cd "$(dirname "$0")/.."
LIB=/usr/local/lib
mode_of() {
    python3 - "$1" <<'PY'
import ctypes, sys
try:
    f = ctypes.CDLL(sys.argv[1]).axon_multisf_syncword
    f.argtypes = []
    f.restype = ctypes.c_int
    print({0: "single", 0x34: "dual"}.get(f(), "unknown"))
except (OSError, AttributeError):
    print("unknown")
PY
}
link_mode() {
    local tmp
    tmp=$(mktemp -d "$LIB/.axon-link.XXXXXX")
    ln -s "libloragw-$1.so" "$tmp/link"
    mv -Tf "$tmp/link" "$LIB/libloragw.so"
    rmdir "$tmp"
}
[[ $EUID = 0 ]] || exit 1
action=${1:-migrate}
[[ "$action" = migrate || "$action" = provision ]] || exit 2
exec 8>/run/lock/axon-hal-select.lock
flock -x 8
active=$(mode_of "$LIB/libloragw.so")
if [[ "$active" = unknown ]]; then
    if [[ "$action" != provision ]]; then
        echo "[hal] Legacy HAL retained; stage variants manually first."
        exit 0
    fi
    # Fresh installation is the only caller allowed to replace an unknown HAL.
    [[ ${2:-} = fresh ]] || { echo "[hal] Unknown existing HAL retained"; exit 0; }
    active=single
else
    target="$LIB/libloragw-$active.so"
    if ! [[ "$LIB/libloragw.so" -ef "$target" ]]; then
        tmp=$(mktemp "$LIB/.axon-hal.XXXXXX")
        install -m 0755 "$LIB/libloragw.so" "$tmp"
        mv -Tf "$tmp" "$target"
    fi
fi
for mode in single dual; do
    if [[ $(mode_of "$LIB/libloragw-$mode.so") != "$mode" ]]; then
        if [[ "$action" != provision ]]; then
            echo "[hal] Missing $mode variant; active HAL retained."
            exit 0
        fi
        bash scripts/patch_hal.sh "--$mode-sync" --stage-only
        [[ $(mode_of "$LIB/libloragw-$mode.so") = "$mode" ]] || exit 1
    fi
done
link_mode "$active"
echo "[hal] Selected $active; both variants staged."
