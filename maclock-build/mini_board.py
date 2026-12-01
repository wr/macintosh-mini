#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mini_board.py
#
# Works out which main board a Macintosh Mini has, once, at start-up.
#
# Up to rev 2026.11 the dial is on GPIO 11 and 10 and the buttons on GPIO 27
# and 26. Rev 2027.01 moves them onto a TCA9554 input chip on the main board,
# which the Pi reads over a software I2C bus on those same pins: GPIO 10 is
# SDA, GPIO 11 is SCL and GPIO 27 is the chip's INT line. The same pins mean
# two different things, so nothing may guess.
#
# The rule: an older Mini is never touched beyond three pin reads, and any
# doubt means "older board".
#
#   1. The 2027.01 interposer has pull-up resistors on all three pins. The
#      older boards have none: nothing on them can drive those pins high. So
#      with the Pi's pull-downs on, all three reading high, every time, means
#      the new interposer. Anything else is an older board, and that is the
#      end of it: no I2C, no driver.
#   2. Only then is the bus loaded (maclock-2027.dts). The kernel's driver
#      asks the chip itself; if it doesn't answer, say so and stop.
#
# The answer goes in /run/maclock/board for brightness_control.py,
# button_handler.py and mini_battery.py, which use the old pins unless it
# says 2027.01.
#
# BOARD in /etc/macintosh-mini.conf overrides step 1:
#   BOARD=auto      (or no line) check as above
#   BOARD=2026.11   an older board; check nothing. The installer writes this
#                   when it updates a Mini set up before 2027.01 existed.
#   BOARD=2027.01   a 2027.01 board wired by hand without the interposer's
#                   three resistors: skip step 1 and leave the Pi's own
#                   pull-ups on.
#
# Not tried on a 2027.01 board yet: none had been built when this was written.
#
# https://wells.ee/projects/macintosh-mini/
# ####################################

import os
import subprocess
import sys
import time

CONF = '/etc/macintosh-mini.conf'
RUN_DIR = '/run/maclock'
BOARD_FILE = os.path.join(RUN_DIR, 'board')

OLD = '2026.11'               # any board before 2027.01
NEW = '2027.01'
NO_CHIP = '2027.01-no-chip'   # the new interposer, but the input chip is silent
SETTINGS = ('auto', OLD, NEW)

SDA_PIN = 10
SCL_PIN = 11
INT_PIN = 27
LINK_PINS = (SDA_PIN, SCL_PIN, INT_PIN)

OVERLAY = 'maclock-2027'
CHIP_LABEL_END = '-0020'      # the kernel names the chip "<bus>-0020"
GAUGE_ADDR = 0x36

# The input chip's lines, from the rev 2027.01 board's README (that board
# is not on main yet).
LINE_DIAL_B = 0
LINE_DIAL_A = 1
LINE_SW2 = 2
LINE_SW1 = 3
LINE_CHG_FULL = 4        # S on the charging board: low when the battery is full
LINE_CHG_CHARGING = 5    # C: low while it charges

# Step 1. A few reads a moment apart, so a dial being turned can't pass.
PULL_SETTLE_S = 0.005
PULL_READS = 5
PULL_READ_GAP_S = 0.002

ANSWER_WAIT_S = 10.0     # how long a helper waits for this check's answer
ANSWER_POLL_S = 0.05

CHIP_WAIT_S = 3.0        # how long the kernel gets to find the chip
CHIP_POLL_S = 0.1
MAX_GPIOCHIPS = 16

# The gauge's VRESET register: the voltage below which it decides the battery
# was taken out and starts its estimate again. Its 3.0 V default sits next to
# the board's 3.08 V cutoff, so a sagging battery near empty would restart it.
# The battery never comes out of a Mini, so the datasheet's 2.5 V applies.
# 7 bits, 40 mV a step, in the top of the high byte; the low bit is kept.
VRESET_REG = 0x18
VRESET_STEPS = 63        # 63 x 40 mV = 2.52 V


