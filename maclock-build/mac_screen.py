#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# mac_screen.py
#
# The Mac's screen on the Mini's web page, and the mouse and keys that come
# back from it. The Macintosh Mini ESP32's main/web_screen.c, for the Pi: the
# page (web_screen.js) and what's said over its WebSocket are the same.
#
# The ESP32 reads the emulator's screen memory. Here the emulator is a
# program drawing in a window, so the screen is read from that window
# (XGetImage) and the mouse and keys are sent to it (the XTEST extension),
# with the libraries the emulator already needs: nothing is installed for
# this. Only the Mac's owner may talk to the display, so that half is a
# small program of its own, the reader, which mac-setup (root) runs as the
# owner while a page is open:
#
#   python3 mac_screen.py reader
#
#   to it, a line each:   rate N        read N times a second
#                         full          send the whole screen next
#                         m X Y         pointer to (X, Y)
#                         b 1 | b 0     button down, up
#                         k CODE 1 | 0  key down, up (an X key code)
#   from it:              'F', length (u32), then u16 width, height, bytes a
#                         row, runs; runs x (u16 first row, u16 rows); the
#                         rows' pixels, 4 bytes each (blue, green, red, -).
#                         Little-endian. Only the rows that changed.
#
# Reading the whole screen costs about 45 ms on a Pi Zero 2 W, nearly all of
# it the display server's; the rows round the pointer cost about 10. The
# display says when the emulator has drawn (the DAMAGE extension) but not
# where: the emulator redraws its whole window, and each separate read costs
# half a millisecond before its first pixel, so hunting for the change in
# many small reads is no cheaper than reading it all. So: each time the
# emulator draws while the pointer is being moved, the rows round the pointer
# are read at once, which is what makes the pointer keep up; the whole screen
# is read a few times a second while drawing goes on, and once more when the
# Mac has been still for a moment. Nothing drawn, nothing read; no page
# open, nothing at all.
#
# The page opens a WebSocket at /screen.
# To the page:
#   binary  0x01, then zlib data: u8 bits per pixel (32), u8 flags (0), u16
#           width, u16 height, u16 bytes per row, u16 runs, runs x (u16 first
#           row, u16 rows), then the rows' pixels, run after run.
#   text    "using" (this page has the Mac), "watching", "taken" (another
#           page took it), "." (nothing new for 2 s), "restart now" (what
#           Restart does here: the Mac restarts at once)
# From the page (text):
#   use                take the Mac
#   m X Y              pointer to (X, Y)
#   b 1 | b 0          button down, up
#   k USAGE 1 | 0      key down, up: USB key code, modifiers 0xe0-0xe7
#   c N                type the character with ASCII code N (phones)
#   p TEXT             text to paste; the page presses Command-V next. The
#                      ESP32 puts it on the Mac's clipboard. The Pi's
#                      emulators are built without a clipboard to share
#                      (SDL video: clip_dummy.cpp), so here that Command-V
#                      types the text instead, a key at a time: plain
#                      characters only, and no faster than Mac OS takes keys
#   r                  let go of every key and the button
#   restart            restart the Mac, as the Mini's left button does
#
# Any number of pages can watch (up to MAX_PAGES); one at a time uses the
# Mac. A page that's only watching gets a few frames a second, the one using
# it up to 15. A slow page gets fewer, bigger updates, never a backlog.
# ####################################

import base64
import hashlib
import os
import select
import struct
import sys
import threading
import time
import zlib

MAX_PAGES = 4
USING_FPS = 60          # the most; the emulator draws less often than this, and that's what paces it
WATCHING_FPS = 4
POINTER_ABOVE = 8       # the rows read round the pointer: Mac OS draws its 16 below and
POINTER_BELOW = 24      # right of where it points, and a little is spare
POINTER_S = 1.5         # how long after it last moved the pointer is still followed
WHOLE_EVERY_S = 0.15    # while the Mac keeps drawing, the whole screen is read this often
SETTLE_S = 0.12         # still for this long, the whole screen is read to be sure
QUIET_S = 2             # say "." when nothing has been sent for this long
WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
MOST_TEXT = 128 * 1024  # of one message from a page

