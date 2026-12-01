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
