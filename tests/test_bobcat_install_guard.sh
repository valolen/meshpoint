#!/usr/bin/env bash
# Test only the detection helper, never execute the installer.
set -euo pipefail
cd "$(dirname "$0")/.."
eval "$(sed -n '/^_is_bobcat_board() {$/,/^}$/p' scripts/install.sh)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/dt"
dt="$tmp/dt"
release="$tmp/armbian-release"
printf 'Bobcat 29x\0' > "$dt/model"
_is_bobcat_board "$dt" "$release"
printf 'Generic RK3566\0' > "$dt/model"
printf 'rockchip,rk3566\0bobcat,29x\0' > "$dt/compatible"
_is_bobcat_board "$dt" "$release"
printf 'rockchip,rk3566\0' > "$dt/compatible"
printf 'BOARD=bobcat-29x\n' > "$release"
_is_bobcat_board "$dt" "$release"
printf 'BOARD="bobcat-28x"\n' > "$release"
_is_bobcat_board "$dt" "$release"
printf 'BOARD=generic-rk3566\n' > "$release"
if _is_bobcat_board "$dt" "$release"; then exit 1; fi
if _is_bobcat_board "$tmp/missing" "$tmp/missing-release"; then exit 1; fi
echo 'Bobcat detection tests passed'
