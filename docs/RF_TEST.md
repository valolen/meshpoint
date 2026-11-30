# Bobcat 29X offline RF diagnostic

Run on the transmitter only. Leave the receiving Meshpoint in its normal dual-sync configuration with MESHPOINT_DEBUG_RX=1. Connect antennas, separate nearby radios if needed, and confirm local ERP/duty-cycle compliance (including antenna gain) before transmitting. Low gain is uncalibrated; reference is the existing nominal 12 dBm LUT entry, not a measured Bobcat output. No automatic repeat or sweep. Keep appropriate intervals between manual transmissions.

From /opt/meshpoint:

    venv/bin/python scripts/rf_test.py
    systemctl stop meshpoint
    venv/bin/python scripts/rf_test.py --send --id 1

The first command is a dry run. The third sends one CRC-enabled LongFast diagnostic frame using the standard RF plan and low gain. The receiver should log IF8 SF11 BW250, size 16; the payload is deliberately not a valid Meshtastic message or LoRaWAN frame. Compare timestamps, length and RF metadata; ordinary logs do not prove payload identity.

On the receiver:

    journalctl -u meshpoint -f -n 0 | grep --line-buffered -E 'RX (CRC_BAD |NO_CRC )?if='

If control succeeds, try IF0 then IF1 then IF4, initially with SF11:

    venv/bin/python scripts/rf_test.py --if 0 --sf 11 --id 2 --send

Change one variable per comparable trial where receiver configuration permits. IF6 is blocked for TX because its occupied bandwidth crosses the configured sub-band boundary. IF7 is permitted only with bandwidth inside its sub-band. The optional target-center mode is experimental. The guard checks systemd inactivity and locks out concurrent instances of this tool, but cannot prevent another process or administrator from opening SPI or starting Meshpoint during a test. Do not start Meshpoint until the tool exits. No changes to service files or installed HAL.

Restore the transmitter after tests:

    systemctl start meshpoint

HAL TX completion alone is not evidence of reception. Hardware validation pending.

## Experimental Multi-SF RX preamble

Based on KMX415/meshpoint cc959076. On the receiving Bobcat only, create a systemd drop-in containing `[Service]` and `Environment=MESHPOINT_MULTISF_PREAMBLE=16`, daemon-reload and restart. Check journal for `Multi-SF RX preamble verified: 16 symbols`. Compare with 10 using identical single-shot TX settings. Remove only this experimental drop-in and restart to restore HAL defaults. Public-sync LoRaWAN compatibility remains unverified. No HAL rebuild needed.
