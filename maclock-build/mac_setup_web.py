#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mac_setup_web.py
#
# The Mini's web pages, served by mac_setup.py on port 80.
#   - On the Mac's own hotspot: the page phones pop up by themselves, asking
#     for the Wi-Fi network, its password and (first time) a password for the Raspberry Pi.
#     Every other address a phone asks for is sent here.
#   - On the owner's Wi-Fi, while there's no ROM: the ROM page.
#   - On the owner's Wi-Fi, once the Mac is running: the Settings page
#     (mac_settings.py), at the Mini's address or <its name>.local.
# With a web page password set (web_auth.py), everything on the owner's Wi-Fi
# asks for a sign-in first; the hotspot's pages stay open, so a Mini with a
# password can always be put back on a network.
# Everything is inline: phones on the hotspot have no internet. The pages look
# like the Macintosh Mini ESP32's (web_style.css is its stylesheet).
# ####################################

import hmac
import html
import ipaddress
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import web_auth
from mac_setup import ConnectRequest

HOTSPOT_IP = '10.42.0.1'
PORTAL_URL = f'http://{HOTSPOT_IP}/'
MAX_ROM_BYTES = 16 * 1024 * 1024
GUIDE_URL = 'https://www.redundantrobot.com/sheepshaver'
GUIDE = ('Need a ROM? <a href="https://www.redundantrobot.com/sheepshaver">Redundant Robot\'s '
         'emulator guide</a> explains which one to use and where to find it. The <b>Performa ROM</b> works best.')


class FormError(Exception):
    """A form was refused; str(e) is the message for the owner."""


def parse_connect_form(body, needs_password):
    f = urllib.parse.parse_qs(body.decode('utf-8', 'replace'), keep_blank_values=True)

    def get(name):
        return f.get(name, [''])[0]

    # A network picked from the list wins; "Other…" (empty) means the typed name.
    ssid = get('network')
    hidden = False
    if not ssid:
        ssid = get('other').strip()
        hidden = True
    if not ssid:
        raise FormError('Pick your Wi-Fi network, or type its name.')
    if len(ssid.encode()) > 32:
        raise FormError('That network name is too long.')
    password = get('password')
    hex_psk = len(password) == 64 and re.fullmatch(r'[0-9a-fA-F]+', password)
    if password and not hex_psk and not 8 <= len(password) <= 63:
        raise FormError('Wi-Fi passwords are 8 to 63 characters. '
                        'Leave it blank if your network has none.')
    mac_password = None
    if needs_password:
        mac_password = get('mac_password')
        if not mac_password:
            raise FormError('Choose a password for the Raspberry Pi.')
        if len(mac_password) < 4:
            raise FormError("Make the Raspberry Pi's password at least 4 characters.")
        if mac_password != get('mac_password2'):
            raise FormError("The two Raspberry Pi passwords don't match.")
    if any(c in s for s in (password, mac_password or '') for c in '\r\n\0'):
        raise FormError("Passwords can't contain line breaks.")
    tz = get('tz')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*', tz) or len(tz) > 64:
        tz = None
    return ConnectRequest(ssid, password, hidden, mac_password, tz)


def fetch_url(url, limit=MAX_ROM_BYTES):
    if urllib.parse.urlsplit(url).scheme not in ('http', 'https'):
        raise FormError("That link doesn't look right. It should start with http:// or https://.")
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'macintosh-mini-setup'})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
    except (urllib.error.URLError, OSError, ValueError):
        raise FormError("Couldn't download that link. Check it and try again.")
    if len(data) > limit:
        raise FormError('That file is too big to be a ROM.')
    return data


# --- pages -----------------------------------------------------------------
# Every page's look and the Settings page's script are the Macintosh Mini
# ESP32's, kept in files of their own beside this one so the two builds'
# copies can be compared.
_HERE = os.path.dirname(os.path.abspath(__file__))


def _asset(name):
    with open(os.path.join(_HERE, name), encoding='utf-8') as f:
        return f.read()


STYLE = _asset('web_style.css')
SETTINGS_JS = _asset('web_settings.js')
DISKS_STYLE = _asset('web_disks.css')
DISKS_JS = _asset('web_disks.js')
SCREEN_STYLE = _asset('web_screen.css')
SCREEN_JS = _asset('web_screen.js')
# A 16 x 16 line icon in the text's colour; each button adds its strokes and </svg>
ICON = ('<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true">')
PIECE_MAX = 4 * 1024 * 1024     # of an upload, in one request
COPY_STALL_S = 30               # a copy of a disk that isn't being taken is given up: the Mac is paused for it
PLAY_ICON = ('<svg width="7" height="8" viewBox="0 0 7 8" aria-hidden="true">'
             '<path d="M0 0l7 4-7 4z" fill="currentColor"/></svg>')


