"""Certificates from Let's Encrypt, by DNS challenge, and their renewal.

This process makes the key, which never leaves root. The ntpdash-acme unit, without root, gets only
the signing request and the DNS provider's credentials, and brings back a certificate. That certificate then
passes the same checks and the same rollback as an upload.

providers.json lists the DNS providers that lego knows, with their fields (acme/make_providers.py).

The admin page only starts ntpdash-cert-renew.service, which calls work(). A timer starts it too."""
import json
import os
import re
import stat
import time

from . import validate
from .certs import NAMES, is_ip
from .chronyconf import ApplyError, read_text, run as real_run, write_atomic
from .validate import Invalid

SYSTEMCTL = "/usr/bin/systemctl"
RENEW, ISSUE = "ntpdash-cert-renew.service", "ntpdash-acme.service"
RENEW_AT = 1 / 3  # of the lifetime left: 30 days for a 90 day certificate, and right for shorter ones too


MAX_FIELD, MAX_FILE = 2000, 10000
with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "providers.json")) as _fh:
    PROVIDERS = json.load(_fh)


class IssueError(ApplyError):
    """detail: the DNS provider's or Let's Encrypt's own words, for the page but not for the audit log."""
    def __init__(self, message, detail=""):
        super().__init__("failed", message)
        self.detail = detail


def clean_settings(v):
    """Only the variables listed for the provider may be set, because they become environment variables."""
    validate.exact_keys(v, ("provider", "fields"))
    if not isinstance(v["provider"], str) or v["provider"] not in PROVIDERS:
        raise Invalid("Choose a DNS provider from the list.")
    known = {f["name"]: f["kind"] for f in PROVIDERS[v["provider"]]["fields"]}
    if not isinstance(v["fields"], dict) or not set(v["fields"]) <= set(known):
        raise Invalid("Those fields do not belong to this DNS provider.")
    fields = {}
    for name, value in v["fields"].items():
        is_file = known[name] == "file"
        if not isinstance(value, str) or len(value) > (MAX_FILE if is_file else MAX_FIELD):
            raise Invalid(f"{name} is not valid, or is too long.")
        value = value.replace("\r\n", "\n") if is_file else value.strip()
        if not (value.replace("\n", "").replace("\t", "") if is_file else value).isprintable():
            raise Invalid(f"{name} contains characters that are not allowed.")
        if value.strip():
            fields[name] = value
    if not fields:
        raise Invalid("Fill in the fields that your DNS provider needs.")
    if v["provider"] == "cloudflare" and re.fullmatch(r"[0-9a-f]{37}|cfk_.*", fields.get("CF_DNS_API_TOKEN", "")):
        raise Invalid("That is Cloudflare's Global API Key, which controls the whole account. Create an API token for this domain instead.")
    return {"provider": v["provider"], "fields": fields}


