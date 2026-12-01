#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mac_disks.py
#
# The Mac's disks, for the Disks window on the Settings web page
# (mac_setup_web.py, web_disks.js): the list, disks coming in (uploads and
# links), which one starts up the Mac, deleting one and sending a copy back.
# The Macintosh Mini ESP32's main/disks.c and disks_web.c, for the Pi.
#
# The Mac's disks are the `disk` lines in the emulator's prefs file, in
# order; the Mac starts up from the first. The installer writes one and
# keeps the file on an update, so the lines are the owner's and the window
# only moves, adds and removes them. It looks after the disks that are plain
# files in the owner's home folder and belong to the owner; any other `disk`
# line (a device, a file somewhere else) is left exactly as it is.
#
# mac-setup runs as root, and the prefs file and the home folder are the
# owner's, so nothing here follows a link or touches a file the owner
# doesn't own.
#
# A disk coming in is checked from its first 2 KB before anything is
# written: an Apple partition map (most disk images, BlueSCSI's too), a bare
# HFS or HFS+ volume, or a DiskCopy 4.2 image (floppies), whose header is
# dropped. A .zip is kept until it's all in, then its first disk is taken.
# It's written to NAME.part and gets its name once it's complete.
#
# Besides the Mac's disks the window lists the other disk images in the home
# folder, which Mount adds to the prefs and Unmount takes out again. The
# emulator reads its prefs when it starts, so every change waits for the
# Mac's next restart, and the window says so. A disk to delete is taken off
# the list at once and deleted after that restart, since Mac OS keeps it
# open until then; one restart does any number.
# ####################################

import json
import os
import secrets
import stat
import sys
import threading
import time
import urllib.parse
import zlib

DISK_SUFFIXES = ('.hda', '.dsk', '.img', '.hfv')
OTHER_SUFFIXES = ('.image', '.dc42', '.dmg', '.toast', '.iso', '.cdr', '.zip', '.bin')
OURS_PREFIX = 'macos-8.1-basilisk-ii-'
HEAD = 2048
MIN_DISK = 400 * 1024           # a 400K floppy
SPARE = 256 * 1024 * 1024       # left free on the card: it's the Pi's system disk too
STALE_S = 30                    # an upload with nothing for this long has been left
BLOCK = 1 << 20

NOT_A_DISK = "That file isn't a Mac disk image."
CANT_WRITE = "The Mini couldn't write to its SD card. Is it full?"
BUSY = 'Another disk is on its way in. Try again when it’s done.'
FULL = 'The SD card is full. Delete a disk to make room.'
STOPPED = 'The upload stopped part way. Try again, and keep the page open until it’s done.'


class DiskError(Exception):
    """str(e) is the message for the owner. fatal: nothing else in a .zip is
    worth trying after it (the card is full)."""

    def __init__(self, message, fatal=False):
        super().__init__(message)
        self.fatal = fatal


def size_text(n):
    """ "1.8 GB", "500 MB" """
    mb = n / 1048576
    if mb >= 1024:
        return f'{mb / 1024:.1f}'.removesuffix('.0') + ' GB'
    return f'{round(mb)} MB' if mb >= 1 else f'{max(1, round(n / 1024)) if n else 0} KB'


def suffix(name):
    dot = name.rfind('.')
    return name[dot:].lower() if dot > 0 else ''


# --- what a file is ----------------------------------------------------------

def _be16(b, at):
    return int.from_bytes(b[at:at + 2], 'big')


def _be32(b, at):
    return int.from_bytes(b[at:at + 4], 'big')