def page(title, body, head='', more=''):
    """One Platinum window. `more` goes after it: another window, scripts."""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="light">{head}'
            f'<title>{html.escape(title)}</title><style>{STYLE}</style></head><body>'
            f'<div class="win"><div class="bar"><h1>{html.escape(title)}</h1></div>'
            f'<div class="body">{body}</div></div>{more}</body></html>')


def _error(msg):
    return f'<div class="err">{html.escape(msg)}</div>' if msg else ''


def _toast(note=None, problem=None):
    """A toast at the top of the page: a note goes by itself, a problem stays
    until it's closed."""
    if problem:
        return (f'<div class="toast bad" role="alert"><span>{html.escape(problem)}</span>'
                '<button class="x" type="button" aria-label="Close">&times;</button></div>')
    if note:
        return f'<div class="toast ok" role="status"><span>{html.escape(note)}</span></div>'
    return ''


def portal_page(state, error=None):
    # value= too: browsers trim spaces from an option's text
    options = ''.join(f'<option value="{html.escape(n)}">{html.escape(n)}</option>'
                      for n in state['networks'])
    mac = ''
    if state['needs_password']:
        # The login's password, not root's: root has none, and the login can sudo
        user = state.get('user')
        who = f', signed in as <b>{html.escape(user)}</b>' if user else ''
        # Under a rule of its own, like the one between a group's rows: it
        # isn't part of joining the Wi-Fi
        mac = ('<div style="margin-top:18px;padding-top:2px;border-top:1px solid var(--hair);'
               'box-shadow:inset 0 1px 0 #fff">'
               '<label for="mp">Password for the Raspberry Pi</label>'
               '<input id="mp" name="mac_password" type="password" autocomplete="new-password" required>'
               '<label for="mp2">Retype password</label>'
               '<input id="mp2" name="mac_password2" type="password" autocomplete="new-password" required>'
               '<p class="small" style="margin:8px 0 0">This is the password for the Linux system '
               f'running under the emulator{who}. Used for SSH and system-level actions.</p></div>')
    body = (_error(error or state.get('error'))
            + '<form method="post" action="/connect">'
            '<label for="n">Your Wi-Fi network</label>'
            f'<select id="n" name="network">{options}<option value="">Other…</option></select>'
            # Shown once "Other…" is picked (straight away if nothing was found).
            f'<div id="otherbox"{" hidden" if state["networks"] else ""}>'
            '<label for="o">Network name</label>'
            '<input id="o" name="other" autocapitalize="off" autocorrect="off" spellcheck="false">'
            '</div>'
            '<label for="p">Wi-Fi password</label>'
            '<input id="p" name="password" type="password" autocomplete="off">'
            + mac
            + '<input type="hidden" name="tz" id="tz">'
            '<div class="acts"><button class="dflt" type="submit">Connect</button></div></form>'
            '<script>try{document.getElementById("tz").value='
            'Intl.DateTimeFormat().resolvedOptions().timeZone||""}catch(e){}'
            'var n=document.getElementById("n"),b=document.getElementById("otherbox");'
            'function other(){b.hidden=n.value!=="";if(!b.hidden)document.getElementById("o").focus()}'
            'n.onchange=other;b.hidden=n.value!=="";</script>')
    return page('Set up Wi-Fi', body)


def connecting_page(network):
    return page('Connecting…', f'<p>Joining <b>{html.escape(network)}</b>…</p>'
                '<p>This setup network goes away once your Mac is connected.</p>')


def rom_page(state, error=None):
    body = (_error(error or state.get('error'))
            + f'<p class="small">{GUIDE}</p>'
            '<label for="f">Upload the ROM (or the .zip you downloaded)</label>'
            '<input id="f" type="file">'
            '<div class="acts"><button id="up" type="button">Use this file</button></div>'
            '<p class="or" style="margin:12px 0">or</p>'
            '<form method="post" action="/rom-url">'
            '<label for="u">Paste its download link</label>'
            '<input id="u" name="url" type="url" inputmode="url" autocapitalize="off" '
            'autocorrect="off" spellcheck="false" placeholder="https://…">'
            '<div class="acts"><button type="submit">Download it</button></div></form>'
            '<script>document.getElementById("up").onclick=async function(){'
            'var f=document.getElementById("f").files[0];if(!f)return;'
            'this.disabled=true;this.textContent="Checking…";'
            'var r=await fetch("/rom",{method:"POST",body:f});'
            'document.open();document.write(await r.text());document.close();}</script>')
    return page('Add a ROM', body)