class Acme:
    def __init__(self, certs, state="/var/lib/ntpdash", results="/var/lib/ntpdash-acme", runner=real_run, clock=time.time):
        self.certs, self.state, self.results, self.run, self.clock = certs, state, results, runner, clock

    # ---- files ----
    def _path(self, name):
        return f"{self.state}/{name}.json"

    def _load(self, name):
        return json.loads(read_text(self._path(name)) or "null")

    def _save(self, name, obj):
        write_atomic(self._path(name), json.dumps(obj), 0o600)

    def _drop(self, name):
        try:
            os.unlink(self._path(name))
        except FileNotFoundError:
            pass

    def _result(self):
        """Written by the unprivileged side, so nothing in it is trusted, not even its file type."""
        try:
            fd = os.open(f"{self.results}/result.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd) as fh:
                r = json.loads(fh.read(100000)) if stat.S_ISREG(os.fstat(fd).st_mode) else None
                return r if isinstance(r, dict) else {}
        except (OSError, ValueError, RecursionError):
            return {}

    # ---- for the page ----
    def _running(self):
        _, out = self.run([SYSTEMCTL, "show", RENEW, "-p", "ActiveState"])
        return out.strip() in ("ActiveState=activating", "ActiveState=active", "ActiveState=reloading", "ActiveState=deactivating")

    def _waiting(self):
        """A request was made a moment ago, and systemd may not have started it yet."""
        try:
            return self.clock() - os.stat(self._path("acme-pending")).st_mtime < 10
        except FileNotFoundError:
            return False

    def _ours(self, info):
        saved = self._load("acme")
        return bool(saved) and saved["fingerprint"] == info["fingerprint"]

    def describe(self, info):
        """info: the certificate in use."""
        on = self._ours(info)
        return {"on": on, "running": self._running() or self._waiting(), "names": [n for n in NAMES if not is_ip(n)],
                "provider": PROVIDERS.get(self._load("acme")["provider"], {}).get("name") if on else None,
                "renews": round(info["until"] - (info["until"] - info["from"]) * RENEW_AT) if on else None,
                "last": self._load("acme-last")}

    def idle(self):
        """Before any other change of certificate, or the request would replace it when it finishes."""
        if self._running():
            raise ApplyError("busy", "A certificate is being requested from Let's Encrypt. Wait for it to finish.")

    def start(self, settings):
        settings = clean_settings(settings)
        self.idle()
        self._drop("acme-last")
        self._save("acme-pending", settings)
        code, _ = self.run([SYSTEMCTL, "start", "--no-block", RENEW])
        if code:
            self._drop("acme-pending")
            raise ApplyError("failed", "The request did not start.")

    def off(self):
        """Forget the credentials. The certificate stays until it expires or is replaced."""
        for name in ("acme", "acme-pending", "acme-last"):
            self._drop(name)

    # ---- for ntpdash-cert-renew ----
    def due(self):
        info = self.certs.info(f"{self.certs.live}/cert.pem")
        return self._ours(info) and info["until"] - self.clock() < (info["until"] - info["from"]) * RENEW_AT

    def _issue(self, saved):
        key, csr = self.certs.make_request([n for n in NAMES if not is_ip(n)])
        started, about = self.clock(), PROVIDERS[saved["provider"]]
        self._save("acme-job", {**{k: saved[k] for k in ("provider", "fields")}, "csr": csr, "wait": about["wait"],
                                "files": [f["name"] for f in about["fields"] if f["kind"] == "file"]})
        try:
            code, _ = self.run([SYSTEMCTL, "start", ISSUE], timeout=600)
        finally:
            self._drop("acme-job")
        r = self._result()
        when = r.get("time")
        if code or isinstance(when, bool) or not isinstance(when, (int, float)) or when < started - 1:
            raise ApplyError("failed", "The request did not finish. See the ntpdash-acme journal on the server.")
        if r.get("ok") is not True:
            raise IssueError(str(r.get("message"))[:300], str(r.get("detail") or "")[:400])
        return self.certs.install(r.get("chain"), key, needs=NAMES[0])

    def work(self):
        """Do what is waiting, or renew if it is time. Returns the certificate's facts, or None if there was nothing to do."""
        pending = self._load("acme-pending")
        saved = pending or (self._load("acme") if self.due() else None)
        if not saved:
            return None
        try:
            info = self._issue(saved)
            self._save("acme", {**saved, "fingerprint": info["fingerprint"]})
        except Exception as e:
            known = isinstance(e, (ApplyError, Invalid))
            self._save("acme-last", {"time": int(self.clock()), "error": str(e) if known else "An internal error occurred. See the ntpdash-cert-renew journal on the server.",
                                     "detail": getattr(e, "detail", "")})
            raise
        finally:
            if pending:
                self._drop("acme-pending")  # credentials that did not work are not kept
        self._save("acme-last", {"time": int(self.clock()), "error": None, "detail": ""})
        return info