def check_head(h, name):
    """What the start of a file is: (kind, skip, limit). kind is 'hda' (a
    partitioned disk) or 'dsk' (a bare volume or a floppy); skip is how many
    bytes at the front to drop, and limit, if not 0, the disk's own length
    (a DiskCopy image's tags follow it). Raises DiskError for anything else,
    saying what it is when that helps."""
    n = len(h)
    if n >= 1026 and _be16(h, 0) == 0x4552 and _be16(h, 512) == 0x504D:     # "ER", "PM"
        return 'hda', 0, 0
    if n >= 1026 and _be16(h, 1024) in (0x4244, 0x482B, 0x4858):           # HFS, HFS+
        return 'dsk', 0, 0
    if n >= 84 + 1026 and 1 <= h[0] <= 63 and _be16(h, 0x52) == 0x0100:     # DiskCopy 4.2
        if _be16(h, 84 + 1024) == 0xD2D7:
            raise DiskError("That's a 400K floppy from the first Macs, which Mac OS 8.1 can't read.")
        if _be16(h, 84 + 1024) == 0x4244:
            return 'dsk', 84, _be32(h, 0x40)
    s = suffix(name)
    if h[:4] == b'SIT!' or h[:7] == b'StuffIt' or s in ('.sit', '.sea'):
        raise DiskError("That's a StuffIt archive, not a disk image. Open it with StuffIt Expander or "
                        'The Unarchiver to get the disk image out, then add that.')
    if h[:4] in (b'7z\xbc\xaf', b'Rar!') or h[:2] == b'\x1f\x8b':
        raise DiskError("That's a compressed archive. Unpack it first, then add the disk image inside.")
    if s == '.dmg':
        raise DiskError("That's a disk image for Mac OS X, which this Mac can't use. It needs an older "
                        'kind: .hda, .dsk, .img or .hfv.')
    if s in ('.iso', '.toast', '.cdr'):
        raise DiskError("That's a CD image. The Mini has no CD drive, so it can't use it.")
    raise DiskError(NOT_A_DISK)


def volume_info(f):
    """(name, boots) of the volume in an open disk image: its name ('' for
    HFS+, whose name is deep in the catalog) and whether it has a System
    Folder. Like Basilisk II, a partitioned disk's volume is its first
    Apple_HFS partition. None when it isn't a Mac volume."""
    def read_at(off, n=512):
        f.seek(off)
        return f.read(n)
    try:
        b = read_at(0)
        vol = 0
        if len(b) == 512 and _be16(b, 0) == 0x4552:
            vol = None
            for i in range(1, 65):
                b = read_at(i * 512)
                if len(b) < 512 or _be16(b, 0) != 0x504D:
                    break
                if b[48:80].rstrip(b'\0') == b'Apple_HFS':
                    vol = _be32(b, 8) * 512
                    break
                if i >= _be32(b, 4):
                    break
            if vol is None:
                return None
        b = read_at(vol + 1024)
    except (OSError, ValueError):
        return None
    if len(b) < 512:
        return None
    sig = _be16(b, 0)
    if sig == 0x4244:       # HFS, maybe wrapping an HFS+ volume of the same name
        raw = b[37:37 + min(b[36], 27)]
        name = ''.join(c for c in raw.decode('mac_roman', 'replace') if c >= ' ' and c != '\x7f')
        return name, _be32(b, 92) != 0      # drFndrInfo[0]: the System Folder
    if sig in (0x482B, 0x4858):
        return '', _be32(b, 80) != 0        # finderInfo[0]
    return None


def safe_name(name, kind, taken):
    """A plain file name for the home folder: the name without its suffix,
    then the disk's own suffix or the kind's. taken(name) says a name is in
    use."""
    name = name.replace('\\', '/').rsplit('/', 1)[-1]
    s = suffix(name)
    ext = '.' + kind
    if s in DISK_SUFFIXES:
        ext, name = name[-len(s):], name[:-len(s)]
    elif s in OTHER_SUFFIXES:
        name = name[:-len(s)]
    base = ''
    for c in name[:59]:
        fine = (c.isascii() and c.isalnum()) or c in " -_.()+&,'"
        if not base and c in '. ':
            fine = False
        base += c if fine else '-'
    base = base.rstrip(' .') or 'Disk'
    out = base + ext
    for i in range(2, 100):
        if not taken(out):
            break
        out = f'{base} {i}{ext}'
    return out


