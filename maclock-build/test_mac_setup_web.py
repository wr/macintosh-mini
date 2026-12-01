#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the setup pages in mac_setup_web.py, against a real local server.

Run: python3 -m unittest test_mac_setup_web
"""

import http.client
import http.server
import threading
import time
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



class WebPassword(Server):
    """The web page password: with one set, everything asks for a sign-in."""

    H = '192.168.1.23'

    def start_password(self, password='quadra 700', **kw):
        import tempfile
        import web_auth
        SettingsPage.start_settings(self)
        self.auth = self.ctl.web_auth = web_auth.WebAuth(Path(tempfile.mkdtemp()) / 'web-password', rounds=50)
        if password:
            self.auth.set(password)

    def signed_in(self):
        return {'Cookie': self.auth.cookie(True).split(';')[0]}

    def password(self, fields, headers=None):
        import json
        r, data = self.post_form('/password', fields, host=self.H, headers=headers)
        return r, json.loads(data)

    def test_the_settings_row(self):
        self.start_password(None)
        r, text = self.request('GET', '/', host=self.H)
        self.assertEqual(r.status, 200)
        self.assertIn('<span>Web page password</span>', text)
        self.assertIn('<span class="muted" id="pwstate">Off</span><button id="pwset" type="button">Set…</button>', text)
        self.assertIn('<button id="out" class="linkbtn" type="button" hidden>Sign Out</button>', text)
        self.assertIn('<label for="pw" id="pwlabel">Password</label>', text)
        self.assertIn('hidden>Turn Off</button>', text)
        self.auth.set('quadra 700')
        r, text = self.request('GET', '/', host=self.H, headers=self.signed_in())
        self.assertIn('id="pwstate">On</span><button id="pwset" type="button">Change…</button>', text)
        self.assertIn('<button id="out" class="linkbtn" type="button">Sign Out</button>', text)
        self.assertIn('<label for="pw" id="pwlabel">New password</label>', text)
        self.assertIn('style="margin-right:auto">Turn Off</button>', text)

    def test_every_page_and_request_asks_for_a_sign_in(self):
        self.start_password()
        r, text = self.request('GET', '/', host=self.H)
        self.assertEqual(r.status, 200)
        self.assertIn('<title>Sign In</title>', text)
        self.assertIn('action="/signin"', text)
        self.assertIn('Forgot password?', text)
        self.assertNotIn('id="sform"', text)
        for path in ('/about.json', '/disks.json', '/screen'):
            r, text = self.request('GET', path, host=self.H)
            self.assertEqual((r.status, text), (401, 'Sign in first.'), path)
        # An address the browser goes to itself, a disk's copy included: on to Sign In
        for path in ('/anything', '/disks/copy?file=x&key=y'):
            r, _ = self.request('GET', path, host=self.H)
            self.assertEqual((r.status, r.getheader('Location')), (302, '/'), path)
        for path in ('/settings', '/play', '/password', '/disks/delete', '/rom', '/rom-url'):
            r, text = self.post_form(path, {'pw': 'mine now', 'off': '1', 'chime': 'StartupMacLC'}, host=self.H)
            self.assertEqual((r.status, text), (401, 'Sign in first.'), path)
        self.assertEqual(self.sys.calls, [])
        self.assertEqual(self.auth.try_password('quadra 700'), 'ok')

    def test_sign_in(self):
        self.start_password()
        r, text = self.post_form('/signin', {'password': 'quadra 800'}, host=self.H)
        self.assertEqual(r.status, 200)
        self.assertIn('<div class="err">That isn&#x27;t the password.</div>', text)
        self.assertIsNone(r.getheader('Set-Cookie'))
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host=self.H)
        self.assertEqual((r.status, r.getheader('Location')), (303, '/'))
        cookie = r.getheader('Set-Cookie')
        self.assertEqual(cookie, self.auth.cookie(True))
        r, text = self.request('GET', '/', host=self.H, headers={'Cookie': cookie.split(';')[0]})
        self.assertIn('id="sform"', text)
        r, _ = self.save(self.form(dim_level='35'), headers={'Cookie': cookie.split(';')[0]})
        self.assertEqual(r.status, 200)

    def test_only_the_minis_own_page_signs_in_or_out(self):
        # Another site's page could use up the wrong tries and keep the owner out
        self.start_password()
        for host, headers in ((self.H, {'Origin': 'http://evil.example'}), (self.H, {'Origin': 'null'}),
                              ('evil.example', {})):
            for _ in range(6):
                r, _ = self.post_form('/signin', {'password': 'no'}, host=host, headers=headers)
                self.assertEqual(r.status, 403, (host, headers))
            r, _ = self.post_form('/signout', {}, host=host, headers=dict(headers, **self.signed_in()))
            self.assertEqual((r.status, r.getheader('Set-Cookie')), (403, None), (host, headers))
        for host, headers in ((self.H, {'Origin': f'http://{self.H}'}),
                              ('macintosh-mini-4e2a.local', {'Origin': 'http://macintosh-mini-4e2a.local'}),
                              ('macintosh-mini-4e2a.lan', {})):
            r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host=host, headers=headers)
            self.assertEqual((r.status, r.getheader('Set-Cookie')), (303, self.auth.cookie(True)), (host, headers))

    def test_sign_in_goes_by_the_minis_name_as_it_is_now(self):
        # Renamed outside the page: the service still remembers the old name
        self.start_password()
        self.settings._hostname = 'kitchen-mac'
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host='kitchen-mac.local',
                              headers={'Origin': 'http://kitchen-mac.local'})
        self.assertEqual(r.status, 303)
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host='macintosh-mini-4e2a.local')
        self.assertEqual(r.status, 403)
        # While setting up there are no settings to ask: the name setup shows
        self.ctl.s['phase'] = 'rom'
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host='macintosh-mini-4e2a.local')
        self.assertEqual(r.status, 303)

    def test_opened_by_an_ipv6_address(self):
        self.start_password()
        for host in ('[fd00::1234]', '[fd00::1234]:80'):
            r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host=host,
                                  headers={'Origin': 'http://[fd00::1234]'})
            self.assertEqual(r.status, 303, host)
            r, _ = self.save(self.form(dim_level='35'), host=host, headers=self.signed_in())
            self.assertEqual(r.status, 200, host)
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host='[fd00::1234]',
                              headers={'Origin': 'http://evil.example'})
        self.assertEqual(r.status, 403)

    def test_a_big_upload_gets_its_answer_not_a_broken_connection(self):
        self.start_password()
        r, text = self.request('POST', '/disks/upload', b'x' * (3 * 1024 * 1024), host=self.H)
        self.assertEqual((r.status, text), (401, 'Sign in first.'))
        r, text = self.request('POST', '/rom', b'x' * (2 * 1024 * 1024), host=self.H)
        self.assertEqual((r.status, text), (401, 'Sign in first.'))

    def test_a_password_set_during_a_sign_in_doesnt_let_the_old_one_in(self):
        # The cookie is for the password that was checked, not the one set a moment later
        self.start_password()
        real = self.auth.sign_in

        def then_changed(password):
            out = real(password)
            self.auth.set('performa')
            return out
        self.auth.sign_in = then_changed
        r, _ = self.post_form('/signin', {'password': 'quadra 700'}, host=self.H)
        self.assertEqual(r.status, 303)
        cookie = r.getheader('Set-Cookie').split(';')[0]
        r, _ = self.request('GET', '/about.json', host=self.H, headers={'Cookie': cookie})
        self.assertEqual(r.status, 401)

    def test_too_many_wrong_passwords(self):
        self.start_password()
        for _ in range(5):
            self.post_form('/signin', {'password': 'no'}, host=self.H)
        r, text = self.post_form('/signin', {'password': 'quadra 700'}, host=self.H)
        self.assertIn('Too many wrong passwords. Wait a minute, then try again.', text)
        self.assertIsNone(r.getheader('Set-Cookie'))

    def test_sign_out(self):
        self.start_password()
        r, _ = self.post_form('/signout', {}, host=self.H, headers=self.signed_in())
        self.assertEqual((r.status, r.getheader('Location')), (303, '/'))
        self.assertIn('Max-Age=0', r.getheader('Set-Cookie'))
        self.assertTrue(self.auth.on())     # this browser only

    def test_setting_one(self):
        self.start_password(None)
        r, j = self.password({'pw': ''})
        self.assertEqual(j, {'password': False, 'error': 'Type a password.'})
        r, j = self.password({'pw': 'x' * 65})
        self.assertEqual(j, {'password': False, 'error': 'That password is too long. Use up to 64 characters.'})
        r, j = self.password({'pw': 'quadra 700'})
        self.assertEqual(j, {'password': True})
        self.assertEqual(r.getheader('Set-Cookie'), self.auth.cookie(True))     # the one who set it stays in
        self.assertEqual(self.auth.try_password('quadra 700'), 'ok')
        r, text = self.request('GET', '/', host=self.H)
        self.assertIn('<title>Sign In</title>', text)

    def test_changing_it_signs_the_others_out(self):
        self.start_password()
        other = self.signed_in()
        r, j = self.password({'pw': 'performa'}, headers=self.signed_in())
        self.assertEqual(j, {'password': True})
        r, _ = self.request('GET', '/about.json', host=self.H, headers=other)
        self.assertEqual(r.status, 401)

    def test_turning_it_off(self):
        self.start_password()
        r, j = self.password({'off': '1'}, headers=self.signed_in())
        self.assertEqual(j, {'password': False})
        self.assertIn('Max-Age=0', r.getheader('Set-Cookie'))
        r, text = self.request('GET', '/', host=self.H)
        self.assertIn('id="sform"', text)

    def test_only_the_minis_own_page_sets_it(self):
        self.start_password(None)
        r, _ = self.post_form('/password', {'pw': 'mine now'}, host=self.H, headers={'Origin': 'http://evil.example'})
        self.assertEqual(r.status, 403)
        self.assertFalse(self.auth.on())

    def test_the_hotspot_stays_open(self):
        # A Mini with a password can always be put back on a network
        self.start_password()
        self.ctl.s['phase'] = 'hotspot'
        r, text = self.request('GET', '/')
        self.assertIn('Set up Wi-Fi', text)
        r, text = self.post_form('/connect', {'network': 'Home', 'password': 'hunter2222', 'mac_password': 'abcd',
                                              'mac_password2': 'abcd'})
        self.assertIn('Connecting', text)
        self.ctl.s['phase'] = 'connecting'
        r, text = self.request('GET', '/', host=self.H)
        self.assertIn('Connecting', text)

    def test_the_rom_page_asks_too(self):
        self.start_password()
        self.ctl.s['phase'] = 'rom'
        r, text = self.request('GET', '/', host=self.H)
        self.assertIn('<title>Sign In</title>', text)
        r, text = self.request('GET', '/', host=self.H, headers=self.signed_in())
        self.assertIn('Add a ROM', text)

    def test_without_a_password_file_to_keep_nothing_changes(self):
        SettingsPage.start_settings(self)      # no web_auth at all
        r, text = self.request('GET', '/', host=self.H)
        self.assertIn('id="pwstate">Off</span>', text)
        r, text = self.post_form('/password', {'pw': 'x'}, host=self.H)
        self.assertEqual(r.status, 404)
        r, _ = self.post_form('/signin', {'password': 'x'}, host=self.H)
        self.assertEqual((r.status, r.getheader('Location')), (303, '/'))

    def save(self, *a, **kw):
        return SettingsPage.save(self, *a, **kw)


class DisksWindow(Server):
    """The Disks window's requests, against real files in a made-up home folder."""

    def start_disks(self):
        import test_mac_disks
        import test_mac_settings
        settings = test_mac_settings.Base()
        settings.setUp()
        case = test_mac_disks.Changing()
        case.setUp()
        self.start(phase='off')
        self.ctl.settings = settings.s
        self.ctl.disks = self.disks = case.d
        self.home, self.sys = case.home, case.sys
        self.H = '192.168.1.23'

    def get_json(self, path='/disks.json'):
        import json
        r, data = self.request('GET', path, host=self.H)
        return r, json.loads(data)

    def post_json(self, path, fields=None, **kw):
        import json
        r, data = self.post_form(path, fields or {}, host=kw.pop('host', self.H), **kw)
        return r, json.loads(data)

    def test_settings_page_has_the_window(self):
        self.start_disks()
        _, page = self.request('GET', '/', host=self.H)
        self.assertIn('<h1>Disks</h1>', page)
        self.assertIn('MiniDisks.window(document.getElementById("dbody"))', page)
        self.assertIn('.dr{', page)     # web_disks.css

    def test_no_window_without_disks(self):
        self.start_disks()
        self.ctl.disks = None
        _, page = self.request('GET', '/', host=self.H)
        self.assertNotIn('MiniDisks', page)
        r, _ = self.request('GET', '/disks.json', host=self.H)
        self.assertEqual(r.status, 404)
        r, j = self.post_json('/disks/restart')
        self.assertEqual(r.status, 404)

    def test_list(self):
        self.start_disks()
        r, j = self.get_json()
        self.assertEqual(r.getheader('Content-Type'), 'application/json')
        self.assertEqual([d['name'] for d in j['disks']], ['Macintosh HD', 'System 7', 'Games', 'Spare'])
        self.assertEqual(j['job']['state'], 'idle')

    def test_upload_as_the_page_sends_it(self):
        from test_mac_disks import hfs
        self.start_disks()
        data = hfs('Uploaded', False, 2 * 1024 * 1024)
        half = len(data) // 2
        for at, last in ((0, '0'), (half, '1')):
            r, body = self.request('POST', '/disks/upload', data[at:at + half], host=self.H, headers={
                'X-Disk-Name': urllib.parse.quote('Up loaded.dsk'), 'X-Disk-Size': str(len(data)),
                'X-Disk-Offset': str(at), 'X-Disk-Done': str(at + half), 'X-Disk-Deflate': '0',
                'X-Disk-Last': last})
            self.assertEqual(r.status, 200)
        self.assertEqual(body, '{"file": "Up loaded.dsk"}')
        self.assertEqual((self.home / 'Up loaded.dsk').read_bytes(), data)

    def test_a_refused_upload_says_why(self):
        self.start_disks()
        r, body = self.request('POST', '/disks/upload', b'not a disk at all', host=self.H, headers={
            'X-Disk-Name': 'x.dmg', 'X-Disk-Size': '17', 'X-Disk-Last': '1'})
        self.assertIn('Mac OS X', body)

    def test_mount_delete_and_restart_from_a_disk(self):
        self.start_disks()

        def disk(name):
            return next(d for d in self.get_json()[1]['disks'] if d['name'] == name)
        self.assertEqual(self.post_json('/disks/mount', {'file': 'Spare.img', 'on': '1'})[1], {})
        self.assertEqual((disk('Spare')['mounted'], disk('Spare')['pending']), (True, True))
        self.post_json('/disks/mount', {'file': 'Spare.img', 'on': '0'})
        self.assertFalse(disk('Spare')['mounted'])
        self.assertEqual(self.post_json('/disks/delete', {'file': 'Games.dsk'})[1], {})
        self.assertTrue(disk('Games')['marked'])
        self.post_json('/disks/delete', {'file': 'Games.dsk', 'undo': '1'})
        self.assertEqual((disk('Games')['marked'], disk('Games')['mounted']), (False, True))
        self.post_json('/disks/delete', {'file': 'Games.dsk'})
        r, j = self.post_json('/disks/restart', {'file': 'System 7.hda'})
        self.assertEqual(j, {})
        self.assertEqual(self.sys.calls, ['restart'])
        self.assertEqual([d['name'] for d in self.get_json()[1]['disks']], ['System 7', 'Macintosh HD', 'Spare'])

    def test_errors_come_back_for_the_page(self):
        self.start_disks()
        _, j = self.post_json('/disks/restart', {'file': 'Games.dsk'})
        self.assertIn("can't start up", j['error'])
        _, j = self.post_json('/disks/link', {'url': 'file:///etc/passwd'})
        self.assertIn("doesn't look right", j['error'])
        r, j = self.post_json('/disks/format')
        self.assertEqual(r.status, 404)

    def test_copy(self):
        import gzip
        from test_mac_disks import hfs
        self.start_disks()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        key = self.get_json()[1]['key']
        conn.request('GET', f'/disks/copy?file=Games.dsk&key={key}', headers={'Host': self.H})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        self.assertEqual(r.getheader('Content-Encoding'), 'gzip')
        self.assertEqual(r.getheader('Content-Disposition'), "attachment; filename*=UTF-8''Games.dsk")
        self.assertEqual(gzip.decompress(data), hfs('Games', False))
        self.assertEqual(self.sys.calls, [('pause', True), ('pause', False)])
        self.assertEqual(self.get_json()[1]['job']['state'], 'done')
        r, _ = self.request('GET', f'/disks/copy?file=nonsense&key={key}', host=self.H)
        self.assertEqual(r.status, 409)

    def test_a_copy_is_only_for_the_disks_window(self):
        # A link on another site's page comes with the Mini's name and no word of where it's from
        self.start_disks()
        for path in ('/disks/copy?file=Games.dsk', '/disks/copy?file=Games.dsk&key=guess'):
            r, _ = self.request('GET', path, host=self.H)
            self.assertEqual(r.status, 403, path)
        self.assertEqual(self.sys.calls, [])
        self.assertEqual(self.get_json()[1]['job']['state'], 'idle')

    def test_a_copy_nobody_takes_lets_the_mac_carry_on(self):
        import os
        import socket
        import mac_setup_web
        self.start_disks()
        (self.home / 'Games.dsk').write_bytes(os.urandom(48 * 1024 * 1024))    # more than the sockets hold
        self.addCleanup(setattr, mac_setup_web, 'COPY_STALL_S', mac_setup_web.COPY_STALL_S)
        mac_setup_web.COPY_STALL_S = 0.3
        key = self.get_json()[1]['key']
        s = socket.create_connection(('127.0.0.1', self.port))
        self.addCleanup(s.close)
        s.sendall(f'GET /disks/copy?file=Games.dsk&key={key} HTTP/1.1\r\nHost: {self.H}\r\n\r\n'.encode())
        end = time.time() + 10      # and never reads
        while self.sys.calls != [('pause', True), ('pause', False)] and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(self.sys.calls, [('pause', True), ('pause', False)])
        self.assertEqual(self.get_json()[1]['job']['state'], 'failed')

    def test_only_the_minis_own_page(self):
        self.start_disks()
        for path in ('/disks/restart', '/disks/delete', '/disks/mount', '/disks/link', '/disks/upload'):
            r, _ = self.post_form(path, {'file': 'Games.dsk'}, host=self.H,
                                  headers={'Origin': 'http://evil.example'})
            self.assertEqual(r.status, 403, path)
        for path in ('/disks.json', '/disks/copy?file=Games.dsk'):
            r, _ = self.request('GET', path, host='evil.example')
            self.assertEqual(r.status, 403, path)
        self.assertEqual(self.sys.calls, [])

    def test_not_during_setup(self):
        self.start_disks()
        self.ctl.s['phase'] = 'rom'
        r, _ = self.request('GET', '/disks.json', host=self.H)
        self.assertEqual(r.status, 404)
        r, _ = self.post_form('/disks/restart', {}, host=self.H)
        self.assertEqual(r.status, 404)


