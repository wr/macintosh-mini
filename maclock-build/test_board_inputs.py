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
import os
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
        self.cancelled = 0
        self.reads = []          # (handle, line)
        self.reads_fail = False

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
        def cancel():
            self.cancelled += 1
        return types.SimpleNamespace(cancel=cancel)

    def gpio_read(self, h, line):
        self.reads.append((h, line))
        if self.reads_fail:
            raise OSError('I2C read failed')
        return self.levels.get((h, line), 1)


def board(answer, chip=True, raises=False):
    """mini_board as the helpers see it, with a made-up answer."""
    def find_chip(lg):
        if raises:
            raise OSError('gpiochip went away')
        return (CHIP, 3) if chip else None
    return types.SimpleNamespace(
        NEW=mb.NEW, NO_CHIP=mb.NO_CHIP, PENDING=mb.PENDING,
        answer=lambda: answer, find_chip=find_chip,
        no_chip_reason=lambda: 'its input chip did not answer',
        LINE_SW1=mb.LINE_SW1, LINE_SW2=mb.LINE_SW2,
        LINE_DIAL_A=mb.LINE_DIAL_A, LINE_DIAL_B=mb.LINE_DIAL_B)


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


PI_BUTTONS = (PI, {bh.BTN1_PIN: 27, bh.BTN2_PIN: 26}, 'up')


class Buttons(unittest.TestCase):

    def test_older_board(self):
        self.assertEqual(bh.open_buttons(FakeLg(), board(mb.OLD)), PI_BUTTONS)

    def test_the_helpers_will_not_run_without_mini_board(self):
        # Without it a helper can't know which board the Mac has. Assuming
        # an older one on a rev 2027.01 Mac would read the input chip's INT
        # line as the power button, so there is no fallback: the import
        # fails and the helper with it.
        here = os.path.dirname(os.path.abspath(__file__))
        for name in ('button_handler.py', 'brightness_control.py'):
            with open(os.path.join(here, name)) as f:
                source = f.read()
            self.assertIn('\nimport mini_board\n', source, name)
            self.assertNotIn('mini_board = None', source, name)

    def test_no_answer_or_an_odd_one_is_the_older_board(self):
        for answer in ('', 'auto', None):
            self.assertEqual(bh.open_buttons(FakeLg(), board(answer)),
                             PI_BUTTONS, answer)

    def test_new_board(self):
        h, lines, pull = bh.open_buttons(FakeLg(), board(mb.NEW))
        self.assertEqual(h, CHIP)
        self.assertEqual(lines, {bh.BTN1_PIN: 3, bh.BTN2_PIN: 2})   # SW1, SW2
        self.assertEqual(pull, 0)       # the chip pulls up, not the Pi

    def test_new_board_never_falls_back_to_the_pi_pins(self):
        # On that board GPIO 27 is the chip's INT line. Read as button 1 it
        # would shut the Mac down when the dial turned. Fail, and let
        # systemd try again.
        for b in (board(mb.NEW, chip=False), board(mb.NEW, raises=True)):
            lg = FakeLg()
            with self.assertRaises((RuntimeError, OSError)):
                bh.open_buttons(lg, b)
            self.assertEqual(lg.claims, [])

    def test_silent_chip_means_no_buttons_at_all(self):
        lg = FakeLg()
        self.assertIsNone(bh.open_buttons(lg, board(mb.NO_CHIP)))
        self.assertEqual(lg.claims, [])


class WhereTheDialIs(unittest.TestCase):

    def test_older_board(self):
        lg = FakeLg()
        dial = bc.open_dial(lg, mb.OLD, board(mb.OLD))
        self.assertIsInstance(dial, bc.PinDial)
        self.assertEqual(lg.claims, [(PI, 11, 'up'), (PI, 10, 'up')])

    def test_no_answer_at_all_is_the_older_board(self):
        self.assertIsInstance(bc.open_dial(FakeLg(), None, board(None)), bc.PinDial)

    def test_older_board_whose_pins_are_taken_fails_as_it_always_did(self):
        # systemd starts the helper again in 2 s; it must not settle for no
        # dial on a board whose dial is on these pins.
        with self.assertRaises(OSError):
            bc.open_dial(FakeLg(pi_pins_busy=True), mb.OLD, board(mb.OLD))

    def test_new_board(self):
        lg = FakeLg()
        dial = bc.open_dial(lg, mb.NEW, board(mb.NEW))
        self.assertIsInstance(dial, bc.ChipDial)
        self.assertEqual(lg.claims, [(CHIP, 1, 0), (CHIP, 0, 0)])   # A, B

    def test_new_board_but_no_chip_waits_for_it_without_the_pi_pins(self):
        lg = FakeLg()
        dial = quiet(bc.open_dial, lg, mb.NEW, board(mb.NEW, chip=False))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertTrue(dial.retry)
        self.assertEqual(lg.claims, [])

    def test_new_board_but_its_lines_wont_open(self):
        lg = FakeLg(chip_claims_fail=True)
        dial = quiet(bc.open_dial, lg, mb.NEW, board(mb.NEW))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertTrue(dial.retry)
        self.assertIn(CHIP, lg.closed)
        self.assertEqual(lg.claims, [])

    def test_the_chip_coming_back_gives_the_dial_back(self):
        lg = FakeLg()
        self.assertIsInstance(
            quiet(bc.open_dial, lg, mb.NEW, board(mb.NEW, chip=False)), bc.NoDial)
        again = bc.open_dial(lg, mb.NEW, board(mb.NEW), quiet=True)
        self.assertIsInstance(again, bc.ChipDial)

    def test_no_answer_yet_means_no_dial_for_now(self):
        # The board's start-up step is still running. The helper must not
        # wait for it: the level socket and the night schedule need its loop.
        lg = FakeLg()
        dial = bc.open_dial(lg, mb.PENDING, board(mb.PENDING))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertTrue(dial.retry)
        self.assertEqual(lg.claims, [])

    def test_silent_chip_means_no_dial_and_no_retry(self):
        lg = FakeLg()
        dial = quiet(bc.open_dial, lg, mb.NO_CHIP, board(mb.NO_CHIP))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertFalse(dial.retry)
        self.assertIsNone(dial.h)
        self.assertFalse(dial.active(0.0))
        self.assertEqual(lg.claims, [])     # the backlight still runs


