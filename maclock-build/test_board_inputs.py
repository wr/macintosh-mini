#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for where button_handler.py and brightness_control.py look for the
buttons and the dial: the Pi's own pins, or the rev 2027.01 board's input
chip, and what they do when the answer is missing or wrong.

Run: python3 -m unittest test_board_inputs
The lgpio module only exists on the Pi, so a fake stands in for it.
"""

import contextlib
import io
import sys
import types
import unittest

sys.modules.setdefault("lgpio", types.ModuleType("lgpio"))

import brightness_control as bc  # noqa: E402
import button_handler as bh  # noqa: E402
import mini_board as mb  # noqa: E402

PI, CHIP = 100, 102      # gpiochip handles


class FakeLg:
    SET_PULL_UP, BOTH_EDGES, FALLING_EDGE = 'up', 'both', 'falling'

    def __init__(self, pi_pins_busy=False, chip_claims_fail=False):
        self.pi_pins_busy = pi_pins_busy
        self.chip_claims_fail = chip_claims_fail
        self.claims = []         # (handle, line, pull)
        self.closed = []
        self.levels = {}         # (handle, line) -> 0 or 1
        self.callbacks = []

    def gpiochip_open(self, n):
        assert n == 0
        return PI

    def gpiochip_close(self, h):
        self.closed.append(h)

    def _claim(self, h, line, pull):
        if h == PI and self.pi_pins_busy:
            raise OSError('GPIO busy')
        if h == CHIP and self.chip_claims_fail:
            raise OSError('no such line')
        self.claims.append((h, line, pull))

    def gpio_claim_input(self, h, line, pull=0):
        self._claim(h, line, pull)

    def gpio_claim_alert(self, h, line, edge, pull=0):
        self._claim(h, line, pull)

    def callback(self, h, line, edge, func):
        self.callbacks.append((h, line, func))
        return types.SimpleNamespace(cancel=lambda: None)

    def gpio_read(self, h, line):
        return self.levels.get((h, line), 1)


def board(answer, chip=True, raises=False):
    """mini_board as the helpers see it, with a made-up answer."""
    def find_chip(lg):
        if raises:
            raise OSError('gpiochip went away')
        return (CHIP, 3) if chip else None
    return types.SimpleNamespace(
        NEW=mb.NEW, answer=lambda: answer, find_chip=find_chip,
        LINE_SW1=mb.LINE_SW1, LINE_SW2=mb.LINE_SW2,
        LINE_DIAL_A=mb.LINE_DIAL_A, LINE_DIAL_B=mb.LINE_DIAL_B)


def quiet(func, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args)


PI_BUTTONS = (PI, {bh.BTN1_PIN: 27, bh.BTN2_PIN: 26}, 'up')


class Buttons(unittest.TestCase):

    def test_older_board(self):
        self.assertEqual(bh.open_buttons(FakeLg(), board(mb.OLD)), PI_BUTTONS)

    def test_no_mini_board_module(self):
        # An older install's button_handler.py, updated on its own.
        self.assertEqual(bh.open_buttons(FakeLg(), None), PI_BUTTONS)

    def test_new_board(self):
        h, lines, pull = bh.open_buttons(FakeLg(), board(mb.NEW))
        self.assertEqual(h, CHIP)
        self.assertEqual(lines, {bh.BTN1_PIN: 3, bh.BTN2_PIN: 2})   # SW1, SW2
        self.assertEqual(pull, 0)       # the chip pulls up, not the Pi

    def test_new_board_but_no_chip_falls_back(self):
        got = quiet(bh.open_buttons, FakeLg(), board(mb.NEW, chip=False))
        self.assertEqual(got, PI_BUTTONS)

    def test_new_board_but_the_lookup_fails_falls_back(self):
        got = quiet(bh.open_buttons, FakeLg(), board(mb.NEW, raises=True))
        self.assertEqual(got, PI_BUTTONS)

    def test_anything_but_an_exact_answer_is_the_older_board(self):
        for answer in (mb.NO_CHIP, '', 'auto'):
            self.assertEqual(bh.open_buttons(FakeLg(), board(answer)),
                             PI_BUTTONS, answer)


class WhereTheDialIs(unittest.TestCase):

    def test_older_board(self):
        lg = FakeLg()
        dial = bc.open_dial(lg, board(mb.OLD))
        self.assertIsInstance(dial, bc.PinDial)
        self.assertEqual(lg.claims, [(PI, 11, 'up'), (PI, 10, 'up')])

    def test_no_mini_board_module(self):
        self.assertIsInstance(bc.open_dial(FakeLg(), None), bc.PinDial)

    def test_new_board(self):
        lg = FakeLg()
        dial = bc.open_dial(lg, board(mb.NEW))
        self.assertIsInstance(dial, bc.ChipDial)
        self.assertEqual(lg.claims, [(CHIP, 1, 0), (CHIP, 0, 0)])   # A, B

    def test_new_board_but_no_chip_falls_back(self):
        dial = quiet(bc.open_dial, FakeLg(), board(mb.NEW, chip=False))
        self.assertIsInstance(dial, bc.PinDial)

    def test_new_board_but_its_lines_wont_open_falls_back(self):
        lg = FakeLg(chip_claims_fail=True)
        dial = quiet(bc.open_dial, lg, board(mb.NEW))
        self.assertIsInstance(dial, bc.PinDial)
        self.assertIn(CHIP, lg.closed)

    def test_nothing_opens_still_gives_a_backlight(self):
        # The new board's bus holds the Pi's pins and the chip is silent.
        lg = FakeLg(pi_pins_busy=True)
        dial = quiet(bc.open_dial, lg, board(mb.NO_CHIP))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertIsNone(dial.h)
        self.assertFalse(dial.active(0.0))
        self.assertIn(PI, lg.closed)


class PinDialReads(unittest.TestCase):

    def test_always_read_and_clk_is_the_high_bit(self):
        lg = FakeLg()
        dial = bc.PinDial(lg, PI)
        self.assertTrue(dial.active(0.0))
        self.assertTrue(dial.active(1e6))
        lg.levels = {(PI, 11): 1, (PI, 10): 0}
        self.assertEqual(dial.read(), 0b10)


class ChipDialReads(unittest.TestCase):

    def setUp(self):
        self.lg = FakeLg()
        self.dial = bc.ChipDial(self.lg, CHIP, mb.LINE_DIAL_A, mb.LINE_DIAL_B,
                                now=0.0)

    def edge(self):
        self.lg.callbacks[0][2](CHIP, mb.LINE_DIAL_A, 0, 0)

    def test_a_is_the_high_bit_like_clk(self):
        self.lg.levels = {(CHIP, mb.LINE_DIAL_A): 1, (CHIP, mb.LINE_DIAL_B): 0}
        self.assertEqual(self.dial.read(), 0b10)

    def test_read_at_first_then_left_alone(self):
        self.assertTrue(self.dial.active(0.01))
        self.assertFalse(self.dial.active(bc.DIAL_QUIET_S + 0.01))
        self.assertFalse(self.dial.active(60.0))

    def test_an_edge_starts_it_reading_until_it_is_still(self):
        self.assertFalse(self.dial.active(10.0))
        self.edge()
        self.assertTrue(self.dial.active(10.0))
        self.assertTrue(self.dial.active(10.0 + bc.DIAL_QUIET_S - 0.001))
        self.edge()                     # still turning: the quiet time restarts
        self.assertTrue(self.dial.active(10.04))
        self.assertTrue(self.dial.active(10.04 + bc.DIAL_QUIET_S - 0.001))
        self.assertFalse(self.dial.active(10.04 + bc.DIAL_QUIET_S + 0.001))

    def test_both_contacts_are_watched(self):
        self.assertEqual([(h, line) for h, line, _ in self.lg.callbacks],
                         [(CHIP, mb.LINE_DIAL_A), (CHIP, mb.LINE_DIAL_B)])


if __name__ == "__main__":
    unittest.main()