def rom_done_page():
    return page('All set', '<p>Got it. Your Mac is starting up: listen for the chime.</p>'
                '<p>If the Mac comes back to this step instead, that ROM didn\'t work. '
                'Reload this page and try another.</p>')


PW_NOTE = ('Asked for when this page is opened. It crosses your Wi-Fi as typed, '
           "so don't reuse one from somewhere else.")


def signin_page(error=None):
    """What a browser that hasn't signed in gets in place of every page."""
    body = (_error(error)
            + '<form method="post" action="/signin"><input id="p" name="password" '
            f'aria-label="Web page password" type="password" maxlength="{web_auth.MAX_BYTES}" '
            'autocomplete="current-password" autofocus>'
            '<div class="acts"><button class="dflt" type="submit">Sign In</button></div></form>'
            # Opens downwards, in the window
            '<details class="more"><summary>Forgot password?</summary>'
            '<p class="small">On the Mini, open Maclock Setup and turn off Web page password.</p>'
            "<p class=\"small\">Or hold the Mini's left button for 10 seconds. That turns the password "
            'off and starts Wi-Fi setup again.</p></details>')
    # "body": it comes before the pages' own style
    return page('Sign In', body, head='<style>body .win{max-width:300px}</style>')


def _dim_menu(ident, name, label, value, sun, sun_word, sun_name, start, sun_known):
    """A menu of dimming times like the control panel's: sunset (or sunrise)
    first, then every half hour from `start`, and the chosen time if it's
    between them."""
    from mac_settings import time_text
    out = (f'<select id="{ident}" name="{name}"'
           + (f' aria-label="{label}"' if label else '')
           + f'><option value="{sun_word}"{" selected" if value == sun else ""}'
           f'{"" if sun_known else " disabled"}>{sun_name}</option>'
           '<option disabled>&#8212;&#8212;</option>')
    for i in range(48):
        m = (start + i * 30) % (24 * 60)
        out += f'<option value="{m}"{" selected" if value == m else ""}>{time_text(m)}</option>'
        if value != sun and value % 30 and value // 30 * 30 == m:
            out += f'<option value="{value}" selected>{time_text(value)}</option>'
    return out + '</select>'


def _meter(label, ident):
    return (f'<div class="meter"><div class="t"><span>{label}</span><span id="{ident}"></span></div>'
            f'<div class="mbar"><i id="{ident}-bar"></i></div></div>')


def mac_page(settings_body, disks):
    """The page once the Mac runs: its screen in a platinum case (web_screen.js,
    mac_screen.py) beside the Settings and Disks windows, stacked on a narrow
    screen. The ESP32's mac_page, with the Pi in System Stats."""
    disks_window = ('<div class="win" id="disks"><div class="bar"><h1>Disks</h1></div>'
                    '<div class="body" id="dbody"></div></div>') if disks else ''
    disks_script = (f'<script>{DISKS_JS}\nMiniDisks.window(document.getElementById("dbody"));</script>'
                    if disks else '')
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><title>Macintosh Mini</title>'
        f'<style>{STYLE}{SCREEN_STYLE}{DISKS_STYLE}</style></head><body>'
        '<div id="desk"><div id="mac"><div class="bezel">'
        '<div id="shot"><canvas id="scr" width="640" height="480" tabindex="0" '
        'aria-label="The Mac\'s screen"></canvas>'
        '<div id="pill"></div></div><div class="chin"><i id="led"></i></div></div>'
        # The buttons under the screen, each with a line icon drawn for this page
        f'<div class="tools"><button id="restart" type="button">{ICON}'
        '<path d="M13.2 8.6A5.3 5.3 0 1 1 11.6 4"/><path d="M12.2 1.6v2.9H9.3"/></svg>'
        f'<span>Restart</span></button><button id="cmd" type="button">{ICON}'
        '<path d="M6 6V4.3A1.8 1.8 0 1 0 4.3 6H11.7A1.8 1.8 0 1 0 10 4.3V11.7A1.8 1.8 0 1 0 11.7 10H4.3'
        'A1.8 1.8 0 1 0 6 11.7Z"/></svg>'
        f'<span>Command</span></button><button id="fs" type="button">{ICON}'
        '<path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/></svg>'
        f'<span>Full Screen</span></button><button id="kb" type="button">{ICON}'
        '<rect x="1.5" y="4" width="13" height="8.5" rx="1.5"/>'
        '<path d="M4.5 7h.01M7 7h.01M9.5 7h.01M12 7h.01M5 9.8h6"/></svg>'
        f'<span>Keyboard</span></button><button id="about" type="button">{ICON}'
        '<path d="M3 13.5V9M8 13.5V3M13 13.5V6.5"/></svg>'
        '<span>System Stats</span></button></div></div>'
        '<div id="right"><div class="win" id="set"><div class="bar"><h1>Settings</h1></div>'
        f'<div class="body">{settings_body}</div></div>{disks_window}</div></div>'
        '<input id="kbin" autocapitalize="off" autocorrect="off" autocomplete="off" spellcheck="false" '
        'aria-hidden="true"><textarea id="clipin" aria-hidden="true" tabindex="-1"></textarea>'
        '<dialog id="ask"><p>Restart your Mac? Anything not saved will be lost.</p>'
        '<div class="acts"><button id="no" type="button">Cancel</button>'
        '<button id="yes" class="dflt" type="button" autofocus>Restart</button></div></dialog>'
        # System Stats: web_screen.js fills it from /about.json while it's open. Two
        # boxes: Mac OS, inside the emulator, and the Pi that runs it
        '<dialog id="aboutd" class="about" aria-labelledby="abt"><div class="bar">'
        '<h1 id="abt">System Stats</h1></div><div class="body">'
        '<fieldset class="grp"><legend>Mac OS</legend>'
        + _meter('Processor <span class="muted" id="a-cpu"></span>', 'a-mbusy')
        + '</fieldset><fieldset class="grp"><legend>Raspberry Pi</legend>'
        + _meter('Processor', 'a-ebusy') + _meter('Memory', 'a-emem') + _meter('SD card', 'a-sd')
        + '<div class="r"><span>Uptime</span><span class="v" id="a-up"></span></div>'
        '<div class="r"><span>Wi-Fi</span><span class="v" id="a-wifi"></span></div></fieldset>'
        '<div class="foot"><span class="muted" id="a-ver"></span>'
        '<button id="aok" class="dflt" type="button" autofocus>OK</button></div></div></dialog>'
        f'<script>{SCREEN_JS}</script>{disks_script}</body></html>')


