"""Alert settings. This process has no network access, so units that run as `ntpdash-alert` do the
talking. Secrets are stored for root only, handed to those units by systemd, and never sent back.

Each channel has one file, and a second one while it is being set up. The second replaces the first
only after a message has been sent with it."""
import json
import os
import re
import secrets
import stat
import threading
import time

from . import validate
from .chronyconf import ApplyError, read_text, run as real_run, write_atomic
from .validate import Invalid

SYSTEMCTL = "/usr/bin/systemctl"
CHANNELS = ("telegram", "email")
TOKEN = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{30,64}")
BOT = re.compile(r"[A-Za-z0-9_]{3,64}")
LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
SECURITY = ("tls", "starttls", "none")
CODE_LIFE, MAX_TO = 15 * 60, 5


def mailbox(value):
    local, at, domain = value.rpartition("@") if isinstance(value, str) and len(value) <= 254 else ("", "", "")
    try:
        if at and len(local) <= 64 and LOCAL.fullmatch(local) and "." in domain:
            return f"{local}@{validate.hostname(domain)}"
    except Invalid:
        pass
    raise Invalid("Enter email addresses in the form name@example.com.")


def _secret(value, name):
    if not isinstance(value, str) or len(value) > 256 or not value.isprintable():
        raise Invalid(f"The {name} is not valid.")
    return value


def mail_settings(v):
    validate.exact_keys(v, ("host", "port", "security", "from", "to"), ("username", "password"))
    if isinstance(v["port"], bool) or not isinstance(v["port"], int) or not 1 <= v["port"] <= 65535:
        raise Invalid("The port must be a number from 1 to 65535. It is usually 465 or 587.")
    if v["security"] not in SECURITY:
        raise Invalid("Security must be tls, starttls or none.")
    if not isinstance(v["to"], list) or not 1 <= len(v["to"]) <= MAX_TO:
        raise Invalid(f"Enter between 1 and {MAX_TO} addresses to send to.")
    user, password = _secret(v.get("username", ""), "user name"), _secret(v.get("password", ""), "password")
    if bool(user) != bool(password):
        raise Invalid("Enter both a user name and a password, or neither.")
    if user and v["security"] == "none":
        raise Invalid("A password cannot be sent without encryption. Choose TLS or STARTTLS, or leave the login empty.")
    return {"host": validate.address(v["host"], "a mail server"), "port": v["port"], "security": v["security"],
            "from": mailbox(v["from"]), "to": [mailbox(a) for a in v["to"]], "username": user, "password": password}


def channel(value):
    if not isinstance(value, str) or value not in CHANNELS:
        raise Invalid("The channel must be telegram or email.")
    return value


class Alerts:
    def __init__(self, state="/var/lib/ntpdash", results="/var/lib/ntpdash-alert", runner=real_run, clock=time.time):
        self.state, self.results, self.run, self.clock = state, results, runner, clock
        self.lock = threading.Lock()

    # ---- files ----
    def path(self, name):
        return f"{self.state}/{name}.json"

    def load(self, name):
        return json.loads(read_text(self.path(name)) or "null")

    def save(self, name, obj):
        write_atomic(self.path(name), json.dumps(obj), 0o600)

    def drop(self, name):
        if os.path.exists(self.path(name)):
            os.unlink(self.path(name))

    def _result(self, name):
        """Written by the unprivileged side, so nothing in it is trusted, not even its file type."""
        try:
            fd = os.open(f"{self.results}/{name}", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd) as fh:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return {}
                r = json.loads(fh.read(10000))
                return r if isinstance(r, dict) else {}
        except (OSError, ValueError):
            return {}

    # ---- reading ----
    def _pending(self):
        p = self.load("telegram-pending")
        return p if p and self.clock() < p["expires"] else None

    def _last(self, name):
        s = self._result(f"{name}/status.json")
        error, when = s.get("error"), s.get("time")
        return {"time": when, "error": error[:200] if isinstance(error, str) else None} if isinstance(when, int) else None

    def describe(self):
        t, e, p = self.load("telegram"), self.load("email"), self._pending()
        return {"telegram": {"connected": bool(t), "bot": t and t["bot"], "to": t and t["to"], "last": t and self._last("telegram"),
                             "pending": p and {"code": p["code"], "expires": int(p["expires"])}},
                "email": {"connected": bool(e), "last": e and self._last("email"),
                          "settings": e and {k: e[k] for k in ("host", "port", "security", "from", "to", "username")}}}

    # ---- changing ----
    def _once(self, name):
        start = self.clock()
        code, _ = self.run([SYSTEMCTL, "start", f"ntpdash-alert-once@{name}.service"])
        r = self._result("once/result.json")
        when = r.get("time")
        if code or r.get("name") != name or not isinstance(when, (int, float)) or when < start - 1:
            raise ApplyError("failed", f"The message could not be sent. See the ntpdash-alert-once@{name} journal on the server.")
        if r.get("ok") is not True:
            raise ApplyError("failed", str(r.get("message"))[:200])
        return r

    def _begin(self, name, settings):
        self.save(name, settings)
        code, _ = self.run([SYSTEMCTL, "restart", f"ntpdash-alert@{name}.service"])
        if code:
            raise ApplyError("failed", "The settings were saved, but the alert service did not start.")

    def connect(self, token):
        if not isinstance(token, str) or not TOKEN.fullmatch(token.strip()):
            raise Invalid("That is not a bot token. It looks like 123456789:ABC… and BotFather gives it to you.")
        with self.lock:
            self.save("telegram-pending", {"token": token.strip(), "code": f"{secrets.randbelow(10 ** 8):08d}",
                                           "expires": self.clock() + CODE_LIFE})

    def confirm(self):
        with self.lock:
            p = self._pending()
            if not p:
                raise ApplyError("conflict", "The code has expired. Enter the bot token again.")
            r = self._once("telegram-pending")
            chat, to, bot = r.get("chat"), r.get("to"), r.get("bot")
            if isinstance(chat, bool) or not isinstance(chat, int) or not isinstance(to, str) \
                    or not isinstance(bot, str) or not BOT.fullmatch(bot):
                raise ApplyError("failed", "The reply from Telegram was not understood.")
            self.drop("telegram-pending")
            self._begin("telegram", {"token": p["token"], "chat": chat, "to": to[:64], "bot": bot})

    def set_email(self, value):
        new = mail_settings(value)
        with self.lock:
            self.save("email-pending", new)
            try:
                self._once("email-pending")
            finally:
                self.drop("email-pending")
            self._begin("email", new)

    def test(self, name):
        with self.lock:
            if not self.load(channel(name)):
                raise ApplyError("conflict", "That alert path is not connected.")
            self._once(name)

    def disconnect(self, name):
        with self.lock:
            self.drop(channel(name))
            self.drop(name + "-pending")
            self.run([SYSTEMCTL, "stop", f"ntpdash-alert@{name}.service"])
