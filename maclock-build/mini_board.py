#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mini_board.py
#
# Which main board a Macintosh Mini has, and the start-up step for the one
# that needs it.
#
# The owner says which board is fitted: the installer asks, and writes
#   BOARD=<rev>
# to /etc/macintosh-mini.conf, <rev> being what the board's silkscreen says.
# Nothing here tries to work it out from the pins. Two versions of that were
# written and both could be fooled, in ways that left a Mac without a dial or
# shut it down when the dial turned.
#
#   2026.02, 2026.05, 2026.09, 2026.11 (or no line at all)
#       The dial is on GPIO 11 and 10 and the buttons on GPIO 27 and 26.
#       Nothing in this file runs at start-up: the helpers read the line and
#       use those pins, as they always have.
#   2027.01
#       The dial and buttons are on a TCA9554 input chip on the main board,
#       which the Pi reads over a software I2C bus on those same pins: GPIO 10
#       is SDA, GPIO 11 is SCL and GPIO 27 is the chip's INT line. Run as a
#       program at start-up (mini-board.service), this loads maclock-2027.dts,
#       checks that a real chip answers, sets up the battery gauge, and
#       writes the outcome to /run/maclock/board:
#           2027.01          the helpers use the input chip
#           2027.01-no-chip  nothing answered: no dial or buttons this time
#       Either way the helpers never use the Pi's own pins on this board.
#       GPIO 27 is INT here, not the power button: read as one, it would
#       shut the Mac down the first time the dial turned.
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

# The boards, by what their silkscreen says. The first four read the dial
# and buttons on the Pi's own pins.
PIN_BOARDS = ('2026.02', '2026.05', '2026.09', '2026.11')
NEW = '2027.01'
BOARDS = PIN_BOARDS + (NEW,)

OLD = 'pins'                  # answer: the dial and buttons are on the Pi's pins
NO_CHIP = '2027.01-no-chip'   # answer: a 2027.01 board whose chip is silent
PENDING = 'pending'           # no answer yet: the start-up step is still at it

SDA_PIN = 10
SCL_PIN = 11
INT_PIN = 27
LINK_PINS = (SDA_PIN, SCL_PIN, INT_PIN)

OVERLAY = 'maclock-2027'
CHIP_LABEL_END = '-0020'      # the kernel names the chip "<bus>-0020"
# ...and so it would any other chip at that address, so the lines' names,
# which only maclock-2027.dts gives, say that the overlay made it.
CHIP_LINE_NAMES = {0: 'DIAL_B', 1: 'DIAL_A'}
GAUGE_ADDR = 0x36

# The input chip's lines (the rev 2027.01 board's README).
LINE_DIAL_B = 0
LINE_DIAL_A = 1
LINE_SW2 = 2
LINE_SW1 = 3
LINE_CHG_FULL = 4        # S on the charging board: low when the battery is full
LINE_CHG_CHARGING = 5    # C: low while it charges
# P6 and P7 go nowhere, so the chip's own pull-ups hold them high. A chip
# that isn't there reads low on every line (a stuck bus looks like a chip
# that says yes to everything), so these two tell a real one from that.
SPARE_LINES = (6, 7)

# How long the kernel gets to bring up the bus and the chip's driver. This
# runs early in start-up on a slow Pi, with the drivers still to be loaded,
# and nothing tries again until the next start-up, so it is generous.
CHIP_WAIT_S = 10.0
CHIP_POLL_S = 0.1
MAX_GPIOCHIPS = 16

# How long a helper waits for this program's answer on a 2027.01 board.
# Longer than mini-board.service's own time limit, so it is never still
# running when a helper gives up.
ANSWER_WAIT_S = 30.0
ANSWER_POLL_S = 0.05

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
    """BOARD from the installer's settings file: one of BOARDS, or None if
    there is no line or it names no board we know.

    The last BOARD line counts, with any white space taken out. The
    installer (installed_board in setup.sh) reads the file the same way: if
    the two disagreed, a Mac could have helpers on one board's pins and
    services for the other's. Everything else asks here.

    Read as bytes: both helpers call this on every board as they start, and
    a stray byte that isn't text, left by an editor, must not stop them.
    White space is what `tr -d '[:space:]'` takes out in the installer, and
    no more: a non-breaking space is not.
    """
    value = None
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError:
        return None
    for line in data.split(b'\n'):
        if line.startswith(b'BOARD='):
            value = line[len(b'BOARD='):].translate(None, b' \t\r\v\f')
    if value is None:
        return None
    value = value.decode('latin-1')
    return value if value in BOARDS else None


def peek(conf=CONF, path=BOARD_FILE):
    """Where the dial and buttons are, without waiting.

    OLD      the Pi's own pins. Every board but 2027.01, and any Mini whose
             settings name no board. Decided from the settings file alone.
    NEW      the 2027.01 board's input chip.
    NO_CHIP  a 2027.01 board, but no chip to read.
    PENDING  a 2027.01 board whose start-up step hasn't reported yet.
    On a 2027.01 board the answer is never OLD.
    """
    if setting(conf) != NEW:
        return OLD
    try:
        with open(path) as f:
            return NEW if f.read().strip() == NEW else NO_CHIP
    except OSError:
        return PENDING


def answer(conf=CONF, path=BOARD_FILE, wait_s=None, sleep=time.sleep,
           clock=time.monotonic):
    """peek(), waiting for the 2027.01 start-up step if it hasn't reported.
    If it never does, the answer is NO_CHIP: on that board it must never be
    OLD."""
    deadline = clock() + (ANSWER_WAIT_S if wait_s is None else wait_s)
    while True:
        got = peek(conf, path)
        if got != PENDING:
            return got
        if clock() >= deadline:
            return NO_CHIP
        sleep(ANSWER_POLL_S)


