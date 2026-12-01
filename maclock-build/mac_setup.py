#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mac_setup.py
#
# Wi-Fi setup from a phone. When the Mac has no saved Wi-Fi, or someone holds
# the left button for 10 seconds, it offers an open "Macintosh Mini XXXX"
# hotspot. Joining it opens a setup page (mac_setup_web.py) for the Wi-Fi, a
# password and, once the Mac is on that network, a ROM. The Mac's own screen
# shows what to do next (mac_setup_screen.py), drawn from status.json.
#
# Once the Mac is running, the same web server shows its Settings page
# (mac_settings.py) to anyone on the owner's network, unless the owner turned
# the web page off in the installer (WEB=0 in /etc/mac-setup.conf).
#
#   mac-setup serve     the service (root, mac-setup.service)
#   mac-setup needed    exit 0 if the launcher should show the setup screen
#                       (answered by the /usr/local/bin/mac-setup wrapper in
#                       shell, so the launcher never waits for Python)
#   mac-setup request   start setup now (the left button's 10-second hold)
#   mac-setup cancel    stop a setup started by the button
#   mac-setup screen    draw the setup screen on tty1
#   mac-setup web-password   set the web pages' password to the line on its
#                       input (root; the installer, when the owner asks for
#                       one). Never an argument: other programs can see those.
# ####################################

import json
import os
import pwd
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from mac_setup_rom import RomError, extract_rom

RUN_DIR = Path('/run/mac-setup')
STATE_DIR = Path('/var/lib/mac-setup')
CONF = '/etc/mac-setup.conf'
WEB_PASSWORD = STATE_DIR / 'web-password'   # web_auth.py; mini-link and mini-link-apply name it too
SERIAL = '/sys/firmware/devicetree/base/serial-number'
ZONE_TAB = '/usr/share/zoneinfo/zone.tab'

HOTSPOT_CON = 'mac-setup-hotspot'
NEW_CON = 'mac-setup-new'      # a network being tried, until it connects
HOTSPOT_IP = '10.42.0.1'
GIVE_UP_S = 300        # a button-started hotspot with nobody on it gives up
TRIAL_S = 60           # a new ROM counts once the emulator has run this long
TRIAL_ABANDON_S = 180  # ...or is forgotten if the emulator never started
NM_POLL_S = 5          # how often to ask NetworkManager while waiting
JOIN_DELAY_S = 3       # let the phone get the "Connecting…" page first
WIRED_GRACE_S = 30     # with a USB Ethernet adapter, wait this long for a wired address
SCAN_TRIES = 3         # Wi-Fi may not be ready at boot: scan again if nothing turns up
# The setup phases with a page to serve. Once setup is over ('off') there's
# the Settings page, on a Mini that has settings to show.
SERVE_PHASES = ('hotspot', 'connecting', 'rom', 'starting')
APPLY = '/usr/local/sbin/mini-link-apply'
MINI_LINK = '/usr/local/bin/mini-link'
HOSTS = '/etc/hosts'
CLOUD_DIR = '/etc/cloud'


@dataclass
class Config:
    user: str
    home: str
    emulator: str   # basilisk | sheepshaver
    prefs: str
    web: bool = True    # the Mac's web page, once it's set up (setup's own pages are always there)


@dataclass
class ConnectRequest:
    ssid: str
    wifi_password: str
    hidden: bool
    mac_password: str | None
    timezone: str | None


def load_config(path=CONF):
    values = {}
    for line in Path(path).read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    # Installs before 1.14.0 wrote no WEB line, and had the page
    return Config(values['USER'], values['HOME'], values['EMULATOR'], values['PREFS'],
                  web=values.get('WEB', '1') != '0')


def serial_suffix(path=SERIAL):
    try:
        serial = Path(path).read_bytes().strip(b'\0\n ').decode().lower()
    except OSError:
        serial = ''
    if len(serial) < 4:
        serial = Path('/etc/machine-id').read_text().strip()
    return serial[-4:]


def hotspot_ssid(suffix):
    return f'Macintosh Mini {suffix.upper()}'


def wifi_qr(ssid):
    # The Wi-Fi QR format phones' cameras understand; \ ; , : " are escaped.
    return 'WIFI:T:nopass;S:' + re.sub(r'([\\;,:"])', r'\\\1', ssid) + ';;'


def country_for_timezone(tz, zone_tab):
    if not tz:
        return None
    for line in zone_tab.splitlines():
        if line.startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) >= 3 and fields[2] == tz:
            return fields[0]
    return None


