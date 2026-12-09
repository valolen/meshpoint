#!/usr/bin/env bash
# Reset the RAK2287/WM1302 concentrator via GPIO.
#
# Different carrier boards route the SX1302 reset to different pins:
#   GPIO 17 — some RAK Pi HAT revisions
#   GPIO 25 — other RAK Pi HAT revisions
# Both pins are toggled to ensure reset works on any board.
# Asserting reset on an unconnected pin is harmless.
#
# ACTIVE HIGH reset: HIGH = chip held in reset, LOW = chip runs.
#
# Usage:
#   reset_concentrator.sh          Full cycle (assert + release) -- ExecStartPre
#   reset_concentrator.sh --hold   Assert reset and hold -- ExecStopPost

# G285 uses Rockchip GPIOs, not Raspberry Pi numbering.
model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)
if [[ "$model" == "Bobcat 285" ]]; then
    set -e
    export_out() {
        local n=$1
        if [ ! -d "/sys/class/gpio/gpio$n" ]; then
            echo "$n" > /sys/class/gpio/export
            sleep 0.1
        fi
        echo out > "/sys/class/gpio/gpio$n/direction"
    }
    export_out 125
    export_out 122
    echo 0 > /sys/class/gpio/gpio125/value
    echo 0 > /sys/class/gpio/gpio122/value
    if [[ "${1:-}" == "--hold" ]]; then
        exit 0
    fi
    export_out 149
    sleep 1
    echo 1 > /sys/class/gpio/gpio125/value
    echo 1 > /sys/class/gpio/gpio122/value
    sleep 0.2
    echo 1 > /sys/class/gpio/gpio149/value
    sleep 0.1
    echo 0 > /sys/class/gpio/gpio149/value
    sleep 0.1
    echo in > /sys/class/gpio/gpio149/direction
    chown root:dialout /dev/spidev1.0
    chmod 660 /dev/spidev1.0
    echo "Bobcat G285 concentrator powered and reset"
    exit 0
fi

# 29X: preserve the power/reset sequence tested on AXM1 and AXM2.
if [[ "$model" == "Bobcat 29x" ]]; then
    set -e
    for n in 147 149; do
        if [ ! -d "/sys/class/gpio/gpio$n" ]; then
            echo "$n" > /sys/class/gpio/export
            sleep 0.1
        fi
        echo out > "/sys/class/gpio/gpio$n/direction"
    done
    if [[ "${1:-}" == "--hold" ]]; then
        echo 1 > /sys/class/gpio/gpio149/value
        echo 0 > /sys/class/gpio/gpio147/value
        exit 0
    fi
    echo 1 > /sys/class/gpio/gpio147/value
    echo 0 > /sys/class/gpio/gpio149/value
    sleep 0.3
    echo 1 > /sys/class/gpio/gpio149/value
    sleep 0.3
    echo 0 > /sys/class/gpio/gpio149/value
    sleep 1.5
    for spi in /dev/spidev5.0 /dev/spidev5.1; do
        if [[ -c "$spi" ]]; then
            chown root:dialout "$spi"
            chmod 660 "$spi"
        fi
    done
    [[ -c /dev/spidev5.0 ]]
    echo "Bobcat 29X concentrator powered and reset"
    exit 0
fi

RESET_PINS="${RESET_GPIO:-17 25}"
HOLD_MODE=false

for arg in "$@"; do
    case "$arg" in
        --hold) HOLD_MODE=true ;;
    esac
done

if command -v pinctrl &>/dev/null; then
    GPIO_CMD="pinctrl"
    _pin_high() { pinctrl set "$1" op dh; }
    _pin_low()  { pinctrl set "$1" op dl; }
elif command -v gpioset &>/dev/null; then
    GPIO_CMD="gpioset"
    _pin_high() { gpioset gpiochip0 "$1=1"; }
    _pin_low()  { gpioset gpiochip0 "$1=0"; }
else
    echo "WARNING: no GPIO tool found (pinctrl or gpioset)" >&2
    exit 1
fi

for pin in $RESET_PINS; do
    _pin_high "$pin"
done
sleep 0.5

if [ "$HOLD_MODE" = true ]; then
    echo "Concentrator held in reset via ${GPIO_CMD} GPIO [${RESET_PINS}]"
else
    for pin in $RESET_PINS; do
        _pin_low "$pin"
    done
    sleep 0.5
    echo "Concentrator reset via ${GPIO_CMD} GPIO [${RESET_PINS}]"
fi
