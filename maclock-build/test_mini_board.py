#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mini_board.py: which board the owner said the Mac has, and the
rev 2027.01 board's start-up step.

Run: python3 -m unittest test_mini_board
No Pi needed: FakePi stands in for lgpio and the kernel.
"""

import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import mini_board as mb

mb.log = lambda msg: None      # keep the test output quiet

NAMES = ['DIAL_B', 'DIAL_A', 'SW2', 'SW1', 'CHG_FULL', 'CHG_CHARGING', '', '']


class FakePi:
    """lgpio as mini_board uses it, over a made-up Mini.

    chip:    'real' (answers once the overlay is loaded), 'none' (nothing at
             0x20) or 'phantom' (a stuck bus: the driver binds, every line
             reads low).
    foreign: some other expander at 0x20 on bus 1, always there.
    """

    SET_PULL_UP = 'up'

    def __init__(self, chip='real', foreign=False):
        self.chip = chip
        self.foreign = foreign
        self.pull = {}
        self.overlay = False
        self.commands = []
        self.i2c = {}                  # (bus, addr) -> {reg: [bytes]}
        self.i2c_writes = []
        self.claimed = set()
        self.spares_busy = False
        self.now = 0.0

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

    def gpiochip_open(self, n):
        if n == 0:
            return 100
        if n == 1 and self.foreign:
            return 101
        if n == 2 and self.overlay and self.chip in ('real', 'phantom'):
            return 102
        raise OSError('no such gpiochip')

    def gpiochip_close(self, h):
        pass

    def gpio_get_chip_info(self, h):
        return {100: [0, 54, 'gpiochip0', 'pinctrl-bcm2835'],
                101: [0, 8, 'gpiochip1', '1-0020'],
                102: [0, 8, 'gpiochip2', '3-0020']}[h]

    def gpio_get_line_info(self, h, line):
        # As lgpio gives it on a Pi: [status, offset, flags, name, user].
        name = {100: 'GPIO%d' % line, 101: '', 102: NAMES[line % 8]}[h]
        return [0, line, 0, name, '']

    def gpio_claim_input(self, h, line, pull=0):
        if h == 100:
            if self.overlay and line in mb.LINK_PINS:
                raise OSError('GPIO busy')
            self.pull[line] = pull
        elif self.spares_busy:
            raise OSError('GPIO busy')
        self.claimed.add((h, line))

    def gpio_free(self, h, line):
        self.claimed.discard((h, line))

    def gpio_read(self, h, line):
        assert (h, line) in self.claimed, 'read a line that was not claimed'
        return 1 if self.chip == 'real' else 0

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


def set_up(pi):
    return mb.set_up(pi, run=pi.run, sleep=pi.sleep, clock=pi.clock)


GAUGE = {(3, mb.GAUGE_ADDR): {mb.VRESET_REG: [0x96, 0x12]}}   # 3.0 V default


class Setting(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.conf = os.path.join(self.dir.name, 'conf')

    def put(self, text):
        with open(self.conf, 'w') as f:
            f.write(text)

    def test_the_released_boards_and_the_new_one(self):
        self.assertEqual(mb.PIN_BOARDS, ('2026.02', '2026.05', '2026.09', '2026.11'))
        for rev in mb.BOARDS:
            self.put(f'VERSION=1.15.0\nBOARD={rev}\n')
            self.assertEqual(mb.setting(self.conf), rev)

    def test_anything_else_is_no_board(self):
        for text in ('VERSION=1.14.0\n', 'BOARD=\n', 'BOARD=auto\n',
                     'BOARD=2026.06\n', 'BOARD=2026.10\n', 'BOARD=2027\n',
                     'MOTHERBOARD=2027.01\n'):
            self.put(text)
            self.assertIsNone(mb.setting(self.conf), text)

    def test_no_file(self):
        self.assertIsNone(mb.setting(self.conf))

    def test_white_space_is_forgiven(self):
        for text in ('BOARD= 2027.01 \n', 'BOARD=2027.01\r\n', 'BOARD=2027.01'):
            self.put(text)
            self.assertEqual(mb.setting(self.conf), mb.NEW, repr(text))

    def test_only_plain_white_space_is_taken_out(self):
        # What `tr -d '[:space:]'` takes out in the installer, and no more.
        # A non-breaking space, pasted in from a web page, is not: the line
        # then names no board, here and there alike.
        for text in ('BOARD=2027.01\u00a0\n', 'BOARD=\u00a02027.01\n',
                     'BOARD=2027.01\u2003\n'):
            self.put(text)
            self.assertIsNone(mb.setting(self.conf), repr(text))
        self.put('BOARD=\t2027.01\v\f\r\n')
        self.assertEqual(mb.setting(self.conf), mb.NEW)

    def test_a_byte_that_is_not_text_stops_nothing(self):
        # Both helpers read this file as they start, on every board.
        for raw, want in ((b'# caf\xe9\nBOARD=2026.11\n', '2026.11'),
                          (b'BOARD=2027.01\nNOTE=\xff\xfe\n', mb.NEW),
                          (b'BOARD=2027.01\xff\n', None),
                          (b'\xff\xfe\x00', None)):
            with open(self.conf, 'wb') as f:
                f.write(raw)
            self.assertEqual(mb.setting(self.conf), want, raw)

    def test_the_last_line_counts(self):
        # A line appended by hand under the one an install left.
        self.put('BOARD=2026.11\nVERSION=1.15.0\nBOARD=2027.01\n')
        self.assertEqual(mb.setting(self.conf), mb.NEW)
        self.put('BOARD=2027.01\nBOARD=2026.11\n')
        self.assertEqual(mb.setting(self.conf), '2026.11')
        self.put('BOARD=2027.01\nBOARD=nonsense\n')
        self.assertIsNone(mb.setting(self.conf))


class Answer(unittest.TestCase):
    """What the helpers are told."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.conf = os.path.join(self.dir.name, 'conf')
        self.run_file = os.path.join(self.dir.name, 'board')
        self.now = 0.0

    def conf_says(self, text):
        with open(self.conf, 'w') as f:
            f.write(text)

    def ask(self, on_sleep=None):
        def sleep(s):
            self.now += s
            if on_sleep:
                on_sleep()
        return mb.answer(self.conf, self.run_file, sleep=sleep,
                         clock=lambda: self.now)

    def no_waiting(self):
        def sleep(s):
            self.fail('waited')
        return mb.answer(self.conf, self.run_file, sleep=sleep)

    def test_every_other_board_is_the_pi_pins_at_once(self):
        for text in ('BOARD=2026.02\n', 'BOARD=2026.05\n', 'BOARD=2026.09\n',
                     'BOARD=2026.11\n', 'VERSION=1.13.0\n', 'BOARD=auto\n'):
            self.conf_says(text)
            self.assertEqual(self.no_waiting(), mb.OLD, text)

    def test_no_settings_file_is_the_pi_pins(self):
        self.assertEqual(self.no_waiting(), mb.OLD)

    def test_a_stray_answer_cannot_move_an_older_board_off_its_pins(self):
        self.conf_says('BOARD=2026.11\n')
        with open(self.run_file, 'w') as f:
            f.write('2027.01\n')
        self.assertEqual(self.no_waiting(), mb.OLD)

    def test_new_board_with_the_chip_up(self):
        self.conf_says('BOARD=2027.01\n')
        with open(self.run_file, 'w') as f:
            f.write('2027.01\n')
        self.assertEqual(self.no_waiting(), mb.NEW)

    def test_new_board_waits_for_the_start_up_step(self):
        self.conf_says('BOARD=2027.01\n')

        def finish():
            if self.now >= 1.0 and not os.path.exists(self.run_file):
                with open(self.run_file, 'w') as f:
                    f.write('2027.01\n')
        self.assertEqual(self.ask(finish), mb.NEW)
        self.assertLess(self.now, 1.2)

    def test_new_board_is_never_the_pi_pins(self):
        # On that board GPIO 27 is the chip's INT line, not the power button.
        self.conf_says('BOARD=2027.01\n')
        self.assertEqual(self.ask(), mb.NO_CHIP)         # nothing ever reported
        self.assertGreaterEqual(self.now, mb.ANSWER_WAIT_S)
        for text in ('2027.01-no-chip\n', '', 'pins\n', '2026.11\n', 'junk\n'):
            with open(self.run_file, 'w') as f:
                f.write(text)
            self.assertEqual(self.no_waiting(), mb.NO_CHIP, text)

    def test_peek_never_waits(self):
        self.assertEqual(mb.peek(self.conf, self.run_file), mb.OLD)
        self.conf_says('BOARD=2027.01\n')
        self.assertEqual(mb.peek(self.conf, self.run_file), mb.PENDING)
        with open(self.run_file, 'w') as f:
            f.write('2027.01\n')
        self.assertEqual(mb.peek(self.conf, self.run_file), mb.NEW)
        with open(self.run_file, 'w') as f:
            f.write('2027.01-no-chip\n')
        self.assertEqual(mb.peek(self.conf, self.run_file), mb.NO_CHIP)

    def test_answer_is_never_pending(self):
        self.conf_says('BOARD=2027.01\n')
        self.assertEqual(self.ask(), mb.NO_CHIP)

    def test_the_two_ways_of_having_no_chip_are_told_apart(self):
        # The step never ran (its service is switched off) ...
        never = mb.no_chip_reason(self.run_file)
        self.assertIn('never reported', never)
        self.assertIn('mini-board.service', never)
        # ... or it ran and found nothing.
        with open(self.run_file, 'w') as f:
            f.write('2027.01-no-chip\n')
        found_none = mb.no_chip_reason(self.run_file)
        self.assertIn("didn't answer", found_none)
        self.assertNotEqual(never, found_none)

    def test_the_service_has_time_for_the_chip_wait(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               'mini-board.service')) as f:
            limit = [line for line in f if line.startswith('TimeoutStartSec=')]
        # 10 s for the driver, and room for Python and dtoverlay before it
        self.assertGreaterEqual(float(limit[0].split('=')[1]), mb.CHIP_WAIT_S + 10)
        self.assertGreaterEqual(mb.CHIP_WAIT_S, 10)

    def test_helpers_outwait_the_service(self):
        with open(os.path.join(os.path.dirname(__file__), 'mini-board.service')) as f:
            limit = [line for line in f if line.startswith('TimeoutStartSec=')]
        self.assertGreater(mb.ANSWER_WAIT_S, float(limit[0].split('=')[1]))


