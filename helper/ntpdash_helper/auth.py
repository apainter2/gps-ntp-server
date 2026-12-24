"""Password store, login throttle and sessions. Sessions live in memory, and remembered ones also in a file
that only root can read. Neither holds the token itself, only its hash."""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from .chronyconf import read_text, write_atomic

SCRYPT = {"n": 2 ** 15, "r": 8, "p": 3}
MIN_LENGTH, MAX_LENGTH = 12, 256
IDLE, ABSOLUTE, MAX_SESSIONS = 15 * 60, 8 * 3600, 20
REMEMBER = 30 * 86400  # from the login, however often the session is used
WINDOW, MAX_DELAY = 15 * 60, 15 * 60
PER_ADDRESS, OVERALL = 5, 20


class AuthError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def hash_password(password, salt, params):
    return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, maxmem=64 * 1024 * 1024, dklen=32,
                          n=params["n"], r=params["r"], p=params["p"])


class Users:
    def __init__(self, path="/var/lib/ntpdash/users.json"):
        self.path = path

    def load(self):
        return json.loads(read_text(self.path) or "{}")

    @staticmethod
    def record(password):
        if not isinstance(password, str) or not MIN_LENGTH <= len(password) <= MAX_LENGTH:
            raise ValueError(f"The password must be {MIN_LENGTH} to {MAX_LENGTH} characters long.")
        salt = os.urandom(16)
        return {**SCRYPT, "salt": salt.hex(), "hash": hash_password(password, salt, SCRYPT).hex()}

    def store(self, name, record):
        users = self.load()
        users[name] = record
        write_atomic(self.path, json.dumps(users, indent=1), 0o600)

    def set(self, name, password):
        self.store(name, self.record(password))

    def delete(self, name):
        users = self.load()
        del users[name]
        write_atomic(self.path, json.dumps(users, indent=1), 0o600)