# --- the prefs file ------------------------------------------------------------

def disk_lines(text):
    """The paths on the prefs file's `disk` lines, in order, as written."""
    return [line[5:].strip() for line in text.splitlines() if line.startswith('disk ')]


def with_disk_lines(text, paths):
    """The prefs with its `disk` lines replaced by these, where the first one
    was (at the top if there was none)."""
    out, placed = [], False
    for line in text.splitlines():
        if line.startswith('disk '):
            if not placed:
                out += [f'disk {p}' for p in paths]
                placed = True
            continue
        out.append(line)
    if not placed:
        out = [f'disk {p}' for p in paths] + out
    return '\n'.join(out) + '\n'


# --- a disk coming in ----------------------------------------------------------

class Incoming:
    """One disk on its way in: feed() it the file's bytes, then end()."""

    def __init__(self, disks, name, size_hint=0):
        self.disks = disks
        self.name = name
        self.size_hint = size_hint
        self.head = b''
        self.decided = False
        self.zip = False
        self.skip = self.limit = self.taken = 0
        self.file = None        # the name it will have
        self.part = None
        self.f = None

    def _open(self, path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        self.disks.chown(fd)
        return os.fdopen(fd, 'wb')

    def _decide(self):
        self.decided = True
        if self.head[:4] == b'PK\x03\x04':
            self.zip = True
            need = self.size_hint * 2       # the .zip, then the disk out of it (at least)
            self.file = self.disks.free_name('upload.zip')
        else:
            kind, self.skip, self.limit = check_head(self.head, self.name)
            need = self.limit or self.size_hint
            self.file = self.disks.free_name(safe_name(self.name, kind, self.disks.name_taken))
        self.disks.check_room(need)
        self.part = os.path.join(self.disks.home, self.file + '.part')
        try:
            self.f = self._open(self.part)
        except OSError:
            self.part = None
            raise DiskError(CANT_WRITE, fatal=True)
        head, self.head = self.head, b''
        self._write(head[self.skip:])

    def _write(self, data):
        if self.limit:
            data = data[:max(0, self.limit - self.taken)]
        self.taken += len(data)
        # However long it said it was (a link may not say, and a .zip can say
        # anything), the card is never filled: it's the Pi's system disk too
        if data and self.disks.free() < SPARE:
            raise DiskError(FULL, fatal=True)
        try:
            self.f.write(data)
        except OSError:
            raise DiskError(CANT_WRITE, fatal=True)

    def feed(self, data):
        if not self.decided:
            self.head += data
            if len(self.head) < HEAD:
                return
            self._decide()
        else:
            self._write(data)

    def end(self):
        """Finishes the disk; returns its file name."""
        if not self.decided:
            self._decide()      # shorter than the head: not a disk, and it says so
        self.f.close()
        self.f = None
        if self.zip:
            return self._unzip()
        if self.taken < MIN_DISK:
            raise DiskError(NOT_A_DISK)
        os.replace(self.part, os.path.join(self.disks.home, self.file))
        self.part = None
        return self.file

    def _unzip(self):
        import zipfile
        zip_path, self.part = self.part, None
        first_why = None
        try:
            try:
                z = zipfile.ZipFile(zip_path)
            except (zipfile.BadZipFile, OSError):
                raise DiskError("That .zip can't be opened. Download it again, then add it.")
            with z:
                for info in z.infolist():
                    if info.is_dir() or '__MACOSX/' in info.filename:
                        continue
                    base = info.filename.rsplit('/', 1)[-1]
                    if base.startswith('.'):
                        continue
                    try:
                        with z.open(info) as src:
                            inner = Incoming(self.disks, base, info.file_size)
                            try:
                                while True:
                                    block = src.read(BLOCK)
                                    if not block:
                                        break
                                    inner.feed(block)
                                return inner.end()
                            except BaseException:
                                inner.abort()
                                raise
                    except DiskError as e:
                        if e.fatal:
                            raise
                        if str(e) != NOT_A_DISK and first_why is None:
                            first_why = str(e)
                    except (zipfile.BadZipFile, zlib.error, OSError, NotImplementedError, RuntimeError):
                        raise DiskError("That .zip can't be opened. Download it again, then add it.")
            raise DiskError(first_why or "There's no Mac disk image in that .zip.")
        finally:
            try:
                os.unlink(zip_path)
            except OSError:
                pass

    def abort(self):
        if self.f:
            self.f.close()
            self.f = None
        if self.part:
            try:
                os.unlink(self.part)
            except OSError:
                pass
            self.part = None


# --- the disks -----------------------------------------------------------------

class Disks:
    """The Mac's disks and the one transfer that can be going on. `system`
    restarts and pauses the Mac (mac_setup.System); everything else can be
    swapped for the tests."""

    def __init__(self, config, system, marks_file, owner=None, chown=None, free=None,
                 clock=time.monotonic, opener=None):
        self.config = config
        self.home = config.home
        self.system = system
        self.marks_file = str(marks_file)
        self._owner = owner             # the owner's uid, for the tests
        self._chown = chown
        self._free = free
        self.clock = clock
        self.opener = opener            # url -> a response to read, for the tests
        self.lock = threading.RLock()
        self.job = {'id': 0, 'state': 'idle', 'kind': '-', 'done': 0, 'total': 0,
                    'name': '', 'file': '', 'why': ''}
        self.incoming = None            # the upload under way
        self.inflate = None
        self.expect = 0                 # bytes of the upload taken so far, as sent
        self.inflated = 0               # ...and unpacked
        self.last_piece = 0.0
        self.paused = False             # the Mac, for a copy
        # What a copy has to be asked for with. The window is told it (/disks.json, which
        # another site's page can't read); a link to a copy alone, on any other page,
        # would otherwise pause the Mac for as long as its disk takes to send
        self.key = secrets.token_urlsafe(16)

    # --- the owner's files -------------------------------------------------
    def owner(self):
        if self._owner is None:
            import pwd
            pw = pwd.getpwnam(self.config.user)
            self._owner = (pw.pw_uid, pw.pw_gid)
        return self._owner

    def chown(self, fd_or_path):
        if self._chown:
            return self._chown(fd_or_path)
        uid, gid = self.owner()
        if isinstance(fd_or_path, int):
            os.fchown(fd_or_path, uid, gid)
        else:
            os.chown(fd_or_path, uid, gid, follow_symlinks=False)

    def free(self):
        if self._free:
            return self._free()
        import shutil
        return shutil.disk_usage(self.home).free

    def check_room(self, need):
        free = self.free()
        if need and need + SPARE > free:
            raise DiskError(f'The SD card has {size_text(max(0, free - SPARE))} free, and that disk needs '
                            f'{size_text(need)}. Delete a disk to make room.', fatal=True)

    def open_disk(self, path):
        """A disk the window looks after, opened for reading, or None: a
        plain file in the home folder itself that the owner owns."""
        if os.path.dirname(path) != self.home.rstrip('/'):
            return None
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            return None
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != self.owner()[0]:
            os.close(fd)
            return None
        return os.fdopen(fd, 'rb')

    def name_taken(self, name):
        return (os.path.lexists(os.path.join(self.home, name))
                or os.path.lexists(os.path.join(self.home, name + '.part')))

    def free_name(self, name):
        if not self.name_taken(name):
            return name
        stem, ext = os.path.splitext(name)
        for i in range(2, 100):
            if not self.name_taken(f'{stem} {i}{ext}'):
                return f'{stem} {i}{ext}'
        raise DiskError(CANT_WRITE, fatal=True)

    # --- the prefs file ------------------------------------------------------
    def _prefs_text(self):
        try:
            fd = os.open(self.config.prefs, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return ''
        with os.fdopen(fd, 'r', encoding='utf-8', errors='surrogateescape') as f:
            return f.read()

    def _write_prefs(self, text):
        tmp = f'{self.config.prefs}.{os.getpid()}.new'
        try:
            os.unlink(tmp)
        except OSError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, 'w', encoding='utf-8', errors='surrogateescape') as f:
            f.write(text)
            self.chown(f.fileno())
        os.replace(tmp, self.config.prefs)

    def _full(self, written):
        return written if written.startswith('/') else os.path.join(self.home, written)

    # --- what's waiting for a restart ----------------------------------------
    # The emulator reads its prefs when it starts, so a change to the Mac's
    # disks shows on the Mac at its next restart. The state file keeps, for
    # each disk changed since: when ("at", seconds since the Pi started), and
    # for one to delete, its size (a different disk put there under the same
    # name stays) and where its line was, for Undo Delete. "boot" tells a
    # change made before the Pi was last turned off, which any start applied.
    def _state(self):
        try:
            with open(self.marks_file) as f:
                state = json.load(f)
            ok = (isinstance(state, dict) and isinstance(state.get('delete'), dict)
                  and isinstance(state.get('changed'), dict)
                  and all(isinstance(v, (int, float)) for v in state['changed'].values())
                  and all(isinstance(v, dict) and isinstance(v.get('size'), int)
                          and isinstance(v.get('at'), (int, float)) for v in state['delete'].values()))
            if ok:
                return state
        except (OSError, ValueError):
            pass
        return {'boot': self.system.boot_id(), 'delete': {}, 'changed': {}}

    def _save_state(self, state):
        tmp = self.marks_file + '.new'
        with open(tmp, 'w') as f:
            json.dump(state, f)
        os.replace(tmp, self.marks_file)

    def _applied(self, state, at, started):
        """Whether the Mac has restarted since a change made at `at`."""
        return state.get('boot') != self.system.boot_id() or started is None or started > at

    def _changed(self, state, file):
        state['boot'] = self.system.boot_id()
        state['changed'][file] = self.system.uptime()

    def settle(self):
        """Forgets the changes a restart has applied, and deletes the disks
        that were waiting for one. Returns the state."""
        state = self._state()
        started = self.system.emulator_started()
        before = json.dumps(state, sort_keys=True)
        state['changed'] = {f: at for f, at in state['changed'].items()
                            if not self._applied(state, at, started)}
        for file, mark in list(state['delete'].items()):
            if self._applied(state, mark['at'], started):
                self._unlink(file, mark['size'])
                del state['delete'][file]
        if not state['changed'] and not state['delete']:
            state['boot'] = self.system.boot_id()
        if json.dumps(state, sort_keys=True) != before:
            self._save_state(state)
        return state

    def sweep(self):
        """Deletes what a disk on its way in left behind when this stopped
        (an update, the power): its NAME.part, which the window doesn't show.
        For when the service starts, with nothing on its way in."""
        try:
            names = os.listdir(self.home)
        except OSError:
            return
        for name in names:
            if not name.endswith('.part') or suffix(name[:-5]) not in DISK_SUFFIXES + ('.zip',):
                continue
            path = os.path.join(self.home, name)
            f = self.open_disk(path)        # the owner's plain file, not a link
            if f is None:
                continue
            f.close()
            try:
                os.unlink(path)
            except OSError:
                pass

    def _unlink(self, file, size):
        """Deletes a disk in the home folder, if it's still the one meant."""
        path = os.path.join(self.home, file)
        f = self.open_disk(path)
        if f is None:
            return
        with f:
            same = os.fstat(f.fileno()).st_size == size
        if same and not any(self._full(w) == path for w in disk_lines(self._prefs_text())):
            try:
                os.unlink(path)
            except OSError:
                pass

    # --- the list --------------------------------------------------------------
    def _entry(self, path, state):
        f = self.open_disk(path)
        if f is None:
            return None
        with f:
            size = os.fstat(f.fileno()).st_size
            info = volume_info(f)
        file = os.path.basename(path)
        mark = state['delete'].get(file)
        return {'path': path, 'file': file, 'name': (info and info[0]) or os.path.splitext(file)[0],
                'size': size, 'boots': bool(info and info[1]), 'ours': file.startswith(OURS_PREFIX),
                'startup': False, 'mounted': False, 'written': None,
                'marked': bool(mark and mark['size'] == size),
                'pending': file in state['changed']}

    def entries(self, state=None):
        """The disks the window shows: the Mac's own, in the prefs' order
        (mounted, with `written`, the path as the prefs has it), then the
        other disk images in the home folder, by name."""
        state = state or self._state()
        out, seen, first = [], set(), True
        for written in disk_lines(self._prefs_text()):
            startup, first = first, False
            path = self._full(written)
            if os.path.basename(path) in seen:
                continue
            d = self._entry(path, state)
            if d is None:
                continue
            seen.add(d['file'])
            d.update(written=written, mounted=True, startup=startup, marked=False)
            out.append(d)
        try:
            names = sorted(os.listdir(self.home), key=str.lower)
        except OSError:
            names = []
        for name in names:
            if name in seen or name.startswith('.') or suffix(name) not in DISK_SUFFIXES:
                continue
            d = self._entry(os.path.join(self.home, name), state)
            if d is not None:
                out.append(d)
        return out

    def listing(self):
        """What /disks.json says."""
        with self.lock:
            self._forget_stale_upload()
            state = self.settle()
            shown = ('file', 'name', 'size', 'boots', 'ours', 'startup', 'mounted', 'pending', 'marked')
            return {'free': max(0, self.free() - SPARE), 'mac': self.system.emulator_running(),
                    'disks': [{k: d[k] for k in shown} for d in self.entries(state)],
                    # "Get Mac OS 8.1 again" isn't on the Pi: the installer fetches that disk
                    'ours': True, 'job': dict(self.job), 'key': self.key}

    def _find(self, file, state=None):
        for d in self.entries(state):
            if d['file'] == file:
                return d
        raise DiskError("That disk isn't on the Mini any more.")

    # --- the transfer going on -------------------------------------------------
    def claim(self, kind, name, total=0):
        with self.lock:
            self._forget_stale_upload()
            if self.job['state'] == 'running':
                raise DiskError(BUSY)
            self.job = {'id': self.job['id'] + 1, 'state': 'running', 'kind': kind, 'done': 0,
                        'total': total, 'name': name, 'file': '', 'why': ''}
            return self.job['id']

    def finish(self, ok, why='', file=''):
        with self.lock:
            self.job.update(state='done' if ok else 'failed', why=why, file=file)

    def _forget_stale_upload(self):
        if self.incoming and self.clock() - self.last_piece > STALE_S:
            self.incoming.abort()
            self.incoming = None
            self.finish(False, 'The upload stopped part way.')

    # --- adding ----------------------------------------------------------------
    def _add_to_prefs(self, file):
        """A disk that has just come in becomes one of the Mac's."""
        text = self._prefs_text()
        self._write_prefs(with_disk_lines(text, disk_lines(text) + [os.path.join(self.home, file)]))
        state = self._state()
        if self.system.emulator_started() is not None:
            self._changed(state, file)
            self._save_state(state)

    def upload_piece(self, name, size, offset, done, deflated, last, data):
        """One piece of an upload, in order. Returns {'file': name} on the
        last, {} before; raises DiskError."""
        with self.lock:
            self._forget_stale_upload()
            if offset == 0:
                if self.incoming:           # the page started over
                    self.incoming.abort()
                    self.incoming = None
                    self.finish(False, 'The upload stopped part way.')
                self.claim('u', name, size)
                self.incoming = Incoming(self, name, size)
                self.inflate = zlib.decompressobj(-15) if deflated else None
                self.expect = self.inflated = 0
            elif not self.incoming or offset != self.expect:
                if self.incoming:
                    self.incoming.abort()
                    self.incoming = None
                    self.finish(False, 'The upload stopped part way.')
                raise DiskError(STOPPED)
            self.last_piece = self.clock()
            piece = len(data)
            try:
                if self.inflate:
                    while True:
                        block = self.inflate.decompress(data, BLOCK)
                        data = self.inflate.unconsumed_tail
                        self.inflated += len(block)
                        if self.inflated > size:
                            raise DiskError(NOT_A_DISK)     # more than the file it said it was
                        if block:
                            self.incoming.feed(block)
                        if not data and len(block) < BLOCK:
                            break
                else:
                    self.incoming.feed(data)
                self.expect = offset + piece
                self.job['done'] = min(done, size)
                if not last:
                    return {}
                # All of it, or it isn't the disk: a short one would be mounted as it is
                if (self.inflated != size or not self.inflate.eof) if self.inflate else self.expect != size:
                    raise DiskError(STOPPED)
                file = self.incoming.end()
                self.incoming = None
                self._add_to_prefs(file)
                self.finish(True, file=file)
                return {'file': file}
            except (DiskError, zlib.error, OSError) as e:
                why = str(e) if isinstance(e, DiskError) else NOT_A_DISK if isinstance(e, zlib.error) else CANT_WRITE
                if self.incoming:
                    self.incoming.abort()
                    self.incoming = None
                self.finish(False, why)
                raise DiskError(why)

    def fetch_link(self, url, spawn=None):
        """Downloads a disk from a link, by itself: the page follows the job."""
        if urllib.parse.urlsplit(url).scheme not in ('http', 'https'):
            raise DiskError("That link doesn't look right. It should start with http:// or https://.")
        # A link pasted with a space or an accent in it still works
        url = urllib.parse.quote(url, safe="%:/?#[]@!$&'()*+,;=~")
        name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1]) or 'Disk'
        self.claim('l', name)
        (spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start()))(lambda: self._fetch(url, name))

    def _fetch(self, url, name):
        incoming = None
        try:
            if self.opener:
                r = self.opener(url)
            else:
                import urllib.request
                r = urllib.request.urlopen(urllib.request.Request(
                    url, headers={'User-Agent': 'macintosh-mini-setup'}), timeout=60)
            with r:
                total = int(r.headers.get('Content-Length') or 0)
                self.job['total'] = total
                incoming = Incoming(self, name, total)
                while True:
                    block = r.read(BLOCK)
                    if not block:
                        break
                    incoming.feed(block)
                    self.job['done'] += len(block)
                file = incoming.end()
            with self.lock:
                self._add_to_prefs(file)
            self.finish(True, file=file)
        except DiskError as e:
            if incoming:
                incoming.abort()
            self.finish(False, str(e))
        except Exception as e:   # the network, mostly
            print(f'mac-setup: disk link: {type(e).__name__}: {e}', file=sys.stderr, flush=True)
            if incoming:
                incoming.abort()
            self.finish(False, "Couldn't download that link. Check it and try again.")

    # --- changing --------------------------------------------------------------
    def _set_lines(self, change):
        """Rewrites the prefs' `disk` lines: change(list of paths as
        written) returns the new list."""
        text = self._prefs_text()
        self._write_prefs(with_disk_lines(text, change(disk_lines(text))))

    def _last_startup(self, d, state):
        """Whether the Mac would have nothing to start up from without d."""
        return d['boots'] and not any(x['mounted'] and x['boots'] and x['file'] != d['file']
                                      for x in self.entries(state))

    def mount(self, file, on):
        """Makes a disk in the home folder one of the Mac's, or not one any
        more. Either way the Mac sees it at its next restart."""
        with self.lock:
            state = self.settle()
            d = self._find(file, state)
            if on == d['mounted']:
                return
            if on:
                if d['marked']:
                    raise DiskError('That disk is being deleted. Undo Delete first.')
                self._set_lines(lambda lines: lines + [d['path']])
            else:
                if self._last_startup(d, state):
                    raise DiskError("That's the only disk your Mac can start up from.")
                self._set_lines(lambda lines: [p for p in lines if p != d['written']])
            if d['pending']:
                # Changed back before a restart: it's as the Mac has it again. (Still
                # waiting, it would pass for a disk the Mac doesn't have open.)
                state['changed'].pop(file, None)
            else:
                self._changed(state, file)
            self._save_state(state)

    def mark(self, file, on):
        """Delete, or Undo Delete. A disk the Mac may have open is taken off
        the Mac's list and deleted once the Mac has restarted; one it can't
        have open goes at once."""
        with self.lock:
            state = self.settle()
            d = self._find(file, state)
            if not on:
                mark = state['delete'].pop(file, None)
                if mark and mark.get('written') and not d['mounted']:
                    at = mark.get('index', 1 << 30)
                    self._set_lines(lambda lines: lines[:at] + [mark['written']] + lines[at:])
                    if mark.get('was_pending'):
                        self._changed(state, file)
                    else:
                        state['changed'].pop(file, None)
                self._save_state(state)
                return
            if d['marked']:
                return
            if d['mounted'] and self._last_startup(d, state):
                raise DiskError("That's the only disk your Mac can start up from.")
            in_use = self.system.emulator_started() is not None and d['mounted'] != d['pending']
            mark = {'size': d['size'], 'at': self.system.uptime()}
            if d['mounted']:
                lines = disk_lines(self._prefs_text())
                mark.update(written=d['written'], index=lines.index(d['written']),
                            was_pending=d['pending'])
                self._set_lines(lambda lines: [p for p in lines if p != d['written']])
            if not in_use:
                state['changed'].pop(file, None)
                self._save_state(state)
                self._unlink(file, d['size'])
                return
            state['boot'] = self.system.boot_id()
            state['delete'][file] = mark
            state['changed'].pop(file, None)
            self._save_state(state)

    def restart(self, file=''):
        """Restarts the Mac, from `file` if given. That applies everything
        that was waiting: the disks marked to delete go now."""
        with self.lock:
            if self.job['state'] == 'running':
                raise DiskError(BUSY)
            state = self.settle()
            if file:
                d = self._find(file, state)
                if not d['boots'] or not d['mounted']:
                    raise DiskError("Your Mac can't start up from that disk.")
                self._set_lines(lambda lines: [d['written']] + [p for p in lines if p != d['written']])
            for name, mark in state['delete'].items():
                self._unlink(name, mark['size'])
            self._save_state({'boot': self.system.boot_id(), 'delete': {}, 'changed': {}})
        self.system.restart_tty1()

    # --- sending a copy --------------------------------------------------------
    def copy_open(self, file):
        """(file name, the disk open for reading). If the Mac may have it
        open, the Mac is paused until copy_close(), so the copy is of one
        moment."""
        with self.lock:
            d = self._find(file)
            f = self.open_disk(d['path'])
            if f is None:
                raise DiskError("That disk isn't on the Mini any more.")
            try:
                self.claim('c', d['name'], d['size'])
            except DiskError:
                f.close()
                raise
        self.paused = d['mounted'] != d['pending']
        if self.paused:
            self.system.pause_emulator(True)
        return d['file'], f

    def copy_blocks(self, f):
        """The disk's bytes gzip-compressed, a block at a time."""
        packer = zlib.compressobj(1, zlib.DEFLATED, 31)     # gzip
        while True:
            block = f.read(BLOCK)
            if not block:
                break
            self.job['done'] += len(block)
            out = packer.compress(block)
            if out:
                yield out
        yield packer.flush()

    def copy_close(self, f, ok):
        f.close()
        if self.paused:
            self.system.pause_emulator(False)
        self.finish(ok, '' if ok else 'The download stopped part way.')