class StartUp(unittest.TestCase):
    """mini-board.service's work on a rev 2027.01 board."""

    def test_chip_found(self):
        pi = FakePi()
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(set_up(pi), mb.NEW)
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY]])
        for pin in mb.LINK_PINS:       # for a board wired without resistors
            self.assertEqual(pi.pull[pin], 'up')
        self.assertEqual(pi.claimed, set())

    def test_no_chip(self):
        # No battery connected: the chip has no power.
        pi = FakePi(chip='none')
        self.assertEqual(set_up(pi), mb.NO_CHIP)
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY],
                                       ['dtoverlay', '-r', mb.OVERLAY]])
        self.assertGreaterEqual(pi.now, mb.CHIP_WAIT_S)

    def test_a_chip_that_is_not_there_is_refused(self):
        # BOARD=2027.01 on a Mac with another board: a dial contact holds the
        # data line low, every byte looks acknowledged and the driver binds.
        pi = FakePi(chip='phantom')
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(set_up(pi), mb.NO_CHIP)
        self.assertFalse(pi.overlay)
        self.assertEqual(pi.i2c_writes, [])
        self.assertEqual(pi.claimed, set())

    def test_another_chip_at_0x20_is_not_the_input_chip(self):
        pi = FakePi(chip='none', foreign=True)
        self.assertIsNone(mb.find_chip(pi))
        self.assertEqual(set_up(pi), mb.NO_CHIP)

    def test_run_again_after_it_is_loaded(self):
        pi = FakePi()
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        self.assertEqual(set_up(pi), mb.NEW)
        self.assertEqual(set_up(pi), mb.NEW)     # the pins are the kernel's now
        self.assertEqual(pi.commands, [['dtoverlay', mb.OVERLAY]])

    def test_spare_lines_held_by_someone_else_do_not_condemn_the_chip(self):
        pi = FakePi()
        self.assertEqual(set_up(pi), mb.NEW)
        pi.spares_busy = True
        self.assertEqual(set_up(pi), mb.NEW)

    def test_gauge_vreset_lowered_and_nothing_else_written(self):
        pi = FakePi()
        pi.i2c = {k: dict(v) for k, v in GAUGE.items()}
        set_up(pi)
        self.assertEqual(pi.i2c_writes,
                         [((3, mb.GAUGE_ADDR), mb.VRESET_REG, [0x7E, 0x12])])

    def test_gauge_already_set_is_left_alone(self):
        pi = FakePi()
        pi.i2c = {(3, mb.GAUGE_ADDR): {mb.VRESET_REG: [0x7E, 0x12]}}
        set_up(pi)
        self.assertEqual(pi.i2c_writes, [])

    def test_no_gauge_still_gives_a_dial(self):
        self.assertEqual(set_up(FakePi()), mb.NEW)      # nothing at 0x36

    def test_dtoverlay_missing(self):
        pi = FakePi()

        def run(cmd):
            raise OSError('dtoverlay: not found')
        with self.assertRaises(OSError):
            mb.set_up(pi, run=run, sleep=pi.sleep, clock=pi.clock)
        # main() turns that into "no chip", never "the Pi's pins".