class PendingAnswer(unittest.TestCase):
    """brightness_control lights the screen before the board's start-up step
    has reported, then keeps asking for its answer."""

    def peek(self, answer):
        self.peeks = 0

        def peek():
            self.peeks += 1
            return answer
        return peek

    def test_an_answer_already_in_is_kept_without_asking(self):
        for board in (mb.OLD, mb.NEW, mb.NO_CHIP):
            got = bc.settled(board, 1000.0, 0.0, peek=self.peek(mb.PENDING))
            self.assertEqual(got, board)
            self.assertEqual(self.peeks, 0)

    def test_still_pending_inside_the_wait(self):
        got = bc.settled(mb.PENDING, 10.0 + mb.ANSWER_WAIT_S - 0.1, 10.0,
                         peek=self.peek(mb.PENDING))
        self.assertEqual(got, mb.PENDING)
        self.assertEqual(self.peeks, 1)

    def test_the_answer_when_it_comes(self):
        for answer in (mb.NEW, mb.NO_CHIP):
            self.assertEqual(bc.settled(mb.PENDING, 12.0, 10.0, peek=self.peek(answer)),
                             answer)
        # However late: an answer beats the wait running out.
        self.assertEqual(bc.settled(mb.PENDING, 500.0, 10.0, peek=self.peek(mb.NEW)), mb.NEW)

    def test_no_chip_once_the_wait_runs_out(self):
        got = bc.settled(mb.PENDING, 10.0 + mb.ANSWER_WAIT_S, 10.0,
                         peek=self.peek(mb.PENDING))
        self.assertEqual(got, mb.NO_CHIP)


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
        self.assertFalse(self.dial.active(bc.DIAL_QUIET_S + 0.02))

    def test_an_edge_starts_it_reading_until_it_is_still(self):
        self.dial.active(9.99)          # the once-a-second read, out of the way
        self.assertFalse(self.dial.active(10.0))
        self.edge()
        self.assertTrue(self.dial.active(10.0))
        self.assertTrue(self.dial.active(10.0 + bc.DIAL_QUIET_S - 0.001))
        self.edge()                     # still turning: the quiet time restarts
        self.assertTrue(self.dial.active(10.04))
        self.assertTrue(self.dial.active(10.04 + bc.DIAL_QUIET_S - 0.001))
        self.assertFalse(self.dial.active(10.04 + bc.DIAL_QUIET_S + 0.001))

    def test_read_once_a_second_even_when_nothing_moved(self):
        # Clears a change the chip reported while it was being read, which
        # would otherwise never be reported again.
        self.assertFalse(self.dial.active(0.5))
        self.assertTrue(self.dial.active(bc.DIAL_KEEPALIVE_S + 0.01))
        self.assertFalse(self.dial.active(bc.DIAL_KEEPALIVE_S + 0.02))
        self.assertTrue(self.dial.active(2 * bc.DIAL_KEEPALIVE_S + 0.02))

    def test_both_contacts_are_watched(self):
        self.assertEqual([(h, line) for h, line, _ in self.lg.callbacks],
                         [(CHIP, mb.LINE_DIAL_A), (CHIP, mb.LINE_DIAL_B)])

    def test_a_read_that_fails_loses_the_dial_and_raises_nothing(self):
        # The chip runs from the battery; unplug it and every read fails.
        # That must not take the backlight's helper down with it.
        self.lg.levels = {(CHIP, mb.LINE_DIAL_A): 1, (CHIP, mb.LINE_DIAL_B): 0}
        self.assertEqual(self.dial.read(), 0b10)
        self.assertFalse(self.dial.lost)
        self.lg.reads_fail = True
        self.assertEqual(self.dial.read(), 0b10)    # the last good reading: no step
        self.assertTrue(self.dial.lost)
        self.assertIn('I2C read failed', str(self.dial.error))

    def test_closing_lets_go_of_everything(self):
        self.dial.close()
        self.assertEqual(self.lg.cancelled, 2)
        self.assertEqual(self.lg.closed, [CHIP])

    def test_the_other_dials_are_never_lost(self):
        self.assertFalse(bc.NoDial().lost)
        self.assertFalse(bc.PinDial(FakeLg(), PI).lost)

    def test_a_dial_that_reads_is_kept(self):
        self.dial.read()
        self.assertIs(bc.without_lost(self.dial), self.dial)
        self.assertEqual(self.lg.closed, [])
        none = bc.NoDial()
        self.assertIs(bc.without_lost(none), none)

    def test_a_lost_dial_is_let_go_and_looked_for_again(self):
        self.lg.reads_fail = True
        self.dial.read()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = bc.without_lost(self.dial)
        self.assertIsInstance(got, bc.NoDial)
        self.assertTrue(got.retry)
        self.assertIsNone(got.h)
        self.assertFalse(got.lost)
        # The chip it was holding, not the stand-in, is what gets closed.
        self.assertEqual(self.lg.closed, [CHIP])
        self.assertEqual(self.lg.cancelled, 2)
        self.assertIn('I2C read failed: no dial for now', out.getvalue())