def log(msg):
    print(msg, flush=True)


def setting(path=CONF):
    """BOARD from the installer's settings file; 'auto' if absent or odd."""
    try:
        with open(path) as f:
            for line in f:
                if line.startswith('BOARD='):
                    value = line[len('BOARD='):].strip()
                    return value if value in SETTINGS else 'auto'
    except OSError:
        pass
    return 'auto'


def read_board(path=BOARD_FILE):
    """What the check decided. Only an exact '2027.01' means the new board:
    a missing file, an empty one or anything else is an older board."""
    try:
        with open(path) as f:
            value = f.read().strip()
    except OSError:
        return OLD
    return NEW if value == NEW else OLD


def answer(conf=CONF, path=BOARD_FILE, wait_s=None, sleep=time.sleep,
           clock=time.monotonic):
    """For the helpers: which board, waiting a little for the check to
    finish if it hasn't yet. A Mini pinned to the older boards doesn't wait,
    and no answer in time is an older board.

    brightness_control.py starts as early as the check does and must not
    hold the backlight up for it, so it lights the screen and then asks.
    """
    if setting(conf) == OLD:
        return OLD
    deadline = clock() + (ANSWER_WAIT_S if wait_s is None else wait_s)
    while not os.path.exists(path) and clock() < deadline:
        sleep(ANSWER_POLL_S)
    return read_board(path)


