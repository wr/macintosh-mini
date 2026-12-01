#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mac_disks.py: the Mac's disks behind the Disks window.

Run: python3 -m unittest test_mac_disks
"""

import io
import json
import os
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

import mac_disks as md
from mac_setup import Config

MB = 1024 * 1024


def hfs(name='Macintosh HD', boots=True, size=MB):
    """A bare HFS volume: just enough of one to be told apart."""
    b = bytearray(size)
    b[1024:1026] = b'BD'
    raw = name.encode('mac_roman')
    b[1024 + 36] = len(raw)
    b[1024 + 37:1024 + 37 + len(raw)] = raw
    if boots:
        b[1024 + 92:1024 + 96] = (2).to_bytes(4, 'big')
    return bytes(b)


def partitioned(name='BlueSCSI', boots=True, size=MB):
    """The same volume behind an Apple partition map."""
    b = bytearray(64 * 512) + hfs(name, boots, size)
    b[0:2] = b'ER'
    for i, kind in ((1, b'Apple_partition_map'), (2, b'Apple_HFS')):
        at = i * 512
        b[at:at + 2] = b'PM'
        b[at + 4:at + 8] = (2).to_bytes(4, 'big')
        b[at + 8:at + 12] = (64 if i == 2 else 1).to_bytes(4, 'big')
        b[at + 48:at + 48 + len(kind)] = kind
    return bytes(b)


def diskcopy(name='Install 1', size=800 * 1024):
    """A DiskCopy 4.2 floppy image: an 84-byte header, the disk, then tags."""
    head = bytearray(84)
    head[0] = len(name)
    head[1:1 + len(name)] = name.encode()
    head[0x40:0x44] = size.to_bytes(4, 'big')
    head[0x52:0x54] = b'\x01\x00'
    return bytes(head) + hfs(name, False, size) + b'T' * 9600


class FakeSystem:
    """A Pi that has been up 100 s, with the Mac running since 10 s in."""

    def __init__(self):
        self.calls = []
        self.started = 10.0
        self.now = 100.0
        self.boot = 'boot-1'

    def emulator_running(self):
        return self.started is not None

    def emulator_started(self):
        return self.started

    def uptime(self):
        self.now += 1
        return self.now

    def boot_id(self):
        return self.boot

    def restart_tty1(self):
        self.calls.append('restart')
        self.started = self.uptime()

    def pause_emulator(self, on):
        self.calls.append(('pause', on))


class Base(unittest.TestCase):

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.home = tmp / 'home'
        self.home.mkdir()
        self.prefs = self.home / '.basilisk_ii_prefs'
        self.put('macos-8.1-basilisk-ii-2026.10.1.hda', partitioned('Macintosh HD'))
        self.prefs.write_text(f'disk {self.home}/macos-8.1-basilisk-ii-2026.10.1.hda\n'
                              f'rom {self.home}/ROM\nramsize 67108864\n')
        self.sys = FakeSystem()
        self.free = 8 * 1024 * MB
        self.now = 0.0
        self.d = md.Disks(Config('mac', str(self.home), 'basilisk', str(self.prefs)), self.sys,
                          tmp / 'marks.json', owner=(os.getuid(), os.getgid()),
                          chown=lambda f: None, free=lambda: self.free, clock=lambda: self.now)

    def put(self, name, data):
        (self.home / name).write_bytes(data)

    def add_line(self, written):
        self.prefs.write_text(self.prefs.read_text() + f'disk {written}\n')

    def files(self):
        return [d['file'] for d in self.d.listing()['disks']]

    def upload(self, name, data, deflate=False, piece=300 * 1024, size=None):
        """As web_disks.js sends one. Returns the last answer."""
        size = len(data) if size is None else size
        body = zlib.compress(data, 6, -15) if deflate else data
        answer = None
        for at in range(0, max(1, len(body)), piece):
            last = at + piece >= len(body)
            answer = self.d.upload_piece(name, size, at, size if last else 0, deflate, last,
                                         body[at:at + piece])
        return answer


class Telling(unittest.TestCase):

    def test_kinds_of_disk(self):
        self.assertEqual(md.check_head(partitioned()[:md.HEAD], 'x.bin'), ('hda', 0, 0))
        self.assertEqual(md.check_head(hfs()[:md.HEAD], 'x'), ('dsk', 0, 0))
        self.assertEqual(md.check_head(diskcopy()[:md.HEAD], 'x.image'), ('dsk', 84, 800 * 1024))

    def test_what_isnt_one_says_what_it_is(self):
        zero = bytes(md.HEAD)
        for head, name, said in ((b'SIT!' + zero, 'x.sit', 'StuffIt'), (b'Rar!' + zero, 'x.rar', 'compressed'),
                                 (zero, 'x.dmg', 'Mac OS X'), (zero, 'x.iso', 'CD image'),
                                 (zero, 'x.hda', "isn't a Mac disk image"), (b'short', 'x.dsk', "isn't a Mac")):
            with self.assertRaises(md.DiskError) as e:
                md.check_head(head, name)
            self.assertIn(said, str(e.exception))

    def test_volume_name_and_system_folder(self):
        self.assertEqual(md.volume_info(io.BytesIO(hfs('Caf\u00e9 Disk', True))), ('Caf\u00e9 Disk', True))
        self.assertEqual(md.volume_info(io.BytesIO(partitioned('Games', False))), ('Games', False))
        self.assertIsNone(md.volume_info(io.BytesIO(bytes(4096))))
        self.assertIsNone(md.volume_info(io.BytesIO(b'ER' + bytes(4096))))

    def test_safe_names(self):
        none = lambda name: False
        self.assertEqual(md.safe_name('My Games.HDA', 'dsk', none), 'My Games.HDA')
        self.assertEqual(md.safe_name('../../etc/passwd', 'hda', none), 'passwd.hda')
        self.assertEqual(md.safe_name('C:\\Disks\\System 7.5.3.zip', 'hda', none), 'System 7.5.3.hda')
        self.assertEqual(md.safe_name('.hidden;rm -rf', 'dsk', none), '-hidden-rm -rf.dsk')
        self.assertEqual(md.safe_name('', 'dsk', none), 'Disk.dsk')
        self.assertEqual(md.safe_name('a.dsk', 'dsk', lambda n: n in ('a.dsk', 'a 2.dsk')), 'a 3.dsk')

    def test_sizes(self):
        self.assertEqual([md.size_text(n) for n in (0, 500, 500 * MB, 1024 * MB, 1843 * MB)],
                         ['0 KB', '1 KB', '500 MB', '1 GB', '1.8 GB'])

    def test_prefs_lines(self):
        text = 'rom /r\ndisk /a.hda\nramsize 1\ndisk b.dsk\n'
        self.assertEqual(md.disk_lines(text), ['/a.hda', 'b.dsk'])
        self.assertEqual(md.with_disk_lines(text, ['b.dsk', '/a.hda', '/c.img']),
                         'rom /r\ndisk b.dsk\ndisk /a.hda\ndisk /c.img\nramsize 1\n')
        self.assertEqual(md.with_disk_lines('rom /r\n', ['/a.hda']), 'disk /a.hda\nrom /r\n')


class Listing(Base):

    def test_the_installed_disk(self):
        j = self.d.listing()
        self.assertEqual(j['disks'], [{'file': 'macos-8.1-basilisk-ii-2026.10.1.hda', 'name': 'Macintosh HD',
                                       'size': 64 * 512 + MB, 'boots': True, 'ours': True, 'startup': True,
                                       'mounted': True, 'pending': False, 'marked': False}])
        self.assertEqual(j['free'], 8 * 1024 * MB - md.SPARE)
        self.assertTrue(j['mac'])
        self.assertEqual(j['job']['state'], 'idle')

    def test_a_name_without_a_folder_is_in_the_home_folder(self):
        self.put('Games.dsk', hfs('Games', False))
        self.add_line('Games.dsk')
        self.assertEqual(self.d.listing()['disks'][1]['name'], 'Games')

    def test_only_the_owners_plain_files_in_the_home_folder(self):
        other = self.home.parent / 'elsewhere.dsk'
        other.write_bytes(hfs())
        os.symlink(other, self.home / 'link.dsk')
        (self.home / 'sub').mkdir()
        (self.home / 'sub' / 'deep.dsk').write_bytes(hfs())
        for written in (str(other), f'{self.home}/link.dsk', f'{self.home}/sub/deep.dsk', '/dev/sda',
                        f'{self.home}/missing.dsk', f'{self.home}/../home/macos-8.1-basilisk-ii-2026.10.1.hda'):
            self.add_line(written)
        self.assertEqual(len(self.files()), 1)
        before = self.prefs.read_text()
        self.d.restart(self.files()[0])     # rewrites the prefs: the other lines stay as written
        after = self.prefs.read_text()
        self.assertEqual(md.disk_lines(after), md.disk_lines(before))
        self.assertEqual(sorted(after.splitlines()), sorted(before.splitlines()))

    def test_someone_elses_file_is_not_ours_to_touch(self):
        self.d._owner = (os.getuid() + 1, 0)
        self.assertEqual(self.files(), [])


class Adding(Base):

    def test_upload_in_pieces(self):
        data = hfs('Games', False, 2 * MB)
        self.assertEqual(self.upload('Games.dsk', data), {'file': 'Games.dsk'})
        self.assertEqual((self.home / 'Games.dsk').read_bytes(), data)
        self.assertFalse((self.home / 'Games.dsk.part').exists())
        self.assertEqual(self.files(), ['macos-8.1-basilisk-ii-2026.10.1.hda', 'Games.dsk'])
        self.assertEqual(md.disk_lines(self.prefs.read_text())[1], f'{self.home}/Games.dsk')
        self.assertIn('ramsize 67108864', self.prefs.read_text())
        job = self.d.listing()['job']
        self.assertEqual((job['state'], job['kind'], job['file']), ('done', 'u', 'Games.dsk'))

    def test_upload_compressed_by_the_browser(self):
        data = partitioned('Big', True, 3 * MB)
        self.assertEqual(self.upload('Big.img', data, deflate=True, piece=700), {'file': 'Big.img'})
        self.assertEqual((self.home / 'Big.img').read_bytes(), data)

    def test_a_name_in_use_gets_a_number(self):
        self.upload('Games.dsk', hfs())
        self.assertEqual(self.upload('Games.dsk', hfs()), {'file': 'Games 2.dsk'})

    def test_a_floppy_image_loses_its_header_and_tags(self):
        self.assertEqual(self.upload('Install 1.image', diskcopy()), {'file': 'Install 1.dsk'})
        self.assertEqual((self.home / 'Install 1.dsk').read_bytes(), hfs('Install 1', False, 800 * 1024))

    def test_a_zip_gives_its_first_disk(self):
        z = io.BytesIO()
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as f:
            f.writestr('Read Me.txt', 'hello')
            f.writestr('__MACOSX/._Games.hda', 'junk')
            f.writestr('folder/Games.hda', partitioned('Games', False))
            f.writestr('folder/Other.hda', partitioned('Other', False))
        self.assertEqual(self.upload('games.zip', z.getvalue()), {'file': 'Games.hda'})
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if not p.name.startswith('.')),
                         ['Games.hda', 'macos-8.1-basilisk-ii-2026.10.1.hda'])
        self.assertEqual(self.files(), ['macos-8.1-basilisk-ii-2026.10.1.hda', 'Games.hda'])

    def test_a_zip_without_a_disk(self):
        z = io.BytesIO()
        with zipfile.ZipFile(z, 'w') as f:
            f.writestr('Read Me.txt', 'x' * 5000)
            f.writestr('Mac OS X.dmg', bytes(5000))
        with self.assertRaises(md.DiskError) as e:
            self.upload('stuff.zip', z.getvalue())
        self.assertIn('Mac OS X', str(e.exception))
        self.assertEqual(len(list(self.home.iterdir())), 2)     # the disk and the prefs: nothing left behind

    def test_not_a_disk_is_refused_before_anything_is_written(self):
        with self.assertRaises(md.DiskError) as e:
            self.upload('holiday.jpg', b'\xff\xd8' + bytes(MB))
        self.assertEqual(str(e.exception), md.NOT_A_DISK)
        self.assertEqual(len(list(self.home.iterdir())), 2)
        self.assertEqual(self.d.listing()['job']['state'], 'failed')
        self.assertEqual(len(md.disk_lines(self.prefs.read_text())), 1)

    def test_no_room(self):
        self.free = md.SPARE + MB
        with self.assertRaises(md.DiskError) as e:
            self.upload('Big.dsk', hfs(size=2 * MB))
        self.assertEqual(str(e.exception), 'The SD card has 1 MB free, and that disk needs 2 MB. '
                                           'Delete a disk to make room.')

    def test_more_than_it_said_is_refused(self):
        with self.assertRaises(md.DiskError):
            self.upload('Bomb.dsk', hfs(size=8 * MB), deflate=True, size=MB)
        self.assertEqual(len(list(self.home.iterdir())), 2)

    def test_a_short_upload_isnt_the_disk(self):
        data = hfs(size=2 * MB)
        for deflate in (False, True):
            with self.assertRaises(md.DiskError) as e:
                self.upload('Short.dsk', data[:MB], deflate=deflate, size=len(data))
            self.assertEqual(str(e.exception), md.STOPPED)
        cut = zlib.compress(data, 6, -15)[:-4]      # all its bytes may be out, but it never ended
        with self.assertRaises(md.DiskError):
            self.d.upload_piece('Short.dsk', len(data), 0, len(data), True, True, cut)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()),
                         ['.basilisk_ii_prefs', 'macos-8.1-basilisk-ii-2026.10.1.hda'])
        self.assertEqual(len(md.disk_lines(self.prefs.read_text())), 1)

    def test_the_card_is_never_filled_whatever_the_size_it_said(self):
        # A link needn't say how long it is
        class Response(io.BytesIO):
            headers = {}

            def read(r, n=-1):
                self.free -= n      # what's written is no longer free
                return io.BytesIO.read(r, n)
        self.free = md.SPARE + 3 * MB
        self.d.opener = lambda u: Response(hfs(size=8 * MB))
        self.d.fetch_link('https://example.com/Huge.dsk', spawn=lambda fn: fn())
        job = self.d.listing()['job']
        self.assertEqual((job['state'], job['why']), ('failed', md.FULL))
        self.assertFalse(any(p.name.startswith('Huge') for p in self.home.iterdir()))

    def test_what_a_cut_short_upload_left_is_swept_away(self):
        self.put('Games.dsk.part', bytes(MB))
        self.put('upload.zip.part', bytes(10))
        self.put('notes.part', b'the owner\'s own')
        (self.home / 'Linked.hda.part').symlink_to(self.home / 'macos-8.1-basilisk-ii-2026.10.1.hda')
        self.d.sweep()
        self.assertEqual(sorted(p.name for p in self.home.iterdir()),
                         ['.basilisk_ii_prefs', 'Linked.hda.part', 'macos-8.1-basilisk-ii-2026.10.1.hda',
                          'notes.part'])

    def test_a_piece_out_of_order_stops_it(self):
        data = hfs(size=2 * MB)
        self.d.upload_piece('Games.dsk', len(data), 0, 0, False, False, data[:MB])
        with self.assertRaises(md.DiskError):
            self.d.upload_piece('Games.dsk', len(data), 5, 0, False, True, data[MB:])
        self.assertFalse((self.home / 'Games.dsk.part').exists())

    def test_one_at_a_time_until_an_upload_is_left(self):
        data = hfs(size=2 * MB)
        self.d.upload_piece('Games.dsk', len(data), 0, 0, False, False, data[:MB])
        with self.assertRaises(md.DiskError) as e:
            self.d.fetch_link('http://example.com/a.dsk', spawn=lambda fn: fn())
        self.assertEqual(str(e.exception), md.BUSY)
        self.now = md.STALE_S + 1
        self.assertEqual(self.d.listing()['job']['state'], 'failed')
        self.assertFalse((self.home / 'Games.dsk.part').exists())

    def link(self, url, body, headers=None):
        class Response(io.BytesIO):
            pass
        r = Response(body)
        r.headers = headers or {'Content-Length': str(len(body))}
        self.d.opener = lambda u: r
        self.d.fetch_link(url, spawn=lambda fn: fn())
        return self.d.listing()['job']

    def test_link(self):
        job = self.link('https://example.com/disks/System%207.hda?x=1', partitioned('System 7'))
        self.assertEqual((job['state'], job['kind'], job['file'], job['name']),
                         ('done', 'l', 'System 7.hda', 'System 7.hda'))
        self.assertEqual(self.files()[1], 'System 7.hda')

    def test_link_with_a_space_in_it(self):
        asked = []

        class Response(io.BytesIO):
            headers = {}
        self.d.opener = lambda u: asked.append(u) or Response(partitioned('Caf\u00e9'))
        self.d.fetch_link('https://example.com/My Disks/Caf\u00e9 1.hda', spawn=lambda fn: fn())
        self.assertEqual(asked, ['https://example.com/My%20Disks/Caf%C3%A9%201.hda'])
        self.assertEqual(self.d.listing()['job']['file'], 'Caf- 1.hda')

    def test_link_to_something_else(self):
        job = self.link('https://example.com/page.html', b'<html>' + bytes(5000))
        self.assertEqual((job['state'], job['why']), ('failed', md.NOT_A_DISK))

    def test_link_that_fails(self):
        def opener(url):
            raise OSError('no route')
        self.d.opener = opener
        self.d.fetch_link('https://example.com/a.dsk', spawn=lambda fn: fn())
        self.assertEqual(self.d.listing()['job']['why'], "Couldn't download that link. Check it and try again.")

    def test_only_web_links(self):
        for url in ('file:///etc/passwd', 'ftp://example.com/a.dsk', 'a.dsk'):
            with self.assertRaises(md.DiskError):
                self.d.fetch_link(url, spawn=lambda fn: fn())
        self.assertEqual(self.d.listing()['job']['state'], 'idle')


class Changing(Base):

    def setUp(self):
        super().setUp()
        self.put('System 7.hda', partitioned('System 7', True))
        self.put('Games.dsk', hfs('Games', False))
        self.put('Spare.img', hfs('Spare', False))      # in the home folder, not one of the Mac's
        self.put('notes.txt', b'not a disk')
        self.add_line(f'{self.home}/System 7.hda')
        self.add_line('Games.dsk')
        self.OURS = 'macos-8.1-basilisk-ii-2026.10.1.hda'

    def disk(self, file):
        return next(d for d in self.d.listing()['disks'] if d['file'] == file)

    def lines(self):
        return [os.path.basename(p) for p in md.disk_lines(self.prefs.read_text())]

    def test_other_images_in_the_home_folder_show_unmounted(self):
        self.assertEqual([(d['file'], d['mounted']) for d in self.d.listing()['disks']],
                         [(self.OURS, True), ('System 7.hda', True), ('Games.dsk', True), ('Spare.img', False)])

    def test_mount_waits_for_a_restart(self):
        self.d.mount('Spare.img', True)
        self.assertEqual(self.lines()[-1], 'Spare.img')
        d = self.disk('Spare.img')
        self.assertEqual((d['mounted'], d['pending']), (True, True))
        self.d.restart()
        self.assertEqual((self.disk('Spare.img')['mounted'], self.disk('Spare.img')['pending']), (True, False))

    def test_unmount_keeps_the_file(self):
        self.d.mount('Games.dsk', False)
        self.assertEqual(self.lines(), [self.OURS, 'System 7.hda'])
        d = self.disk('Games.dsk')
        self.assertEqual((d['mounted'], d['pending']), (False, True))
        self.assertTrue((self.home / 'Games.dsk').exists())

    def test_unmounted_and_mounted_again_is_still_a_disk_the_mac_has_open(self):
        self.d.mount('Games.dsk', False)
        self.d.mount('Games.dsk', True)
        d = self.disk('Games.dsk')
        self.assertEqual((d['mounted'], d['pending']), (True, False))
        self.d.mark('Games.dsk', True)              # so Delete waits for the restart
        self.assertTrue((self.home / 'Games.dsk').exists())
        self.d.mark('Games.dsk', False)
        name, f = self.d.copy_open('Games.dsk')     # and a copy pauses the Mac
        self.d.copy_close(f, True)
        self.assertEqual(self.sys.calls, [('pause', True), ('pause', False)])

    def test_mounted_and_unmounted_again_is_a_disk_the_mac_doesnt_have(self):
        self.d.mount('Spare.img', True)
        self.d.mount('Spare.img', False)
        d = self.disk('Spare.img')
        self.assertEqual((d['mounted'], d['pending']), (False, False))
        self.d.mark('Spare.img', True)
        self.assertFalse((self.home / 'Spare.img').exists())

    def test_a_restart_from_the_button_applies_changes_too(self):
        self.d.mount('Games.dsk', False)
        self.sys.started = self.sys.uptime()    # the Mac restarted some other way
        self.assertFalse(self.disk('Games.dsk')['pending'])

    def test_nothing_waits_while_the_mac_is_off(self):
        self.sys.started = None
        self.d.mount('Spare.img', True)
        self.assertFalse(self.disk('Spare.img')['pending'])

    def test_the_last_disk_that_starts_up_stays_mounted(self):
        self.d.mount('System 7.hda', False)
        with self.assertRaises(md.DiskError) as e:
            self.d.mount(self.OURS, False)
        self.assertIn('only disk', str(e.exception))
        with self.assertRaises(md.DiskError):
            self.d.mark(self.OURS, True)

    def test_start_up_from_another_disk(self):
        self.d.restart('System 7.hda')
        self.assertEqual(self.lines(), ['System 7.hda', self.OURS, 'Games.dsk'])
        self.assertEqual(self.sys.calls, ['restart'])
        self.assertTrue(self.disk('System 7.hda')['startup'])

    def test_not_from_a_disk_that_cant_start_up_the_mac(self):
        for file in ('Games.dsk', 'Spare.img', 'nonsense.dsk'):
            with self.assertRaises(md.DiskError):
                self.d.restart(file)
        self.assertEqual(self.sys.calls, [])

    def test_delete_of_a_disk_the_mac_has_open_waits_for_the_restart(self):
        self.d.mark('Games.dsk', True)
        self.assertEqual(self.lines(), [self.OURS, 'System 7.hda'])     # off the Mac's list at once
        self.assertTrue((self.home / 'Games.dsk').exists())
        d = self.disk('Games.dsk')
        self.assertEqual((d['mounted'], d['marked']), (False, True))
        self.d.restart()
        self.assertFalse((self.home / 'Games.dsk').exists())
        self.assertEqual([d['file'] for d in self.d.listing()['disks']], [self.OURS, 'System 7.hda', 'Spare.img'])

    def test_delete_goes_through_however_the_mac_restarts(self):
        self.d.mark('Games.dsk', True)
        self.sys.started = self.sys.uptime()
        self.d.listing()
        self.assertFalse((self.home / 'Games.dsk').exists())

    def test_delete_goes_through_when_the_pi_restarts(self):
        self.d.mark('Games.dsk', True)
        self.sys.boot, self.sys.started, self.sys.now = 'boot-2', 5.0, 6.0
        self.d.settle()
        self.assertFalse((self.home / 'Games.dsk').exists())

    def test_delete_of_a_disk_the_mac_doesnt_have_goes_at_once(self):
        self.d.mark('Spare.img', True)
        self.assertFalse((self.home / 'Spare.img').exists())

    def test_undo_delete_puts_the_disk_back_where_it_was(self):
        self.d.mark('System 7.hda', True)
        self.d.mark('System 7.hda', False)
        self.assertEqual(self.lines(), [self.OURS, 'System 7.hda', 'Games.dsk'])
        d = self.disk('System 7.hda')
        self.assertEqual((d['mounted'], d['marked'], d['pending']), (True, False, False))
        self.d.restart()
        self.assertTrue((self.home / 'System 7.hda').exists())

    def test_a_different_disk_under_a_marked_name_stays(self):
        self.d.mark('Games.dsk', True)
        self.put('Games.dsk', hfs('Games', False, 2 * MB))
        self.assertFalse(self.disk('Games.dsk')['marked'])
        self.d.restart()
        self.assertTrue((self.home / 'Games.dsk').exists())

    def test_a_marked_disk_cant_be_mounted_until_undone(self):
        self.d.mark('Games.dsk', True)
        with self.assertRaises(md.DiskError):
            self.d.mount('Games.dsk', True)

    def test_an_upload_waits_for_a_restart(self):
        self.upload('New.dsk', hfs('New', False))
        self.assertEqual((self.disk('New.dsk')['mounted'], self.disk('New.dsk')['pending']), (True, True))

    def test_a_copy_of_a_disk_the_mac_doesnt_have_needs_no_pause(self):
        _, f = self.d.copy_open('Spare.img')
        b''.join(self.d.copy_blocks(f))
        self.d.copy_close(f, True)
        self.assertEqual(self.sys.calls, [])

    def test_copy_pauses_the_mac_and_sends_the_disk_gzipped(self):
        name, f = self.d.copy_open('Games.dsk')
        self.assertEqual(self.d.listing()['job']['kind'], 'c')
        data = b''.join(self.d.copy_blocks(f))
        self.d.copy_close(f, True)
        self.assertEqual(name, 'Games.dsk')
        self.assertEqual(zlib.decompress(data, 31), hfs('Games', False))
        self.assertEqual(self.sys.calls, [('pause', True), ('pause', False)])
        job = self.d.listing()['job']
        self.assertEqual((job['state'], job['done'], job['total']), ('done', MB, MB))

    def test_no_restart_while_a_copy_is_going(self):
        _, f = self.d.copy_open('Games.dsk')
        with self.assertRaises(md.DiskError):
            self.d.restart()
        with self.assertRaises(md.DiskError):
            self.d.copy_open('System 7.hda')
        self.d.copy_close(f, False)
        self.assertEqual(self.d.listing()['job']['state'], 'failed')
        self.d.restart()

    def test_a_broken_state_file_is_nothing_waiting(self):
        for text in ('[1, 2', '{"delete": {"Games.dsk": "big"}, "changed": {}}', '{"delete": []}'):
            Path(self.d.marks_file).write_text(text)
            self.assertFalse(self.disk('Games.dsk')['marked'])
        self.assertTrue((self.home / 'Games.dsk').exists())


if __name__ == '__main__':
    unittest.main()
