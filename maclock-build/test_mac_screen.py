#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mac_screen.py: the reader, the WebSocket and the pages' share of the Mac.

Run: python3 -m unittest test_mac_screen
"""

import os
import struct
import threading
import time
import unittest
import zlib

import mac_screen as ms

W, H, ROW = 8, 6, 32


def picture(*rows_set):
    """A W x H screen, black but for the rows named, each filled with its number."""
    data = bytearray(ROW * H)
    for y in rows_set:
        data[y * ROW:(y + 1) * ROW] = bytes([y + 1]) * ROW
    return bytes(data)


def unpack_page(message):
    """A binary message to a page, as web_screen.js reads it: (bits, flags,
    width, height, row, {row number: pixels})."""
    assert message[0] == 1
    body = zlib.decompress(message[1:])
    bits, flags, w, h, row, n = struct.unpack_from('<BB4H', body, 0)
    runs = [struct.unpack_from('<2H', body, 10 + 4 * i) for i in range(n)]
    at, rows = 10 + 4 * n, {}
    for y, count in runs:
        for i in range(count):
            rows[y + i] = body[at:at + row]
            at += row
    assert at == len(body)
    return bits, flags, w, h, row, rows


class Rows(unittest.TestCase):

    def test_changed_runs(self):
        a = picture()
        self.assertEqual(ms.changed_runs(None, a, ROW, H), [(0, H)])
        self.assertEqual(ms.changed_runs(a, a, ROW, H), [])
        self.assertEqual(ms.changed_runs(a, picture(1, 2, 5), ROW, H), [(1, 2), (5, 1)])
        self.assertEqual(ms.changed_runs(a, picture(0), ROW, H), [(0, 1)])
        self.assertEqual(ms.changed_runs(b'short', a, ROW, H), [(0, H)])    # the screen changed size

    def test_frame_message(self):
        m = ms.frame_message(W, H, ROW, [(1, 2), (5, 1)], picture(1, 2, 5))
        self.assertEqual(m[:1], b'F')
        self.assertEqual(struct.unpack_from('<I', m, 1)[0], len(m) - 5)
        self.assertEqual(struct.unpack_from('<4H', m, 5), (W, H, ROW, 2))
        self.assertEqual(m[-ROW:], bytes([6]) * ROW)


class FakeDisplay:
    def __init__(self):
        self.window = None
        self.size = (W, H)
        self.there = True
        self.screens = [picture()]
        self.did = []
        self.read = []

    def find(self):
        self.window = 1 if self.there else None
        return self.there

    def grab(self):
        """Each whole read sees the next screen in the list, as a display
        that can't say when it's drawn in."""
        if len(self.screens) > 1:
            return ROW, self.screens.pop(0)
        return ROW, self.screens[0]

    def rows(self, y, count):
        self.read.append((y, count))
        return ROW, self.screens[0][y * ROW:(y + count) * ROW]

    def fileno(self):
        return None

    def drew(self):
        return True

    def pointer(self, x, y):
        self.did.append(('m', x, y))

    def button(self, down):
        self.did.append(('b', down))

    def key(self, code, down):
        self.did.append(('k', code, down))


class Reader(unittest.TestCase):

    def run_reader(self, display, lines, reads=3):
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        t = threading.Thread(target=ms.reader_main, args=(display, to_r, from_w), daemon=True)
        t.start()
        os.write(to_w, b'rate 30\n')
        for line in lines:
            os.write(to_w, line.encode() + b'\n')
        time.sleep(reads / 30 + 0.2)
        os.close(to_w)
        t.join(2)
        self.assertFalse(t.is_alive())
        os.close(from_w)
        out = b''
        while True:
            more = os.read(from_r, 65536)
            if not more:
                break
            out += more
        frames = []
        while out:
            self.assertEqual(out[:1], b'F')
            n = struct.unpack_from('<I', out, 1)[0]
            frames.append(out[5:5 + n])
            out = out[5 + n:]
        return frames

    def test_whole_screen_first_then_only_what_changed(self):
        d = FakeDisplay()
        d.screens = [picture(), picture(), picture(2), picture(2)]
        frames = self.run_reader(d, [], reads=6)
        self.assertEqual(struct.unpack_from('<4H', frames[0], 0), (W, H, ROW, 1))
        self.assertEqual(struct.unpack_from('<2H', frames[0], 8), (0, H))
        self.assertEqual(len(frames), 2)
        self.assertEqual(struct.unpack_from('<2H', frames[1], 8), (2, 1))

    def test_mouse_and_keys_go_to_the_display(self):
        d = FakeDisplay()
        self.run_reader(d, ['m 3 4', 'b 1', 'b 0', 'k 38 1', 'k 38 0', 'nonsense', 'm x y', 'k'])
        self.assertEqual(d.did, [('m', 3, 4), ('b', True), ('b', False), ('k', 38, True), ('k', 38, False)])

    def test_full_sends_everything_again(self):
        d = FakeDisplay()
        frames = self.run_reader(d, [], reads=3)
        self.assertEqual(len(frames), 1)
        d2 = FakeDisplay()
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        t = threading.Thread(target=ms.reader_main, args=(d2, to_r, from_w), daemon=True)
        t.start()
        os.write(to_w, b'rate 30\n')
        time.sleep(0.2)
        os.write(to_w, b'full\n')
        time.sleep(0.2)
        os.close(to_w)
        t.join(2)
        os.close(from_w)
        out = os.read(from_r, 65536)
        self.assertEqual(out.count(b'F' + struct.pack('<I', 8 + 4 + ROW * H)), 2)

    def test_no_window_is_waited_for(self):
        d = FakeDisplay()
        d.there = False
        self.assertEqual(self.run_reader(d, []), [])


class Looking(unittest.TestCase):
    """Reading: the rows round the pointer, and the whole read."""

    H = 64

    def tall(self, *rows_set):
        data = bytearray(ROW * self.H)
        for y in rows_set:
            data[y * ROW:(y + 1) * ROW] = bytes([y % 250 + 1]) * ROW
        return bytes(data)

    def setUp(self):
        self.d = FakeDisplay()
        self.d.size = (W, self.H)
        self.d.screens = [self.tall()]
        self.d.grab = lambda: (ROW, self.d.screens[0])
        self.r = ms.Reading(self.d)
        self.assertEqual(self.r.everything(), [(0, self.H)])
        self.d.read.clear()

    def test_merge_runs(self):
        self.assertEqual(ms.merge_runs([(10, 2), (0, 3), (3, 1), (11, 5), (30, 1)]), [(0, 4), (10, 6), (30, 1)])

    def test_without_a_pointer_theres_nothing_to_read_round(self):
        self.assertEqual(self.r.near_pointer(), [])
        self.assertEqual(self.d.read, [])

    def test_the_rows_round_the_pointer(self):
        self.d.screens = [self.tall(42, 10)]
        self.r.pointer = (3, 40)
        self.assertEqual(self.r.near_pointer(), [(42, 1)])      # row 10 is out of its reach
        self.assertEqual(self.d.read, [(40 - ms.POINTER_ABOVE, ms.POINTER_ABOVE + ms.POINTER_BELOW)])
        self.assertEqual(bytes(self.r.frame), self.tall(42))    # so the frame doesn't have it yet

    def test_where_the_pointer_was_is_read_once_more(self):
        self.d.screens = [self.tall(42)]
        self.r.pointer = (3, 40)
        self.r.near_pointer()
        self.d.screens = [self.tall()]      # the old pointer rubbed out
        self.r.pointer = (3, 4)
        self.d.read.clear()
        self.assertEqual(self.r.near_pointer(), [(42, 1)])
        self.assertEqual(self.d.read, [(0, 4 + ms.POINTER_BELOW), (32, 32)])
        self.d.read.clear()
        self.r.near_pointer()
        self.assertEqual(self.d.read, [(0, 4 + ms.POINTER_BELOW)])

    def test_the_whole_read_finds_the_rest(self):
        self.d.screens = [self.tall(60)]
        self.r.pointer = (3, 4)
        self.assertEqual(self.r.near_pointer(), [])
        self.assertEqual(self.r.everything(), [(60, 1)])

    def test_a_window_that_has_gone(self):
        self.d.rows = lambda y, count: None
        self.r.pointer = (3, 4)
        self.assertIsNone(self.r.near_pointer())


def window_of(mac, kind):
    """The window's pixels (blue, green, red, one to skip) for a Mac screen
    kept as `kind`."""
    out = bytearray()
    step = 2 if kind == b'G' else 4
    for i in range(0, len(mac), step):
        if kind == b'G':
            v = mac[i] << 8 | mac[i + 1]
            r, g, b = (v >> 10 & 31) << 3, (v >> 5 & 31) << 3, (v & 31) << 3
        else:
            r, g, b = mac[i + 1], mac[i + 2], mac[i + 3]
        out += bytes((b, g, r, 0))
    return bytes(out)


class FromMemory(unittest.TestCase):
    """The Mac's screen read where the emulator keeps it."""

    MW, MH = 64, 16

    def mac_screen(self, kind, seed=1):
        import random
        rnd = random.Random(seed)
        if kind == b'G':
            return bytes(b for _ in range(self.MW * self.MH) for b in (rnd.randrange(128), rnd.randrange(256)))
        # the first byte of each is spare, and Mac OS leaves anything in it
        return bytes(b for _ in range(self.MW * self.MH) for b in (rnd.choice((0, 255)), rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))

    def emulator(self, kind, at=0x3000, spare=4096, name='BasiliskII'):
        """A made-up /proc with one emulator whose memory holds a Mac screen."""
        import tempfile
        self.mac = self.mac_screen(kind)
        proc = tempfile.mkdtemp()
        os.mkdir(f'{proc}/42')
        os.mkdir(f'{proc}/self-test')       # not a number: not a program
        with open(f'{proc}/42/comm', 'w') as f:
            f.write(name + '\n')
        size = len(self.mac) + spare
        with open(f'{proc}/42/maps', 'w') as f:
            f.write(f'00001000-{at + 4096:08x} r--p 00000000 00:00 0\n'           # listed as one with what's before it
                    f'{at + 4096:08x}-{at + size:08x} rw-p 00000000 00:00 0\n'
                    f'00900000-00a00000 rw-p 00000000 00:00 0          [heap]\n'
                    f'00b00000-00c00000 r-xp 00000000 b3:02 77         /usr/bin/BasiliskII\n')
        with open(f'{proc}/42/mem', 'wb') as f:
            f.seek(at)                      # the screen starts where its block does
            f.write(self.mac)
            f.truncate(at + size)
        d = FakeDisplay()
        d.size = (self.MW, self.MH)
        row = self.MW * 4
        d.grab = lambda: (row, window_of(self.mac, kind))
        d.rows = lambda y, count: (row, window_of(self.mac, kind)[y * row:(y + count) * row])
        return proc, d, at

    def test_pixels_as_the_mac_keeps_them(self):
        self.assertEqual(ms.mac_pixels(b'G', bytes((0, 0, 255, 0, 255, 255, 255, 0))), b'\x7c\x00\x7f\xff')
        self.assertEqual(ms.mac_pixels(b'H', bytes((1, 2, 3, 9))), bytes((0, 3, 2, 1)))

    def test_blocks(self):
        text = ('1000-2000 r--p 0 00:00 0\n2000-5000 rw-p 0 00:00 0\n6000-7000 ---p 0 00:00 0\n'
                '7000-8000 rw-p 0 00:00 0 [heap]\n9000-a000 rw-p 0 00:00 0\n')
        self.assertEqual(ms.anonymous_blocks(text), [(0x1000, 0x4000, [0x1000, 0x2000]), (0x9000, 0x1000, [0x9000])])

    def test_found_at_thousands_and_at_millions(self):
        real = ms.STRETCH
        ms.STRETCH = 16
        self.addCleanup(setattr, ms, 'STRETCH', real)
        for kind, row in ((b'G', self.MW * 2), (b'H', self.MW * 4)):
            proc, d, address = self.emulator(kind)
            m = ms.find_mac_memory(d, proc=proc)
            self.assertIsNotNone(m, kind)
            self.assertEqual((m.address, m.row, m.kind), (address, row, kind))
            self.assertEqual(m.read(0, self.MH), self.mac)
            self.assertEqual(m.read(3, 2), self.mac[3 * row:5 * row])
            m.close()

    def test_not_found(self):
        real = ms.STRETCH
        ms.STRETCH = 16
        self.addCleanup(setattr, ms, 'STRETCH', real)
        proc, d, _ = self.emulator(b'G')
        d.grab = lambda: (self.MW * 4, bytes(self.MW * self.MH * 4))       # a black window: nothing to go by
        self.assertIsNone(ms.find_mac_memory(d, proc=proc))
        proc, d, _ = self.emulator(b'G')
        other = window_of(self.mac_screen(b'G', seed=2), b'G')             # the window shows something else
        d.grab = lambda: (self.MW * 4, other)
        self.assertIsNone(ms.find_mac_memory(d, proc=proc))
        proc, d, _ = self.emulator(b'G', name='bash')                      # no emulator running
        self.assertIsNone(ms.find_mac_memory(d, proc=proc))
        self.assertIsNone(ms.find_mac_memory(d, proc='/nonexistent'))

    def reading(self, kind=b'G'):
        real = ms.STRETCH
        ms.STRETCH = 16
        self.addCleanup(setattr, ms, 'STRETCH', real)
        proc, d, address = self.emulator(kind)
        r = ms.Reading(d)
        r.attach(ms.find_mac_memory(d, proc=proc))
        return proc, d, r, address

    def test_the_screen_comes_from_memory_once_its_found(self):
        proc, d, r, address = self.reading()
        d.grab = lambda: self.fail('the window was read')
        self.assertEqual(r.everything(), [(0, self.MH)])
        self.assertEqual((r.kind, r.row, bytes(r.frame)), (b'G', self.MW * 2, self.mac))
        with open(f'{proc}/42/mem', 'r+b') as f:        # the Mac draws on row 5
            f.seek(address + 5 * self.MW * 2)
            f.write(b'\x12\x34' * self.MW)
        self.assertEqual(r.everything(), [(5, 1)])
        self.assertEqual(r.everything(), [])

    def test_memory_that_goes_falls_back_to_the_window(self):
        proc, d, r, _ = self.reading()
        r.everything()
        os.truncate(f'{proc}/42/mem', 16)
        self.assertEqual(r.everything(), [(0, self.MH)])        # the whole window, in its own pixels
        self.assertEqual((r.kind, r.row), (b'F', self.MW * 4))
        self.assertIsNone(r.memory)

    def test_checked_against_the_window(self):
        proc, d, r, address = self.reading()
        self.assertTrue(r.memory_still_right())
        with open(f'{proc}/42/mem', 'r+b') as f:        # the emulator put its screen somewhere else
            f.seek(address)
            f.write(bytes(len(self.mac)))
        self.assertEqual([r.memory_still_right() for _ in range(3)], [True, True, False])


