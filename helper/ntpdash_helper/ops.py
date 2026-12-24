"""The complete list of things the web process can ask for."""
import collections
import glob
import gzip
import json
import os
import re
import time

from . import validate
from .acme import PROVIDERS
from .auth import AuthError
from .certs import facts
from .chronyconf import ApplyError, read_text
from .validate import Invalid, exact_keys

SYSTEMCTL = "/usr/bin/systemctl"
JOBS = {"update": "ntpdash-apt-update.service", "upgrade": "ntpdash-apt-upgrade.service",
        "changelog": None}  # the changelog unit is a template, named after the package
SERVICES = {"chrony": "chrony.service", "gpsd": "gpsd.service"}
# gpsd has a socket that starts it again as soon as anything connects, so both must stop
UNITS = {"chrony": ["chrony.service"], "gpsd": ["gpsd.socket", "gpsd.service"]}
WATCHED = {"chrony": "chrony.service", "gpsd": "gpsd.service", "nginx": "nginx.service",
           "ntpdash-collector": "ntpdash-collector.service"}
LOG_CHUNK = 32768
AUDIT_REACH = 16 * 1024 * 1024  # bytes: the page shows no entries older than this
AUDIT_PAGES = (20, 50, 100, 250)
SETTINGS_FORMAT = "ntpdash-settings"
SCHEDULED = "/run/systemd/shutdown/scheduled"


def escape_unit(name):
    """systemd-escape, for a validated package name."""
    return "".join(c if c.isalnum() or c in ":_" or (c == "." and i) else f"\\x{ord(c):02x}"
                   for i, c in enumerate(name))


