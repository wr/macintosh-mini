#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the web pages' password in web_auth.py.

Run: python3 -m unittest test_web_auth
"""

import os
import stat
import tempfile
import unittest
from pathlib import Path

import web_auth


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Password(unittest.TestCase):

    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / 'web-password'
        self.clock = Clock()
        self.a = web_auth.WebAuth(self.path, clock=self.clock, rounds=50)

    def cookie(self):
        return self.a.cookie(True).split(';')[0]

    def test_off_until_one_is_set(self):
        self.assertFalse(self.a.on())
        self.assertIsNone(self.a.key())
        self.assertTrue(self.a.ok(None))
        self.assertEqual(self.a.try_password('anything'), web_auth.OK)

    def test_set_then_only_a_signed_in_browser_gets_in(self):
        self.assertTrue(self.a.set('quadra 700'))
        self.assertTrue(self.a.on())
        for cookies in (None, '', 'mini=', 'mini=' + '0' * 64, 'other=' + self.a.key(), 'mini'):
            self.assertFalse(self.a.ok(cookies), cookies)
        self.assertTrue(self.a.ok(self.cookie()))
        self.assertTrue(self.a.ok('theme=dark; ' + self.cookie() + '; x=y'))
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.OK)
        self.assertEqual(self.a.try_password('quadra 800'), web_auth.WRONG)

    def test_the_file_holds_no_password_and_only_root_reads_it(self):
        self.a.set('quadra 700')
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertNotIn('quadra', self.path.read_text())
        self.assertEqual(os.listdir(self.path.parent), ['web-password'])

    def test_it_lasts_a_restart(self):
        self.a.set('quadra 700')
        cookie = self.cookie()
        again = web_auth.WebAuth(self.path, rounds=50)
        self.assertTrue(again.ok(cookie))
        self.assertEqual(again.try_password('quadra 700'), web_auth.OK)

    def test_setting_it_again_signs_every_browser_out(self):
        self.a.set('quadra 700')
        old = self.cookie()
        self.a.set('quadra 700')
        self.assertFalse(self.a.ok(old))
        self.assertTrue(self.a.ok(self.cookie()))

    def test_turning_it_off(self):
        self.a.set('quadra 700')
        for off in (None, ''):
            self.assertTrue(self.a.set(off))
            self.assertFalse(self.a.on())
            self.assertFalse(self.path.exists())
            self.assertTrue(self.a.ok(None))
        self.assertIn('Max-Age=0', self.a.cookie(True))     # nothing to sign in to

    def test_turned_off_from_outside_by_deleting_the_file(self):
        # mini-link-apply, for Maclock Setup
        self.a.set('quadra 700')
        key = self.a.key()
        self.path.unlink()
        self.assertFalse(self.a.on())
        self.assertNotEqual(self.a.key(), key)
        self.assertTrue(self.a.ok(None))

    def test_a_broken_file_is_no_password(self):
        for text in ('', '{', '{"salt": "zz"}', '[]', '{"salt":"00","hash":"00","key":"00","rounds":1}'):
            self.path.write_text(text)
            os.utime(self.path, ns=(len(text), len(text)))
            self.assertFalse(self.a.on(), text)

    def test_too_long(self):
        self.assertFalse(self.a.set('x' * 65))
        self.assertFalse(self.a.on())
        self.assertTrue(self.a.set('é' * 32))
        self.assertFalse(self.a.set('é' * 33))     # bytes, not letters
        self.assertEqual(self.a.try_password('x' * 500), web_auth.WRONG)

    def test_five_wrong_in_a_row_then_a_minute(self):
        self.a.set('quadra 700')
        for _ in range(4):
            self.assertEqual(self.a.try_password('no'), web_auth.WRONG)
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.OK)     # starts the count again
        for _ in range(5):
            self.assertEqual(self.a.try_password('no'), web_auth.WRONG)
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.WAIT)
        self.clock.now = 59
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.WAIT)
        self.clock.now = 61
        self.assertEqual(self.a.try_password('no'), web_auth.WRONG)          # one more, and another minute
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.WAIT)
        self.clock.now = 122
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.OK)

    def test_setting_it_ends_the_wait(self):
        self.a.set('quadra 700')
        for _ in range(5):
            self.a.try_password('no')
        self.a.set('performa')
        self.assertEqual(self.a.try_password('performa'), web_auth.OK)

    def test_its_on_the_card_before_it_takes_the_old_files_place(self):
        # A power cut must not leave an empty file, which reads as no password
        calls = []
        real_fsync, real_replace = os.fsync, os.replace
        os.fsync = lambda fd: calls.append('fsync') or real_fsync(fd)
        os.replace = lambda a, b: calls.append('replace') or real_replace(a, b)
        try:
            self.assertTrue(self.a.set('quadra 700'))
            self.assertEqual(calls, ['fsync', 'replace', 'fsync'])      # the file, then the folder
            calls.clear()
            self.assertTrue(self.a.set(None))
            self.assertEqual(calls, ['fsync'])
        finally:
            os.fsync, os.replace = real_fsync, real_replace

    def test_a_folder_that_wont_sync_doesnt_make_it_a_failure(self):
        # The change is made by then: saying it wasn't would sign the owner out
        # under a password they were told wasn't set
        real = os.fsync
        calls = []

        def second_fails(fd):
            calls.append(fd)
            if len(calls) % 2 == 0:
                raise OSError('input/output error')
            return real(fd)
        os.fsync = second_fails
        try:
            self.assertTrue(self.a.set('quadra 700'))
        finally:
            os.fsync = real
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.OK)
        os.fsync = lambda fd: (_ for _ in ()).throw(OSError('input/output error'))
        try:
            self.assertTrue(self.a.set(None))
        finally:
            os.fsync = real
        self.assertFalse(self.a.on())

    def test_a_write_that_fails_leaves_nothing_behind(self):
        self.a.set('quadra 700')
        real = os.replace

        def fails(a, b):
            raise OSError('no room')
        os.replace = fails
        try:
            self.assertFalse(self.a.set('performa'))
        finally:
            os.replace = real
        self.assertEqual(os.listdir(self.path.parent), ['web-password'])
        self.assertEqual(self.a.try_password('quadra 700'), web_auth.OK)

    def test_trying_a_password_doesnt_hold_up_other_requests(self):
        import hashlib
        import threading
        self.a.set('quadra 700')
        cookie = self.cookie()
        started, go = threading.Event(), threading.Event()
        real = hashlib.pbkdf2_hmac

        def slow(*args):
            started.set()
            go.wait(5)
            return real(*args)
        web_auth.hashlib.pbkdf2_hmac = slow
        try:
            result = []
            t = threading.Thread(target=lambda: result.append(self.a.try_password('quadra 700')))
            t.start()
            self.assertTrue(started.wait(5))
            done = []
            asking = threading.Thread(target=lambda: done.append(self.a.ok(cookie)))
            asking.start()
            asking.join(2)
            self.assertEqual(done, [True])      # answered while the hash was still going
            go.set()
            t.join(5)
            self.assertEqual(result, [web_auth.OK])
        finally:
            go.set()
            web_auth.hashlib.pbkdf2_hmac = real

    def test_a_password_set_meanwhile_isnt_let_in_by_the_old_one(self):
        import hashlib
        self.a.set('quadra 700')
        real = hashlib.pbkdf2_hmac
        other = web_auth.WebAuth(self.path, rounds=50)

        def swap(*args):
            out = real(*args)
            web_auth.hashlib.pbkdf2_hmac = real
            other.set('performa')       # from another program, as the installer does
            return out
        web_auth.hashlib.pbkdf2_hmac = swap
        try:
            self.assertEqual(self.a.try_password('quadra 700'), web_auth.WRONG)
        finally:
            web_auth.hashlib.pbkdf2_hmac = real
        self.assertEqual(self.a.try_password('performa'), web_auth.OK)

    def test_the_cookie_is_for_the_password_that_was_checked_or_set(self):
        key = self.a.set('quadra 700')
        self.assertEqual(self.a.cookie_for(key), self.a.cookie(True))
        result, checked = self.a.sign_in('quadra 700')
        self.assertEqual((result, checked), (web_auth.OK, key))
        self.assertEqual(self.a.sign_in('no'), (web_auth.WRONG, None))
        # Set again straight after: the key in hand is the old one, and no use
        self.a.set('performa')
        self.assertFalse(self.a.ok(self.a.cookie_for(checked).split(';')[0]))
        self.assertTrue(self.a.set(None) is True)
        self.assertIn('Max-Age=0', self.a.cookie_for(True))
        self.assertIn('Max-Age=0', self.a.cookie_for(None))
        self.assertEqual(self.a.sign_in('anything'), (web_auth.OK, None))

    def test_cant_be_saved(self):
        a = web_auth.WebAuth(self.path.parent / 'missing' / 'web-password', rounds=50)
        self.assertFalse(a.set('quadra 700'))
        self.assertFalse(a.on())

    def test_the_cookie(self):
        self.a.set('quadra 700')
        cookie = self.a.cookie(True)
        self.assertRegex(cookie, r'^mini=[0-9a-f]{64}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax$')
        self.assertEqual(self.a.cookie(False), 'mini=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax')


if __name__ == '__main__':
    unittest.main()