class ColoursChanged(FromMemory):
    """Mac OS set to another number of colours keeps its screen in memory
    another way: what the old way reads there is nonsense."""

    def test_nothing_is_sent_until_the_screen_is_found_again(self):
        real = ms.STRETCH
        ms.STRETCH = 16
        self.addCleanup(setattr, ms, 'STRETCH', real)
        proc, d, at = self.emulator(b'G')
        with open(f'{proc}/42/maps', 'w') as f:     # the screen begins a piece of memory, as on a Pi
            f.write(f'{at:08x}-{at + len(self.mac) + 4096:08x} rw-p 00000000 00:00 0\n')
        now = [b'G', self.mac]
        row = self.MW * 4
        d.grab = lambda: (row, window_of(now[1], now[0]))
        d.rows = lambda y, count: (row, window_of(now[1], now[0])[y * row:(y + count) * row])
        told_r, told_w = os.pipe()
        os.set_blocking(told_r, False)
        d.fileno = lambda: told_r

        def drew():
            try:
                return bool(os.read(told_r, 64))
            except BlockingIOError:
                return False
        d.drew = drew
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        t = threading.Thread(target=ms.reader_main, args=(d, to_r, from_w), daemon=True, kwargs={
            'find': lambda display, thorough=True: ms.find_mac_memory(display, proc=proc, thorough=False)})
        t.start()
        os.write(to_w, b'rate 30\n')
        time.sleep(0.4)
        millions = self.mac_screen(b'H', seed=5)
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(millions)
        now[:] = [b'H', millions]
        os.write(told_w, b'x')
        time.sleep(0.5)
        # And back to fewer: only the first rows of what was the screen are drawn in
        thousands = self.mac_screen(b'G', seed=7)
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(thousands)
        now[:] = [b'G', thousands]
        os.write(told_w, b'x')
        time.sleep(0.5)
        os.close(to_w)
        t.join(2)
        os.close(from_w)
        out = os.read(from_r, 1 << 20)
        got = []
        while out:
            n = struct.unpack_from('<I', out, 1)[0]
            got.append((out[:1], out[5:5 + n]))
            out = out[5 + n:]
        self.assertEqual([kind for kind, _ in got], [b'G', b'H', b'G'])     # and no nonsense between
        self.assertEqual(got[1][1][8 + 4:], millions)
        self.assertEqual(got[2][1][8 + 4:], thousands)

    def test_old_rows_left_below_a_smaller_screen_arent_the_screen(self):
        # At millions, then thousands: the lower half of the old screen is still in memory
        # and still looks like the window. The window says thousands, the one that takes less
        proc, d, r, address = self.reading(b'H')
        millions = self.mac
        thousands = bytes(b for i in range(0, len(millions), 4)
                          for b in ((millions[i + 1] >> 3 << 10 | millions[i + 2] >> 3 << 5 | millions[i + 3] >> 3) >> 8,
                                    (millions[i + 2] >> 3 << 5 | millions[i + 3] >> 3) & 255))
        row = self.MW * 4
        d.rows = lambda y, count: (row, window_of(thousands, b'G')[y * row:(y + count) * row])
        self.assertIsNone(r.kept_another_way())          # nothing has changed in memory yet
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(address)
            f.write(thousands)
        self.assertEqual(r.kept_another_way(), b'G')
        r.switch(b'G')
        self.assertEqual((r.kind, r.memory.row, r.memory.address), (b'G', self.MW * 2, address))
        self.assertEqual(r.everything(), [(0, self.MH)])
        self.assertEqual(bytes(r.frame), thousands)
        self.assertIsNone(r.kept_another_way())

    def test_a_plain_screen_says_nothing(self):
        proc, d, r, address = self.reading(b'G')
        d.rows = lambda y, count: (self.MW * 4, bytes(self.MW * 4 * count))
        self.assertIsNone(r.kind_now())


