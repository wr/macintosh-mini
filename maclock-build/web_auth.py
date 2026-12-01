#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later

# ####################################
# web_auth.py
#
# The web pages' password, as on the Macintosh Mini ESP32 (its web_auth.c).
# Off unless the owner sets one, on the Settings page or when the installer
# offers (mac-setup web-password). With one set, a browser
# signs in once and keeps a cookie; every page and request but signing in asks
# for it. Holding the left button for 10 seconds, or Maclock Setup in Mac OS,
# turns it off.
#
# Kept in one file only root can read, as a salted PBKDF2 hash, never the
# password itself, beside a random key made each time the password is set. A
# browser that signs in gets the key as its cookie, so it stays signed in
# across restarts, and setting the password again (a new key) signs every
# browser out. No file: no password. mini-link-apply turns it off by deleting
# the file, so the file is looked at again for every request.
#
# The pages are plain HTTP: the password and the cookie cross the owner's
# Wi-Fi as they are. This keeps other people on the network out of the page;
# it doesn't hide anything from someone who can listen to the network.
# ####################################

import hashlib
import hmac
import json
import os
import secrets
import threading
import time

MAX_BYTES = 64          # the longest password
COOKIE = 'mini'
ROUNDS = 100000         # a quarter of a second on a Zero 2 W: slow to guess, quick enough
TRIES = 5               # wrong passwords in a row before the wait
WAIT_S = 60

OK, WRONG, WAIT = 'ok', 'wrong', 'wait'


class WebAuth:
    def __init__(self, path, clock=time.monotonic, rounds=ROUNDS):
        self.path = str(path)
        self.clock = clock
        self.rounds = rounds
        self.lock = threading.Lock()        # what's kept below; never held for long: every request asks
        self.trying = threading.Lock()      # one typed password at a time: guesses can't be tried side by side
        self.seen = None        # the file as last read: (inode, size, when it changed)
        self.kept = None        # what it held: {'salt', 'hash', 'key'} in bytes and 'rounds', or None
        self.wrong = 0
        self.wait_until = 0.0

    def _load(self):
        """What the file holds now, or None: no password. Call with the lock held."""
        try:
            st = os.stat(self.path)
            seen = (st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            seen = None
        if seen == self.seen:
            return self.kept
        kept = None
        if seen is not None:
            try:
                with open(self.path, encoding='ascii') as f:
                    j = json.load(f)
                kept = {'salt': bytes.fromhex(j['salt']), 'hash': bytes.fromhex(j['hash']),
                        'key': bytes.fromhex(j['key']), 'rounds': int(j['rounds'])}
                if not (kept['salt'] and len(kept['hash']) == 32 and len(kept['key']) == 32
                        and 1 <= kept['rounds'] <= 10000000):
                    kept = None
            except (OSError, ValueError, KeyError, TypeError):
                kept = None     # a file that can't be read is no password: the page stays reachable
        if (kept and kept['key']) != (self.kept and self.kept['key']):
            self.wrong = 0      # set or turned off from somewhere else
            self.wait_until = 0.0
        self.seen, self.kept = seen, kept
        return kept

    def on(self):
        """A password is set."""
        with self.lock:
            return self._load() is not None

    def key(self):
        """What a signed-in browser's cookie holds, or None with no password.
        It changes each time the password is set or turned off, so a page's
        open connection from before can be told from one made since."""
        with self.lock:
            kept = self._load()
            return kept['key'].hex() if kept else None

    def set(self, password):
        """Sets the password, or with None or '' turns it off. Either way
        every browser is signed out. False if it couldn't be saved; otherwise
        true: the new key (for cookie_for) when one was set."""
        key = None
        if password:
            data = password.encode()
            if len(data) > MAX_BYTES:
                return False
            salt = secrets.token_bytes(16)
            key = secrets.token_hex(32)
            text = json.dumps({'salt': salt.hex(), 'rounds': self.rounds, 'key': key,
                               'hash': hashlib.pbkdf2_hmac('sha256', data, salt, self.rounds).hex()})
        with self.lock:
            new = f'{self.path}.{os.getpid()}.new'
            try:
                if password:
                    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, 'w', encoding='ascii') as f:
                        os.fchmod(f.fileno(), 0o600)
                        f.write(text)
                        # On the card before it takes the old file's place: a
                        # power cut must never leave an empty file, which
                        # reads as no password
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(new, self.path)
                else:
                    try:
                        os.unlink(self.path)
                    except FileNotFoundError:
                        pass
                self._sync_folder()
            except OSError:
                try:
                    os.unlink(new)
                except OSError:
                    pass
                return False
            self.seen = False   # unlike any file: read it again
            self._load()
            self.wrong = 0
            self.wait_until = 0.0
            return key or True

    def _sync_folder(self):
        """The file's coming or going, on the card too. If that can't be done
        the change is still made, and that's what the owner is told."""
        try:
            fd = os.open(os.path.dirname(self.path) or '.', os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def try_password(self, password):
        """A password typed at the sign-in page: OK, WRONG, or after 5 wrong
        ones in a row nothing is tried for a minute: WAIT."""
        return self.sign_in(password)[0]

    def sign_in(self, password):
        """try_password, and with OK the key of the password that was checked
        (None when there is none): the cookie comes from that, never from a
        password set a moment later."""
        with self.trying:
            with self.lock:
                kept = self._load()
                if kept is None:
                    return OK, None
                if self.wrong >= TRIES and self.clock() < self.wait_until:
                    return WAIT, None
            # The slow part, without the lock every other request needs
            data = password.encode()
            right = len(data) <= MAX_BYTES and hmac.compare_digest(
                hashlib.pbkdf2_hmac('sha256', data, kept['salt'], kept['rounds']), kept['hash'])
            with self.lock:
                now = self._load()
                if now is None:
                    return OK, None
                if now['key'] != kept['key']:
                    return WRONG, None  # the password was set again meanwhile: this one was for the old
                if right:
                    self.wrong = 0
                else:
                    self.wrong += 1
                    if self.wrong >= TRIES:
                        self.wait_until = self.clock() + WAIT_S
                return (OK, kept['key'].hex()) if right else (WRONG, None)

    def ok(self, cookies):
        """No password is set, or the browser that sent this Cookie header has
        signed in."""
        key = self.key()
        if key is None:
            return True
        for part in (cookies or '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == COOKIE and hmac.compare_digest(value.encode('utf-8', 'replace'), key.encode()):
                return True
        return False

    def cookie(self, signed_in):
        """The Set-Cookie that signs a browser in under the password as it is
        now, or out."""
        return self.cookie_for(self.key() if signed_in else None)

    def cookie_for(self, key):
        """The Set-Cookie for a key from sign_in or set; out, with none."""
        if key and key is not True:
            # A year. Lax: other sites' pages can't make this browser post here
            return f'{COOKIE}={key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax'
        return f'{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax'
