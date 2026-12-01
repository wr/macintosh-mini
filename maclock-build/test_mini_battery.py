#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mini_battery.py: turning the gauge's bytes and the charging
board's two lines into /run/maclock/battery.

Run: python3 -m unittest test_mini_battery
"""

import os
import tempfile
import unittest

import mini_battery as bat
import mini_board as mb


class FakeLg:
    def __init__(self, regs=None, lines=None):
        self.regs = regs          # {reg: [high, low]}, or None for no gauge
        self.lines = lines        # {line: level}, or None for no chip
        self.opened = 0
        self.closed = 0
        self.writes = 0

    def i2c_open(self, bus, addr):
        assert addr == mb.GAUGE_ADDR
        if self.regs is None:
            raise OSError('no answer')
        self.opened += 1
        return 7

    def i2c_close(self, h):
        self.closed += 1

    def i2c_read_i2c_block_data(self, h, reg, count):
        return count, bytearray(self.regs[reg])

    def i2c_write_i2c_block_data(self, *a):
        self.writes += 1

    def gpio_read(self, chip, line):
        if self.lines is None:
            raise OSError('gone')
        return self.lines[line]


class Numbers(unittest.TestCase):

    def test_volts(self):
        # 4.2 V is 53760 steps of 78.125 uV: 0xD200.
        self.assertAlmostEqual(bat.volts_from(0xD2, 0x00), 4.2)
        self.assertAlmostEqual(bat.volts_from(0x9A, 0x00), 3.08, places=2)

    def test_percent_rounds_and_stays_in_range(self):
        self.assertEqual(bat.percent_from(87, 0), 87)
        self.assertEqual(bat.percent_from(87, 127), 87)
        self.assertEqual(bat.percent_from(87, 128), 88)
        self.assertEqual(bat.percent_from(0, 0), 0)
        self.assertEqual(bat.percent_from(103, 40), 100)   # just off the charger


class Reading(unittest.TestCase):

    def test_gauge(self):
        lg = FakeLg(regs={bat.VCELL_REG: [0xC8, 0x00], bat.SOC_REG: [64, 0]})
        percent, volts = bat.read_gauge(lg, 3)
        self.assertEqual(percent, 64)
        self.assertAlmostEqual(volts, 4.0)
        self.assertEqual(lg.opened, lg.closed)
        self.assertEqual(lg.writes, 0, 'the gauge is only ever read here')

    def test_no_gauge(self):
        self.assertIsNone(bat.read_gauge(FakeLg(), 3))

    def test_charger_lines_pull_low(self):
        C, S = mb.LINE_CHG_CHARGING, mb.LINE_CHG_FULL
        for lines, want in (({C: 0, S: 1}, (True, False)),    # charging
                            ({C: 1, S: 0}, (False, True)),    # full
                            ({C: 1, S: 1}, (False, False))):  # unplugged
            self.assertEqual(bat.read_charger(FakeLg(lines=lines), 0), want)

    def test_no_chip(self):
        self.assertIsNone(bat.read_charger(FakeLg(), 0))


class File(unittest.TestCase):

    def test_text(self):
        self.assertEqual(bat.format_state((87, 3.984), (True, False)),
                         'percent=87\nvolts=3.98\ncharging=1\nfull=0\n')

    def test_missing_readings_are_left_out(self):
        self.assertEqual(bat.format_state(None, (False, False)),
                         'charging=0\nfull=0\n')
        self.assertEqual(bat.format_state((5, 3.3), None),
                         'percent=5\nvolts=3.30\n')
        self.assertEqual(bat.format_state(None, None), '')

    def test_cleared_so_an_old_level_is_never_read_as_current(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'maclock', 'battery')
            bat.clear(path)                         # nothing there: no error
            bat.publish('percent=80\ncharging=1\n', path)
            bat.clear(path)
            self.assertFalse(os.path.exists(path))

    def test_cleared_at_start_and_on_the_way_out(self):
        with open(bat.__file__) as f:
            main = f.read().split('def main():', 1)[1]
        self.assertLess(main.index('clear()'), main.index('mini_board.answer()'))
        self.assertIn('finally:\n        clear()', main)

    def test_anyone_may_read_it(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'maclock', 'battery')
            bat.publish('percent=50\n', path)
            with open(path) as f:
                self.assertEqual(f.read(), 'percent=50\n')
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o644)


if __name__ == '__main__':
    unittest.main()