# USB key codes (what the page sends) as Linux key codes; the display
# server's are these + 8. Letters first, then the rest of a US keyboard.
LINUX_KEY = dict(zip(range(4, 30), (30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50, 49, 24, 25,
                                    16, 19, 31, 20, 22, 47, 17, 45, 21, 44)))
LINUX_KEY.update(zip(range(30, 39), range(2, 11)))                      # 1-9
LINUX_KEY.update(zip(range(58, 68), range(59, 69)))                     # F1-F10
LINUX_KEY.update(zip(range(89, 98), (79, 80, 81, 75, 76, 77, 71, 72, 73)))   # keypad 1-9
LINUX_KEY.update({
    39: 11, 40: 28, 41: 1, 42: 14, 43: 15, 44: 57, 45: 12, 46: 13, 47: 26, 48: 27, 49: 43, 50: 43,
    51: 39, 52: 40, 53: 41, 54: 51, 55: 52, 56: 53, 57: 58, 68: 87, 69: 88, 70: 99, 71: 70, 72: 119,
    73: 110, 74: 102, 75: 104, 76: 111, 77: 107, 78: 109, 79: 106, 80: 105, 81: 108, 82: 103,
    83: 69, 84: 98, 85: 55, 86: 74, 87: 78, 88: 96, 98: 82, 99: 83, 100: 86, 103: 117,
    224: 29, 225: 42, 228: 97, 229: 54,     # Control, Shift
    # The emulators take the PC's Alt for Command and its Windows key for Option
    227: 56, 231: 100, 226: 125, 230: 126,
})
SHIFT = 225

# What to press for an ASCII character: (USB key code, with Shift)
ASCII_KEY = {}
for _i, _c in enumerate('abcdefghijklmnopqrstuvwxyz'):
    ASCII_KEY[_c] = (4 + _i, False)
    ASCII_KEY[_c.upper()] = (4 + _i, True)
for _c, _s, _u in zip('1234567890', '!@#$%^&*()', list(range(30, 39)) + [39]):
    ASCII_KEY[_c], ASCII_KEY[_s] = (_u, False), (_u, True)
for _c, _s, _u in zip("-=[]\\;'`,./", '_+{}|:"~<>?', (45, 46, 47, 48, 49, 51, 52, 53, 54, 55, 56)):
    ASCII_KEY[_c], ASCII_KEY[_s] = (_u, False), (_u, True)
ASCII_KEY.update({' ': (44, False), '\n': (40, False), '\r': (40, False), '\t': (43, False)})
# What pasted text is typed as, where a keyboard has no key for it
PLAIN = {'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"', '\u2013': '-', '\u2014': '-',
         '\u2026': '...', '\u00a0': ' ', '\u2022': '*'}
PASTE_KEY = 25          # V
PASTE_WAIT_S = 3        # how long text waits for the Command-V that pastes it
MOST_PASTE = 4000       # characters typed for one paste
KEY_GAP_S = 0.025       # between one key event and the next: at 12 ms a Pi's Mac OS dropped a key in 70
SHIFT_GAP_S = 0.06      # before and after Shift goes down or up: sooner, a letter beside it took the wrong Shift


# --- the reader: runs as the Mac's owner -----------------------------------------