class LaterTries(unittest.TestCase):
    """Looking again for a chip that wouldn't open or stopped answering."""

    def test_a_chip_that_opens_and_reads_is_the_dial(self):
        lg = FakeLg()
        lg.levels = {(CHIP, mb.LINE_DIAL_A): 0, (CHIP, mb.LINE_DIAL_B): 1}
        dial = bc.try_dial(lg, mb.NEW, board=board(mb.NEW), quiet=True)
        self.assertIsInstance(dial, bc.ChipDial)
        self.assertEqual(dial.h, CHIP)
        self.assertEqual(dial.last, 0b01)       # where main starts counting from
        self.assertEqual(lg.closed, [])

    def test_a_chip_that_opens_but_cannot_be_read_is_not(self):
        lg = FakeLg()
        lg.reads_fail = True
        dial = quiet(bc.try_dial, lg, mb.NEW, board=board(mb.NEW), quiet=True)
        self.assertIsInstance(dial, bc.NoDial)
        self.assertTrue(dial.retry)
        self.assertEqual(lg.closed, [CHIP])     # nothing left held
        self.assertEqual(lg.cancelled, 2)

    def test_no_chip_to_open_is_tried_again_later(self):
        dial = quiet(bc.try_dial, FakeLg(), mb.NEW,
                     board=board(mb.NEW, chip=False), quiet=True)
        self.assertIsInstance(dial, bc.NoDial)
        self.assertTrue(dial.retry)

    def test_no_chip_this_start_up_stops_the_asking(self):
        dial = quiet(bc.try_dial, FakeLg(), mb.NO_CHIP, board=board(mb.NO_CHIP))
        self.assertIsInstance(dial, bc.NoDial)
        self.assertFalse(dial.retry)

    def test_main_uses_both(self):
        with open(bc.__file__) as f:
            loop = f.read().split('def main():', 1)[1]
        self.assertIn('dial = without_lost(dial)', loop)
        self.assertIn('again = try_dial(lgpio, board, quiet=not was_pending)', loop)


class ButtonKeepalive(unittest.TestCase):
    """The input chip reports a change once, until it is read. If one is
    missed, only a read brings the buttons back."""

    def test_reads_the_chip_once_a_period(self):
        lg = FakeLg()
        k = bh.Keepalive(lg, CHIP, mb.LINE_SW1, now=100.0)
        self.assertFalse(k.tick(100.5))
        self.assertEqual(lg.reads, [])
        self.assertTrue(k.tick(100.0 + bh.CHIP_KEEPALIVE_S))
        self.assertFalse(k.tick(100.1 + bh.CHIP_KEEPALIVE_S))
        self.assertTrue(k.tick(100.0 + 2 * bh.CHIP_KEEPALIVE_S))
        self.assertEqual(lg.reads, [(CHIP, mb.LINE_SW1)] * 2)

    def test_a_read_that_fails_is_let_go(self):
        lg = FakeLg()
        lg.reads_fail = True
        k = bh.Keepalive(lg, CHIP, mb.LINE_SW1, now=0.0)
        self.assertTrue(k.tick(bh.CHIP_KEEPALIVE_S))

    def test_only_on_the_input_chip(self):
        with open(bh.__file__) as f:
            self.assertIn('keepalive = (None if pull else', f.read())


if __name__ == "__main__":
    unittest.main()