def no_chip_reason(path=BOARD_FILE):
    """For the helpers' logs: why a 2027.01 board has no chip to read. Two
    different faults look the same from a helper, and send the owner to
    different places."""
    if os.path.exists(path):
        return ("its input chip didn't answer at start-up (see the "
                "mini-board log; the chip runs from the battery)")
    return ("its start-up step never reported. Is mini-board.service "
            "switched on? (sudo systemctl enable mini-board mini-battery, "
            "then restart)")


def write_board(value, path=BOARD_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(value + '\n')
    os.replace(tmp, path)


def set_pullups(lg):
    """Leave the Pi's pull-ups on for the bus and INT. The interposer has
    resistors of its own and these, far weaker, do no harm beside them; a
    board wired by hand without them needs these. The Pi keeps a pin's pull
    after the pin is let go, so claim, set and release."""
    h = lg.gpiochip_open(0)
    try:
        for pin in LINK_PINS:
            try:
                lg.gpio_claim_input(h, pin, lg.SET_PULL_UP)
                lg.gpio_free(h, pin)
            except Exception as e:
                log(f'mini-board: GPIO {pin}: {e}')
    finally:
        lg.gpiochip_close(h)


def text(value):
    if isinstance(value, bytes):
        value = value.decode('ascii', 'replace')
    return str(value)


def made_by_overlay(lg, h):
    """Whether this gpiochip is the one maclock-2027.dts sets up: labelled
    <bus>-0020, with the overlay's line names. Returns the bus, or None."""
    label = text(lg.gpio_get_chip_info(h)[-1])
    if not label.endswith(CHIP_LABEL_END):
        return None
    for line, want in CHIP_LINE_NAMES.items():
        if text(lg.gpio_get_line_info(h, line)[3]) != want:
            return None
    return int(label[:-len(CHIP_LABEL_END)])


def find_chip(lg):
    """The input chip's gpiochip: (handle, I2C bus number), or None. The
    caller owns the handle."""
    for n in range(MAX_GPIOCHIPS):
        try:
            h = lg.gpiochip_open(n)
        except Exception:
            continue
        try:
            bus = made_by_overlay(lg, h)
            if bus is not None:
                return h, bus
        except Exception:
            pass
        lg.gpiochip_close(h)
    return None


def wait_for_chip(lg, sleep=time.sleep, clock=time.monotonic):
    deadline = clock() + CHIP_WAIT_S
    while True:
        found = find_chip(lg)
        if found is not None or clock() >= deadline:
            return found
        sleep(CHIP_POLL_S)


def answers_like_a_chip(lg, h):
    """True if the two spare lines read high, as a real chip's do. False if
    they read low. None if they can't be read because another program
    already holds them, which only happens once this has passed before."""
    claimed = []
    try:
        try:
            for line in SPARE_LINES:
                lg.gpio_claim_input(h, line)
                claimed.append(line)
        except Exception:
            return None
        try:
            return all(lg.gpio_read(h, line) == 1 for line in SPARE_LINES)
        except Exception:       # the read itself failed: nothing is there
            return False
    finally:
        for line in claimed:
            try:
                lg.gpio_free(h, line)
            except Exception:
                pass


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
    EnSleep bit, are never written. Returns True if it had to be written,
    False if it was already right."""
    h = lg.i2c_open(bus, GAUGE_ADDR)
    try:
        count, data = lg.i2c_read_i2c_block_data(h, VRESET_REG, 2)
        if count != 2:
            raise OSError(f'read {count} bytes of 2')
        new = vreset_bytes(data[0], data[1])
        if new is not None:
            lg.i2c_write_i2c_block_data(h, VRESET_REG, new)
        return new is not None
    finally:
        lg.i2c_close(h)


def set_up(lg, run=subprocess.run, sleep=time.sleep, clock=time.monotonic):
    """The 2027.01 board's start-up step. Returns NEW or NO_CHIP."""
    found = find_chip(lg)       # already loaded, if this ran before
    if found is None:
        set_pullups(lg)
        if not load_overlay(run):
            log(f'mini-board: could not load the {OVERLAY} overlay')
        found = wait_for_chip(lg, sleep, clock)
    if found is None:
        unload_overlay(run)
        log('mini-board: the input chip is not answering. It runs from the '
            'battery: is one connected? If this Mac has a board other than '
            f'rev {NEW}, change BOARD in {CONF}. No dial or buttons until '
            'the next start-up.')
        return NO_CHIP

    h, bus = found
    try:
        real = answers_like_a_chip(lg, h)
    finally:
        lg.gpiochip_close(h)
    if real is False:
        unload_overlay(run)
        log('mini-board: something answers at the input chip\'s address but '
            'it does not read like one. Is this really a rev '
            f'{NEW} board? If not, change BOARD in {CONF}. No dial or '
            'buttons until the next start-up.')
        return NO_CHIP

    try:
        set_vreset(lg, bus)
    except Exception as e:      # the gauge is not what the dial depends on
        log(f'mini-board: could not set up the battery gauge: {e}')
    log(f'mini-board: rev {NEW} main board, input chip on I2C bus {bus}')
    return NEW


def main():
    if setting() != NEW:
        # The installer switches mini-board.service on for that board alone.
        # Switched on elsewhere by mistake, or run by hand, say why there is
        # nothing to do.
        log(f'mini-board: BOARD is not {NEW} in {CONF}: nothing to set up')
        return 0
    result = NO_CHIP
    try:
        import lgpio
        result = set_up(lgpio)
    except Exception as e:
        log(f'mini-board: could not set up the input chip ({e}). '
            'No dial or buttons until the next start-up.')
    try:
        write_board(result)
    except OSError as e:
        log(f'mini-board: could not write {BOARD_FILE}: {e}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