def _xlib():
    import ctypes as C
    import ctypes.util

    class XImage(C.Structure):
        _fields_ = [('width', C.c_int), ('height', C.c_int), ('xoffset', C.c_int), ('format', C.c_int),
                    ('data', C.c_void_p), ('byte_order', C.c_int), ('bitmap_unit', C.c_int),
                    ('bitmap_bit_order', C.c_int), ('bitmap_pad', C.c_int), ('depth', C.c_int),
                    ('bytes_per_line', C.c_int), ('bits_per_pixel', C.c_int), ('red_mask', C.c_ulong),
                    ('green_mask', C.c_ulong), ('blue_mask', C.c_ulong), ('obdata', C.c_void_p),
                    ('create_image', C.c_void_p), ('destroy_image', C.c_void_p)]

    class Attributes(C.Structure):
        _fields_ = [('x', C.c_int), ('y', C.c_int), ('width', C.c_int), ('height', C.c_int),
                    ('rest', C.c_char * 256)]

    X = C.CDLL(ctypes.util.find_library('X11') or 'libX11.so.6')
    T = C.CDLL(ctypes.util.find_library('Xtst') or 'libXtst.so.6')
    X.XOpenDisplay.restype = C.c_void_p
    X.XDefaultRootWindow.restype = C.c_ulong
    X.XDefaultRootWindow.argtypes = [C.c_void_p]
    X.XGetImage.restype = C.POINTER(XImage)
    X.XGetImage.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_ulong, C.c_int]
    X.XQueryTree.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.POINTER(C.c_ulong),
                             C.POINTER(C.POINTER(C.c_ulong)), C.POINTER(C.c_uint)]
    X.XFetchName.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(C.c_char_p)]
    X.XGetWindowAttributes.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(Attributes)]
    X.XFree.argtypes = [C.c_void_p]
    X.XFlush.argtypes = [C.c_void_p]
    X.XCloseDisplay.argtypes = [C.c_void_p]
    T.XTestFakeMotionEvent.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_ulong]
    T.XTestFakeButtonEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
    T.XTestFakeKeyEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
    X.XPending.argtypes = [C.c_void_p]
    X.XNextEvent.argtypes = [C.c_void_p, C.c_void_p]
    X.XConnectionNumber.argtypes = [C.c_void_p]
    # A window that has gone (the Mac restarting) is an error to answer, not to die of
    handler = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(lambda display, error: 0)
    X.XSetErrorHandler(handler)
    X.keep = handler
    return C, X, T, XImage, Attributes


class Display:
    """The emulator's window on the owner's display: its pixels, and the
    mouse and keys sent to it."""

    NAMES = (b'Basilisk', b'SheepShaver')

    def __init__(self):
        self.C, self.X, self.T, self.XImage, self.Attributes = _xlib()
        self.d = None
        self.window = None
        self.size = (0, 0)
        self.damage = None      # the DAMAGE library, where the display has it
        self.event = 0

    def find(self):
        """Looks for the emulator's window. True when there's one."""
        C, X = self.C, self.X
        if self.d is None:
            d = X.XOpenDisplay(None)
            if not d:
                return False
            self.d = C.c_void_p(d)
        root, parent, kids, n = C.c_ulong(), C.c_ulong(), C.POINTER(C.c_ulong)(), C.c_uint()
        self.window = None
        if not X.XQueryTree(self.d, X.XDefaultRootWindow(self.d), C.byref(root), C.byref(parent),
                            C.byref(kids), C.byref(n)):
            return False
        for i in range(n.value):
            name = C.c_char_p()
            X.XFetchName(self.d, kids[i], C.byref(name))
            if name.value and any(known in name.value for known in self.NAMES):
                a = self.Attributes()
                if X.XGetWindowAttributes(self.d, kids[i], C.byref(a)) and a.width and a.height:
                    self.window, self.size = kids[i], (a.width, a.height)
        if n.value:
            X.XFree(kids)
        if self.window is not None:
            self._watch()
        return self.window is not None

    def _watch(self):
        """Asks to be told when the window is drawn in. Without the DAMAGE
        extension there's no telling, and drew() always says yes."""
        C = self.C
        self.damage = None
        try:
            import ctypes.util
            D = C.CDLL(ctypes.util.find_library('Xdamage') or 'libXdamage.so.1')
            event, error = C.c_int(), C.c_int()
            if not D.XDamageQueryExtension(self.d, C.byref(event), C.byref(error)):
                return
            D.XDamageCreate.restype = C.c_ulong
            D.XDamageCreate.argtypes = [C.c_void_p, C.c_ulong, C.c_int]
            D.XDamageCreate(self.d, self.window, 0)     # every time, not only the first
            self.X.XFlush(self.d)
            self.damage, self.event = D, event.value
        except (OSError, AttributeError):
            pass

    def fileno(self):
        """What to wait on for drew() to have something to say, or None."""
        return self.X.XConnectionNumber(self.d) if self.d and self.damage else None

    def drew(self):
        """Whether the emulator has drawn in its window since last asked."""
        if not self.damage:
            return True
        C, X = self.C, self.X
        drawn = False
        event = C.create_string_buffer(256)
        while X.XPending(self.d):
            X.XNextEvent(self.d, event)
            if C.cast(event, C.POINTER(C.c_int))[0] == self.event:
                drawn = True
        return drawn

    def rows(self, y, count):
        """(bytes a row, the pixels of `count` whole rows from row y), or
        None when the window has gone."""
        C, X = self.C, self.X
        if self.window is None:
            return None
        img = X.XGetImage(self.d, self.window, 0, y, self.size[0], count, C.c_ulong(-1).value, 2)
        if not img:
            self.window = None
            return None
        i = img.contents
        ok = i.bits_per_pixel == 32
        data = C.string_at(i.data, i.bytes_per_line * i.height) if ok else None
        row = i.bytes_per_line
        C.CFUNCTYPE(C.c_int, C.POINTER(self.XImage))(i.destroy_image)(img)
        return (row, data) if ok else None

    def grab(self):
        """(bytes a row, the window's pixels), or None when it has gone."""
        return self.rows(0, self.size[1])

    def pointer(self, x, y):
        if self.d:
            self.T.XTestFakeMotionEvent(self.d, 0, x, y, 0)
            self.X.XFlush(self.d)

    def button(self, down):
        if self.d:
            self.T.XTestFakeButtonEvent(self.d, 1, 1 if down else 0, 0)
            self.X.XFlush(self.d)

    def key(self, code, down):
        if self.d:
            self.T.XTestFakeKeyEvent(self.d, code, 1 if down else 0, 0)
            self.X.XFlush(self.d)


