#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mac_settings.py
#
# The Mini's settings, as the Settings web page (mac_setup_web.py) shows and
# saves them: its name, the startup chime, the time zone and night dimming.
# They're the same settings the Maclock Setup control panel changes through
# mini-link, kept in the same places, so the page, the control panel and the
# installer's settings editor always agree.
#
# mac-setup runs as root, so the time zone and night dimming go straight to
# mini-link-apply (which checks what it's given). The chime's files live in
# the owner's home folder, so that part is mini-link's own, run as the owner.
# ####################################

import os
import sys
import time
from datetime import datetime

BIN_DIR = '/usr/local/bin'              # night_schedule.py and mini-link
MINI_LINK = BIN_DIR + '/mini-link'
INSTALL_STATE = '/etc/macintosh-mini.conf'
NAME_MAX = 32
CHIME_WAIT_S = 150      # a new chime and its crash sound download first

SAVED_REST = ' The other settings were saved.'
NAME_ERROR = ("The name didn't change. Use up to 32 letters, numbers and hyphens, "
              'with no hyphen at either end.')
RENAME_ERROR = "The name didn't change: the Mini couldn't take it."
CHIME_ERROR = "The chime didn't change: it couldn't be downloaded."
DIAL_NOTE = 'Turn the dial to override the schedule.'


def load_parts(bin_dir=BIN_DIR, mini_link=MINI_LINK):
    """(night_schedule, mini_link), the two modules the settings live in.
    Beside this file in the repository; on a Mini, where setup.sh puts them
    (mini-link without its .py). Raises ImportError or OSError when they
    aren't installed."""
    try:
        import night_schedule
    except ImportError:
        if bin_dir not in sys.path:
            sys.path.append(bin_dir)
        import night_schedule
    try:
        import mini_link as link
    except ImportError:
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader('mini_link', mini_link)
        link = module_from_spec(spec_from_loader('mini_link', loader))
        loader.exec_module(link)
        sys.modules['mini_link'] = link
    return night_schedule, link


def clean_hostname(name):
    """The name as the Mini takes it ("Kitchen Mac" is kitchen-mac), or None
    when it can't be used. The Macintosh Mini ESP32's rule."""
    name = name.strip(' ')
    if not 0 < len(name) <= NAME_MAX:
        return None
    out = ''
    for c in name:
        if c in ' _':
            c = '-'
        elif 'A' <= c <= 'Z':
            c = c.lower()
        elif not ('a' <= c <= 'z' or '0' <= c <= '9' or c == '-'):
            return None
        out += c
    if out[0] == '-' or out[-1] == '-':
        return None
    return out


def time_text(minutes):
    """ "10:00 PM" """
    h = minutes // 60 % 24
    return f"{h % 12 or 12}:{minutes % 60:02d} {'AM' if h < 12 else 'PM'}"


def parse_dim_time(text, word, value, fallback):
    """A dimming menu's choice: the word for `value` (sunset, sunrise), or
    minutes after midnight. Anything else leaves the time as it was."""
    if text == word:
        return value
    if text.isascii() and text.isdigit() and len(text) <= 4 and int(text) < 24 * 60:
        return int(text)
    return fallback