class Auth:
    def __init__(self, users, clock=time.monotonic, path=None, wall=time.time):
        self.users, self.clock, self.path, self.wall = users, clock, path, wall
        self.saved = {}
        self.sessions = self._load()
        self.failures = []          # (time, address)
        self.lock = threading.Lock()
        self.hash_lock = threading.Lock()  # one scrypt at a time: caps memory, serialises guesses
        self._dummy = os.urandom(16)

    # ---- throttle ----
    def _wait(self, addr):
        now = self.clock()
        self.failures = [f for f in self.failures if now - f[0] < WINDOW + MAX_DELAY]
        wait = 0
        for limit, times in ((PER_ADDRESS, [t for t, a in self.failures if a == addr]),
                             (OVERALL, [t for t, _ in self.failures])):
            if len(times) >= limit:
                delay = min(MAX_DELAY, 30 * 2 ** min(len(times) - limit, 10))
                wait = max(wait, times[-1] + delay - now)
        return wait

    def _verify(self, name, password, addr):
        """Return the user's current credential id, or raise."""
        if not isinstance(name, str) or not isinstance(password, str) or len(password) > MAX_LENGTH:
            raise AuthError("denied", "The user name or password is wrong.")
        if not self.hash_lock.acquire(timeout=10):
            raise AuthError("throttled", "The server is busy. Please try again.")
        try:
            with self.lock:
                wait = self._wait(addr)
            if wait > 0:
                raise AuthError("throttled", f"There have been too many failed attempts. Try again in {int(wait) + 1} second{'s' if wait >= 1 else ''}.")
            rec = self.users.load().get(name)
            salt = bytes.fromhex(rec["salt"]) if rec else self._dummy
            got = hash_password(password, salt, rec or SCRYPT)
            if not rec or not hmac.compare_digest(got.hex(), rec["hash"]):
                with self.lock:
                    self.failures.append((self.clock(), addr))
                raise AuthError("denied", "The user name or password is wrong.")
            with self.lock:
                self.failures = [f for f in self.failures if f[1] != addr]
            return self._cred(rec)
        finally:
            self.hash_lock.release()

    # ---- sessions ----
    def _load(self):
        """The remembered sessions from before a restart."""
        try:
            saved = json.loads((self.path and read_text(self.path)) or "{}")
            now = self.clock()
            sessions = {str(k): {"user": s["user"], "csrf": str(s["csrf"]), "cred": str(s["cred"]), "until": float(s["until"]),
                                 "start": now, "last": now} for k, s in saved.items()}
        except (ValueError, KeyError, TypeError, AttributeError):
            return {}  # everyone logs in again
        self.saved = saved
        return sessions

    def _save(self):
        """Call with the lock held, after any change to the sessions."""
        keep = {k: {f: s[f] for f in ("user", "csrf", "cred", "until")} for k, s in self.sessions.items() if s["until"]}
        if self.path and keep != self.saved:
            try:
                write_atomic(self.path, json.dumps(keep), 0o600)
                self.saved = keep
            except OSError as e:  # such as a full disk: logins must still work, and the next call tries again
                print(f"remembered sessions not saved: {e}", flush=True)

    @staticmethod
    def _cred(record):
        """Changes with the password, so that a new password ends the session."""
        return hashlib.sha256(record["hash"].encode()).hexdigest() if record else None

    def login(self, name, password, addr, remember=False):
        cred = self._verify(name, password, addr)
        token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), self.clock()
        with self.lock:
            self._purge(now)
            while len(self.sessions) >= MAX_SESSIONS:
                del self.sessions[min(self.sessions, key=lambda k: self.sessions[k]["last"])]
            self.sessions[self._key(token)] = {"user": name, "csrf": csrf, "cred": cred, "start": now, "last": now,
                                               "until": self.wall() + REMEMBER if remember else None}
            self._save()
        return {"token": token, "csrf": csrf, "user": name, **({"max_age": REMEMBER} if remember else {})}

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()

    def _purge(self, now):
        self.sessions = {k: s for k, s in self.sessions.items() if self._left(s, now) > 0}

    def _left(self, s, now):
        if s["until"]:
            return min(s["until"] - self.wall(), REMEMBER)
        return min(IDLE - (now - s["last"]), ABSOLUTE - (now - s["start"]))

    def check(self, token, background=False):
        if not isinstance(token, str) or not 1 <= len(token) <= 200:
            raise AuthError("unauthenticated", "Please log in first.")
        with self.lock:
            users = self.users.load()  # inside the lock, so change_password is seen whole or not at all
            now = self.clock()
            self._purge(now)
            key = self._key(token)
            s = self.sessions.get(key)
            if s and self._cred(users.get(s["user"])) != s["cred"]:
                del self.sessions[key]  # password changed or user removed
                s = None
            self._save()
            if not s:
                raise AuthError("unauthenticated", "Your session has ended. Please log in again.")
            if not background:
                s["last"] = now
            return {"user": s["user"], "csrf": s["csrf"], "expires_in": int(self._left(s, now))}

    @staticmethod
    def check_csrf(session, given):
        if not isinstance(given, str) or not hmac.compare_digest(given.encode("utf-8", "surrogatepass"), session["csrf"].encode()):
            raise AuthError("forbidden", "The request could not be verified. Reload the page and try again.")

    def confirm(self, session, password, addr):
        try:
            self._verify(session["user"], password, addr)
        except AuthError as e:
            if e.code == "denied":
                raise AuthError("forbidden", "The password is wrong.") from None
            raise

    def change_password(self, token, new):
        """Call after confirm(). Ends the user's other sessions and keeps this one."""
        with self.hash_lock:
            record = self.users.record(new)
        with self.lock:
            s = self.sessions.get(self._key(token))
            if not s or self._cred(self.users.load().get(s["user"])) != s["cred"]:
                raise AuthError("unauthenticated", "Your session has ended. Please log in again.")
            self.users.store(s["user"], record)
            s["cred"] = self._cred(record)
            self.sessions = {k: x for k, x in self.sessions.items() if x is s or x["user"] != s["user"]}
            self._save()

    def logout(self, token):
        with self.lock:
            self.sessions.pop(self._key(token), None)
            self._save()
