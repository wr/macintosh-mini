#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mini_board.py, which decides which main board a Mini has.

Run: python3 -m unittest test_mini_board
No Pi needed: FakePi stands in for lgpio, the pins and the kernel.
"""

import os
import tempfile
import types
import unittest

import mini_board as mb

mb.log = lambda msg: None      # keep the test output quiet


class FakePi:
    """lgpio as mini_board uses it, over a made-up Mini.

    pullups: which of GPIO 10/11/27 have an outside pull-up resistor.
    closed:  pins a dial contact or button is holding to ground; a callable
             is asked on every read, for a dial that is being turned.
    chip:    whether the input chip answers once the overlay is loaded.
    """

    SET_PULL_UP, SET_PULL_DOWN, SET_PULL_NONE = 'up', 'down', 'none'

    def __init__(self, pullups=(), closed=(), chip=True, busy=(), foreign=False):
        self.pullups = set(pullups)
        self.closed = closed
        self.chip = chip
        self.busy = set(busy)          # pins some other program holds
        self.foreign = foreign         # some other expander at 0x20, on bus 1
        self.pull = {}                 # pin -> the pull it was last given
        self.claimed = set()
        self.overlay = False
        self.commands = []
        self.i2c = {}                  # (bus, addr) -> {reg: [bytes]}
        self.i2c_writes = []
        self.reads = 0
        self.now = 0.0

    # --- the kernel -------------------------------------------------------
    def run(self, cmd):
        self.commands.append(cmd)
        if cmd == ['dtoverlay', mb.OVERLAY]:
            self.overlay = True
        elif cmd == ['dtoverlay', '-r', mb.OVERLAY]:
            self.overlay = False
        return types.SimpleNamespace(returncode=0)

    def sleep(self, s):
        self.now += s

    def clock(self):
        return self.now

    # --- gpio -------------------------------------------------------------
    def gpiochip_open(self, n):
        if n == 0:
            return 100
        if n == 1 and self.foreign:
            return 101
        if n == 2 and self.overlay and self.chip:
            return 102
        raise OSError('no such gpiochip')

    def gpiochip_close(self, h):
        pass

    def gpio_get_chip_info(self, h):
        if h == 100:
            return (0, 54, 'gpiochip0', 'pinctrl-bcm2835')
        if h == 101:
            return [0, 8, 'gpiochip1', '1-0020']
        return [0, 8, 'gpiochip2', '3-0020']

    def gpio_get_line_info(self, h, line):
        # As lgpio gives it on a Pi: [status, offset, flags, name, user].
        names = {100: 'GPIO%d' % line, 101: '',
                 102: ['DIAL_B', 'DIAL_A', 'SW2', 'SW1',
                       'CHG_FULL', 'CHG_CHARGING', '', ''][line % 8]}
        return [0, line, 0, names[h], '']

    def gpio_claim_input(self, h, pin, pull=0):
        if pin in self.busy or (self.overlay and pin in mb.LINK_PINS):
            raise OSError('GPIO busy')
        self.claimed.add(pin)
        self.pull[pin] = pull

    def gpio_free(self, h, pin):
        self.claimed.discard(pin)

    def gpio_read(self, h, pin):
        assert pin in self.claimed, 'read a pin that was not claimed'
        self.reads += 1
        closed = self.closed(self.reads) if callable(self.closed) else self.closed
        if pin in closed:
            return 0
        if pin in self.pullups:
            return 1                   # 2.2 k or 10 k beats the Pi's ~50 k
        return 1 if self.pull[pin] == 'up' else 0

    # --- i2c --------------------------------------------------------------
    def i2c_open(self, bus, addr):
        if (bus, addr) not in self.i2c:
            raise OSError('no answer')
        return (bus, addr)

    def i2c_close(self, h):
        pass

    def i2c_read_i2c_block_data(self, h, reg, count):
        return count, bytearray(self.i2c[h][reg][:count])

    def i2c_write_i2c_block_data(self, h, reg, data):
        self.i2c_writes.append((h, reg, list(data)))
        self.i2c[h][reg] = list(data)


def decide(pi, choice='auto'):
    return mb.decide(pi, choice, run=pi.run, sleep=pi.sleep, clock=pi.clock)


NEW_INTERPOSER = (10, 11, 27)
GAUGE = {(3, mb.GAUGE_ADDR): {mb.VRESET_REG: [0x96, 0x12]}}   # 3.0 V default


class OlderBoards(unittest.TestCase):
    """Nothing but reads of two pins, and those pins left as they were."""

    def check_untouched(self, pi):
        self.assertEqual(pi.commands, [], 'ran a command on an older board')
        self.assertFalse(pi.overlay)
        self.assertEqual(pi.i2c_writes, [])
        self.assertEqual(pi.claimed, set(), 'left a pin claimed')
        for pin in mb.PULLUP_PINS:
            self.assertEqual(pi.pull[pin], 'up', f'GPIO {pin} not put back')
        self.assertNotIn(mb.INT_PIN, pi.pull, 'the button pin was touched')

    def test_dial_open(self):
        pi = FakePi()
        self.assertEqual(decide(pi), mb.OLD)
        self.check_untouched(pi)

    def test_dial_resting_closed(self):
        for closed in ((10,), (11,), (10, 11), (27,)):
            pi = FakePi(closed=closed)
            self.assertEqual(decide(pi), mb.OLD, closed)
            self.check_untouched(pi)

    def test_dial_being_turned(self):
        pi = FakePi(closed=lambda n: (10,) if n % 2 else (11,))
        self.assertEqual(decide(pi), mb.OLD)
        self.check_untouched(pi)

    def test_another_chip_at_0x20_is_not_the_input_chip(self):
        # A hand-wired build with some other expander at that address: its
        # gpiochip is labelled like ours but its lines aren't named like ours.
        pi = FakePi(foreign=True)
        pi.i2c = {(1, mb.GAUGE_ADDR): {mb.VRESET_REG: [0x00, 0x00]}}
        self.assertEqual(decide(pi), mb.OLD)
        self.check_untouched(pi)
        self.assertIsNone(mb.find_chip(pi))

    def test_a_pin_in_use_is_an_older_board(self):
        # Seen on a real 2026.11 Mini: the helpers hold the pins when the
        # installer runs again.
        pi = FakePi(pullups=NEW_INTERPOSER, busy=(11,))
        self.assertEqual(decide(pi), mb.OLD)
        self.assertEqual(pi.commands, [])
        self.assertEqual(pi.claimed, set())
        self.assertEqual(pi.pull[10], 'up')     # the one it did get is put back

    def test_unreadable_pins_are_none_not_false(self):
        pi = FakePi(busy=mb.LINK_PINS)
        self.assertIsNone(mb.has_pullups(pi, 100, pi.sleep))
        self.assertIs(mb.has_pullups(FakePi(), 100, lambda s: None), False)
        self.assertIs(mb.has_pullups(FakePi(pullups=NEW_INTERPOSER), 100,
                                     lambda s: None), True)

    def test_pinned_checks_nothing_at_all(self):
        pi = FakePi(pullups=NEW_INTERPOSER)
        self.assertEqual(decide(pi, mb.OLD), mb.OLD)
        self.assertEqual(pi.reads, 0)
        self.assertEqual(pi.pull, {})
        self.assertEqual(pi.commands, [])


class NewBoard(unittest.TestCase):

    def test_found(self):
        pi = FakePi(pullups=NEW_INTERPOSER)
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(decide(pi), mb.NEW)
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY]])
        for pin in mb.LINK_PINS:       # the interposer's resistors do it
            self.assertEqual(pi.pull[pin], 'none')

    def test_one_low_read_is_enough_to_say_no(self):
        # Better a Mini that needs BOARD=2027.01 than an older one with a
        # bus on its dial. Read 7 is GPIO 10 on the fourth pass.
        pi = FakePi(pullups=NEW_INTERPOSER, closed=lambda n: (10,) if n == 7 else ())
        self.assertEqual(decide(pi), mb.OLD)
        self.assertEqual(pi.commands, [])

    def test_int_held_low_is_still_the_new_board(self):
        # The input chip runs from the battery while the Mac is off. Plug the
        # charger in then, or nudge the dial, and it holds INT low until it
        # is read: GPIO 27 reads 0 at the next start-up, pull-up or not.
        pi = FakePi(pullups=NEW_INTERPOSER, closed=(27,))
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(decide(pi), mb.NEW)
        self.assertNotIn(mb.INT_PIN, [p for p in pi.claimed])

    def test_pull_ups_on_the_dial_pins_but_no_chip_is_not_the_older_board(self):
        # Whatever this is, GPIO 27 may be an INT line: no pins, not the
        # older board's.
        pi = FakePi(pullups=(10, 11), chip=False)
        self.assertEqual(decide(pi), mb.NO_CHIP)
        self.assertFalse(pi.overlay)

    def test_trouble_after_the_interposer_is_found_never_says_older(self):
        pi = FakePi(pullups=NEW_INTERPOSER)

        def run(cmd):
            raise OSError('dtoverlay: not found')
        got = mb.decide(pi, 'auto', run=run, sleep=pi.sleep, clock=pi.clock)
        self.assertEqual(got, mb.NO_CHIP)

    def test_chip_silent(self):
        # A Pi on its own USB with no battery: the chips have no power.
        pi = FakePi(pullups=NEW_INTERPOSER, chip=False)
        self.assertEqual(decide(pi), mb.NO_CHIP)
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY],
                                       ['dtoverlay', '-r', mb.OVERLAY]])
        self.assertGreaterEqual(pi.now, mb.CHIP_WAIT_S)

    def test_gauge_vreset_lowered_and_nothing_else_written(self):
        pi = FakePi(pullups=NEW_INTERPOSER)
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        decide(pi)
        self.assertEqual(pi.i2c_writes,
                         [((3, mb.GAUGE_ADDR), mb.VRESET_REG, [0x7E, 0x12])])

    def test_gauge_already_set_is_left_alone(self):
        pi = FakePi(pullups=NEW_INTERPOSER)
        pi.i2c = {(3, mb.GAUGE_ADDR): {mb.VRESET_REG: [0x7E, 0x12]}}
        decide(pi)
        self.assertEqual(pi.i2c_writes, [])

    def test_no_gauge_still_gives_a_dial(self):
        pi = FakePi(pullups=NEW_INTERPOSER)      # nothing at 0x36
        self.assertEqual(decide(pi), mb.NEW)

    def test_run_again_after_the_bus_is_loaded(self):
        pi = FakePi(pullups=NEW_INTERPOSER)
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(decide(pi), mb.NEW)
        self.assertEqual(decide(pi), mb.NEW)     # the pins are the kernel's now
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY]])

    def test_wired_by_hand_without_resistors(self):
        pi = FakePi()                            # no pull-ups anywhere
        self.assertEqual(decide(pi, 'auto'), mb.OLD)
        pi = FakePi()
        self.assertEqual(decide(pi, mb.NEW), mb.NEW)
        for pin in mb.LINK_PINS:                 # the Pi's own stand in
            self.assertEqual(pi.pull[pin], 'up')

    def test_forced_on_a_mini_without_the_chip(self):
        pi = FakePi(chip=False)
        self.assertEqual(decide(pi, mb.NEW), mb.NO_CHIP)
        self.assertFalse(pi.overlay)


class VresetBytes(unittest.TestCase):

    def test_default_becomes_2v52(self):
        self.assertEqual(mb.vreset_bytes(0x96, 0x12), [0x7E, 0x12])
        self.assertAlmostEqual((0x7E >> 1) * 0.040, 2.52)

    def test_keeps_the_low_bit(self):
        self.assertEqual(mb.vreset_bytes(0x97, 0x12), [0x7F, 0x12])

    def test_already_right(self):
        self.assertIsNone(mb.vreset_bytes(0x7E, 0x12))


class Files(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'f')

    def put(self, text):
        with open(self.path, 'w') as f:
            f.write(text)

    def test_setting(self):
        for text, want in (
                ('VERSION=1.14.0\nBOARD=2026.11\n', mb.OLD),
                ('BOARD=2027.01\n', mb.NEW),
                ('BOARD=auto\n', 'auto'),
                ('VERSION=1.14.0\n', 'auto'),
                ('BOARD=\n', 'auto'),
                ('BOARD=2028.05\n', 'auto'),
                ('BOARD= 2027.01 \n', mb.NEW),
                ('MOTHERBOARD=2027.01\n', 'auto')):
            self.put(text)
            self.assertEqual(mb.setting(self.path), want, text)

    def test_setting_without_a_file(self):
        self.assertEqual(mb.setting(self.path), 'auto')

    def test_read_board_only_trusts_an_exact_answer(self):
        self.assertEqual(mb.read_board(self.path), mb.OLD)      # no file
        for text, want in (('2027.01\n', mb.NEW), ('2026.11\n', mb.OLD),
                           ('2027.01-no-chip\n', mb.NO_CHIP), ('', mb.OLD),
                           ('2027.01 or so\n', mb.OLD), ('no-chip\n', mb.OLD)):
            self.put(text)
            self.assertEqual(mb.read_board(self.path), want, text)

    def test_answer_waits_for_the_check_but_not_for_long(self):
        now = [0.0]
        naps = []

        def sleep(s):
            naps.append(s)
            now[0] += s
            if now[0] >= 1.0 and not os.path.exists(self.path):
                self.put('2027.01\n')          # the check finishes
        conf = os.path.join(self.dir.name, 'conf')
        got = mb.answer(conf, self.path, sleep=sleep, clock=lambda: now[0],
                        service=self.dir.name)
        self.assertEqual(got, mb.NEW)
        self.assertLess(now[0], 1.2)

    def test_answer_gives_up_and_says_older_board(self):
        now = [0.0]

        def sleep(s):
            now[0] += s
        conf = os.path.join(self.dir.name, 'conf')
        got = mb.answer(conf, self.path, sleep=sleep, clock=lambda: now[0],
                        service=self.dir.name)
        self.assertEqual(got, mb.OLD)
        self.assertGreaterEqual(now[0], mb.ANSWER_WAIT_S)

    def test_answer_does_not_wait_when_the_check_was_never_installed(self):
        # The helpers set up by hand, without mini-board.service.
        def sleep(s):
            self.fail('waited')
        conf = os.path.join(self.dir.name, 'conf')
        gone = os.path.join(self.dir.name, 'mini-board.service')
        self.assertEqual(mb.answer(conf, self.path, sleep=sleep, service=gone),
                         mb.OLD)
        self.put('2027.01\n')                  # but an answer that is there counts
        self.assertEqual(mb.answer(conf, self.path, sleep=sleep, service=gone),
                         mb.NEW)

    def test_answer_does_not_wait_when_pinned(self):
        conf = os.path.join(self.dir.name, 'conf')
        with open(conf, 'w') as f:
            f.write('VERSION=1.13.0\nBOARD=2026.11\n')
        self.put('2027.01\n')                  # even a stray answer loses

        def sleep(s):
            self.fail('waited')
        self.assertEqual(mb.answer(conf, self.path, sleep=sleep,
                                   service=self.dir.name), mb.OLD)

    def test_write_then_read(self):
        path = os.path.join(self.dir.name, 'run', 'board')
        mb.write_board(mb.NEW, path)
        self.assertEqual(mb.read_board(path), mb.NEW)


if __name__ == '__main__':
    unittest.main()