class VresetBytes(unittest.TestCase):

    def test_default_becomes_2v52(self):
        self.assertEqual(mb.vreset_bytes(0x96, 0x12), [0x7E, 0x12])
        self.assertAlmostEqual((0x7E >> 1) * 0.040, 2.52)

    def test_keeps_the_low_bit(self):
        self.assertEqual(mb.vreset_bytes(0x97, 0x12), [0x7F, 0x12])

    def test_already_right(self):
        self.assertIsNone(mb.vreset_bytes(0x7E, 0x12))


class Services(unittest.TestCase):
    """On every board but 2027.01 the two new services are switched off, and
    do nothing if switched on by mistake."""

    HERE = os.path.dirname(os.path.abspath(__file__))

    def test_the_services_do_not_read_the_board_line_themselves(self):
        # mini_board.py is the one reader on the Pi. A second one in a unit
        # file, in shell, is one more thing that can disagree with it.
        for name in ('mini-board.service', 'mini-battery.service'):
            with open(os.path.join(self.HERE, name)) as f:
                text = f.read()
            self.assertNotIn('ExecCondition', text, name)
            self.assertNotIn('BOARD=', text, name)
            self.assertIn('ExecStart=/usr/bin/python3 /usr/local/bin/mini_', text, name)

    def test_the_start_up_step_does_nothing_on_another_board(self):
        # Switched on by mistake: no overlay, no answer file, a clean exit.
        for rev in (None,) + mb.PIN_BOARDS:
            said = []
            with mock.patch.object(mb, 'setting', return_value=rev), \
                    mock.patch.object(mb, 'set_up', side_effect=AssertionError('ran')), \
                    mock.patch.object(mb, 'write_board', side_effect=AssertionError('wrote')), \
                    mock.patch.object(mb, 'log', said.append):
                self.assertEqual(mb.main(), 0, rev)
            self.assertIn('nothing to set up', said[0])

    def test_the_battery_helper_stops_on_another_board(self):
        import mini_battery
        said = []
        with mock.patch.object(mini_battery.mini_board, 'answer', return_value=mb.OLD), \
                mock.patch.object(mini_battery, 'clear'), \
                mock.patch.object(mini_battery, 'log', said.append):
            self.assertEqual(mini_battery.main(), 0)     # 0: systemd leaves it stopped
        self.assertIn('no battery gauge', said[0])

    def test_nothing_pulls_them_in(self):
        # On an older board they are switched off; a Wants= elsewhere would
        # start them anyway, and log it on every start-up.
        for name in sorted(os.listdir(self.HERE)):
            if name.endswith('.service'):
                with open(os.path.join(self.HERE, name)) as f:
                    wants = [l for l in f if l.startswith(('Wants=', 'Requires='))]
                for line in wants:
                    self.assertNotIn('mini-board', line, name)
                    self.assertNotIn('mini-battery', line, name)

    def test_start_up_does_not_wait_for_the_board(self):
        with open(os.path.join(os.path.dirname(__file__), 'mini-board.service')) as f:
            before = [line for line in f if line.startswith('Before=')][0]
        self.assertNotIn('sysinit.target', before)

    def test_write_then_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'run', 'board')
            mb.write_board(mb.NEW, path)
            with open(path) as f:
                self.assertEqual(f.read(), '2027.01\n')


if __name__ == '__main__':
    unittest.main()