class Settings:
    """Reads and saves the settings. `system` does what touches the Mini
    (mac_setup.System); everything else can be swapped for the tests."""

    def __init__(self, config, system, parts=None, night_conf=None,
                 install_state=INSTALL_STATE, hostname=None, zone=None, tabs=None, now=None):
        self.config = config
        self.system = system
        self.parts = parts              # (night_schedule, mini_link), once loaded
        self.night_conf = night_conf
        self.install_state = install_state
        self._hostname = hostname       # for the tests
        self._zone = zone
        self._tabs = tabs               # (zone.tab's text, every table's text)
        self._now = now

    def available(self):
        """Whether there are settings to show: not on a Mini whose installer
        hasn't put mini-link there (yet)."""
        if self.parts is None:
            try:
                self.parts = load_parts()
            except (ImportError, OSError, SyntaxError):
                return False
        return True

    # --- what's set now ------------------------------------------------------
    def hostname(self):
        if self._hostname is not None:
            return self._hostname
        import socket
        return socket.gethostname()

    def tabs(self):
        if self._tabs is None:
            ns = self.parts[0]
            self._tabs = (ns.read_zone_tab((ns.ZONE_TAB,)), ns.read_zone_tab())
        return self._tabs

    def zone(self):
        return self._zone or self.parts[0].system_timezone() or ''

    def night(self):
        ns = self.parts[0]
        try:
            return ns.load_config(self.night_conf or ns.CONFIG)
        except (OSError, ValueError):
            return ns.NightConfig()

    def chime(self):
        """The startup chime's number, 0 for none."""
        link = self.parts[1]
        tag = link.read_text(os.path.join(self.config.home, '.macintosh_chime'))
        for i, entry in enumerate(link.CHIMES, 1):
            if entry[0] == tag:
                return i
        return 0

    def version(self):
        try:
            with open(self.install_state) as f:
                for line in f:
                    if line.startswith('VERSION='):
                        return line[len('VERSION='):].strip()
        except OSError:
            pass
        return ''

    def sun(self, cfg):
        """(tonight's sunset, tomorrow's sunrise) in minutes after midnight;
        each None when it isn't known."""
        ns = self.parts[0]
        if self._now is None:
            time.tzset()    # a save may just have changed the zone
            now = datetime.now().astimezone()
        else:
            now = self._now
        coords = ns.place(cfg, self.zone(), self.tabs()[1])
        return ns.sun_minutes(coords, now, True), ns.sun_minutes(coords, now, False, 1)

    def dim_note(self, cfg):
        """The line under the dimming: tonight's times, and the dial."""
        ns = self.parts[0]
        note = ''
        if cfg.from_ == ns.SUNSET or cfg.until == ns.SUNRISE:
            sunset, sunrise = self.sun(cfg)
            if sunset is not None and sunrise is not None:
                start = sunset if cfg.from_ == ns.SUNSET else cfg.from_
                end = sunrise if cfg.until == ns.SUNRISE else cfg.until
                note = f'Tonight {time_text(start)} to {time_text(end)}. '
        return note + DIAL_NOTE

    def read(self):
        """Everything the page shows."""
        ns, link = self.parts
        cfg = self.night()
        sunset, sunrise = self.sun(cfg)
        n = self.chime()
        return {
            'hostname': self.hostname(),
            'chime': link.CHIMES[n - 1][2] if n else '',
            'chimes': [(c[2], link.chime_name(c)) for c in link.CHIMES],
            'zone': self.zone(),
            'zones': ns.zone_names(self.tabs()[0]),
            'dim_on': cfg.on,
            'dim_from': cfg.from_,
            'dim_until': cfg.until,
            'dim_level': cfg.level,
            'sunset': ns.SUNSET,
            'sunrise': ns.SUNRISE,
            'sun_known': sunset is not None and sunrise is not None,
            'note': self.dim_note(cfg),
            'version': self.version(),
        }

    # --- saving --------------------------------------------------------------
    def chime_number(self, file):
        """A chime menu value as its number: 0 for none, None if unknown."""
        if not file:
            return 0
        for i, entry in enumerate(self.parts[1].CHIMES, 1):
            if entry[2] == file:
                return i
        return None

    def save(self, form):
        """Saves the Settings form (name -> value). Each setting is saved by
        itself, so one that fails doesn't hold back the rest. Returns what the
        page needs to know: hostname, old_hostname, chime, note, and error
        and bad_name when something didn't change."""
        ns = self.parts[0]
        errors = []
        bad_name = None

        zone = form.get('tz', '')
        if zone and zone != self.zone() and zone in ns.zone_names(self.tabs()[0]):
            if self.system.apply('zone', zone):
                self._zone = zone if self._zone else None

        cfg = self.night()
        on = 'dim_on' in form
        start = parse_dim_time(form.get('dim_from', ''), 'sunset', ns.SUNSET, cfg.from_)
        end = parse_dim_time(form.get('dim_until', ''), 'sunrise', ns.SUNRISE, cfg.until)
        try:
            level = max(0, min(100, int(form.get('dim_level', ''))))
        except ValueError:
            level = cfg.level
        if (on, start, end, level) != (cfg.on, cfg.from_, cfg.until, cfg.level):
            self.system.apply('night', int(on), start, end, level)

        n = self.chime_number(form.get('chime', ''))
        if n is not None and n != self.chime():
            if not self.system.mini_link(self.config, '--set-chime', n, wait=CHIME_WAIT_S):
                errors.append(CHIME_ERROR)

        # Last: once the name changes, the page may have to move to it
        old = self.hostname()
        if 'hostname' in form:
            name = clean_hostname(form['hostname'])
            if name is None:
                bad_name = form['hostname']
                errors.insert(0, NAME_ERROR)
            elif name != old:
                if self.system.set_hostname(name):
                    if self._hostname is not None:
                        self._hostname = name
                else:
                    bad_name = form['hostname']
                    errors.insert(0, RENAME_ERROR)

        chime = self.chime()
        result = {
            'hostname': self.hostname(),
            'old_hostname': old,
            'chime': self.parts[1].CHIMES[chime - 1][2] if chime else '',
            'note': self.dim_note(self.night()),
        }
        if errors:
            result['error'] = ' '.join(errors) + SAVED_REST
        if bad_name is not None:
            result['bad_name'] = bad_name
        return result

    def play(self, file):
        """Plays a chime on the Mini's speaker; doesn't wait for it."""
        n = self.chime_number(file)
        if n:
            self.system.mini_link(self.config, '--play', n)