def changed_runs(old, new, row, height):
    """[(first row, rows)] of the rows that differ. old None: all of them."""
    if old is None or len(old) != len(new):
        return [(0, height)]
    if old == new:
        return []
    runs, start = [], None
    old, new = memoryview(old), memoryview(new)     # rows compared where they are, not copied out
    for y in range(height):
        if old[y * row:(y + 1) * row] != new[y * row:(y + 1) * row]:
            if start is None:
                start = y
        elif start is not None:
            runs.append((start, y - start))
            start = None
    if start is not None:
        runs.append((start, height - start))
    return runs


def frame_parts(width, height, row, runs, data):
    """What the reader writes for one read, in pieces to write one after
    another: the rows in `runs` out of `data`, which aren't copied."""
    head = struct.pack('<4H', width, height, row, len(runs))
    head += b''.join(struct.pack('<2H', y, n) for y, n in runs)
    view = memoryview(data)
    rows = [view[y * row:(y + n) * row] for y, n in runs]
    return [b'F' + struct.pack('<I', len(head) + sum(len(r) for r in rows)) + head] + rows


def frame_message(width, height, row, runs, data):
    return b''.join(frame_parts(width, height, row, runs, data))


class Reading:
    """The screen as the reader last saw it, and its looks at the display
    for what has changed since. Each returns the runs of rows that changed
    ([(first row, rows)]), or None when the window has gone."""

    def __init__(self, display):
        self.display = display
        self.frame = None       # a bytearray, once the whole screen has been read
        self.row = 0
        self.pointer = None     # where the page's pointer is, and was before
        self.pointer_was = None

    def everything(self):
        got = self.display.grab()
        if got is None:
            return None
        row, data = got
        width, height = self.display.size
        runs = changed_runs(self.frame if row == self.row else None, data, row, height)
        self.frame, self.row = bytearray(data), row
        return runs

    def _band(self, y, count):
        """Reads `count` rows from y into the frame; the runs that changed."""
        height = self.display.size[1]
        if y < 0:
            y, count = 0, count + y
        count = min(count, height - y)
        if count <= 0:
            return []
        got = self.display.rows(y, count)
        if got is None:
            return None
        row, data = got
        if row != self.row:
            return self.everything()
        at = y * row
        old = bytes(self.frame[at:at + count * row])
        runs = [(y + first, n) for first, n in changed_runs(old, data, row, count)]
        self.frame[at:at + count * row] = data
        return runs

    def near_pointer(self):
        """Reads the rows round where the pointer is, and where it was."""
        if self.frame is None:
            return self.everything()
        bands = merge_runs([(spot[1] - POINTER_ABOVE, POINTER_ABOVE + POINTER_BELOW)
                            for spot in (self.pointer_was, self.pointer) if spot is not None])
        self.pointer_was = self.pointer
        runs = []
        for y, count in bands:
            got = self._band(y, count)
            if got is None:
                return None
            runs += got
        return merge_runs(runs)