def write_board(value, path=BOARD_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(value + '\n')
    os.replace(tmp, path)


def set_pulls(lg, h, pull, quiet=False):
    """Leave the three pins with this pull. The Pi keeps a pin's pull after
    the pin is let go, so claim, set and release."""
    for pin in LINK_PINS:
        try:
            lg.gpio_claim_input(h, pin, pull)
            lg.gpio_free(h, pin)
        except Exception as e:     # a pin someone else holds: leave it be
            if not quiet:
                log(f'mini-board: GPIO {pin}: {e}')


def has_pullups(lg, h, sleep=time.sleep):
    """Step 1: True only if all three pins read high against the Pi's
    pull-downs, every time. False if any read low. None if they could not
    be read at all, which the caller also treats as an older board."""
    claimed = []
    try:
        for pin in LINK_PINS:
            lg.gpio_claim_input(h, pin, lg.SET_PULL_DOWN)
            claimed.append(pin)
        sleep(PULL_SETTLE_S)
        for _ in range(PULL_READS):
            if any(lg.gpio_read(h, pin) != 1 for pin in LINK_PINS):
                return False
            sleep(PULL_READ_GAP_S)
        return True
    except Exception as e:
        log(f'mini-board: could not read GPIO 10, 11 and 27 ({e}); '
            'taking this for a board before rev 2027.01')
        return None
    finally:
        for pin in claimed:
            try:
                lg.gpio_free(h, pin)
            except Exception:
                pass


def chip_label(lg, h):
    info = lg.gpio_get_chip_info(h)
    label = info[-1]
    if isinstance(label, bytes):
        label = label.decode('ascii', 'replace')
    return str(label)


def find_chip(lg):
    """The input chip's gpiochip: (handle, I2C bus number), or None. The
    caller owns the handle."""
    for n in range(MAX_GPIOCHIPS):
        try:
            h = lg.gpiochip_open(n)
        except Exception:
            continue
        try:
            label = chip_label(lg, h)
            if label.endswith(CHIP_LABEL_END):
                return h, int(label[:-len(CHIP_LABEL_END)])
        except Exception:
            pass
        lg.gpiochip_close(h)
    return None


def chip_bus(lg):
    """The I2C bus the input chip is on, or None if it isn't there."""
    found = find_chip(lg)
    if found is None:
        return None
    lg.gpiochip_close(found[0])
    return found[1]


def wait_for_chip(lg, sleep=time.sleep, clock=time.monotonic):
    deadline = clock() + CHIP_WAIT_S
    while True:
        bus = chip_bus(lg)
        if bus is not None or clock() >= deadline:
            return bus
        sleep(CHIP_POLL_S)


def load_overlay(run=subprocess.run):
    return run(['dtoverlay', OVERLAY]).returncode == 0


def unload_overlay(run=subprocess.run):
    return run(['dtoverlay', '-r', OVERLAY]).returncode == 0


def vreset_bytes(high, low):
    """The two bytes to write to VRESET, or None if they are already right."""
    want = (VRESET_STEPS << 1) | (high & 1)
    return None if high == want else [want, low]


def set_vreset(lg, bus):
    """Lower the gauge's VRESET to 2.5 V. Touches nothing else: MODE, and its
    EnSleep bit, are never written."""
    h = lg.i2c_open(bus, GAUGE_ADDR)
    try:
        count, data = lg.i2c_read_i2c_block_data(h, VRESET_REG, 2)
        if count != 2:
            raise OSError(f'read {count} bytes of 2')
        new = vreset_bytes(data[0], data[1])
        if new is not None:
            lg.i2c_write_i2c_block_data(h, VRESET_REG, new)
    finally:
        lg.i2c_close(h)


def decide(lg, choice, run=subprocess.run, sleep=time.sleep,
           clock=time.monotonic):
    """Run the check for this BOARD setting and return what to record."""
    if choice == OLD:
        log('mini-board: BOARD=2026.11 is set, so nothing was checked. '
            'If this Mini now has a rev 2027.01 board, set BOARD=auto in '
            f'{CONF} and restart.')
        return OLD

    # Already set up, if this ran earlier since the Pi started: the kernel
    # holds the three pins then, so they can't be read again.
    bus = chip_bus(lg)
    if bus is None:
        h = lg.gpiochip_open(0)
        try:
            if choice == 'auto':
                found = has_pullups(lg, h, sleep)
                if not found:
                    # Put the pins back as the dial and button expect them.
                    # Unreadable usually means the helpers already hold
                    # them, as on an installer re-run: nothing to put back.
                    set_pulls(lg, h, lg.SET_PULL_UP, quiet=found is None)
                    if found is False:
                        log('mini-board: no pull-ups on GPIO 10, 11 and 27: '
                            'a board before rev 2027.01')
                    return OLD
                set_pulls(lg, h, lg.SET_PULL_NONE)
                log('mini-board: pull-ups on GPIO 10, 11 and 27: '
                    'the rev 2027.01 interposer')
            else:
                # Wired by hand, perhaps without the three resistors.
                set_pulls(lg, h, lg.SET_PULL_UP)
                log('mini-board: BOARD=2027.01 is set; '
                    "leaving the Pi's own pull-ups on")
        finally:
            lg.gpiochip_close(h)

        if not load_overlay(run):
            log(f'mini-board: could not load the {OVERLAY} overlay')
        bus = wait_for_chip(lg, sleep, clock)
    if bus is None:
        unload_overlay(run)
        log('mini-board: rev 2027.01 interposer, but the input chip is not '
            'answering. It runs from the battery: is one connected? '
            'No dial or buttons until it does.')
        return NO_CHIP

    try:
        set_vreset(lg, bus)
    except Exception as e:      # the gauge is not what the dial depends on
        log(f'mini-board: could not set up the battery gauge: {e}')
    log(f'mini-board: rev 2027.01 main board, input chip on I2C bus {bus}')
    return NEW


def main():
    choice = setting()
    result = OLD
    try:
        if choice == OLD:
            result = decide(None, choice)      # pinned: nothing to read
        else:
            import lgpio
            result = decide(lgpio, choice)
    except Exception as e:
        log(f'mini-board: check failed ({e}); using the older pins')
    try:
        write_board(result)
    except OSError as e:
        log(f'mini-board: could not write {BOARD_FILE}: {e}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