def settings_page(s, note=None, error=None, bad_name=None, disks=False, screen=False, password=False):
    """The Settings window: two group boxes of rows, as in a control panel,
    the second titled by its checkbox. `s` is mac_settings.Settings.read().
    How the last save went is a toast; bad_name is a name that wasn't taken,
    shown again to be put right. Saving happens in place (web_settings.js).
    With `disks`, the Disks window (web_disks.js) goes under it; with
    `screen`, both go beside the Mac's screen (mac_page). The first box's
    last row is the web page password (web_auth.py), named as Maclock Setup
    names it: On or Off (`password`) and a button for its dialog, which sets
    it or turns it off there and then (/password), apart from Save."""
    esc = html.escape
    chimes = ''.join(f'<option value="{esc(f)}"{" selected" if f == s["chime"] else ""}>{esc(n)}</option>'
                     for f, n in s['chimes'])
    zones = list(s['zones'])
    if s['zone'] and s['zone'] not in zones:
        zones.insert(0, s['zone'])     # never show (and then save) a zone that isn't the Mini's
    zone_options = ''.join(f'<option{" selected" if z == s["zone"] else ""}>{esc(z)}</option>'
                           for z in zones)
    # Beside the screen, the version is in System Stats
    version = (f'<span class="muted">Version {esc(s["version"])}</span>'
               if s['version'] and not screen else '')
    body = (
        _toast(note, error)
        + '<p id="said" class="vh" role="status"></p>'     # what web_settings.js's notes say, read out
        '<form id="sform" method="post" action="/settings" data-live><div class="grp">'
        '<div class="r"><label for="h">Name</label><span class="v"><input id="h" name="hostname" type="text"'
        + (' class="bad" aria-invalid="true"' if bad_name is not None else '')
        + f' value="{esc(bad_name if bad_name is not None else s["hostname"])}" maxlength="32" '
        'autocapitalize="off" autocorrect="off" autocomplete="off" spellcheck="false">'
        '<span class="sfx">.local</span></span></div>'
        '<div class="r"><label for="c">Startup chime</label><span class="v"><select id="c" name="chime">'
        + chimes
        + f'<option value=""{"" if s["chime"] else " selected"}>None</option></select>'
        f'<button id="play" class="icon" type="button" aria-label="Play">{PLAY_ICON}</button></span></div>'
        '<div class="r"><label for="z">Time zone</label><span class="v"><select id="z" name="tz">'
        + zone_options
        + '</select></span></div><div class="r"><span>Web page password</span><span class="v">'
        f'<span class="muted" id="pwstate">{"On" if password else "Off"}</span>'
        f'<button id="pwset" type="button">{"Change…" if password else "Set…"}</button></span></div></div>'
        '<fieldset class="grp"><legend><label class="check"><input id="d" name="dim_on" type="checkbox" '
        f'value="1"{" checked" if s["dim_on"] else ""}>Dim at night</label></legend>'
        '<div class="r"><label for="f1">From</label><span class="v">'
        + _dim_menu('f1', 'dim_from', None, s['dim_from'], s['sunset'], 'sunset', 'Sunset', 12 * 60,
                    s['sun_known'])
        + '<span class="muted">to</span>'
        + _dim_menu('f2', 'dim_until', 'Until', s['dim_until'], s['sunrise'], 'sunrise', 'Sunrise', 0,
                    s['sun_known'])
        + '</span></div><div class="r"><label for="l">How dim</label><span class="v">'
        '<span class="muted">Off</span><input id="l" name="dim_level" type="range" min="0" max="100" '
        f'value="{s["dim_level"]}" style="--f:{s["dim_level"] / 100:.2f}"></span></div>'
        f'<p class="gnote" id="gnote">{esc(s["note"])}</p></fieldset>'
        f'<div class="foot">{version}'
        # In a span: the foot pushes its own buttons to the right
        f'<span><button id="out" class="linkbtn" type="button"{"" if password else " hidden"}>Sign Out</button></span>'
        '<button class="dflt" type="submit">Save</button></div></form>'
        '<dialog id="pwd" class="sheet" aria-labelledby="pwt"><div class="bar"><h1 id="pwt">Web Page Password</h1></div>'
        '<form id="pwform" class="body"><div class="err" id="pwerr" hidden></div>'
        f'<label for="pw" id="pwlabel">{"New password" if password else "Password"}</label>'
        f'<input id="pw" type="password" maxlength="{web_auth.MAX_BYTES}" autocomplete="new-password">'
        f'<p class="small" style="margin:10px 0 0">{esc(PW_NOTE)}</p>'
        '<div class="acts"><button id="pwoff" type="button" style="margin-right:auto"'
        f'{"" if password else " hidden"}>Turn Off</button>'
        '<button id="pwno" type="button">Cancel</button>'
        '<button class="dflt" type="submit">Set Password</button></div></form></dialog>'
        f'<script>{SETTINGS_JS}</script>')
    if screen:
        return mac_page(body, disks)
    if not disks:
        return page('Settings', body)
    return page('Settings', body, head=f'<style>{DISKS_STYLE}</style>', more=(
        '<div class="win" id="disks" style="margin-top:16px"><div class="bar"><h1>Disks</h1></div>'
        '<div class="body" id="dbody"></div></div>'
        f'<script>{DISKS_JS}\nMiniDisks.window(document.getElementById("dbody"));</script>'))


