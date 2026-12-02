#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mini_battery.py
#
# Publishes the battery's state on a rev 2027.01 main board, for anything
# that wants to show it or act on it:
#
#   /run/maclock/battery
#     percent=87        from the MAX17048 gauge (0-100)
#     volts=3.98        the battery's voltage, from the gauge
#     charging=1        the charging board's C line is low
#     full=0            the charging board's S line is low
#
# A line is left out when its reading isn't available. Both charging lines
# float with no charger plugged in, so charging=0 and full=0 means unplugged.
# The file is there only while this is running: no file, no reading.
#
# This reads. The gauge's one setting is mini_board.py's business: it is set
# at start-up, and checked here on every pass through mini_board.py's own
# function, because the gauge forgets it if the battery is unplugged and put
# back while the Pi runs from its own USB. Its MODE register (EnSleep) is
# never written by anything.
#
# Only a rev 2027.01 board has a gauge. The installer switches
# mini-battery.service on for that board alone; started on any other, by
# mistake or by hand, this says so and stops.
#
# Not tried on a 2027.01 board yet: none had been built when this was written.
#
# https://wells.ee/projects/macintosh-mini/
# ####################################

import os
import signal
import sys
import time

import mini_board

BATTERY_FILE = os.path.join(mini_board.RUN_DIR, 'battery')

VCELL_REG = 0x02     # 16 bits, 78.125 uV a step
SOC_REG = 0x04       # high byte percent, low byte 1/256 percent
VCELL_STEP_V = 78.125e-6

PERIOD_S = 5.0


def log(msg):
    print(msg, flush=True)


def volts_from(high, low):
    return ((high << 8) | low) * VCELL_STEP_V


def percent_from(high, low):
    """Whole percent, rounded, kept to 0-100 (the gauge can read past 100)."""
    return max(0, min(100, int(high + low / 256 + 0.5)))


def read_gauge(lg, bus):
    """(percent, volts), or None if the gauge doesn't answer."""
    try:
        h = lg.i2c_open(bus, mini_board.GAUGE_ADDR)
    except Exception:
        return None
    try:
        n, v = lg.i2c_read_i2c_block_data(h, VCELL_REG, 2)
        m, s = lg.i2c_read_i2c_block_data(h, SOC_REG, 2)
        if n != 2 or m != 2:
            return None
        return percent_from(s[0], s[1]), volts_from(v[0], v[1])
    except Exception:
        return None
    finally:
        lg.i2c_close(h)


def read_charger(lg, chip):
    """(charging, full) from the input chip, or None. Both lines pull low."""
    try:
        return (lg.gpio_read(chip, mini_board.LINE_CHG_CHARGING) == 0,
                lg.gpio_read(chip, mini_board.LINE_CHG_FULL) == 0)
    except Exception:
        return None


def keep_vreset(lg, bus):
    """Put the gauge's VRESET back if it has gone to its default, which is
    what happens when the battery is unplugged and plugged in again. A gauge
    that doesn't answer is left for the next pass."""
    try:
        if mini_board.set_vreset(lg, bus):
            log("mini-battery: the gauge had lost its setting (was the "
                "battery unplugged?): set again")
            return True
    except Exception:
        pass
    return False


def format_state(gauge, charger):
    lines = []
    if gauge is not None:
        lines += [f'percent={gauge[0]}', f'volts={gauge[1]:.2f}']
    if charger is not None:
        lines += [f'charging={int(charger[0])}', f'full={int(charger[1])}']
    return ''.join(line + '\n' for line in lines)


def publish(text, path=BATTERY_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def clear(path=BATTERY_FILE):
    """Take the file away, so that nothing reads an old level as today's."""
    try:
        os.remove(path)
    except OSError:
        pass


def main():
    clear()     # whatever an earlier run left
    if mini_board.answer() != mini_board.NEW:
        log('mini-battery: no rev 2027.01 board answering, so no battery gauge')
        return 0

    import lgpio
    found = mini_board.find_chip(lgpio)
    if found is None:
        log("mini-battery: the input chip won't open")
        return 1
    chip, bus = found
    for line in (mini_board.LINE_CHG_CHARGING, mini_board.LINE_CHG_FULL):
        lgpio.gpio_claim_input(chip, line)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log(f'mini-battery: gauge on I2C bus {bus}')
    last = None
    try:
        while True:
            keep_vreset(lgpio, bus)
            text = format_state(read_gauge(lgpio, bus),
                                read_charger(lgpio, chip))
            if text != last:
                publish(text)
                last = text
            time.sleep(PERIOD_S)
    finally:
        clear()
        lgpio.gpiochip_close(chip)


if __name__ == '__main__':
    sys.exit(main())