class Audit:
    def __init__(self, path="/var/log/ntpdash/audit.log"):
        self.path = path

    def write(self, user, addr, op, result, detail=None):
        entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "user": user, "addr": addr,
                 "op": op, "result": result}
        if detail:
            entry["detail"] = detail
        line = json.dumps(entry)
        print("audit " + line, flush=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
        with os.fdopen(fd, "w") as fh:
            fh.write(line + "\n")

    def _files(self):
        """Newest first. logrotate names the old ones audit.log.1, audit.log.2.gz and so on."""
        old = [(int(m[1]), f) for f in glob.glob(glob.escape(self.path) + ".*")
               if (m := re.search(r"\.(\d+)(\.gz)?$", f))]
        return [self.path, *(f for _, f in sorted(old))]

    def page(self, offset, count):
        """(entries, newest first, and how many there are in all)"""
        lines, room = [], AUDIT_REACH
        for path in self._files():
            keep, size = collections.deque(), 0
            try:
                with (gzip.open if path.endswith(".gz") else open)(path, "rb") as fh:
                    for line in fh:
                        keep.append(line)
                        size += len(line)
                        while size > room:
                            size -= len(keep.popleft())
            except FileNotFoundError:
                continue
            except (OSError, EOFError):
                pass  # a damaged old file: show what could be read
            lines += reversed(keep)
            room -= size
        out = []
        for line in lines[offset:offset + count]:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass  # cut short by a power failure
        return out, len(lines)

    def usage(self):
        """Bytes: the size of the log with its old files, and the disk that holds it."""
        size = 0
        for path in self._files():
            try:
                size += os.stat(path).st_size
            except FileNotFoundError:
                pass
        disk = os.statvfs(os.path.dirname(self.path))
        return {"size": size, "disk_free": disk.f_bavail * disk.f_frsize, "disk_total": disk.f_blocks * disk.f_frsize}

    def clear(self):
        """Returns how many entries there were. The caller then writes who cleared them."""
        count = self.page(0, 0)[1]
        for path in self._files()[1:]:
            os.unlink(path)
        if os.path.exists(self.path):
            os.truncate(self.path, 0)
        return count


class Ops:
    """TABLE: name -> (method, changes something, needs the password again)."""
    TABLE = {
        "config.get": ("config_get", False, False),
        "config.set_sources": ("set_sources", True, False),
        "config.set_refclocks": ("set_refclocks", True, False),
        "config.set_allow": ("set_allow", True, False),
        "config.revert": ("revert", True, False),
        "config.restore": ("restore", True, False),
        "service.restart": ("service_restart", True, False),
        "service.start": ("service_start", True, False),
        "service.stop": ("service_stop", True, True),
        "service.status": ("service_status", False, False),
        "updates.list": ("updates_list", False, False),
        "updates.check": ("updates_check", True, False),
        "updates.changelog": ("updates_changelog", True, False),
        "updates.install": ("updates_install", True, True),
        "job.log": ("job_log", False, False),
        "system.reboot": ("reboot", True, True),
        "system.power_off": ("power_off", True, True),
        "system.cancel_reboot": ("cancel_reboot", True, False),
        "cert.get": ("cert_get", False, False),
        "cert.request": ("cert_request", True, False),
        "cert.install": ("cert_install", True, True),
        "cert.self_sign": ("cert_self_sign", True, True),
        "cert.providers": ("cert_providers", False, False),
        "cert.acme_start": ("cert_acme_start", True, True),
        "cert.acme_off": ("cert_acme_off", True, False),
        "alerts.get": ("alerts_get", False, False),
        "alerts.connect": ("alerts_connect", True, False),
        "alerts.confirm": ("alerts_confirm", True, False),
        "alerts.set_email": ("alerts_set_email", True, False),
        "alerts.test": ("alerts_test", True, False),
        "alerts.disconnect": ("alerts_disconnect", True, False),
        "account.set_password": ("set_password", True, True),
        "audit.list": ("audit_list", False, False),
        "audit.clear": ("audit_clear", True, True),
    }
    NEEDS_TOKEN = {"account.set_password"}  # these also receive the caller's session token

    def __init__(self, auth, chrony, audit, runner, state="/var/lib/ntpdash", scheduled=SCHEDULED, certs=None,
                 alerts=None, acme=None):
        self.auth, self.chrony, self.audit, self.run = auth, chrony, audit, runner
        self.state, self.scheduled_file, self.certs = state, scheduled, certs
        self.alerts, self.acme = alerts, acme

    # ---- dispatch ----
    def handle(self, req):
        exact_keys(req, ("op",), ("token", "csrf", "addr", "background", "password", "args"))
        op, addr = req["op"], str(req.get("addr", "?"))[:45]
        args = req.get("args", {})
        if not isinstance(op, str) or not isinstance(args, dict):
            raise Invalid("The request was not valid.")
        if op == "login":
            return self._login(args, addr)
        session = self.auth.check(req.get("token"), background=req.get("background") is True)
        if op == "session":
            return session
        if op == "logout":
            self.auth.check_csrf(session, req.get("csrf"))
            self.auth.logout(req["token"])
            self.audit.write(session["user"], addr, op, "ok")
            return {}
        if op not in self.TABLE:
            raise Invalid("That operation does not exist.")
        method, changes, confirm = self.TABLE[op]
        detail = {}
        try:
            if changes:
                self.auth.check_csrf(session, req.get("csrf"))
            if confirm:
                self.auth.confirm(session, req.get("password"), addr)
            extra = (req["token"],) if op in self.NEEDS_TOKEN else ()
            result = getattr(self, method)(args, detail, *extra)
        except (AuthError, ApplyError, Invalid) as e:
            if changes:
                self.audit.write(session["user"], addr, op, f"refused: {e}", detail)
            raise
        except Exception:
            self.audit.write(session["user"], addr, op, "error", detail)
            raise
        if changes:
            self.audit.write(session["user"], addr, op, "ok", detail)
        return result

    def _login(self, args, addr):
        exact_keys(args, ("user", "password"), ("remember",))
        remember = args.get("remember") is True
        try:
            out = self.auth.login(args["user"], args["password"], addr, remember)
        except AuthError as e:
            known = isinstance(args["user"], str) and args["user"] in self.auth.users.load()
            self.audit.write(args["user"] if known else "unknown", addr, "login", f"refused: {e}")
            raise
        self.audit.write(out["user"], addr, "login", "ok", {"remembered": True} if remember else None)
        return out

    # ---- chrony ----
    def config_get(self, args, detail):
        exact_keys(args, ())
        return self.chrony.describe()

    def _set(self, section, args, detail):
        exact_keys(args, (section, "version"), ("force",))
        r = self.chrony.change(section, args[section], args["version"], args.get("force") is True)
        detail.update(before=r["before"][section], after=r["after"][section])
        return self.chrony.describe()

    def set_sources(self, args, detail):
        return self._set("sources", args, detail)

    def set_refclocks(self, args, detail):
        return self._set("refclocks", args, detail)

    def set_allow(self, args, detail):
        return self._set("allow", args, detail)

    def restore(self, args, detail):
        """`settings` is the file that the page saves: a format name, a format version and the config."""
        exact_keys(args, ("settings", "version"), ("force",))
        s = args["settings"]
        if not isinstance(s, dict) or s.get("format") != SETTINGS_FORMAT:
            raise Invalid("That is not a settings file from this page.")
        if s.get("format_version") != 1 or isinstance(s["format_version"], bool):
            raise Invalid("That settings file was made by a different version of this page.")
        exact_keys(s, ("format", "format_version", "config"), ("saved",))
        return self._swap(self.chrony.replace(s["config"], args["version"], args.get("force") is True), detail)

    def revert(self, args, detail):
        exact_keys(args, ("version",), ("force",))
        return self._swap(self.chrony.revert(args["version"], args.get("force") is True), detail)

    def _swap(self, r, detail):
        detail.update({k: {"before": r["before"][k], "after": r["after"][k]}
                       for k in r["after"] if r["before"][k] != r["after"][k]})
        return self.chrony.describe()

    def _service(self, args, detail):
        exact_keys(args, ("service",))
        name = args["service"]
        if not isinstance(name, str) or name not in SERVICES:
            raise Invalid("That service cannot be controlled from here.")
        detail["service"] = name
        return name

    def service_start(self, args, detail):
        name = self._service(args, detail)
        code, out = self.run([SYSTEMCTL, "start", *UNITS[name]])
        if code:
            raise ApplyError("failed", f"{name} did not start: {out.strip()[:200]}")
        return {}

    def service_stop(self, args, detail):
        """It stays stopped until it is started here or the server reboots."""
        name = self._service(args, detail)
        code, out = self.run([SYSTEMCTL, "stop", *UNITS[name]])
        if code:
            raise ApplyError("failed", f"{name} did not stop: {out.strip()[:200]}")
        return {}

    def service_restart(self, args, detail):
        name = self._service(args, detail)
        code, out = self.run([SYSTEMCTL, "restart", SERVICES[name]])
        if code:
            raise ApplyError("failed", f"{name} did not restart: {out.strip()[:200]}")
        return {}

    def service_status(self, args, detail):
        exact_keys(args, ())
        code, out = self.run([SYSTEMCTL, "show", *WATCHED.values(), "--timestamp=unix",
                              "-p", "Id,ActiveState,ActiveEnterTimestamp"])
        if code:
            raise ApplyError("failed", "The state of the services could not be read.")
        units = {}
        for block in out.split("\n\n"):
            p = dict(l.split("=", 1) for l in block.splitlines() if "=" in l)
            since = p.get("ActiveEnterTimestamp", "").lstrip("@")
            units[p.get("Id")] = {"active": p.get("ActiveState") == "active",
                                  "since": int(since) if since.isdigit() else None}
        return {"services": [{"name": n, **units.get(u, {"active": False, "since": None})} for n, u in WATCHED.items()]}

    # ---- updates ----
    def _unit(self, unit):
        _, out = self.run([SYSTEMCTL, "show", unit, "-p", "ActiveState,Result,ExecMainStatus,InvocationID"])
        p = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        running = p.get("ActiveState") in ("activating", "active", "reloading", "deactivating")
        return {"running": running, "id": p.get("InvocationID", ""),
                "ok": None if running or not p.get("InvocationID") else p.get("Result") == "success"}

    def _apt_running(self):
        return next((j for j in ("update", "upgrade") if self._unit(JOBS[j])["running"]), None)

    def _start(self, unit):
        code, out = self.run([SYSTEMCTL, "start", "--no-block", unit])
        if code:
            raise ApplyError("failed", "The job did not start: " + out.strip()[:200])

    def _start_apt(self, job):
        running = self._apt_running()
        if running:
            raise ApplyError("busy", f"An {running} job is already running.")
        self._start(JOBS[job])

    def _pending(self):
        return json.loads(read_text(f"{self.state}/updates.json") or '{"checked": null, "packages": []}')

    def scheduled(self):
        m = re.search(r"^USEC=(\d+)$", read_text(self.scheduled_file) or "", re.M)
        return int(m.group(1)) // 1_000_000 if m else None

    def updates_list(self, args, detail):
        exact_keys(args, ())
        return {**self._pending(), "jobs": {j: self._unit(u) for j, u in JOBS.items() if u},
                "reboot_at": self.scheduled()}

    def updates_check(self, args, detail):
        exact_keys(args, ())
        self._start_apt("update")
        return {}

    def updates_changelog(self, args, detail):
        exact_keys(args, ("package",))
        name = validate.package(args["package"])
        if name not in {p["name"] for p in self._pending()["packages"]}:
            raise Invalid("There is no pending update for that package.")
        detail["package"] = name
        code, out = self.run([SYSTEMCTL, "start", f"ntpdash-changelog@{escape_unit(name)}.service"], timeout=60)
        text = (read_text(f"{self.state}/jobs/changelog.log") or "")[:LOG_CHUNK]
        if not code and not re.search(r"^E: ", text, re.M):
            return {"text": text, "ok": True}
        # apt gives a reason in brackets, or none if the archive offers no changelogs at all
        if re.search(r"^E: .*Changelog unavailable for \S+( \(404 .*)?$", text, re.M):
            return {"text": "No changelog is available for this version.", "ok": False}
        return {"text": "The changelog could not be downloaded. Try again later.", "ok": False}

    def updates_install(self, args, detail):
        exact_keys(args, ())
        if self.scheduled():
            raise ApplyError("busy", "A reboot is scheduled. Cancel it before installing updates.")
        detail["packages"] = [f"{p['name']} {p['new']}" for p in self._pending()["packages"] if not p["held"]]
        self._start_apt("upgrade")
        return {}

    def job_log(self, args, detail):
        exact_keys(args, ("job", "offset"))
        job, offset = args["job"], args["offset"]
        if job not in ("update", "upgrade"):
            raise Invalid("Unknown job")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise Invalid("Bad offset")
        state = self._unit(JOBS[job])  # before reading, so the last chunk is never missed
        data, size = b"", 0
        try:
            with open(f"{self.state}/jobs/{job}.log", "rb") as fh:
                size = fh.seek(0, 2)
                offset = 0 if offset > size else offset
                fh.seek(offset)
                data = fh.read(LOG_CHUNK)
        except FileNotFoundError:
            offset = 0
        return {**state, "text": data.decode(errors="replace"), "offset": offset + len(data), "size": size}

    # ---- power ----
    def _not_during_updates(self):
        running = self._apt_running()
        if running:
            raise ApplyError("busy", f"An {running} job is running. Wait for it to finish, then try again.")

    def power_off(self, args, detail):
        exact_keys(args, ())
        self._not_during_updates()
        code, out = self.run([SYSTEMCTL, "--no-block", "poweroff"])
        if code:
            raise ApplyError("failed", "The power off was not accepted: " + out.strip()[:200])
        return {}

    def reboot(self, args, detail):
        exact_keys(args, (), ("at",))
        self._not_during_updates()
        if "at" in args:
            detail["at"] = validate.clock_time(args["at"])
            code, out = self.run(["/usr/sbin/shutdown", "-r", args["at"]])
        else:
            detail["at"] = "now"
            code, out = self.run([SYSTEMCTL, "--no-block", "reboot"])
        if code:
            raise ApplyError("failed", "The reboot was not accepted: " + out.strip()[:200])
        return {"reboot_at": self.scheduled()}

    def cancel_reboot(self, args, detail):
        exact_keys(args, ())
        code, out = self.run(["/usr/sbin/shutdown", "-c"])
        if code:
            raise ApplyError("failed", out.strip()[:200])
        return {"reboot_at": self.scheduled()}

    # ---- certificate ----
    def cert_get(self, args, detail):
        exact_keys(args, ())
        return self._cert()

    def _cert(self):
        d = self.certs.describe()
        return {**d, "acme": self.acme.describe(d)}

    def cert_request(self, args, detail):
        exact_keys(args, ("key_type",))
        self.certs.request(args["key_type"])
        return self._cert()

    def _installed(self, info, detail):
        detail["certificate"] = facts(info)
        self.acme.off()  # or it would replace this certificate later
        return self._cert()

    def cert_install(self, args, detail):
        exact_keys(args, ("certificate",), ("key",))
        self.acme.idle()
        return self._installed(self.certs.install(args["certificate"], args.get("key")), detail)

    def cert_self_sign(self, args, detail):
        exact_keys(args, ())
        self.acme.idle()
        return self._installed(self.certs.self_sign(), detail)

    def cert_acme_start(self, args, detail):
        exact_keys(args, ("settings", "agree"))
        if args["agree"] is not True:
            raise Invalid("Agree to the Let's Encrypt Subscriber Agreement first.")
        self.acme.start(args["settings"])
        detail["provider"] = args["settings"]["provider"]
        return self._cert()

    def cert_providers(self, args, detail):
        exact_keys(args, ())
        return {"providers": {k: {x: p[x] for x in ("name", "url", "hint", "fields")} for k, p in PROVIDERS.items()}}

    def cert_acme_off(self, args, detail):
        exact_keys(args, ())
        self.acme.idle()
        self.acme.off()
        return self._cert()

    # ---- alerts ----
    def alerts_get(self, args, detail):
        exact_keys(args, ())
        return self.alerts.describe()

    def alerts_connect(self, args, detail):
        exact_keys(args, ("token",))
        self.alerts.connect(args["token"])
        return self.alerts.describe()

    def alerts_confirm(self, args, detail):
        exact_keys(args, ())
        self.alerts.confirm()
        d = self.alerts.describe()
        detail["alerts"] = f"{d['telegram']['to']}, from @{d['telegram']['bot']}"
        return d

    def alerts_set_email(self, args, detail):
        exact_keys(args, ("settings",))
        self.alerts.set_email(args["settings"])
        d = self.alerts.describe()
        s = d["email"]["settings"]
        detail["alerts"] = f"{', '.join(s['to'])}, through {s['host']}"
        return d

    def alerts_test(self, args, detail):
        exact_keys(args, ("channel",))
        self.alerts.test(args["channel"])
        detail["channel"] = args["channel"]
        return {}

    def alerts_disconnect(self, args, detail):
        exact_keys(args, ("channel",))
        self.alerts.disconnect(args["channel"])
        detail["channel"] = args["channel"]
        return self.alerts.describe()

    # ---- account ----
    def set_password(self, args, detail, token):
        exact_keys(args, ("new",))
        try:
            self.auth.change_password(token, args["new"])
        except ValueError as e:
            raise Invalid(str(e)) from None
        return {}

    def audit_list(self, args, detail):
        exact_keys(args, (), ("offset", "count"))
        offset, count = args.get("offset", 0), args.get("count", 50)
        if type(offset) is not int or not 0 <= offset <= 10 ** 9 or type(count) is not int or count not in AUDIT_PAGES:
            raise Invalid("That page of the log does not exist.")
        entries, total = self.audit.page(offset, count)
        return {"entries": entries, "total": total, **self.audit.usage()}

    def audit_clear(self, args, detail):
        exact_keys(args, ())
        detail["cleared"] = self.audit.clear()
        return {}