def _split_terse(line):
    # nmcli -t separates fields with ':' and escapes ':' and '\' in values.
    fields, cur, i = [], '', 0
    while i < len(line):
        ch = line[i]
        if ch == '\\' and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ':':
            fields.append(cur)
            cur = ''
        else:
            cur += ch
        i += 1
    fields.append(cur)
    return fields


def parse_scan(out):
    """nmcli -t -f SSID,SIGNAL output -> SSIDs, strongest first, no repeats."""
    best = {}
    for line in out.splitlines():
        fields = _split_terse(line)
        if len(fields) < 2 or not fields[0]:
            continue
        try:
            signal = int(fields[1])
        except ValueError:
            signal = 0
        best[fields[0]] = max(signal, best.get(fields[0], -1))
    return sorted(best, key=lambda s: -best[s])


def parse_saved(out):
    """nmcli -t -f NAME,TYPE connection show -> saved Wi-Fi names."""
    names = []
    for line in out.splitlines():
        fields = _split_terse(line)
        if len(fields) >= 2 and fields[1] == '802-11-wireless' and fields[0] != HOTSPOT_CON:
            names.append(fields[0])
    return names


def hosts_with_name(text, name):
    """/etc/hosts with every 127.0.1.1 line collapsed into one carrying the
    new name, as setup.sh's set_host does. Matching on the old name instead
    would add a second line whenever the file and the running hostname
    disagree, which is what cloud-init leaves behind."""
    out, seen = [], False
    for line in text.splitlines():
        if re.match(r'127\.0\.1\.1[ \t]', line):
            if not seen:
                out.append(f'127.0.1.1\t{name}')
                seen = True
            continue
        out.append(line)
    if not seen:
        out.append(f'127.0.1.1\t{name}')
    return '\n'.join(out) + '\n'


def _replace_text(path, text, mode=0o644):
    """Writes the file whole, or not at all."""
    tmp = Path(f'{path}.{os.getpid()}.new')
    tmp.write_text(text)
    os.chmod(tmp, mode)
    tmp.replace(path)


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _describe(e):
    # Never log a command line: joining a network puts its password on one.
    if isinstance(e, subprocess.SubprocessError) and getattr(e, 'cmd', None):
        return f'{type(e).__name__} running {e.cmd[0]}'
    return type(e).__name__ if isinstance(e, subprocess.SubprocessError) else repr(e)


class NM:
    """NetworkManager, through nmcli. Never restarts NetworkManager."""

    def saved_wifi(self):
        r = _run(['nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show'])
        if r.returncode:
            # Not "no networks": NetworkManager may just be restarting.
            raise RuntimeError('nmcli could not list connections')
        return parse_saved(r.stdout)

    def has_wired(self):
        out = _run(['nmcli', '-t', '-f', 'TYPE,STATE', 'device']).stdout
        return any(f[0] == 'ethernet' and f[1] not in ('unavailable', 'unmanaged')
                   for f in (_split_terse(line) for line in out.splitlines()) if len(f) >= 2)

    def scan(self):
        try:
            out = _run(['nmcli', '-t', '-f', 'SSID,SIGNAL', 'device', 'wifi', 'list',
                        '--rescan', 'yes'], timeout=30).stdout
        except (subprocess.SubprocessError, OSError):
            return []
        return parse_scan(out)

    def start_hotspot(self, ssid):
        _run(['nmcli', 'connection', 'delete', HOTSPOT_CON])
        add = _run(['nmcli', 'connection', 'add', 'save', 'no', 'type', 'wifi', 'ifname', 'wlan0',
                    'con-name', HOTSPOT_CON, 'autoconnect', 'no', 'ssid', ssid,
                    '802-11-wireless.mode', 'ap', '802-11-wireless.band', 'bg',
                    'ipv4.method', 'shared', 'ipv4.addresses', f'{HOTSPOT_IP}/24',
                    'ipv6.method', 'disabled'])
        up = _run(['nmcli', '--wait', '20', 'connection', 'up', HOTSPOT_CON])
        if add.returncode or up.returncode:
            raise RuntimeError(f'hotspot failed: {add.stderr.strip()} {up.stderr.strip()}')

    def stop_hotspot(self):
        _run(['nmcli', 'connection', 'down', HOTSPOT_CON])
        _run(['nmcli', 'connection', 'delete', HOTSPOT_CON])

    def join(self, ssid, password, hidden, timeout=45):
        # Tried under a temporary name, so a typo doesn't throw away a saved
        # profile that works. Only once it connects does it replace any saved
        # one of the same name (same network, new password). NetworkManager
        # works out WPA2/WPA3/open from the scan.
        _run(['nmcli', 'connection', 'delete', 'id', NEW_CON])
        _run(['nmcli', 'device', 'wifi', 'rescan'])
        time.sleep(4)
        cmd = ['nmcli', '--wait', str(timeout), 'device', 'wifi', 'connect', ssid,
               'ifname', 'wlan0', 'name', NEW_CON]
        if password:
            cmd += ['password', password]
        if hidden:
            cmd += ['hidden', 'yes']
        try:
            ok = _run(cmd, timeout=timeout + 15).returncode == 0
        except (subprocess.SubprocessError, OSError):
            ok = False
        if not ok:
            _run(['nmcli', 'connection', 'delete', 'id', NEW_CON])
            return False
        _run(['nmcli', 'connection', 'delete', 'id', ssid])
        _run(['nmcli', 'connection', 'modify', NEW_CON, 'connection.id', ssid])
        return True

    def client_count(self):
        out = _run(['iw', 'dev', 'wlan0', 'station', 'dump']).stdout
        return sum(1 for line in out.splitlines() if line.startswith('Station '))

    def ip(self):
        out = _run(['ip', '-4', '-o', 'addr', 'show', 'scope', 'global']).stdout
        for m in re.finditer(r'inet (\d+\.\d+\.\d+\.\d+)/', out):
            if m.group(1) != HOTSPOT_IP:
                return m.group(1)
        return None