class PaletteColours(FromMemory):
    """256 colours down to black and white: the screen is numbers in a
    palette, learnt by setting memory beside the window."""

    def palette(self, bits):
        import random
        rnd = random.Random(bits)
        colours = [(255, 255, 255)] + [(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
                                       for _ in range((1 << bits) - 2)] + [(0, 0, 0)]
        return colours

    def numbers(self, bits, seed=3):
        import random
        rnd = random.Random(seed)
        return [rnd.randrange(1 << bits) for _ in range(self.MW * self.MH)]

    def packed(self, numbers, bits):
        out = bytearray()
        per = 8 // bits
        for i in range(0, len(numbers), per):
            b = 0
            for n in numbers[i:i + per]:
                b = b << bits | n
            out.append(b)
        return bytes(out)

    def window(self, numbers, colours):
        return b''.join(bytes((colours[n][2], colours[n][1], colours[n][0], 0)) for n in numbers)

    def machine(self, bits):
        import tempfile
        real = ms.STRETCH
        ms.STRETCH = 16
        self.addCleanup(setattr, ms, 'STRETCH', real)
        self.colours = self.palette(bits)
        self.nums = self.numbers(bits)
        self.mac = self.packed(self.nums, bits)
        proc = tempfile.mkdtemp()
        os.mkdir(f'{proc}/42')
        with open(f'{proc}/42/comm', 'w') as f:
            f.write('BasiliskII\n')
        at = 0x3000
        with open(f'{proc}/42/maps', 'w') as f:
            f.write(f'00001000-{at + 4096:08x} rw-p 00000000 00:00 0\n{at + 4096:08x}-{at + 8192:08x} r--p 00000000 00:00 0\n')
        with open(f'{proc}/42/mem', 'wb') as f:
            f.seek(at)
            f.write(self.mac)
            f.truncate(at + 8192)
        d = FakeDisplay()
        d.size = (self.MW, self.MH)
        row = self.MW * 4
        d.grab = lambda: (row, self.window(self.nums, self.colours))
        d.rows = lambda y, count: (row, self.window(self.nums, self.colours)[y * row:(y + count) * row])
        return proc, d, at

    def test_pixel_numbers(self):
        self.assertEqual(ms.pixel_numbers(b'\xa5', 1), [b'\x01', b'\x00', b'\x01', b'\x00', b'\x00', b'\x01', b'\x00', b'\x01'])
        self.assertEqual(ms.pixel_numbers(b'\x1b\xe4', 2), [b'\x00\x03', b'\x01\x02', b'\x02\x01', b'\x03\x00'])
        self.assertEqual(ms.pixel_numbers(b'\x4f', 4), [b'\x04', b'\x0f'])
        self.assertEqual(ms.pixel_numbers(b'\x4f', 8), [b'\x4f'])

    def test_found_and_its_palette_learnt_at_every_depth(self):
        for bits in (8, 4, 2, 1):
            proc, d, at = self.machine(bits)
            m = ms.find_mac_memory(d, proc=proc)
            self.assertIsNotNone(m, bits)
            self.assertEqual((m.address, m.kind, m.bits, m.row), (at, str(bits).encode(), bits, self.MW * bits // 8))
            for n in set(self.nums):
                self.assertEqual(tuple(m.palette[n * 3:n * 3 + 3]), self.colours[n], (bits, n))
            self.assertEqual(m.known, set(self.nums))
            m.close()

    def test_found_with_a_ramp_of_colours_on_the_screen(self):
        # Many of its numbers look alike, and the window's colours are a shade out
        proc, d, at = self.machine(8)
        base = [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255), (128, 128, 128)]
        self.colours = [tuple(min(250, c + n // 8) for c in base[n % 8]) for n in range(256)]
        self.mac = self.packed(self.nums, 8)
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(self.mac)
        row = self.MW * 4
        shade = lambda: bytes(min(255, c + (i // 4) % 3) for i, c in enumerate(self.window(self.nums, self.colours)))
        d.grab = lambda: (row, shade())
        m = ms.find_mac_memory(d, proc=proc)
        self.assertEqual((m.kind, m.address), (b'8', at))

    def test_black_and_white_desktop_pattern(self):
        """Every other pixel black: the same byte all along a row, which is
        still a screen."""
        proc, d, at = self.machine(1)
        self.nums = [(x + y) % 2 for y in range(self.MH) for x in range(self.MW)]
        for y in (3, 8, 12):       # and a few rows with something else on them, as any screen has
            self.nums[y * self.MW + 5:y * self.MW + 20] = [1] * 15
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(self.packed(self.nums, 1))
        m = ms.find_mac_memory(d, proc=proc)
        self.assertIsNotNone(m)
        self.assertEqual((m.kind, m.address), (b'1', at))
        m.close()

    def test_black_and_white(self):
        proc, d, _ = self.machine(1)
        m = ms.find_mac_memory(d, proc=proc)
        self.assertEqual(bytes(m.palette[:6]), b'\xff\xff\xff\x00\x00\x00')      # 0 is white, 1 is black
        m.close()

    def reading_at(self, bits):
        proc, d, at = self.machine(bits)
        r = ms.Reading(d)
        r.attach(ms.find_mac_memory(d, proc=proc))
        return proc, d, r, at

    def test_reading_tells_the_pages_the_palette(self):
        proc, d, r, at = self.reading_at(4)
        self.assertTrue(r.palette_news)
        self.assertEqual(r.everything(), [(0, self.MH)])
        self.assertEqual((r.kind, r.row), (b'4', self.MW // 2))

    def test_a_number_not_met_before_sends_it_to_the_window(self):
        proc, d, r, at = self.reading_at(8)
        self.nums = [n if n != 7 else 8 for n in self.nums]     # the screen without number 7, for now
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(self.packed(self.nums, 8))
        r.attach(ms.find_mac_memory(d, proc=proc))
        r.everything()
        self.assertNotIn(7, r.memory.known)
        r.palette_news = False
        self.nums[5 * self.MW + 3] = 7                           # Mac OS draws with it
        with open(f'{proc}/42/mem', 'r+b') as f:
            f.seek(at)
            f.write(self.packed(self.nums, 8))
        self.assertEqual(r.everything(), [(0, self.MH)])         # the whole screen again, with the palette
        self.assertTrue(r.palette_news)
        self.assertEqual(tuple(r.memory.palette[21:24]), self.colours[7])

    def test_a_palette_that_changes_is_learnt_again_at_the_check(self):
        proc, d, r, at = self.reading_at(2)
        r.everything()
        self.assertTrue(r.memory_still_right())
        r.palette_news = False
        self.colours[1] = (9, 99, 199)                           # Mac OS changes a colour
        self.assertTrue(r.memory_still_right())                  # one strike, and it looks again
        self.assertTrue(r.palette_news)
        self.assertEqual(tuple(r.memory.palette[3:6]), (9, 99, 199))
        self.assertTrue(r.memory_still_right())
        self.assertEqual(r.strikes, 0)

    def test_a_colour_changed_anywhere_on_the_screen_is_noticed(self):
        # A program sets a colour of its own, where the rows that are checked don't show it
        proc, d, r, at = self.reading_at(8)
        r.everything()
        r.palette_news = False
        self.assertIsNone(r.palette_check())
        self.colours[self.nums[0]] = (9, 99, 199)
        self.assertEqual(r.palette_check(), 'unsure')            # once isn't enough: the window may be behind
        self.assertFalse(r.palette_news)
        self.assertEqual(r.palette_check(), 'changed')
        n = self.nums[0]
        self.assertEqual(tuple(r.memory.palette[n * 3:n * 3 + 3]), (9, 99, 199))
        self.assertTrue(r.palette_news)
        self.assertEqual(r.everything(), [(0, self.MH)])         # all of it again, in the new colours
        self.assertIsNone(r.palette_check())

    def test_a_window_a_moment_behind_changes_no_colour(self):
        proc, d, r, at = self.reading_at(4)
        r.everything()
        r.palette_news = False
        was = bytes(r.memory.palette)
        real = self.colours[self.nums[0]]
        self.colours[self.nums[0]] = (9, 99, 199)                # for one look only
        self.assertEqual(r.palette_check(), 'unsure')
        self.colours[self.nums[0]] = real
        self.assertIsNone(r.palette_check())
        self.assertEqual((bytes(r.memory.palette), r.palette_news), (was, False))

    def test_what_moves_while_its_read_says_nothing_about_colours(self):
        proc, d, r, at = self.reading_at(8)
        r.everything()
        row = self.MW * 4
        other = bytes(255 - c for c in self.window(self.nums, self.colours))
        shots = [other, self.window(self.nums, self.colours)]
        d.grab = lambda: (row, shots.append(shots.pop(0)) or shots[-1])
        self.assertIsNone(r.palette_check())
        self.assertIsNone(r.palette_check())

    def test_black_and_white_has_no_colours_to_change(self):
        proc, d, r, at = self.reading_at(1)
        self.colours = [(1, 2, 3), (4, 5, 6)]
        self.assertIsNone(r.palette_check())

    def test_the_wrong_block_is_given_up(self):
        proc, d, r, at = self.reading_at(8)
        with open(f'{proc}/42/mem', 'r+b') as f:                 # the screen has moved; this is something else
            f.seek(at)
            f.write(bytes(range(256)) * (len(self.mac) // 256))
        self.assertEqual([r.memory_still_right() for _ in range(3)], [True, True, False])

    def test_pages_get_the_palette_once_each_time_it_changes(self):
        s = ms.Screen(lambda: FakeReader(), lambda: None)
        got = []
        page = s.open(got.append)
        self.addCleanup(s.close, page)
        pal = bytes(range(256)) * 3
        s.take_palette(pal)
        s.take(ms.frame_message(W, H, 1, [(0, H)], bytes(H), b'1')[5:], b'1')

        def head(message):
            body = zlib.decompress(message[1:])
            return body[0], body[1], body[10:778] if body[1] & 1 else None
        self.assertEqual(head(s.message({0}, page)), (1, 1, pal))
        self.assertEqual(head(s.message({0}, page)), (1, 0, None))       # it has it now
        s.take_palette(bytes(768))
        self.assertEqual(head(s.message({0}, page)), (1, 1, bytes(768)))
        self.assertEqual(head(s.message({0})), (1, 1, bytes(768)))       # nobody in particular: always with it


class WaitingForTheMac(unittest.TestCase):
    """The reader with a display that says when the emulator has drawn."""

    def test_reads_when_the_mac_draws_then_everything_once_it_is_still(self):
        d = FakeDisplay()
        told_r, told_w = os.pipe()
        d.fileno = lambda: told_r
        drawn = []

        def drew():
            try:
                os.set_blocking(told_r, False)
                drawn.append(os.read(told_r, 64))
                return True
            except BlockingIOError:
                return False
        d.drew = drew
        d.grab = lambda: (ROW, d.screens[0])
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        t = threading.Thread(target=ms.reader_main, args=(d, to_r, from_w),
                             kwargs={'find': lambda display, thorough=True: None}, daemon=True)
        t.start()
        os.write(to_w, b'rate 30\n')
        time.sleep(0.3)                 # the whole screen has gone out, and it's still
        reads_at_rest = len(d.read)
        time.sleep(0.3)
        self.assertEqual(len(d.read), reads_at_rest)        # nothing drawn, nothing read
        d.screens = [picture(3)]
        os.write(told_w, b'x')
        time.sleep(ms.WHOLE_EVERY_S + ms.SETTLE_S + 0.4)
        os.close(to_w)
        t.join(2)
        os.close(from_w)
        out = os.read(from_r, 65536)
        whole = b'F' + struct.pack('<I', 8 + 4 + ROW * H)
        one_row = b'F' + struct.pack('<I', 8 + 4 + ROW) + struct.pack('<4H2H', W, H, ROW, 1, 3, 1)
        self.assertTrue(out.startswith(whole))
        self.assertEqual(out.count(one_row), 1)             # read once, though it was looked at again when still
        self.assertEqual(len(drawn), 1)


class WebSocket(unittest.TestCase):

    def test_accept_is_the_standards_example(self):
        self.assertEqual(ms.ws_accept('dGhlIHNhbXBsZSBub25jZQ=='), 's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')

    def test_frames_out(self):
        self.assertEqual(ms.ws_frame(b'hi'), b'\x81\x02hi')
        self.assertEqual(ms.ws_frame(b'x' * 200, binary=True)[:4], b'\x82\x7e\x00\xc8')
        self.assertEqual(ms.ws_frame(b'x' * 70000, binary=True)[:10], b'\x82\x7f' + struct.pack('>Q', 70000))

    def masked(self, payload, op=1, fin=True):
        mask = b'\x01\x02\x03\x04'
        n = len(payload)
        head = bytes([(0x80 if fin else 0) | op]) + (bytes([0x80 | n]) if n < 126
                                                      else bytes([0x80 | 126]) + struct.pack('>H', n))
        return head + mask + bytes(c ^ mask[i & 3] for i, c in enumerate(payload))

    def read(self, data):
        buf = [data]

        def recv(n):
            out, buf[0] = buf[0][:n], buf[0][n:]
            if len(out) < n:
                raise ms.WsClosed()
            return out
        return ms.ws_read(recv)

    def test_frames_in(self):
        self.assertEqual(self.read(self.masked(b'm 10 20')), (1, b'm 10 20'))
        self.assertEqual(self.read(self.masked(b'p ' + b'x' * 300)), (1, b'p ' + b'x' * 300))
        self.assertEqual(self.read(self.masked(b'', op=8)), (8, b''))

    def test_what_a_page_wouldnt_send_closes_it(self):
        for bad in (b'\x81\x02hi',                              # not masked
                    self.masked(b'half', fin=False),            # in pieces
                    b'\x81\xff' + struct.pack('>Q', 1 << 40)):  # enormous
            with self.assertRaises(ms.WsClosed):
                self.read(bad)


class FakeReader:
    """What Screen sees of the reader's process."""

    class In:
        def __init__(self):
            self.lines = []

        def write(self, data):
            self.lines += data.decode().split('\n')[:-1]

        def flush(self):
            pass

        def close(self):
            pass

    class Out:
        def readinto(self, view):
            time.sleep(60)
            return 0

    def __init__(self):
        self.stdin, self.stdout = self.In(), self.Out()
        self.ended = False

    def terminate(self):
        self.ended = True


class Sharing(unittest.TestCase):

    def setUp(self):
        self.readers, self.restarts = [], []

        def start():
            self.readers.append(FakeReader())
            return self.readers[-1]
        self.s = ms.Screen(start, lambda: self.restarts.append(1))

    def open(self):
        got = []
        page = self.s.open(got.append)
        self.addCleanup(self.s.close, page)
        return page, got

    def lines(self):
        return self.readers[-1].stdin.lines

    def wait(self, got, n, secs=3):
        end = time.time() + secs
        while len(got) < n and time.time() < end:
            time.sleep(0.01)
        return got

    def heard(self, got, text, secs=3):
        end = time.time() + secs
        while text not in self.texts(got) and time.time() < end:
            time.sleep(0.01)
        return text in self.texts(got)

    def texts(self, got):
        return [m[2:].decode() for m in got if m[0] == 0x81]

    def frame(self, *rows):
        self.s.take(ms.frame_message(W, H, ROW, [(0, H)], picture(*rows))[5:])

    def test_reader_runs_only_while_a_page_is_open(self):
        self.assertEqual(self.readers, [])
        a, _ = self.open()
        b, _ = self.open()
        self.assertEqual(len(self.readers), 1)
        self.s.close(a)
        self.assertFalse(self.readers[0].ended)
        self.s.close(b)
        self.assertTrue(self.readers[0].ended)

    def test_a_reader_that_goes_is_run_again_while_a_page_is_open(self):
        # The Mac restarting takes the reader's display away, and the page stays
        class Gone(FakeReader.Out):
            def readinto(self, view):
                return 0
        first = FakeReader()
        first.stdout = Gone()
        ready = [first]
        self.s.start_reader = lambda: (self.readers.append(ready.pop() if ready else FakeReader())
                                       or self.readers[-1])
        self.s.sleep = lambda secs: time.sleep(0.01)
        self.open()
        end = time.time() + 3
        while len(self.readers) < 2 and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(len(self.readers), 2)
        self.assertIs(self.s.reader, self.readers[1])
        time.sleep(0.1)
        self.assertEqual(len(self.readers), 2)      # and only the once

    def test_a_reader_that_cant_start_yet_is_tried_again(self):
        tries = []

        def start():
            tries.append(1)
            if len(tries) < 3:
                return None     # no display yet
            self.readers.append(FakeReader())
            return self.readers[-1]
        self.s.start_reader = start
        self.s.sleep = lambda secs: time.sleep(0.01)
        self.open()
        end = time.time() + 3
        while not self.readers and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(len(tries), 3)
        self.assertIs(self.s.reader, self.readers[0])

    def test_no_reader_is_run_again_once_the_pages_have_gone(self):
        tries = []
        self.s.start_reader = lambda: tries.append(1)
        self.s.sleep = lambda secs: time.sleep(0.01)
        page = self.s.open(lambda data: None)
        self.s.close(page)
        n = len(tries)
        time.sleep(0.1)
        self.assertLessEqual(len(tries), n + 1)
        self.assertFalse(self.s.trying)

    def test_a_new_page_is_told_it_watches_and_gets_the_whole_screen(self):
        first, _ = self.open()      # the reader is running and has read the screen
        self.frame(2)
        page, got = self.open()
        self.wait(got, 3)
        self.assertEqual(self.texts(got)[:2], ['watching', 'restart now'])
        binary = [m for m in got if m[0] == 0x82]
        bits, flags, w, h, row, rows = unpack_page(binary[0][2:] if binary[0][1] < 126 else binary[0][4:])
        self.assertEqual((bits, flags, w, h, row), (32, 0, W, H, ROW))
        self.assertEqual(sorted(rows), list(range(H)))
        self.assertEqual(rows[2], bytes([3]) * ROW)

    def test_message_carries_only_the_rows_asked_for(self):
        self.open()
        self.frame(1, 2, 5)
        bits, flags, w, h, row, rows = unpack_page(self.s.message({1, 2, 5, 99}))
        self.assertEqual(sorted(rows), [1, 2, 5])
        self.assertEqual(rows[5], bytes([6]) * ROW)
        self.assertIsNone(ms.Screen(lambda: None, lambda: None).message({0}))

    def test_too_many_pages(self):
        for _ in range(ms.MAX_PAGES):
            self.open()
        self.assertIsNone(self.s.open(lambda data: None))

    def test_only_the_page_using_the_mac_moves_it(self):
        self.frame()
        a, got_a = self.open()
        b, got_b = self.open()
        self.s.command(a, 'm 3 4')
        self.assertNotIn('m 3 4', self.lines())
        self.s.command(a, 'use')
        self.assertIn(f'rate {ms.USING_FPS}', self.lines())
        self.s.command(a, 'm 3 4')
        self.s.command(a, 'b 1')
        self.s.command(b, 'm 1 1')
        self.s.command(a, 'm 800 4')        # off the screen
        self.assertEqual([x for x in self.lines() if x[0] in 'mb'], ['m 3 4', 'b 1'])
        self.assertTrue(self.heard(got_a, 'using'))

    def test_taking_the_mac_lets_go_of_what_the_other_page_held(self):
        self.frame()
        a, got_a = self.open()
        b, _ = self.open()
        self.s.command(a, 'use')
        self.s.command(a, 'k 227 1')        # Command
        self.s.command(a, 'k 4 1')          # A
        self.s.command(a, 'b 1')
        del self.lines()[:]
        self.s.command(b, 'use')
        self.assertEqual(sorted(x for x in self.lines() if x[0] in 'kb'), ['b 0', 'k 38 0', 'k 64 0'])
        self.assertTrue(self.heard(got_a, 'taken'))

    def test_a_page_that_goes_lets_go_too(self):
        self.frame()
        a, _ = self.open()
        self.open()
        self.s.command(a, 'use')
        self.s.command(a, 'k 225 1')
        self.s.close(a)
        self.assertEqual(self.lines()[-2:], ['k 50 0', 'rate 4'])

    def test_keys(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        del self.lines()[:]
        for line in ('k 4 1', 'k 4 1', 'k 4 0', 'k 4 0', 'k 999 1', 'k x 1', 'k 227 1', 'k 226 1', 'r'):
            self.s.command(a, line)
        # A is X key 38; Command is the PC's Alt (64), Option its Windows key (133)
        self.assertEqual(self.lines(), ['k 38 1', 'k 38 0', 'k 64 1', 'k 133 1', 'k 133 0', 'k 64 0'])

    def test_typed_characters(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        del self.lines()[:]
        self.s.command(a, 'c 97')       # a
        self.s.command(a, 'c 63')       # ?
        self.s.command(a, 'c 7')        # nothing to press
        self.assertEqual(self.lines(), ['k 38 1', 'k 38 0', 'k 50 1', 'k 61 1', 'k 61 0', 'k 50 0'])

    def paste(self, a, text, before=('k 227 1',), after=('k 25 1', 'k 25 0')):
        """As web_screen.js pastes on a Mac: Command is down, the text, then V."""
        self.s.sleep = lambda secs: None
        for line in before:
            self.s.command(a, line)
        del self.lines()[:]
        self.s.command(a, 'p ' + text)
        for line in after:
            self.s.command(a, line)
        end = time.time() + 2
        while (not self.lines() or self.lines()[-1] != 'k 64 1') and time.time() < end:
            time.sleep(0.01)
        return self.lines()

    def test_paste_is_typed_with_command_let_up_for_it(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        self.assertEqual(self.paste(a, 'Hi a'),
                         ['k 64 0',                                     # Command up
                          'k 50 1', 'k 43 1', 'k 43 0', 'k 50 0',       # H
                          'k 31 1', 'k 31 0',                           # i
                          'k 65 1', 'k 65 0', 'k 38 1', 'k 38 0',       # space, a
                          'k 64 1'])                                    # Command down again: the page still has it
        self.assertNotIn('k 55 1', self.lines())                        # the V itself was never pressed

    def test_paste_types_what_a_keyboard_can(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        lines = self.paste(a, '\u201cA\u201d\r\nb\u00e9\u2026')
        typed = [x for x in lines if x.endswith(' 1') and x not in ('k 64 1', 'k 50 1')]
        # " A " Return b . . .  (the é has no key)
        self.assertEqual(typed, ['k 48 1', 'k 38 1', 'k 48 1', 'k 36 1', 'k 56 1', 'k 60 1', 'k 60 1', 'k 60 1'])

    def test_a_v_without_text_is_just_a_v(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        self.s.command(a, 'k 227 1')
        self.s.command(a, 'k 25 1')
        self.assertEqual(self.lines()[-1], 'k 55 1')

    def test_text_that_waited_too_long_isnt_typed(self):
        self.frame()
        a, _ = self.open()
        now = [0.0]
        self.s.clock = lambda: now[0]
        self.s.command(a, 'use')
        self.s.command(a, 'p secret')
        now[0] = ms.PASTE_WAIT_S + 1
        self.s.command(a, 'k 25 1')
        self.assertEqual(self.lines()[-1], 'k 55 1')

    def test_letting_go_stops_a_paste(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'use')
        gate = threading.Event()
        self.s.sleep = lambda secs: gate.wait(2)
        self.s.command(a, 'p ' + 'x' * 500)
        self.s.command(a, 'k 25 1')
        time.sleep(0.05)
        self.s.command(a, 'r')
        gate.set()
        time.sleep(0.2)
        self.assertLess(len(self.lines()), 40)

    def test_restart(self):
        self.frame()
        a, _ = self.open()
        self.s.command(a, 'restart')
        self.assertEqual(self.restarts, [])     # only from the page using the Mac
        self.s.command(a, 'use')
        self.s.command(a, 'restart')
        self.assertEqual(self.restarts, [1])

    def test_a_quiet_screen_still_says_something(self):
        real = ms.QUIET_S
        ms.QUIET_S = 0.05
        self.addCleanup(setattr, ms, 'QUIET_S', real)
        page, got = self.open()
        self.assertTrue(self.heard(got, '.'))

    def test_a_page_that_stops_reading_is_dropped(self):
        def broken(data):
            raise BrokenPipeError
        page = self.s.open(broken)
        time.sleep(0.1)
        self.assertTrue(page.gone)
        self.s.close(page)


if __name__ == '__main__':
    unittest.main()