def merge_runs(runs):
    """Runs in order, joined where they touch or overlap."""
    out = []
    for y, n in sorted(runs):
        if out and y <= out[-1][0] + out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], y + n - out[-1][0]))
        else:
            out.append((y, n))
    return out


def reader_main(display=None, fd_in=0, fd_out=1, clock=time.monotonic):
    """Reads the screen and takes the mouse and keys until its input closes."""
    display = display or Display()
    reading = Reading(display)
    rate, buf = WATCHING_FPS, b''
    looked = -10.0          # when the window was last looked for
    whole = -10.0           # when the whole screen was last read
    moved = -10.0           # when the page's pointer last moved
    drew = False            # the emulator has drawn since the whole screen was last read
    fresh = False           # ...and since the pointer's rows were
    settle = None           # when to read everything, if it stays still
    full = True             # a page wants the whole screen

    def write(data):
        data = memoryview(data)
        while data:
            data = data[os.write(fd_out, data):]

    try:    # room for most of a screen, so a read goes out in a few writes
        import fcntl
        fcntl.fcntl(fd_out, fcntl.F_SETPIPE_SZ, 1 << 20)
    except (ImportError, AttributeError, OSError):
        pass

    def send(runs):
        if runs:
            width, height = display.size
            for part in frame_parts(width, height, reading.row, runs, reading.frame):
                write(part)

    while True:
        now = clock()
        watch = [fd_in]
        every = max(WHOLE_EVERY_S, 1 / rate)
        if display.window is None:
            wait = max(0.0, looked + 1 - now)
        else:
            told = display.fileno()
            if told is not None:
                watch.append(told)
            if full:
                wait = 0.0
            elif drew or told is None:
                wait = max(0.0, whole + every - now)
            elif settle is not None:
                wait = max(0.0, settle - now)
            else:
                wait = 2.0
        ready, _, _ = select.select(watch, [], [], wait)
        if fd_in in ready:
            more = os.read(fd_in, 4096)
            if not more:
                return
            buf += more
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                words = line.decode('ascii', 'replace').split()
                try:
                    if words[0] == 'rate':
                        rate = max(1, min(60, int(words[1])))
                    elif words[0] == 'full':
                        full = True
                    elif words[0] == 'm':
                        reading.pointer = (int(words[1]), int(words[2]))
                        moved = clock()
                        display.pointer(*reading.pointer)
                    elif words[0] == 'b':
                        display.button(words[1] == '1')
                    elif words[0] == 'k':
                        display.key(int(words[1]), words[2] == '1')
                except (IndexError, ValueError):
                    pass
        now = clock()
        if display.window is None:
            # No window: the Mac is starting, or off. Look once a second
            if now - looked < 1:
                continue
            looked = now
            if not display.find():
                continue
            reading.frame, full, drew, fresh, settle = None, True, False, False, None
        told = display.fileno()
        if display.drew():
            drew = fresh = True
        try:
            if full or reading.frame is None:
                reading.frame = None            # a page wants it all
                runs = reading.everything()
                full, settle, whole = False, None, clock()
            elif told is None:
                # No telling when the Mac draws: all of it, as often as the pages want
                if now - whole < 1 / rate:
                    continue
                runs = reading.everything()
                whole = clock()
            elif drew and now - whole >= every:
                runs = reading.everything()
                whole, settle = clock(), clock() + SETTLE_S
            elif fresh and now - moved < POINTER_S:
                runs = reading.near_pointer()   # the rest waits its turn; drew stays set for it
                fresh = False
                settle = clock() + SETTLE_S
                if runs is None:
                    continue
                send(runs)
                # Draws that came while that was read are for the next time round
                continue
            elif not drew and settle is not None and now >= settle:
                runs = reading.everything()
                settle, whole = None, clock()
            else:
                continue
            drew = fresh = False
            if runs is None:
                continue        # the window went: it's looked for again
            send(runs)
        except OSError:
            return


# --- WebSocket, as much of it as the page needs -------------------------------------