class MacScreen(Server):
    """The Mac's screen on the page: its layout, System Stats and the WebSocket."""

    def start_screen(self):
        import mac_screen
        import test_mac_disks
        import test_mac_screen
        import test_mac_settings
        settings = test_mac_settings.Base()
        settings.setUp()
        disks = test_mac_disks.Changing()
        disks.setUp()
        self.start(phase='off')
        self.ctl.settings, self.ctl.disks = settings.s, disks.d
        self.readers = []

        def reader():
            self.readers.append(test_mac_screen.FakeReader())
            return self.readers[-1]
        self.ctl.screen = self.screen = mac_screen.Screen(reader, lambda: None)
        self.ctl.config = disks.d.config

        class Stats:
            def stats(self, home):
                return {'up': 3600, 'busy': 12, 'mac_busy': 34, 'mem': [100, 400], 'sd': [5, 30]}

            def emulator_running(self):
                return True
        self.ctl.system = Stats()
        self.H = '192.168.1.23'

    def test_the_page_puts_the_screen_beside_the_windows(self):
        self.start_screen()
        _, page = self.request('GET', '/', host=self.H)
        for part in ('<title>Macintosh Mini</title>', '<canvas id="scr" width="640" height="480"',
                     '<div class="win" id="set">', '<div class="win" id="disks">', '<legend>Raspberry Pi</legend>',
                     'id="a-mbusy"', 'new WebSocket(', 'MiniDisks.window(', '#desk{', '.dr{', 'id="sform"'):
            self.assertIn(part, page)
        self.assertNotIn('id="a-mmem"', page)        # no Mac OS memory to show on the Pi
        self.assertNotIn('Version 1.13.0', page)     # it's in System Stats here
        # every element the page's script looks up by id is on the page
        import re
        ids = set(re.findall(r'\$\("([a-z-]+)"\)', web.SCREEN_JS)) - {'a-mmem'}
        for ident in sorted(ids):
            self.assertIn(f'id="{ident}"', page, ident)

    def test_without_a_screen_the_page_is_as_before(self):
        self.start_screen()
        self.ctl.screen = None
        _, page = self.request('GET', '/', host=self.H)
        self.assertNotIn('<canvas', page)
        self.assertIn('Version 1.13.0', page)
        r, _ = self.request('GET', '/about.json', host=self.H)
        self.assertEqual(r.status, 404)

    def test_system_stats(self):
        import json
        self.start_screen()
        r, data = self.request('GET', '/about.json', host=self.H)
        j = json.loads(data)
        self.assertEqual(j['mac'], {'cpu': 0, 'on': True, 'busy': 34})
        self.assertEqual((j['esp'], j['sd'], j['up'], j['version']),
                         ({'busy': 12, 'mem': [100, 400]}, [5, 30], 3600, '1.13.0'))

    def socket(self, headers):
        import socket
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        self.addCleanup(s.close)
        lines = ['GET /screen HTTP/1.1'] + [f'{k}: {v}' for k, v in headers.items()]
        s.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode())
        return s

    def test_websocket(self):
        import struct
        import test_mac_screen
        self.start_screen()
        s = self.socket({'Host': self.H, 'Origin': f'http://{self.H}', 'Upgrade': 'websocket',
                         'Connection': 'Upgrade', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==',
                         'Sec-WebSocket-Version': '13'})
        data = b''
        while b'restart now' not in data:
            data += s.recv(4096)
        self.assertTrue(data.startswith(b'HTTP/1.1 101 '))
        self.assertIn(b'Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=', data)
        self.assertIn(b'\x81\x08watching', data)
        mask = b'\x05\x06\x07\x08'

        def say(text):
            s.sendall(bytes([0x81, 0x80 | len(text)]) + mask + bytes(c ^ mask[i & 3] for i, c in enumerate(text)))
        say(b'use')
        say(b'm 3 4')
        data = b''
        while b'using' not in data:
            data += s.recv(4096)
        self.screen.take(test_mac_screen.ms.frame_message(8, 6, 32, [(0, 6)], test_mac_screen.picture(2))[5:])
        data = b''
        while b'\x82' not in data:
            data += s.recv(4096)
        at = data.index(b'\x82')
        rows = test_mac_screen.unpack_page(data[at + 2:at + 2 + data[at + 1]])[5]
        self.assertEqual(rows[2], bytes([3]) * 32)
        s.close()
        for _ in range(100):
            if self.readers[0].ended:
                break
            time.sleep(0.02)
        self.assertTrue(self.readers[0].ended)       # nobody watching: nothing reading

    def test_only_the_minis_own_page_gets_the_screen(self):
        self.start_screen()
        ws = {'Upgrade': 'websocket', 'Connection': 'Upgrade', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ=='}
        for headers in ({'Host': self.H, 'Origin': 'http://evil.example'},
                        {'Host': 'evil.example', 'Origin': 'http://evil.example'},
                        {'Host': self.H}):      # a socket always says where it's from
            s = self.socket(dict(ws, **headers))
            answer = s.recv(4096)
            self.assertRegex(answer, rb'^HTTP/1.[01] 40[03] ', headers)
        r, _ = self.request('GET', '/about.json', host='evil.example')
        self.assertEqual(r.status, 403)
        r, _ = self.request('GET', '/screen', host=self.H)      # not a socket
        self.assertEqual(r.status, 400)
        self.assertEqual(self.readers, [])

    def test_the_screen_asks_for_a_sign_in_and_closes_when_the_password_changes(self):
        import tempfile
        import web_auth
        self.start_screen()
        auth = self.ctl.web_auth = web_auth.WebAuth(Path(tempfile.mkdtemp()) / 'web-password', rounds=50)
        auth.set('quadra 700')
        ws = {'Host': self.H, 'Origin': f'http://{self.H}', 'Upgrade': 'websocket', 'Connection': 'Upgrade',
              'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==', 'Sec-WebSocket-Version': '13'}
        s = self.socket(ws)
        self.assertRegex(s.recv(4096), rb'^HTTP/1.[01] 401 ')
        self.assertEqual(self.readers, [])
        s = self.socket(dict(ws, Cookie=auth.cookie(True).split(';')[0]))
        s.settimeout(10)
        data = b''
        while b'restart now' not in data:
            data += s.recv(4096)
        self.assertTrue(data.startswith(b'HTTP/1.1 101 '))
        auth.set('performa')
        data = b''
        while b'\x88\x02\x03\xf0' not in data:     # a close, 1008: within a couple of seconds
            more = s.recv(4096)
            self.assertTrue(more, 'closed without saying so')
            data += more
        self.assertEqual(self.screen.pages, [])     # its place is free at once, not when it hangs up
        s.close()

    def test_a_signed_out_screen_sends_nothing_more_to_the_mac(self):
        import tempfile
        import web_auth
        self.start_screen()
        auth = self.ctl.web_auth = web_auth.WebAuth(Path(tempfile.mkdtemp()) / 'web-password', rounds=50)
        auth.set('quadra 700')
        s = self.socket({'Host': self.H, 'Origin': f'http://{self.H}', 'Upgrade': 'websocket',
                         'Connection': 'Upgrade', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==',
                         'Sec-WebSocket-Version': '13', 'Cookie': auth.cookie(True).split(';')[0]})
        s.settimeout(10)
        data = b''
        while b'restart now' not in data:
            data += s.recv(4096)
        mask = b'\x05\x06\x07\x08'

        def say(text):
            s.sendall(bytes([0x81, 0x80 | len(text)]) + mask + bytes(c ^ mask[i & 3] for i, c in enumerate(text)))
        say(b'use')
        data = b''
        while b'using' not in data:
            data += s.recv(4096)
        lines = self.readers[0].stdin.lines
        say(b'b 1')         # while signed in, the button reaches the Mac
        for _ in range(200):
            if 'b 1' in lines:
                break
            time.sleep(0.02)
        self.assertEqual(lines.count('b 1'), 1)
        say(b'b 0')
        auth.set('performa')
        say(b'b 1')         # at once, before the page has been told
        try:
            while s.recv(4096):
                pass
        except OSError:
            pass
        self.assertEqual(lines.count('b 1'), 1)
        s.close()

if __name__ == '__main__':
    unittest.main()
