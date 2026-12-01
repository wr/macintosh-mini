#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the setup pages in mac_setup_web.py, against a real local server.

Run: python3 -m unittest test_mac_setup_web
"""

import http.client
import http.server
import threading
import unittest
from pathlib import Path
import urllib.parse

import mac_setup_web as web
from test_mac_setup_rom import make_rom

GUIDE = ('Need a ROM? <a href="https://www.redundantrobot.com/sheepshaver">Redundant Robot\'s '
         'emulator guide</a> explains which one to use and where to find it. The <b>Performa ROM</b> works best.')


class FakeController:
    def __init__(self, phase='hotspot', needs_password=True, error=None):
        self.s = {'phase': phase, 'reason': 'first-run', 'ssid': 'Macintosh Mini 4E2A',
                  'networks': ['Home', 'Cafe <3'], 'needs_password': needs_password,
                  'error': error, 'network': 'Home', 'hostname': 'macintosh-mini-4e2a',
                  'url': 'http://macintosh-mini-4e2a.local/', 'ip': '192.168.1.23'}
        self.wifi = []
        self.roms = []
        self.rom_error = None

    def state(self):
        return dict(self.s)

    def submit_wifi(self, req):
        self.wifi.append(req)

    def submit_rom(self, data):
        self.roms.append(data)
        return self.rom_error


class Server(unittest.TestCase):

    def start(self, **kw):
        self.ctl = FakeController(**kw)
        self.server = web.make_server(self.ctl, port=0, host='127.0.0.1')
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, host='10.42.0.1', headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        h = {'Host': host}
        h.update(headers or {})
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read().decode('utf-8', 'replace')
        conn.close()
        return r, data

    def post_form(self, path, fields, headers=None, **kw):
        body = urllib.parse.urlencode(fields)
        return self.request('POST', path, body, headers=dict(
            {'Content-Type': 'application/x-www-form-urlencoded'}, **(headers or {})), **kw)


class Portal(Server):

    def test_portal_lists_networks(self):
        self.start()
        r, page = self.request('GET', '/')
        self.assertEqual(r.status, 200)
        self.assertIn('Home', page)
        self.assertIn('Cafe &lt;3', page)   # escaped
        self.assertIn('name="mac_password"', page)

    def test_portal_says_plainly_what_the_password_is(self):
        self.start()
        self.ctl.s['user'] = 'mac'
        _, page = self.request('GET', '/')
        self.assertIn('<label for="mp">Password for the Raspberry Pi</label>', page)
        self.assertIn('<label for="mp2">Retype password</label>', page)
        self.assertIn('This is the password for the Linux system running under the emulator, '
                      'signed in as <b>mac</b>. Used for SSH and system-level actions.', page)
        # set apart from the Wi-Fi fields by a rule
        self.assertRegex(page, r'name="password"[^>]*><div style="[^"]*border-top:1px solid[^"]*">'
                               r'<label for="mp">')

    def test_portal_hides_password_fields_when_not_needed(self):
        self.start(needs_password=False)
        _, page = self.request('GET', '/')
        self.assertNotIn('name="mac_password"', page)

    def test_portal_shows_last_error(self):
        self.start(error="Couldn't join Home. Check the password and try again.")
        _, page = self.request('GET', '/')
        self.assertIn('Couldn&#x27;t join Home.', page)

    def test_captive_probe_redirects(self):
        self.start()
        r, _ = self.request('GET', '/hotspot-detect.html', host='captive.apple.com')
        self.assertEqual(r.status, 302)
        self.assertEqual(r.getheader('Location'), 'http://10.42.0.1/')
        r, _ = self.request('GET', '/generate_204', host='connectivitycheck.gstatic.com')
        self.assertEqual(r.status, 302)

    def test_connect_bad_wifi_password_length(self):
        self.start()
        r, page = self.post_form('/connect', {'network': 'Home', 'password': 'short',
                                              'mac_password': 'applepie', 'mac_password2': 'applepie'})
        self.assertEqual(r.status, 200)
        self.assertIn('8 to 63 characters', page)
        self.assertEqual(self.ctl.wifi, [])

    def test_connect_passwords_must_match(self):
        self.start()
        _, page = self.post_form('/connect', {'network': 'Home', 'password': 'hunter222',
                                              'mac_password': 'applepie', 'mac_password2': 'applepiE'})
        self.assertIn('don&#x27;t match', page)
        self.assertEqual(self.ctl.wifi, [])

    def test_connect_ok_calls_controller_and_shows_connecting(self):
        self.start()
        _, page = self.post_form('/connect', {'network': 'Home', 'password': 'hunter222',
                                              'mac_password': 'applepie', 'mac_password2': 'applepie',
                                              'tz': 'Europe/Berlin'})
        self.assertIn('Joining <b>Home</b>', page)
        req = self.ctl.wifi[0]
        self.assertEqual((req.ssid, req.wifi_password, req.hidden, req.mac_password, req.timezone),
                         ('Home', 'hunter222', False, 'applepie', 'Europe/Berlin'))

    def test_connect_typed_network_is_hidden(self):
        self.start(needs_password=False)
        self.post_form('/connect', {'network': '', 'other': 'Attic', 'password': ''})
        self.assertEqual((self.ctl.wifi[0].ssid, self.ctl.wifi[0].hidden), ('Attic', True))


class Polish(Server):
    """Fixes from trying the pages on an iPhone."""

    def test_buttons_have_visible_text(self):
        self.start()
        _, page = self.request('GET', '/')
        self.assertRegex(page, r'input,select,button\{[^}]*color:var\(--ink\)')
        self.assertIn('color-scheme" content="light"', page)

    def test_other_name_box_hidden_until_other_chosen(self):
        self.start()
        _, page = self.request('GET', '/')
        self.assertIn('id="otherbox" hidden', page)
        self.assertIn('otherbox', page.split('<script>')[1])

    def test_other_name_box_shown_when_no_networks_found(self):
        self.start()
        self.ctl.s['networks'] = []
        _, page = self.request('GET', '/')
        self.assertIn('id="otherbox"', page)
        self.assertNotIn('id="otherbox" hidden', page)

    def test_connecting_page_says_the_network_goes_away(self):
        self.start()
        _, page = self.post_form('/connect', {'network': 'Home', 'password': 'hunter222',
                                              'mac_password': 'applepie', 'mac_password2': 'applepie'})
        self.assertNotIn('how it went', page)
        self.assertIn('Joining <b>Home</b>', page)
        self.assertIn('goes away', page)


class ParseForm(unittest.TestCase):

    def parse(self, fields, needs_password=False):
        return web.parse_connect_form(urllib.parse.urlencode(fields).encode(), needs_password)

    def test_no_network(self):
        with self.assertRaises(web.FormError):
            self.parse({'network': '', 'other': ''})

    def test_long_ssid(self):
        with self.assertRaises(web.FormError):
            self.parse({'network': 'x' * 33})

    def test_picked_network_wins_over_leftover_typed_name(self):
        r = self.parse({'network': 'Home', 'other': 'Attic'})
        self.assertEqual((r.ssid, r.hidden), ('Home', False))

    def test_hex_psk_allowed(self):
        self.assertEqual(self.parse({'network': 'Home', 'password': 'a' * 64}).wifi_password, 'a' * 64)

    def test_mac_password_required(self):
        with self.assertRaises(web.FormError):
            self.parse({'network': 'Home'}, needs_password=True)

    def test_mac_password_newline_rejected(self):
        with self.assertRaises(web.FormError):
            self.parse({'network': 'Home', 'mac_password': 'ab\ncd', 'mac_password2': 'ab\ncd'},
                       needs_password=True)

    def test_bad_timezone_dropped(self):
        self.assertIsNone(self.parse({'network': 'Home', 'tz': '../../etc'}).timezone)


class RomPage(Server):

    def test_rom_page_has_guide_link_copy(self):
        self.start(phase='rom')
        r, page = self.request('GET', '/', host='macintosh-mini-4e2a.local')
        self.assertEqual(r.status, 200)
        self.assertIn(GUIDE, page)

    def test_rom_upload_ok(self):
        self.start(phase='rom')
        data = make_rom(512 * 1024)
        _, page = self.request('POST', '/rom', body=data, host='192.168.1.23')
        self.assertEqual(self.ctl.roms, [data])
        self.assertIn('chime', page)

    def test_rom_upload_error_shown(self):
        self.start(phase='rom')
        self.ctl.rom_error = "That file isn't a Mac ROM."
        _, page = self.request('POST', '/rom', body=b'nope', host='192.168.1.23')
        self.assertIn('That file isn&#x27;t a Mac ROM.', page)

    def test_rom_url_rejects_non_http(self):
        self.start(phase='rom')
        _, page = self.post_form('/rom-url', {'url': 'file:///etc/passwd'}, host='192.168.1.23')
        self.assertIn('http://', page)
        self.assertEqual(self.ctl.roms, [])

    def test_rom_url_fetches(self):
        data = make_rom(512 * 1024)
        url = self.serve_bytes(data)
        self.start(phase='rom')
        self.post_form('/rom-url', {'url': url}, host='192.168.1.23')
        self.assertEqual(self.ctl.roms, [data])

    def test_rom_url_too_big(self):
        url = self.serve_bytes(bytes(17 * 1024 * 1024))
        self.start(phase='rom')
        _, page = self.post_form('/rom-url', {'url': url}, host='192.168.1.23')
        self.assertIn('That file is too big to be a ROM.', page)
        self.assertEqual(self.ctl.roms, [])

    def test_rom_upload_too_big(self):
        self.start(phase='rom')
        r, page = self.request('POST', '/rom', body=b'', host='192.168.1.23',
                               headers={'Content-Length': str(17 * 1024 * 1024)})
        self.assertIn('too big', page)
        self.assertEqual(self.ctl.roms, [])

    def serve_bytes(self, payload):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f'http://127.0.0.1:{srv.server_address[1]}/1mbMacrom.zip'


class Phases(Server):

    def test_off_phase_404(self):
        self.start(phase='off')
        r, _ = self.request('GET', '/')
        self.assertEqual(r.status, 404)

    def test_connect_not_allowed_on_rom_phase(self):
        self.start(phase='rom')
        r, _ = self.post_form('/connect', {'network': 'Home'}, host='192.168.1.23')
        self.assertEqual(r.status, 404)
        self.assertEqual(self.ctl.wifi, [])



class SettingsPage(Server):
    """Once the Mac is running: its Settings page, saved in place."""

    def start_settings(self):
        import test_mac_settings
        case = test_mac_settings.Base()
        case.setUp()
        self.start(phase='off')
        self.ctl.settings = self.settings = case.s
        self.sys = case.sys
        self.form = case.form

    def save(self, fields, host='192.168.1.23', headers=None, json_answer=True):
        h = {'Content-Type': 'application/x-www-form-urlencoded'}
        if json_answer:
            h['Accept'] = 'application/json'
        h.update(headers or {})
        r, data = self.request('POST', '/settings', urllib.parse.urlencode(fields), host=host, headers=h)
        if json_answer and r.status == 200:
            import json
            data = json.loads(data)
        return r, data

    def test_nothing_without_settings(self):
        self.start(phase='off')
        r, _ = self.request('GET', '/', host='192.168.1.23')
        self.assertEqual(r.status, 404)
        r, _ = self.post_form('/settings', {'hostname': 'x'}, host='192.168.1.23')
        self.assertEqual(r.status, 404)

    def test_not_during_setup(self):
        self.start_settings()
        self.ctl.s['phase'] = 'rom'
        _, page = self.request('GET', '/', host='192.168.1.23')
        self.assertIn('Add a ROM', page)
        r, _ = self.save(self.form())
        self.assertEqual(r.status, 404)

    def test_page_shows_what_is_set(self):
        self.start_settings()
        r, page = self.request('GET', '/', host='192.168.1.23')
        self.assertEqual(r.status, 200)
        self.assertIn('<h1>Settings</h1>', page)
        self.assertIn('value="macintosh-mini-4e2a"', page)
        self.assertIn('<option value="StartupMacII" selected>Macintosh II (1987)</option>', page)
        self.assertIn('<option selected>Europe/Berlin</option>', page)
        self.assertIn('name="dim_on" type="checkbox" value="1" checked', page)
        self.assertIn('<option value="1320" selected>10:00 PM</option>', page)
        self.assertIn('<option value="420" selected>7:00 AM</option>', page)
        self.assertIn('value="20" style="--f:0.20"', page)
        self.assertIn('Version 1.13.0', page)
        self.assertIn('fetch("/settings"', page)        # web_settings.js
        self.assertNotIn('class="toast', page)

    def test_a_zone_the_list_lacks_is_still_the_one_shown(self):
        self.start_settings()
        self.settings._zone = 'Etc/UTC'
        _, page = self.request('GET', '/', host='192.168.1.23')
        self.assertIn('<option selected>Etc/UTC</option>', page)

    def test_a_time_between_half_hours_gets_its_own_line(self):
        self.start_settings()
        Path(self.settings.night_conf).write_text(
            'NIGHT_DIM=1\nNIGHT_FROM=22:10\nNIGHT_UNTIL=sunrise\nNIGHT_LEVEL=20\n')
        _, page = self.request('GET', '/', host='192.168.1.23')
        self.assertIn('<option value="1320">10:00 PM</option><option value="1330" selected>10:10 PM</option>', page)
        self.assertIn('<option value="sunrise" selected>Sunrise</option>', page)

    def test_save_in_place(self):
        self.start_settings()
        r, j = self.save(self.form(dim_level='35', chime='StartupMacQuadra'))
        self.assertEqual(r.getheader('Content-Type'), 'application/json')
        self.assertEqual(j, {'hostname': 'macintosh-mini-4e2a', 'chime': 'StartupMacQuadra',
                             'note': 'Turn the dial to override the schedule.'})
        self.assertEqual(self.sys.calls, [('apply', 'night', 1, 1320, 420, 35),
                                          ('mini_link', '--set-chime', 4)])

    def test_save_without_the_script_shows_the_page_again(self):
        self.start_settings()
        r, page = self.save(self.form(dim_level='35'), json_answer=False)
        self.assertEqual(r.status, 200)
        self.assertIn('<div class="toast ok" role="status"><span>Saved</span></div>', page)
        self.assertIn('value="35"', page)

    def test_bad_name(self):
        self.start_settings()
        _, j = self.save(self.form(hostname='kitchen.mac'))
        self.assertIs(j['bad_name'], True)
        self.assertIn("The name didn't change.", j['error'])
        self.assertEqual(j['hostname'], 'macintosh-mini-4e2a')
        _, page = self.save(self.form(hostname='<kitchen>'), json_answer=False)
        self.assertIn('class="bad" aria-invalid="true" value="&lt;kitchen&gt;"', page)
        self.assertIn('class="toast bad" role="alert"', page)

    def test_rename_by_address_stays_put(self):
        self.start_settings()
        _, j = self.save(self.form(hostname='Kitchen Mac'))
        self.assertEqual(j['hostname'], 'kitchen-mac')
        self.assertNotIn('go', j)
        self.assertEqual(self.ctl.hostname, 'kitchen-mac')

    def test_rename_by_name_moves_to_the_new_name(self):
        self.start_settings()
        self.addCleanup(setattr, web.time, 'sleep', web.time.sleep)
        web.time.sleep = lambda s: None
        _, j = self.save(self.form(hostname='kitchen'), host='Macintosh-Mini-4E2A.local')
        self.assertEqual(j['go'], 'http://kitchen.local/?saved')
        _, page = self.request('GET', '/?saved', host='kitchen.local')
        self.assertIn('<span>Saved</span>', page)

    def test_play(self):
        self.start_settings()
        r, text = self.post_form('/play', {'chime': 'StartupMacLC'}, host='192.168.1.23')
        self.assertEqual((r.status, text), (200, 'ok'))
        self.assertEqual(self.sys.calls, [('mini_link', '--play', 3)])

    def test_only_the_minis_own_page_can_save(self):
        self.start_settings()
        changed = self.form(dim_level='35')
        # another site's page posting here, and a name pointed at the Mini
        for host, headers in (('192.168.1.23', {'Origin': 'http://evil.example'}),
                              ('192.168.1.23', {'Origin': 'null'}),
                              ('evil.example', {'Origin': 'http://evil.example'}),
                              ('evil.example', {})):
            r, _ = self.save(changed, host=host, headers=headers)
            self.assertEqual(r.status, 403, (host, headers))
            r, _ = self.post_form('/play', {'chime': 'StartupMacLC'}, host=host, headers=headers)
            self.assertEqual(r.status, 403, (host, headers))
        self.assertEqual(self.sys.calls, [])
        for host, headers in (('192.168.1.23', {'Origin': 'http://192.168.1.23'}),
                              ('macintosh-mini-4e2a.local', {'Origin': 'http://macintosh-mini-4e2a.local'}),
                              ('macintosh-mini-4e2a.lan', {'Origin': 'http://macintosh-mini-4e2a.lan'}),
                              ('macintosh-mini-4e2a', {})):
            r, _ = self.save(changed, host=host, headers=headers)
            self.assertEqual(r.status, 200, (host, headers))


if __name__ == '__main__':
    unittest.main()