def ws_accept(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def ws_frame(payload, binary=False, opcode=None):
    """One whole message as a frame from the server (never masked)."""
    op = opcode if opcode is not None else (2 if binary else 1)
    n = len(payload)
    if n < 126:
        head = bytes([0x80 | op, n])
    elif n < 65536:
        head = bytes([0x80 | op, 126]) + struct.pack('>H', n)
    else:
        head = bytes([0x80 | op, 127]) + struct.pack('>Q', n)
    return head + payload


class WsClosed(Exception):
    pass


def ws_read(recv):
    """(opcode, payload) of the next frame; recv(n) returns exactly n bytes.
    Raises WsClosed for anything a page wouldn't send."""
    b0, b1 = recv(2)
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack('>H', recv(2))[0]
    elif n == 127:
        n = struct.unpack('>Q', recv(8))[0]
    if not b1 & 0x80 or not b0 & 0x80 or n > MOST_TEXT:    # unmasked, in pieces, or huge
        raise WsClosed()
    mask = recv(4)
    data = recv(n)
    return b0 & 0x0F, bytes(c ^ mask[i & 3] for i, c in enumerate(data))


# --- the pages ------------------------------------------------------------------

class Page:
    """One browser page showing the screen."""

    def __init__(self, send):
        self.send = send                # bytes -> None; raises OSError when the page has gone
        self.lock = threading.Lock()    # one frame on the wire at a time
        self.wake = threading.Condition()
        self.dirty = set()              # rows it hasn't been sent
        self.texts = []                 # things to say to it
        self.sent_at = 0.0
        self.gone = False


class Screen:
    """The Mac's screen for every page that has it open. `start_reader()`
    returns the reader's process (stdin and stdout pipes) or None, and
    `restart()` restarts the Mac; mac_setup gives both."""

    def __init__(self, start_reader, restart, clock=time.monotonic):
        self.start_reader = start_reader
        self.restart = restart
        self.clock = clock
        self.lock = threading.RLock()
        self.pages = []
        self.user = None                # the page using the Mac
        self.reader = None
        self.width = self.height = self.row = 0
        self.frame = None               # the screen as last read, a bytearray
        self.held = set()               # USB key codes the user's page has down
        self.button_down = False
        self.tell_lock = threading.Lock()
        self.paste = None               # (text, until when) waiting for its Command-V
        self.typing = 0                 # counts up to stop the paste being typed
        self.sleep = time.sleep

    # --- to the reader -------------------------------------------------------
    def _tell(self, line):
        reader = self.reader
        if reader is None:
            return
        try:
            with self.tell_lock:
                reader.stdin.write(line.encode() + b'\n')
                reader.stdin.flush()
        except (OSError, ValueError):
            pass

    def _rate(self):
        self._tell(f'rate {USING_FPS if self.user else WATCHING_FPS}')

    def _start(self):
        """Runs the reader, and a thread taking what it reads."""
        reader = self.start_reader()
        if reader is None:
            return
        self.reader = reader
        self.frame = None
        self._rate()
        threading.Thread(target=self._read, args=(reader,), daemon=True).start()

    def _stop(self):
        reader, self.reader = self.reader, None
        if reader is not None:
            try:
                reader.stdin.close()
            except OSError:
                pass
            try:
                reader.terminate()
            except OSError:
                pass

    def _read(self, reader):
        def exactly(n):
            data = bytearray(n)
            view, at = memoryview(data), 0
            while at < n:
                got = reader.stdout.readinto(view[at:])
                if not got:
                    raise EOFError
                at += got
            return data
        try:
            while True:
                if exactly(1) != b'F':
                    break
                body = exactly(struct.unpack('<I', exactly(4))[0])
                self.take(body)
        except (EOFError, OSError, ValueError, struct.error):
            pass
        with self.lock:
            if self.reader is reader:       # it died by itself: start it again when next wanted
                self.reader = None

    def take(self, body):
        """What the reader read: the rows that changed go into the frame, and
        every page is owed them."""
        width, height, row, n = struct.unpack_from('<4H', body, 0)
        runs = [struct.unpack_from('<2H', body, 8 + 4 * i) for i in range(n)]
        at = 8 + 4 * n
        with self.lock:
            if (width, height, row) != (self.width, self.height, self.row) or self.frame is None:
                self.width, self.height, self.row = width, height, row
                self.frame = bytearray(row * height)
            rows = set()
            for y, count in runs:
                if y + count > height:
                    return
                self.frame[y * row:(y + count) * row] = body[at:at + count * row]
                at += count * row
                rows.update(range(y, y + count))
            pages = list(self.pages)
        for page in pages:
            with page.wake:
                page.dirty |= rows
                page.wake.notify()

    # --- to a page -----------------------------------------------------------
    def message(self, rows):
        """The screen's rows `rows` as the page takes them, or None when
        there's no screen yet."""
        with self.lock:
            if self.frame is None:
                return None
            row = self.row
            ordered = sorted(y for y in rows if y < self.height)
            runs = []
            for y in ordered:
                if runs and runs[-1][0] + runs[-1][1] == y:
                    runs[-1][1] += 1
                else:
                    runs.append([y, 1])
            # Packed as it's gathered, so the rows are never copied; the fastest
            # setting, which the Pi can keep up with
            packer = zlib.compressobj(1)
            head = struct.pack('<BB4H', 32, 0, self.width, self.height, row, len(runs))
            head += b''.join(struct.pack('<2H', y, n) for y, n in runs)
            out = [b'\x01', packer.compress(head)]
            view = memoryview(self.frame)
            for y, n in runs:
                out.append(packer.compress(view[y * row:(y + n) * row]))
            out.append(packer.flush())
        return b''.join(out)

    def say(self, page, text):
        with page.wake:
            page.texts.append(text)
            page.wake.notify()

    def _send_loop(self, page):
        """Sends a page what it's owed, no faster than its share."""
        try:
            while not page.gone:
                with page.wake:
                    every = 1 / (USING_FPS if page is self.user else WATCHING_FPS)
                    wait = QUIET_S
                    if page.dirty:
                        wait = max(0.0, page.sent_at + every - self.clock())
                    if not page.texts and (wait > 0 or not page.dirty):
                        page.wake.wait(wait)
                    texts, page.texts = page.texts, []
                    rows = set()
                    if page.dirty and self.clock() - page.sent_at >= every:
                        rows, page.dirty = page.dirty, set()
                for text in texts:
                    page.send(ws_frame(text.encode()))
                    page.sent_at = self.clock()
                if rows:
                    message = self.message(rows)
                    if message:
                        page.send(ws_frame(message, binary=True))
                        page.sent_at = self.clock()
                elif not texts and self.clock() - page.sent_at >= QUIET_S:
                    page.send(ws_frame(b'.'))
                    page.sent_at = self.clock()
        except OSError:
            pass
        page.gone = True

    # --- pages coming and going ------------------------------------------------
    def open(self, send):
        """A page opened the screen. Returns it, or None when there are too
        many."""
        page = Page(send)
        with self.lock:
            if len(self.pages) >= MAX_PAGES:
                return None
            self.pages.append(page)
            if self.reader is None:
                self._start()
            if self.height:
                page.dirty = set(range(self.height))
        self.say(page, 'watching')
        self.say(page, 'restart now')
        threading.Thread(target=self._send_loop, args=(page,), daemon=True).start()
        return page

    def close(self, page):
        with self.lock:
            page.gone = True
            if page in self.pages:
                self.pages.remove(page)
            if self.user is page:
                self.let_go()
                self.user = None
                self._rate()
            if not self.pages:
                self._stop()
        with page.wake:
            page.wake.notify()

    # --- what a page asks for --------------------------------------------------
    def let_go(self):
        """Every key and the button up: a page that goes away mustn't leave
        the Mac with Command held."""
        self.typing += 1    # and a paste stops where it is
        self.paste = None
        for usage in sorted(self.held):
            self._key(usage, False)
        if self.button_down:
            self.button_down = False
            self._tell('b 0')

    def _key(self, usage, down):
        code = LINUX_KEY.get(usage)
        if code is None or down == (usage in self.held):
            return      # no such key, or a key that's already where it's asked to be
        (self.held.add if down else self.held.discard)(usage)
        self._tell(f'k {code + 8} {1 if down else 0}')

    def _type(self, text):
        """Types pasted text, in a thread of its own. The modifiers the page
        has down (the Command of Command-V) come up for it and go down again
        after, so the page and the Mac still agree on them."""
        text = ''.join(PLAIN.get(c, c) for c in text.replace('\r\n', '\n'))[:MOST_PASTE]
        keys = [ASCII_KEY[c] for c in text if c in ASCII_KEY]
        self.typing += 1
        mine = self.typing

        def press(usage, down):
            self._tell(f'k {LINUX_KEY[usage] + 8} {1 if down else 0}')
            self.sleep(SHIFT_GAP_S if usage >= 224 else KEY_GAP_S)

        def run():
            with self.lock:
                modifiers = sorted(u for u in self.held if u >= 224)
            for usage in modifiers:
                press(usage, False)
            shifted = False
            for usage, shift in keys:
                if self.typing != mine:
                    break
                if shift != shifted:
                    self.sleep(SHIFT_GAP_S)     # Mac OS has taken the last key by now
                    press(SHIFT, shift)
                    shifted = shift
                press(usage, True)
                press(usage, False)
            if shifted:
                press(SHIFT, False)
            with self.lock:     # those still down on the page go down again
                for usage in modifiers:
                    if usage in self.held and self.typing == mine:
                        press(usage, True)
        threading.Thread(target=run, daemon=True).start()

    def command(self, page, text):
        """One line from a page."""
        words = text.split(' ')
        with self.lock:
            if text == 'use':
                if self.user is not page:
                    if self.user is not None:
                        self.let_go()
                        self.say(self.user, 'taken')
                    self.user = page
                    self._rate()
                self.say(page, 'using')
                with page.wake:
                    page.wake.notify()
                return
            if page is not self.user:
                return
            try:
                if words[0] == 'm':
                    x, y = int(words[1]), int(words[2])
                    if 0 <= x < max(1, self.width) and 0 <= y < max(1, self.height):
                        self._tell(f'm {x} {y}')
                elif words[0] == 'b':
                    self.button_down = words[1] == '1'
                    self._tell(f'b {1 if self.button_down else 0}')
                elif words[0] == 'p':
                    self.paste = (text[2:], self.clock() + PASTE_WAIT_S)
                elif words[0] == 'k':
                    usage, down = int(words[1]), words[2] == '1'
                    if usage == PASTE_KEY and down and self.paste:
                        pasted, until = self.paste
                        self.paste = None
                        if self.clock() < until:
                            self._type(pasted)      # instead of the V: its key-up finds no key down
                            return
                    self._key(usage, down)
                elif words[0] == 'c':
                    usage, shift = ASCII_KEY[chr(int(words[1]))]
                    add_shift = shift and SHIFT not in self.held
                    if add_shift:
                        self._key(SHIFT, True)
                    self._key(usage, True)
                    self._key(usage, False)
                    if add_shift:
                        self._key(SHIFT, False)
                elif words[0] == 'r':
                    self.let_go()
                elif text == 'restart':
                    self.let_go()
                    self.restart()
            except (IndexError, ValueError, KeyError):
                pass


def serve_page(screen, connection, key):
    """Speaks WebSocket on a connection whose request asked for /screen,
    until the page goes. The handler has checked who's asking."""
    lock = threading.Lock()

    def send(data):
        with lock:
            connection.sendall(data)

    send(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
          f'Sec-WebSocket-Accept: {ws_accept(key)}\r\n\r\n').encode())
    connection.settimeout(30)       # a page that stops reading doesn't hold a frame for ever
    page = screen.open(send)
    if page is None:
        send(ws_frame(struct.pack('>H', 1013), opcode=8))   # try again later
        return

    def recv(n):
        data = b''
        while len(data) < n:
            try:
                more = connection.recv(n - len(data))
            except TimeoutError:
                if page.gone:
                    raise WsClosed()
                continue        # a page with nothing to say
            if not more:
                raise WsClosed()
            data += more
        return data

    try:
        while not page.gone:
            op, payload = ws_read(recv)
            if op == 1:
                screen.command(page, payload.decode('utf-8', 'replace'))
            elif op == 9:
                send(ws_frame(payload, opcode=10))
            elif op == 8:
                break
    except (WsClosed, OSError):
        pass
    finally:
        screen.close(page)


if __name__ == '__main__':
    if sys.argv[1:] == ['reader']:
        reader_main()
    else:
        sys.exit('usage: mac_screen.py reader')
