#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for mac_settings.py: what the Settings web page shows and saves.

Run: python3 -m unittest test_mac_settings
"""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import mac_settings
import mini_link
import night_schedule as ns
from mac_setup import Config

ZONE_TAB = """\
# country\tcoordinates\tTZ\tcomments
US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)
DE\t+5230+01322\tEurope/Berlin\tmost of Germany
GB\t+513030-0000731\tEurope/London
"""


class FakeSystem:
    """Does what mini-link-apply and mini-link would, to the test's files."""

    def __init__(self, home, night_conf):
        self.home = Path(home)
        self.night_conf = night_conf
        self.calls = []
        self.chime_ok = True
        self.rename_ok = True

    def apply(self, *args):
        self.calls.append(('apply',) + args)
        if args[0] == 'night':
            on, start, end, level = args[1:]
            cfg = ns.NightConfig(bool(on), start, end, level)
            Path(self.night_conf).write_text(ns.format_config(cfg))
        return True

    def mini_link(self, config, *args, wait=None):
        self.calls.append(('mini_link',) + args)
        if args[0] == '--set-chime' and self.chime_ok:
            n = args[1]
            name = mini_link.CHIMES[n - 1][0] if n else mini_link.NO_CHIME
            (self.home / '.macintosh_chime').write_text(name + '\n')
        return self.chime_ok

    def set_hostname(self, name):
        self.calls.append(('hostname', name))
        return self.rename_ok


class Base(unittest.TestCase):

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.home = tmp / 'home'
        self.home.mkdir()
        (self.home / '.macintosh_chime').write_text('Macintosh II\n')
        self.night_conf = tmp / 'brightness-control'
        self.night_conf.write_text('NIGHT_DIM=1\nNIGHT_FROM=22:00\nNIGHT_UNTIL=07:00\nNIGHT_LEVEL=20\n')
        state = tmp / 'macintosh-mini.conf'
        state.write_text('VERSION=1.13.0\nMACLOCK=1\n')
        self.sys = FakeSystem(self.home, self.night_conf)
        config = Config(user='mac', home=str(self.home), emulator='basilisk', prefs='')
        self.s = mac_settings.Settings(
            config, self.sys, parts=(ns, mini_link), night_conf=str(self.night_conf),
            install_state=str(state), hostname='macintosh-mini-4e2a', zone='Europe/Berlin',
            tabs=(ZONE_TAB, ZONE_TAB),
            now=datetime(2026, 6, 21, 12, tzinfo=ZoneInfo('Europe/Berlin')))

    def form(self, **changes):
        """The form as the page would send it unchanged, then `changes`."""
        r = self.s.read()
        f = {'hostname': r['hostname'], 'chime': r['chime'], 'tz': r['zone'],
             'dim_from': str(r['dim_from']), 'dim_until': str(r['dim_until']),
             'dim_level': str(r['dim_level'])}
        if r['dim_on']:
            f['dim_on'] = '1'
        f.update(changes)
        return {k: v for k, v in f.items() if v is not None}


class Names(unittest.TestCase):

    def test_tidied_as_the_esp32_does(self):
        self.assertEqual(mac_settings.clean_hostname(' Kitchen Mac '), 'kitchen-mac')
        self.assertEqual(mac_settings.clean_hostname('my_mini'), 'my-mini')
        self.assertEqual(mac_settings.clean_hostname('a' * 32), 'a' * 32)

    def test_refused(self):
        for bad in ('', '   ', 'a' * 33, '-mini', 'mini-', 'mini.local', 'café', 'a;reboot', 'a\nb'):
            self.assertIsNone(mac_settings.clean_hostname(bad), bad)

    def test_time_text(self):
        self.assertEqual(mac_settings.time_text(0), '12:00 AM')
        self.assertEqual(mac_settings.time_text(22 * 60), '10:00 PM')
        self.assertEqual(mac_settings.time_text(12 * 60 + 5), '12:05 PM')


class Read(Base):

    def test_what_the_page_shows(self):
        r = self.s.read()
        self.assertEqual(r['hostname'], 'macintosh-mini-4e2a')
        self.assertEqual(r['chime'], 'StartupMacII')
        self.assertEqual(r['chimes'][0], ('StartupMacI', 'Macintosh I (1984)'))
        self.assertEqual(r['zone'], 'Europe/Berlin')
        self.assertEqual(r['zones'], ['America/New_York', 'Europe/Berlin', 'Europe/London'])
        self.assertEqual((r['dim_on'], r['dim_from'], r['dim_until'], r['dim_level']),
                         (True, 22 * 60, 7 * 60, 20))
        self.assertTrue(r['sun_known'])
        self.assertEqual(r['note'], 'Turn the dial to override the schedule.')
        self.assertEqual(r['version'], '1.13.0')

    def test_no_chime(self):
        (self.home / '.macintosh_chime').write_text('None\n')
        self.assertEqual(self.s.read()['chime'], '')

    def test_note_gives_tonights_times_for_sunset(self):
        self.night_conf.write_text('NIGHT_DIM=1\nNIGHT_FROM=sunset\nNIGHT_UNTIL=07:00\nNIGHT_LEVEL=20\n')
        self.assertRegex(self.s.read()['note'],
                         r'^Tonight 9:\d\d PM to 7:00 AM\. Turn the dial to override the schedule\.$')

    def test_a_broken_settings_file_reads_as_the_defaults(self):
        self.night_conf.write_text('NIGHT_LEVEL=900\n')
        self.assertFalse(self.s.read()['dim_on'])