class System:

    def set_password(self, user, password):
        if _run(['chpasswd'], input=f'{user}:{password}\n').returncode:
            return False
        _run(['passwd', '-u', user])
        return True

    def set_timezone(self, tz):
        _run(['timedatectl', 'set-timezone', tz])
        # Night dimming works out sunset from the time zone.
        _run(['systemctl', 'try-restart', 'brightness-control.service'])

    def set_hostname(self, name, hosts=HOSTS, cloud_dir=CLOUD_DIR):
        """Renames the Mini, as setup.sh's set_host does. True once the new
        name is the hostname; what follows only keeps it that way."""
        if _run(['hostnamectl', 'set-hostname', name]).returncode:
            return False
        try:
            # Never leave /etc/hosts short: losing it breaks localhost and sudo
            text = hosts_with_name(Path(hosts).read_text(), name)
            if 'localhost' in text:
                _replace_text(hosts, text)
            # cloud-init, where the image has it, puts the old name back at
            # every boot and re-adds it to /etc/hosts
            cfg = Path(cloud_dir) / 'cloud.cfg'
            if cfg.is_file():
                (Path(cloud_dir) / 'cloud.cfg.d').mkdir(exist_ok=True)
                _replace_text(Path(cloud_dir) / 'cloud.cfg.d' / '99-preserve-hostname.cfg',
                              '# Hostname is set locally; do not let cloud-init reset it each boot.\n'
                              'preserve_hostname: true\n')
                old = cfg.read_text()
                new = re.sub(r'(?m)^([ \t]*)-[ \t]+update_etc_hosts[ \t]*$',
                             r'\1# - update_etc_hosts   # disabled by macintosh-mini: '
                             r'/etc/hosts is managed locally', old)
                if new != old:
                    orig = Path(str(cfg) + '.orig')
                    if not orig.exists():
                        orig.write_text(old)
                    _replace_text(cfg, new)
        except OSError as e:
            print(f'mac-setup: renamed, but: {e!r}', file=sys.stderr, flush=True)
        # avahi answers for <name>.local, and keeps the name it started with
        _run(['systemctl', 'try-restart', 'avahi-daemon.service'])
        return True

    def apply(self, *args):
        """mini-link-apply, which saves the time zone and night dimming and
        checks what it's given. True when it worked."""
        try:
            return _run([APPLY, *[str(a) for a in args]], timeout=20).returncode == 0
        except (subprocess.SubprocessError, OSError):
            return False

    def mini_link(self, config, *args, wait=None):
        """Runs mini-link as the Mac's owner, whose home folder the chime is
        kept in. With `wait` (seconds), True when it worked; without, it's
        left to run by itself."""
        try:
            pw = pwd.getpwnam(config.user)
            p = subprocess.Popen(
                [MINI_LINK, *[str(a) for a in args]], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                user=pw.pw_uid, group=pw.pw_gid, extra_groups=os.getgrouplist(config.user, pw.pw_gid),
                cwd=config.home, env={'HOME': config.home, 'USER': config.user, 'LOGNAME': config.user,
                                      'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'})
        except (KeyError, OSError, subprocess.SubprocessError) as e:
            print(f'mac-setup: mini-link: {_describe(e)}', file=sys.stderr, flush=True)
            return False
        if wait is None:
            return True
        try:
            return p.wait(wait) == 0
        except subprocess.TimeoutExpired:
            return False

    def set_country(self, cc):
        _run(['iw', 'reg', 'set', cc])
        if os.path.exists('/usr/bin/raspi-config'):
            _run(['raspi-config', 'nonint', 'do_wifi_country', cc])

    def restart_tty1(self):
        _run(['systemctl', 'restart', 'getty@tty1.service'])

    def emulator_running(self):
        return any(_run(['pgrep', '-x', name]).returncode == 0
                   for name in ('BasiliskII', 'SheepShaver'))

    def emulator_started(self):
        """When the emulator running now started, in seconds since the Pi did,
        or None when there's none."""
        for name in ('BasiliskII', 'SheepShaver'):
            pid = _run(['pgrep', '-o', '-x', name]).stdout.strip()
            try:
                # field 22, counted after the name, which may hold spaces
                ticks = int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19])
                return ticks / os.sysconf('SC_CLK_TCK')
            except (OSError, ValueError, IndexError):
                continue
        return None

    def uptime(self):
        return time.clock_gettime(time.CLOCK_BOOTTIME)

    def boot_id(self):
        try:
            return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        except OSError:
            return ''

    def screen_reader(self, config, program=None):
        """Runs the screen's reader (mac_screen.py) as the Mac's owner, the
        only one the display answers. Returns the process, or None."""
        program = program or str(Path(__file__).with_name('mac_screen.py'))
        try:
            pw = pwd.getpwnam(config.user)
            # The display the emulator draws on: the owner's, the lowest-numbered
            numbers = sorted(int(p.name[1:]) for p in Path('/tmp/.X11-unix').glob('X*')
                             if p.name[1:].isdigit() and p.stat().st_uid == pw.pw_uid)
            if not numbers:
                return None
            return subprocess.Popen(
                [sys.executable, '-I', program, 'reader'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True,
                user=pw.pw_uid, group=pw.pw_gid, extra_groups=os.getgrouplist(config.user, pw.pw_gid),
                cwd=config.home, env={'HOME': config.home, 'USER': config.user, 'LOGNAME': config.user,
                                      'DISPLAY': f':{numbers[0]}', 'PATH': '/usr/bin:/bin'})
        except (KeyError, OSError, ValueError, subprocess.SubprocessError) as e:
            print(f'mac-setup: screen: {_describe(e)}', file=sys.stderr, flush=True)
            return None

    def stats(self, home='/'):
        """System Stats for the page: how busy the Pi and the emulator have
        been since the last asking (percent; the emulator's of one core), the
        Pi's memory and card as [free, all] in bytes, and seconds up."""
        import shutil
        out = {'up': 0, 'busy': 0, 'mac_busy': 0, 'mem': [0, 0], 'sd': [0, 0]}
        try:
            cpu = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
            idle, total = cpu[3] + cpu[4], sum(cpu[:8])
            mem = {}
            for line in Path('/proc/meminfo').read_text().splitlines():
                key, _, value = line.partition(':')
                mem[key] = int(value.split()[0]) * 1024
            out['mem'] = [mem.get('MemAvailable', 0), mem.get('MemTotal', 0)]
            out['up'] = int(float(Path('/proc/uptime').read_text().split()[0]))
        except (OSError, ValueError, IndexError):
            return out
        emulator = 0
        for name in ('BasiliskII', 'SheepShaver'):
            pid = _run(['pgrep', '-o', '-x', name]).stdout.strip()
            try:
                fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
                emulator = int(fields[11]) + int(fields[12])
                break
            except (OSError, ValueError, IndexError):
                continue
        now = time.monotonic()
        last = getattr(self, '_stats', None)
        self._stats = (now, idle, total, emulator)
        if last and now > last[0] and total > last[2]:
            out['busy'] = round(100 * (1 - (idle - last[1]) / (total - last[2])))
            ticks = os.sysconf('SC_CLK_TCK')
            out['mac_busy'] = max(0, min(100, round(100 * (emulator - last[3]) / ticks / (now - last[0]))))
        try:
            usage = shutil.disk_usage(home)
            out['sd'] = [usage.free, usage.total]
        except OSError:
            pass
        return out

    def pause_emulator(self, on):
        """Stops the emulator where it is, or lets it carry on: while a copy of
        a disk is sent, so the copy is of one moment."""
        for name in ('BasiliskII', 'SheepShaver'):
            _run(['pkill', '-STOP' if on else '-CONT', '-x', name])

    def beep(self):
        self.sound('beep')

    def sound(self, name):
        # Short tones made here (no Apple sounds), so setup can be heard as
        # well as seen: the screen alone can look as if nothing happened.
        path = RUN_DIR / f'{name}.wav'
        if not path.exists():
            write_tones(path, SOUNDS[name])
        # One at a time and to the end: the Pi's audio plays one sound at once,
        # and "connected" is followed straight away by "next".
        try:
            subprocess.run(['aplay', '-q', str(path)], timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            pass


# (frequency in Hz, seconds); 0 Hz is a rest.
SOUNDS = {
    'beep': ((880, .15),),                                         # button hold registered
    'ready': ((659, .12), (988, .22)),                             # setup network is up
    'connected': ((523, .1), (659, .1), (784, .1), (1047, .3)),    # joined the Wi-Fi
    'next': ((0, .3), (1319, .12), (0, .06), (1319, .2)),          # ...and there's a step 2
    'failed': ((392, .2), (262, .4)),                              # didn't work
}


def write_tones(path, notes, rate=22050):
    import math
    import wave
    frames = bytearray()
    for freq, secs in notes:
        n = int(rate * secs)
        for i in range(n):
            env = min(1.0, i / (rate * .005)) * (1 - i / n) ** 1.5 if freq else 0
            v = int(9000 * env * math.sin(2 * math.pi * freq * i / rate))
            frames += v.to_bytes(2, 'little', signed=True)
    tmp = Path(str(path) + '.tmp')
    with wave.open(str(tmp), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    tmp.replace(path)


class Controller:
    """Decides what setup is doing. tick() runs about once a second; the web
    pages call submit_wifi() and submit_rom() from their own threads."""

    def __init__(self, config, nm, system, clock=time.monotonic, run_dir=RUN_DIR,
                 state_dir=STATE_DIR, hostname=None, suffix=None, spawn=None,
                 sleep=time.sleep, zone_tab=None, chown=None):
        self.config = config
        self.nm = nm
        self.system = system
        self.clock = clock
        self.run_dir = Path(run_dir)
        self.state_dir = Path(state_dir)
        self.hostname = hostname or socket.gethostname()
        self.ssid = hotspot_ssid(suffix or serial_suffix())
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.sleep = sleep
        self._zone_tab = zone_tab
        self.chown = chown or self._chown_to_user
        self.lock = threading.RLock()
        self.settings = None   # mac_settings.Settings, on a Mini (serve() sets it)
        self.disks = None      # mac_disks.Disks, likewise
        self.screen = None     # mac_screen.Screen, likewise
        self.web_auth = None   # web_auth.WebAuth: the web pages' password (serve() sets it)

        self.phase = None      # set by the first tick()
        self.reason = None     # first-run | button
        self.error = None
        self.network = None
        self.networks = []
        self.ip = None
        self.hotspot_since = 0.0
        self.last_client = 0.0
        self.trial_started = 0.0
        self.last_nm_poll = -1e9
        self.started_at = None
        self._last_status = None

    # --- files -------------------------------------------------------------
    def _flag(self, name):
        return (self.run_dir / name).exists()

    def _clear(self, name):
        try:
            (self.run_dir / name).unlink()
        except FileNotFoundError:
            pass

    def needs_password(self):
        return (self.state_dir / 'needs-password').exists()

    def rom_path(self):
        try:
            for line in Path(self.config.prefs).read_text().splitlines():
                if line.startswith('rom '):
                    p = line[4:].strip()
                    return Path(p if p.startswith('/') else os.path.join(self.config.home, p))
        except OSError:
            pass
        return Path(self.config.home) / 'ROM'

    def has_rom(self):
        return self.rom_path().is_file()

    def zone_tab(self):
        if self._zone_tab is None:
            try:
                self._zone_tab = Path(ZONE_TAB).read_text()
            except OSError:
                self._zone_tab = ''
        return self._zone_tab

    def _chown_to_user(self, path):
        pw = pwd.getpwnam(self.config.user)
        os.chown(path, pw.pw_uid, pw.pw_gid)

    # --- state ---------------------------------------------------------------
    def state(self):
        with self.lock:
            return {
                'phase': self.phase or 'preparing',
                'reason': self.reason,
                'ssid': self.ssid,
                'networks': list(self.networks),
                'needs_password': self.needs_password(),
                'error': self.error,
                'network': self.network,
                'hostname': self.hostname,
                'user': self.config.user,
                'url': f'http://{self.hostname}.local/',
                'ip': self.ip,
            }

    def serving(self):
        """Whether there's a page to show now: a setup page, or Settings once
        the Mac is set up."""
        phase = self.state()['phase']
        if phase in SERVE_PHASES:
            return True
        return phase == 'off' and self.settings is not None and self.settings.available()

    def screen_for(self, s):
        phase = s['phase']
        ssid = s['ssid']
        blank = {'title': '', 'step': None, 'icon': None, 'lines': [], 'qr': None, 'note': None}

        def screen(**kw):
            return dict(blank, **kw)
        note = 'Press left button to cancel' if s['reason'] == 'button' else None
        if phase == 'hotspot':
            if s['error']:
                return screen(title="Couldn't join", step=1, qr=wifi_qr(ssid), note=note,
                              lines=[f"Couldn't join {s['network']}.", 'Check the password and',
                                     'join this network again:', '**' + ssid])
            return screen(title='Set up Wi-Fi', step=1, qr=wifi_qr(ssid), note=note,
                          lines=['Join this Wi-Fi network', 'on your phone:', '**' + ssid, '',
                                 'or scan the code.'])
        if phase == 'connecting':
            return screen(title='Connecting…', step=1, icon='wifi',
                          lines=['Joining', '**' + (s['network'] or ''), '', 'One moment…'])
        if phase == 'waiting':
            return screen(title='Looking for Wi-Fi…', icon='wifi',
                          lines=['To use a different', 'network, hold the left', 'button for 10 seconds.'])
        if phase == 'rom':
            if s['error']:
                lines = ["That ROM didn't start", 'the Mac. Try another.', '']
            else:
                lines = ['++Wi-Fi connected.', '']
            if s['ip']:
                # The code opens the page by address: .local names don't
                # resolve on every network.
                return screen(title='Add a ROM', step=2, qr=f"http://{s['ip']}/",
                              lines=lines + ['Scan the code, or open', f"**http://{s['ip']}",
                                             'on a computer.'])
            return screen(title='Add a ROM', step=2, icon='wifi',
                          lines=lines + ['On a computer, open', f"**{s['hostname']}.local"])
        if phase == 'starting':
            return screen(title='Starting up…', icon='check',
                          lines=['Got the ROM.', 'Listen for the chime!'])
        if phase == 'preparing':
            return screen(title='Wi-Fi setup', icon='wifi', lines=['One moment…'])
        return blank

    def _write_status(self):
        s = self.state()
        s['screen'] = self.screen_for(s)
        text = json.dumps(s, sort_keys=True)
        if text == self._last_status:
            return
        tmp = self.run_dir / 'status.json.tmp'
        tmp.write_text(text)
        os.chmod(tmp, 0o644)
        tmp.replace(self.run_dir / 'status.json')
        self._last_status = text

    # --- decisions -----------------------------------------------------------
    def tick(self):
        with self.lock:
            now = self.clock()
            if self.started_at is None:
                self.started_at = now
                self._clear('rom-trial')   # left over from before a restart
            if self._flag('cancel'):
                self._clear('cancel')
                if self.phase == 'hotspot' and self.reason == 'button':
                    self._end_button_setup()
            if self._flag('requested') and self.phase not in ('hotspot', 'connecting'):
                self._start_setup('button')
            elif self.phase == 'hotspot':
                if self.reason == 'button':
                    if self.nm.client_count() > 0:
                        self.last_client = now
                    if now - max(self.hotspot_since, self.last_client) > GIVE_UP_S:
                        self._end_button_setup()
            elif self.phase == 'starting':
                self._check_trial(now)
            elif self.phase == 'off':
                if not self.has_rom():          # deleted, or moved aside by the launcher
                    self.last_nm_poll = now
                    self._settle()
            elif self.phase in (None, 'preparing', 'waiting', 'rom'):
                if now - self.last_nm_poll >= NM_POLL_S or self.phase is None:
                    self.last_nm_poll = now
                    self._settle()
            self._write_status()

    def _settle(self):
        try:
            saved = self.nm.saved_wifi()
        except Exception as e:  # ask again at the next poll
            print(f'mac-setup: {_describe(e)}', file=sys.stderr, flush=True)
            return
        if not saved:
            # No Wi-Fi saved, but a wired connection (USB Ethernet) is not a first run.
            ip = self.nm.ip()
            if ip:
                self.ip = ip
                self.phase = 'off' if self.has_rom() else 'rom'
                return
            if self.nm.has_wired() and self.clock() - self.started_at < WIRED_GRACE_S:
                self.phase = 'preparing'
                return
            self._start_setup('first-run')
            return
        if self.has_rom():
            self.phase = 'off'
            return
        self.ip = self.nm.ip()
        self.phase = 'rom' if self.ip else 'waiting'

    def _start_setup(self, reason, error=None):
        if reason == 'button' and self.web_auth is not None:
            self.web_auth.set(None)     # the way back in when the pages' password is forgotten
        self.reason = reason
        self.error = error
        self._clear('rom-trial')     # a ROM still on trial is abandoned
        self.phase = 'preparing'
        self._write_status()         # the screen says "One moment…" during the scan
        self.networks = []
        for attempt in range(SCAN_TRIES):
            try:
                self.networks = self.nm.scan()
            except Exception as e:
                print(f'mac-setup: scan: {_describe(e)}', file=sys.stderr, flush=True)
            if self.networks:
                break
            if attempt < SCAN_TRIES - 1:
                self.sleep(3)
        try:
            self.nm.start_hotspot(self.ssid)
        except Exception as e:  # tried again on the next tick
            print(f'mac-setup: {_describe(e)}', file=sys.stderr, flush=True)
            return
        self.phase = 'hotspot'
        self.hotspot_since = self.last_client = self.clock()
        self.system.sound('ready')

    def _end_button_setup(self):
        self.nm.stop_hotspot()
        self._clear('requested')
        self.reason = None
        self.error = None
        self.phase = None
        self._settle()

    def _check_trial(self, now):
        if not self.has_rom():
            # The launcher moved it aside: the emulator quit straight away.
            self._clear('rom-trial')
            self.phase = 'rom'
            self.error = "That ROM didn't start the Mac. Try another."
            self.system.sound('failed')
            self.ip = self.nm.ip()
        elif now - self.trial_started >= TRIAL_S and self.system.emulator_running():
            self._clear('rom-trial')
            self.phase = 'off'
            self.error = None
        elif now - self.trial_started >= TRIAL_ABANDON_S:
            self._clear('rom-trial')
            self.phase = 'off'

    # --- from the web pages -------------------------------------------------
    def submit_wifi(self, req):
        with self.lock:
            if self.phase != 'hotspot':
                return
            if self.needs_password() and req.mac_password:
                if not self.system.set_password(self.config.user, req.mac_password):
                    self.error = "Couldn't set the Raspberry Pi's password. Try again."
                    self._write_status()
                    return self.error
                (self.state_dir / 'needs-password').unlink()
            self.phase = 'connecting'
            self.network = req.ssid
            self.error = None
            self._write_status()
        self.spawn(lambda: self._join(req))
        return None

    def _join(self, req):
        try:
            self.sleep(JOIN_DELAY_S)
            self.nm.stop_hotspot()
            # After the hotspot is down: a new Wi-Fi country can reset the radio.
            if req.timezone:
                self.system.set_timezone(req.timezone)
                cc = country_for_timezone(req.timezone, self.zone_tab())
                if cc:
                    self.system.set_country(cc)
            ok = self.nm.join(req.ssid, req.wifi_password, req.hidden)
        except Exception as e:
            print(f'mac-setup: joining failed: {_describe(e)}', file=sys.stderr, flush=True)
            ok = False
        with self.lock:
            if ok:
                self._clear('requested')
                self.reason = None
                self.system.sound('connected')
                if self.has_rom():
                    self.phase = 'off'
                else:
                    self.ip = self.nm.ip()
                    self.phase = 'rom'
                    self.system.sound('next')    # there's a second step
            else:
                self.system.sound('failed')
                self._start_setup(self.reason or 'first-run',
                                  error=f"Couldn't join {req.ssid}. Check the password and try again.")
            self._write_status()

    def submit_rom(self, data):
        with self.lock:
            if self.phase != 'rom':
                return 'This Mac already has a ROM.'
            try:
                rom = extract_rom(data, self.config.emulator)
            except RomError as e:
                return str(e)
            path = self.rom_path()
            tmp = path.with_name(path.name + '.part')
            tmp.write_bytes(rom)
            os.chmod(tmp, 0o644)
            self.chown(tmp)
            tmp.replace(path)
            (self.run_dir / 'rom-trial').touch()
            self.trial_started = self.clock()
            self.phase = 'starting'
            self.error = None
            self._write_status()
            return None


class WebServer:
    """The web server, listening only while there's a page to show
    (Controller.serving). sync() starts or stops it to match; it runs after
    every tick."""

    def __init__(self, controller, factory, port=80):
        self.controller = controller
        self.factory = factory      # (controller, port) -> a server with serve_forever()
        self.port = port
        self.server = None

    def sync(self):
        wanted = self.controller.serving()
        if wanted and self.server is None:
            try:
                self.server = self.factory(self.controller, self.port)
            except OSError as e:    # port busy: try again on the next tick
                print(f'mac-setup: web server: {e}', file=sys.stderr, flush=True)
                return
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        elif not wanted and self.server is not None:
            server, self.server = self.server, None
            server.shutdown()
            server.server_close()


# --- command line ------------------------------------------------------------
def serve():
    import mac_disks
    import mac_screen
    import mac_settings
    import mac_setup_web
    import web_auth
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    controller = Controller(load_config(), NM(), System())
    disks = mac_disks.Disks(controller.config, controller.system, STATE_DIR / 'disks.json')
    controller.web_auth = web_auth.WebAuth(WEB_PASSWORD)
    # The owner chooses in the installer whether the Mac has a web page. Without
    # one, nothing is served once setup is over (Controller.serving).
    if controller.config.web:
        controller.settings = mac_settings.Settings(controller.config, controller.system)
        controller.disks = disks
        controller.screen = mac_screen.Screen(lambda: controller.system.screen_reader(controller.config),
                                              controller.system.restart_tty1)
    controller.system.pause_emulator(False)     # in case a copy was cut short by a restart of this
    try:
        disks.settle()       # deletes the disks that were waiting for a restart
        disks.sweep()        # and what an upload cut short left behind
    except Exception as e:
        print(f'mac-setup: disks: {_describe(e)}', file=sys.stderr, flush=True)
    web = WebServer(controller, mac_setup_web.make_server)
    print(f'mac-setup running, hotspot name "{controller.ssid}"', flush=True)
    while True:
        try:
            controller.tick()
            web.sync()
        except Exception as e:  # keep going; the next tick tries again
            print(f'mac-setup: {_describe(e)}', file=sys.stderr, flush=True)
        time.sleep(1)


def request():
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    (RUN_DIR / 'requested').touch()
    system = System()
    system.restart_tty1()   # quit Mac OS; the launcher then shows the setup screen
    system.beep()
    return 0


def cancel():
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    (RUN_DIR / 'cancel').touch()
    return 0


def web_password(read=None, path=None):
    """Sets the web pages' password to the first line of input. The running
    service looks at the file for every request, so it asks from then on."""
    import web_auth
    # As bytes, and UTF-8 or nothing: a browser sends the password as UTF-8
    # whatever this terminal's locale says, and the two have to match
    line = (read or sys.stdin.buffer.readline)().rstrip(b'\r\n')
    try:
        password = line.decode('utf-8')
    except UnicodeDecodeError:
        print("mac-setup: that password has a character this terminal didn't send as UTF-8", file=sys.stderr)
        return 2
    if not password or len(line) > web_auth.MAX_BYTES:
        print(f'mac-setup: a web page password is 1 to {web_auth.MAX_BYTES} characters', file=sys.stderr)
        return 2
    path = Path(path or WEB_PASSWORD)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    if not web_auth.WebAuth(path).set(password):
        print(f"mac-setup: couldn't save the web page password in {path}", file=sys.stderr)
        return 1
    return 0


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ''
    if cmd == 'serve':
        return serve()
    if cmd == 'request':
        return request()
    if cmd == 'cancel':
        return cancel()
    if cmd == 'screen':
        import mac_setup_screen
        return mac_setup_screen.main(RUN_DIR / 'status.json', RUN_DIR / 'requested')
    if cmd == 'web-password':
        return web_password()
    print('usage: mac-setup serve|request|cancel|screen|web-password', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