# --- server ----------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = 'macintosh-mini'
    sys_version = ''

    def log_message(self, fmt, *args):
        pass   # nothing secret, but nothing worth keeping either

    def _send(self, status, body='', headers=None, kind='text/html; charset=utf-8'):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _redirect(self, to=PORTAL_URL):
        self._send(302, '', {'Location': to})

    def _auth(self):
        """The web pages' password (web_auth.WebAuth), on a Mini that has one to set."""
        return getattr(self.server.controller, 'web_auth', None)

    def _signed_in(self):
        auth = self._auth()
        return auth is None or auth.ok(self.headers.get('Cookie'))

    def _sign_in_first(self):
        # With what was being sent read first: closing on an upload part way
        # reaches the browser as a broken connection, not as this answer
        self._discard_body()
        return self._send(401, 'Sign in first.', kind='text/plain')

    def _discard_body(self, most=MAX_ROM_BYTES):
        try:
            left = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            left = 0
        if left > most:
            self.close_connection = True
            return
        while left > 0:
            got = self.rfile.read(min(left, 64 * 1024))
            if not got:
                break
            left -= len(got)

    def _body(self, limit):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length > limit:
            self.close_connection = True
            return None
        return self.rfile.read(length)

    def _host(self):
        """The name or address the page was opened at, without the port (an
        IPv6 address without its brackets)."""
        host = (self.headers.get('Host') or '').strip()
        try:
            return urllib.parse.urlsplit('//' + host).hostname or ''
        except ValueError:
            return host.split(':')[0]

    def _settings(self, s):
        """The Mini's settings, once setup is over and there are some to show."""
        settings = getattr(self.server.controller, 'settings', None)
        if s['phase'] == 'off' and settings is not None and settings.available():
            return settings
        return None

    def _own_page(self, settings):
        """Whether a form came from the Mini's own page, opened at its address
        or its name (kitchen-mac.local, or kitchen-mac.lan and the like from
        a router). Any other web page the owner has open could post here
        too, and without a web page password nothing here asks who's there."""
        return self._from_mini(settings.hostname())

    def _from_mini(self, name):
        """_own_page, for a Mini called `name`."""
        host = self._host().lower()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if host.split('.')[0] != (name or '').lower():
                return False
        origin = self.headers.get('Origin')
        if origin is None:
            return True
        try:
            return (urllib.parse.urlsplit(origin).hostname or '').lower() == host
        except ValueError:
            return False

    def _form(self, limit):
        body = self._body(limit) or b''
        fields = urllib.parse.parse_qs(body.decode('utf-8', 'replace'), keep_blank_values=True)
        return {k: v[0] for k, v in fields.items()}

    def _json(self, data, status=200):
        return self._send(status, json.dumps(data), kind='application/json')

    def _disks(self, settings):
        """The Mac's disks, where there's a Settings page to show them on."""
        return getattr(self.server.controller, 'disks', None) if settings else None

    def _screen(self, settings):
        """The Mac's screen, where there's a Settings page to show it on."""
        return getattr(self.server.controller, 'screen', None) if settings else None

    def _settings_page(self, settings, **kw):
        auth = self._auth()
        return settings_page(settings.read(), disks=self._disks(settings) is not None,
                             screen=self._screen(settings) is not None,
                             password=auth is not None and auth.on(), **kw)

    def _about(self, ctl, settings):
        """System Stats, for web_screen.js: sizes in bytes as [free, all], the
        signal in dBm, busy in percent. mac: the emulator (its share of one
        core); esp: the Pi itself, under the name the ESP32's page uses."""
        stats = ctl.system.stats(ctl.config.home)
        cpu = 0
        try:
            if ctl.config.emulator == 'basilisk':
                with open(ctl.config.prefs, errors='replace') as f:
                    for line in f:
                        if line.startswith('cpu '):
                            cpu = int(line.split()[1])
        except (OSError, ValueError, IndexError):
            pass
        out = {'up': stats['up'],
               'mac': {'cpu': cpu, 'on': ctl.system.emulator_running(), 'busy': stats['mac_busy']},
               'esp': {'busy': stats['busy'], 'mem': stats['mem']}, 'sd': stats['sd'],
               'version': settings.version(), 'radio': ''}
        try:
            name, signal, address = settings.parts[1].Wifi().read()
            if name:
                out['wifi'] = {'ssid': name.decode('utf-8', 'replace'), 'rssi': signal, 'ip': address}
        except Exception:   # no Wi-Fi to ask: the page says "Not connected"
            pass
        return self._json(out)

    def _screen_socket(self, screen):
        """/screen: the page's WebSocket (mac_screen.py). Unlike a form, a
        socket isn't kept to its own site by the browser, so who opened it has
        to be said (Origin) and has been checked."""
        import mac_screen
        key = self.headers.get('Sec-WebSocket-Key')
        if (self.headers.get('Upgrade') or '').lower() != 'websocket' or not key or not self.headers.get('Origin'):
            return self._send(400, page('Not here', '<p>That address is for the page itself.</p>'))
        # Signed in under the password as it is now: once it's set again, or
        # turned off, this page signs in again like every other
        auth = self._auth()
        was = auth.key() if auth else None
        if auth and not auth.ok(self.headers.get('Cookie')):
            return self._sign_in_first()
        self.close_connection = True
        mac_screen.serve_page(screen, self.connection, key,
                              stale=(lambda: auth.key() != was) if auth else None)

    def _signin(self):
        """The sign-in page's password. Right: the browser gets its cookie and
        the page it came for."""
        password = self._form(1024).get('password', '')
        auth = self._auth()
        if auth is None or not auth.on():
            return self._send(303, '', {'Location': '/'})
        result, key = auth.sign_in(password)
        if result == web_auth.OK:
            return self._send(303, '', {'Location': '/', 'Set-Cookie': auth.cookie_for(key)})
        if result == web_auth.WAIT:
            return self._send(200, signin_page('Too many wrong passwords. Wait a minute, then try again.'))
        return self._send(200, signin_page("That isn't the password."))

    def _signout(self):
        self._form(1024)
        auth = self._auth()
        return self._send(303, '', {'Location': '/', **({'Set-Cookie': auth.cookie(False)} if auth else {})})

    def _password(self):
        """The password's dialog: pw sets it, off turns it off. The browser
        that set it stays signed in; every other one signs in again."""
        form = self._form(1024)
        auth = self._auth()
        if auth is None:
            return self._json({'password': False, 'error': "The Mini can't do that."}, 404)
        error, cookie = None, None
        pw = form.get('pw', '')
        if form.get('off'):
            if auth.set(None):
                cookie = auth.cookie(False)
            else:
                error = "The Mini couldn't turn the password off. Try again."
        elif not pw:
            error = 'Type a password.'
        elif len(pw.encode()) > web_auth.MAX_BYTES:
            error = f'That password is too long. Use up to {web_auth.MAX_BYTES} characters.'
        else:
            key = auth.set(pw)
            if key:
                cookie = auth.cookie_for(key)   # for the password this browser set, whatever follows
            else:
                error = "The Mini couldn't save the password. Try again."
        out = {'password': auth.on()}
        if error:
            out['error'] = error
        return self._send(200, json.dumps(out), {'Set-Cookie': cookie} if cookie else None,
                          kind='application/json')

    def _number(self, header):
        try:
            return max(0, int(self.headers.get(header) or 0))
        except ValueError:
            return 0

    def _disks_post(self, disks, path):
        """The Disks window's requests; each answers in JSON, {"error": …}
        when it couldn't."""
        from mac_disks import DiskError
        try:
            if path == '/disks/upload':
                data = self._body(PIECE_MAX)
                if data is None:
                    raise DiskError('The upload stopped part way.')
                return self._json(disks.upload_piece(
                    urllib.parse.unquote(self.headers.get('X-Disk-Name') or 'Disk'),
                    self._number('X-Disk-Size'), self._number('X-Disk-Offset'), self._number('X-Disk-Done'),
                    self.headers.get('X-Disk-Deflate') == '1', self.headers.get('X-Disk-Last') == '1', data))
            form = self._form(8 * 1024)
            if path == '/disks/link':
                disks.fetch_link(form.get('url', '').strip())
            elif path == '/disks/restart':
                disks.restart(form.get('file', ''))
            elif path == '/disks/mount':
                disks.mount(form.get('file', ''), form.get('on') == '1')
            elif path == '/disks/delete':
                disks.mark(form.get('file', ''), form.get('undo') != '1')
            else:
                return self._json({'error': "The Mini can't do that."}, 404)
            return self._json({})
        except DiskError as e:
            return self._json({'error': str(e)})
        except OSError:
            return self._json({'error': "The Mini couldn't change its disks."})

    def _disks_copy(self, disks):
        from mac_disks import DiskError
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        # Only from the Disks window, which was told the key: a browser asks for a
        # link on any other site's page without saying where it's from
        if not hmac.compare_digest(query.get('key', [''])[0].encode(), disks.key.encode()):
            return self._send(403, page('Not here', "<p>Open the Mini's own page to copy a disk.</p>"))
        try:
            name, f = disks.copy_open(query.get('file', [''])[0])
        except DiskError as e:
            return self._send(409, page('Disks', f'<p>{html.escape(str(e))}</p>'))
        ok = False
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Encoding', 'gzip')    # the browser saves the disk itself
            self.send_header('Content-Disposition',
                             "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.close_connection = True                    # its end is the end of the disk
            self.connection.settimeout(COPY_STALL_S)        # (a timeout is an OSError)
            if self.command != 'HEAD':
                for block in disks.copy_blocks(f):
                    self.wfile.write(block)
            ok = True
        except OSError:
            pass    # the browser went away
        finally:
            disks.copy_close(f, ok)

    def _save_settings(self, ctl, settings):
        with self.server.save_lock:
            result = settings.save(self._form(8 * 1024))
        old, name = result['old_hostname'], result['hostname']
        go = None
        if name != old:
            ctl.hostname = name     # the setup screens name it too
            # Opened by its old name: that name is gone, so go to the new one,
            # once it's been announced
            if self._host().lower() == old.lower() + '.local':
                time.sleep(1.5)
                go = f'http://{name}.local/?saved'
        error, bad_name = result.get('error'), result.get('bad_name')
        # Saved in place (web_settings.js): say how it went, and what changed on the page
        if 'application/json' in (self.headers.get('Accept') or ''):
            out = {'hostname': name, 'chime': result['chime'], 'note': result['note']}
            if go:
                out['go'] = go
            if error:
                out['error'] = error
            if bad_name is not None:
                out['bad_name'] = True
            return self._send(200, json.dumps(out), kind='application/json')
        if go:
            return self._send(302, '', {'Location': go})
        return self._send(200, self._settings_page(settings, note=None if error else 'Saved',
                                                   error=error, bad_name=bad_name))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        ctl = self.server.controller
        s = ctl.state()
        path = urllib.parse.urlsplit(self.path).path
        if s['phase'] == 'hotspot':
            if self._host() != HOTSPOT_IP or path != '/':
                return self._redirect()
            return self._send(200, portal_page(s))
        if s['phase'] == 'connecting' and path == '/':
            return self._send(200, connecting_page(s['network'] or ''))
        if not self._signed_in():
            if path == '/':
                return self._send(200, signin_page())
            if path in ('/screen', '/about.json', '/disks.json'):
                return self._sign_in_first()    # the page's scripts then load it again, to sign in
            return self._redirect('/')          # an address the browser went to, a disk's copy included
        if s['phase'] == 'rom' and path == '/':
            return self._send(200, rom_page(s))
        if s['phase'] == 'starting' and path == '/':
            return self._send(200, rom_done_page())
        settings = self._settings(s)
        if settings and path == '/':
            # Saved under a new name: the page moved to it, and says so there
            saved = urllib.parse.urlsplit(self.path).query == 'saved'
            return self._send(200, self._settings_page(settings, note='Saved' if saved else None))
        if self._screen(settings) and path in ('/screen', '/about.json'):
            if not self._own_page(settings):
                return self._send(403, page('Not here', "<p>Open the Mini's own page to see its screen.</p>"))
            if path == '/about.json':
                return self._about(ctl, settings)
            return self._screen_socket(self._screen(settings))
        if self._disks(settings) and path in ('/disks.json', '/disks/copy'):
            # Not for another site's page to read, or to pause the Mac with
            if not self._own_page(settings):
                return self._send(403, page('Not here', "<p>Open the Mini's own page to see its disks.</p>"))
            if path == '/disks.json':
                return self._send(200, json.dumps(self._disks(settings).listing()), kind='application/json')
            return self._disks_copy(self._disks(settings))
        return self._send(404, page('Not here', '<p>Nothing to set up right now.</p>'))

    def do_POST(self):
        ctl = self.server.controller
        s = ctl.state()
        path = urllib.parse.urlsplit(self.path).path
        if s['phase'] == 'hotspot' and path == '/connect':
            body = self._body(64 * 1024)
            if body is None:
                return self._send(413, portal_page(s, 'That was too much to send.'))
            try:
                req = parse_connect_form(body, s['needs_password'])
            except FormError as e:
                return self._send(200, portal_page(s, str(e)))
            error = ctl.submit_wifi(req)
            if error:
                return self._send(200, portal_page(ctl.state(), error))
            return self._send(200, connecting_page(req.ssid))
        if s['phase'] != 'hotspot':
            if path in ('/signin', '/signout'):
                # Only from the Mini's own page: another site's page could
                # otherwise use up the wrong tries and keep the owner out
                # (by its name as it is now, where there are settings to say)
                now = self._settings(s)
                if not self._from_mini(now.hostname() if now else s.get('hostname')):
                    self._discard_body()
                    return self._send(403, page('Not here', "<p>Open the Mini's own page to sign in.</p>"))
                return self._signin() if path == '/signin' else self._signout()
            if not self._signed_in():
                return self._sign_in_first()
        if s['phase'] == 'rom' and path == '/rom':
            data = self._body(MAX_ROM_BYTES)
            if data is None:
                return self._send(413, rom_page(s, 'That file is too big to be a ROM.'))
            return self._rom_result(ctl, s, data)
        if s['phase'] == 'rom' and path == '/rom-url':
            body = self._body(8 * 1024)
            url = urllib.parse.parse_qs((body or b'').decode('utf-8', 'replace')).get('url', [''])[0].strip()
            try:
                data = fetch_url(url)
            except FormError as e:
                return self._send(200, rom_page(s, str(e)))
            return self._rom_result(ctl, s, data)
        settings = self._settings(s)
        if settings and (path in ('/settings', '/play', '/password') or path.startswith('/disks/')):
            if not self._own_page(settings):
                return self._send(403, page('Not here', "<p>Open the Mini's own page to change its settings.</p>"))
            if path == '/password':
                return self._password()
            if path == '/play':
                settings.play(self._form(512).get('chime', ''))
                return self._send(200, 'ok', kind='text/plain')
            if path.startswith('/disks/'):
                if not self._disks(settings):
                    return self._json({'error': "The Mini can't do that."}, 404)
                return self._disks_post(self._disks(settings), path)
            return self._save_settings(ctl, settings)
        return self._send(404, page('Not here', '<p>Nothing to set up right now.</p>'))

    def _rom_result(self, ctl, s, data):
        error = ctl.submit_rom(data)
        if error:
            return self._send(200, rom_page(s, error))
        return self._send(200, rom_done_page())


def make_server(controller, port=80, host=''):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.controller = controller
    server.save_lock = threading.Lock()     # one save at a time
    return server