class Save(Base):

    def test_saving_unchanged_changes_nothing(self):
        r = self.s.save(self.form())
        self.assertEqual(self.sys.calls, [])
        self.assertNotIn('error', r)
        self.assertEqual((r['hostname'], r['old_hostname'], r['chime']),
                         ('macintosh-mini-4e2a', 'macintosh-mini-4e2a', 'StartupMacII'))

    def test_night_dimming(self):
        r = self.s.save(self.form(dim_on=None, dim_from='sunset', dim_until='390', dim_level='35'))
        self.assertEqual(self.sys.calls, [('apply', 'night', 0, ns.SUNSET, 390, 35)])
        self.assertRegex(r['note'], r'^Tonight 9:\d\d PM to 6:30 AM\.')

    def test_bad_dimming_values_leave_it_as_it_was(self):
        self.s.save(self.form(dim_from='sunrise', dim_until='1440', dim_level='lots'))
        self.assertEqual(self.sys.calls, [])

    def test_dim_level_is_kept_in_range(self):
        self.s.save(self.form(dim_level='250'))
        self.assertEqual(self.sys.calls, [('apply', 'night', 1, 22 * 60, 7 * 60, 100)])

    def test_time_zone(self):
        self.s.save(self.form(tz='America/New_York'))
        self.assertEqual(self.sys.calls, [('apply', 'zone', 'America/New_York')])
        self.assertEqual(self.s.read()['zone'], 'America/New_York')

    def test_a_zone_not_in_the_list_is_ignored(self):
        self.s.save(self.form(tz='../../etc/passwd'))
        self.assertEqual(self.sys.calls, [])

    def test_chime(self):
        r = self.s.save(self.form(chime='StartupMacQuadra'))
        self.assertEqual(self.sys.calls, [('mini_link', '--set-chime', 4)])
        self.assertEqual(r['chime'], 'StartupMacQuadra')

    def test_no_chime(self):
        r = self.s.save(self.form(chime=''))
        self.assertEqual(self.sys.calls, [('mini_link', '--set-chime', 0)])
        self.assertEqual(r['chime'], '')

    def test_an_unknown_chime_is_ignored(self):
        self.s.save(self.form(chime='../../etc/passwd'))
        self.assertEqual(self.sys.calls, [])

    def test_a_chime_that_wont_download_says_so_and_stays(self):
        self.sys.chime_ok = False
        r = self.s.save(self.form(chime='StartupMacQuadra', dim_level='35'))
        self.assertEqual(r['error'], "The chime didn't change: it couldn't be downloaded. "
                                     'The other settings were saved.')
        self.assertEqual(r['chime'], 'StartupMacII')
        self.assertNotIn('bad_name', r)
        self.assertIn(('apply', 'night', 1, 22 * 60, 7 * 60, 35), self.sys.calls)

    def test_rename(self):
        r = self.s.save(self.form(hostname='Kitchen Mac'))
        self.assertEqual(self.sys.calls, [('hostname', 'kitchen-mac')])
        self.assertEqual((r['old_hostname'], r['hostname']), ('macintosh-mini-4e2a', 'kitchen-mac'))

    def test_a_bad_name_is_refused_and_the_rest_saved(self):
        r = self.s.save(self.form(hostname='kitchen.mac', dim_level='35'))
        self.assertEqual(self.sys.calls, [('apply', 'night', 1, 22 * 60, 7 * 60, 35)])
        self.assertEqual(r['bad_name'], 'kitchen.mac')
        self.assertEqual(r['hostname'], 'macintosh-mini-4e2a')
        self.assertEqual(r['error'], "The name didn't change. Use up to 32 letters, numbers and hyphens, "
                                     'with no hyphen at either end. The other settings were saved.')

    def test_a_rename_that_fails_says_so(self):
        self.sys.rename_ok = False
        r = self.s.save(self.form(hostname='kitchen'))
        self.assertEqual(r['hostname'], 'macintosh-mini-4e2a')
        self.assertIn("couldn't take it", r['error'])
        self.assertEqual(r['bad_name'], 'kitchen')

    def test_play(self):
        self.s.play('StartupMacLC')
        self.s.play('nonsense')
        self.s.play('')
        self.assertEqual(self.sys.calls, [('mini_link', '--play', 3)])


class Available(unittest.TestCase):

    def test_not_until_mini_link_is_installed(self):
        s = mac_settings.Settings(Config('mac', '/home/mac', 'basilisk', ''), None)
        real = mac_settings.load_parts
        self.addCleanup(setattr, mac_settings, 'load_parts', real)

        def missing():
            raise FileNotFoundError('/usr/local/bin/mini-link')
        mac_settings.load_parts = missing
        self.assertFalse(s.available())
        mac_settings.load_parts = real      # the installer got to it
        self.assertTrue(s.available())
        self.assertIs(s.parts[0], ns)

    def test_mini_link_loads_from_where_the_installer_puts_it(self):
        here = Path(__file__).resolve().parent
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'mini-link').write_text((here / 'mini_link.py').read_text())
        import sys
        saved = sys.modules.pop('mini_link')
        path = list(sys.path)
        self.addCleanup(sys.modules.__setitem__, 'mini_link', saved)
        self.addCleanup(setattr, sys, 'path', path)
        sys.path = [p for p in sys.path if Path(p or '.').resolve() != here]
        _, link = mac_settings.load_parts(str(tmp), str(tmp / 'mini-link'))
        self.assertEqual(link.__file__, str(tmp / 'mini-link'))
        self.assertEqual(len(link.CHIMES), 8)


if __name__ == '__main__':
    unittest.main()
