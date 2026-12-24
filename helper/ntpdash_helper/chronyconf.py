"""Owns two chrony files, rendered from config.json. Never accepts config text."""
import hashlib
import json
import os
import subprocess
import threading
import time

from . import validate
from .validate import Invalid

HEADER = "# Written by ntpdash-helper from /var/lib/ntpdash/config.json. Use the admin page, not an editor.\n"
MOVED = ("refclock", "allow", "authselectmode", "server", "pool")
MOVED_NOTE = ("# Sources, reference clocks and client ranges are in sources.d/ntpdash.sources",
              "# and conf.d/ntpdash.conf, written by the admin page.")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"}
SECTIONS = {"sources": validate.sources, "refclocks": validate.refclocks, "allow": validate.allow}


class ApplyError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def run(argv, timeout=60):
    """Fixed argument lists only. Returns (exit code, combined output)."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout, env=ENV, cwd="/")
        return r.returncode, r.stdout
    except (subprocess.TimeoutExpired, OSError) as e:
        return 255, str(e)


def write_atomic(path, text, mode=0o644):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w") as fh:
        os.fchmod(fh.fileno(), mode)
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def read_text(path):
    try:
        with open(path) as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def digest(text):
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


def seconds(x):
    return f"{x:.9f}".rstrip("0").rstrip(".")


def render_sources(cfg):
    lines = []
    for s in cfg["sources"]:
        if not s["enabled"]:
            continue
        words = [s["type"], s["address"], "iburst"]
        if s["type"] == "pool":
            words += ["maxsources", "2"]
        words += [f for f in ("nts", "prefer", "trust", "noselect") if s[f]]
        lines.append(" ".join(words))
    return HEADER + "\n".join(lines) + "\n"


def render_conf(cfg):
    r = cfg["refclocks"]
    pps = f" offset {seconds(r['pps_offset'])}" if r["pps_offset"] else ""
    return (HEADER
            + f"refclock SHM 0 refid GPS precision 1e-1 offset {seconds(r['gps_offset'])} delay 0.2 poll 4\n"
            + f"refclock PPS /dev/pps0 refid PPS lock GPS poll 4 precision 1e-7 prefer{pps}\n"
            + "# Every source votes, so the internet sources can outvote a faulty GPS.\n"
            + "authselectmode ignore\n"
            + "".join(f"allow {a}\n" for a in cfg["allow"]))


def main_without_moved(text):
    """chrony.conf without the lines that move to the helper's files, and one note that says where they are."""
    kept = [l for l in text.splitlines() if l.split()[:1] not in [[m] for m in MOVED] and l not in MOVED_NOTE]
    return "\n".join(MOVED_NOTE) + "\n" + "\n".join(kept).strip() + "\n"


def parse_existing(text):
    """Read sources, offsets and ranges out of chrony config text (used once, by migrate)."""
    cfg = {"sources": [], "refclocks": {"gps_offset": 0.0, "pps_offset": 0.0}, "allow": []}
    for line in text.splitlines():
        w = line.split("#")[0].split()
        if not w:
            continue
        if w[0] in ("server", "pool"):
            cfg["sources"].append({"type": w[0], "address": w[1], "enabled": True,
                                   **{f: f in w[2:] for f in ("nts", "prefer", "trust", "noselect")}})
        elif w[0] == "refclock" and "offset" in w:
            key = "pps_offset" if w[1] == "PPS" else "gps_offset"
            cfg["refclocks"][key] = float(w[w.index("offset") + 1])
        elif w[0] == "allow" and len(w) > 1:
            cfg["allow"].append(w[1])
    return {k: check(cfg[k]) for k, check in SECTIONS.items()}


class ChronyConfig:
    def __init__(self, etc="/etc/chrony", state="/var/lib/ntpdash", runner=run, sleep=time.sleep):
        self.main = f"{etc}/chrony.conf"
        self.sources_file = f"{etc}/sources.d/ntpdash.sources"
        self.conf_file = f"{etc}/conf.d/ntpdash.conf"
        self.check_file = f"{etc}/conf.d/ntpdash-check.tmp"  # not *.conf, so chronyd ignores it
        self.state = f"{state}/config.json"
        self.previous = f"{state}/config.prev.json"
        self.run, self.sleep = runner, sleep
        self.lock = threading.Lock()
        self.last_restart = None

    # ---- state ----
    def load(self, path=None):
        text = read_text(path or self.state)
        if text is None:
            raise ApplyError("unavailable", "There is no saved configuration. Run migrate.py on the server.")
        doc = json.loads(text)
        doc["config"] = {k: check(doc["config"][k]) for k, check in SECTIONS.items()}
        return doc

    def drifted(self, doc):
        live = {"sources": digest(read_text(self.sources_file)), "conf": digest(read_text(self.conf_file))}
        return [n for n, path in (("sources", self.sources_file), ("conf", self.conf_file))
                if live[n] != doc["files"][n]]

    def describe(self):
        doc = self.load()
        return {**doc["config"], "version": doc["version"], "hand_edited": bool(self.drifted(doc)),
                "can_revert": os.path.exists(self.previous), "last_restart": self.last_restart,
                "firewall": {"lan": str(validate.LAN), "ntp_only": [str(n) for n in validate.NTP_ONLY]},
                "warnings": self.warnings(doc["config"]) + self.unused(doc["config"])}

    def listed(self):
        """Names chronyd has a source for, or None if it is not answering."""
        code, out = self.run(["/usr/bin/chronyc", "-c", "-N", "-a", "sources"], timeout=5)
        return None if code else {r[2].lower() for r in (l.split(",") for l in out.splitlines()) if len(r) > 2}

    def unused(self, cfg, names=None):
        names = self.listed() if names is None else names
        missing = sorted({s["address"] for s in cfg["sources"] if s["enabled"]} - names) if names else []
        return ["Not in use, because the name cannot be found or it is the same server as another entry: "
                + ", ".join(missing)] if missing else []

    @staticmethod
    def warnings(cfg):
        out = validate.allow_warnings(cfg["allow"])
        n = sum(1 for s in cfg["sources"] if s["enabled"] and not s["noselect"])
        if n < 4:
            out.append(f"Only {n} internet source{' is' if n == 1 else 's are'} usable. At least four are needed to detect a GPS fault reliably")
        return out

    # ---- changes ----
    def change(self, section, value, version, force=False):
        value = SECTIONS[section](value)
        return self._locked(lambda doc: {**doc["config"], section: value}, version, force)

    def replace(self, config, version, force=False):
        """All sections at once, from a settings file. Nothing is applied unless every one is valid."""
        validate.exact_keys(config, SECTIONS)
        new = {k: check(config[k]) for k, check in SECTIONS.items()}
        return self._locked(lambda doc: new, version, force)

    def revert(self, version, force=False):
        return self._locked(lambda doc: self.load(self.previous)["config"], version, force)

    def _locked(self, make, version, force):
        if not self.lock.acquire(blocking=False):
            raise ApplyError("busy", "Another change is being applied. Please try again shortly.")
        try:
            doc = self.load()
            if isinstance(version, bool) or version != doc["version"]:
                raise ApplyError("conflict", "The configuration has changed since this page was loaded. Reload the page and try again.")
            if self.drifted(doc) and not force:
                raise ApplyError("drift", "A file managed by this page has been edited by hand. Applying your change now will discard that edit.")
            new = make(doc)
            warnings = self._apply(new)
            write_atomic(self.previous, json.dumps(doc, indent=1), 0o600)
            self._save(new, doc["version"] + 1)
            return {"before": doc["config"], "after": new, "warnings": self.warnings(new) + warnings}
        finally:
            self.lock.release()

    def _save(self, cfg, version):
        files = {"sources": digest(render_sources(cfg)), "conf": digest(render_conf(cfg))}
        write_atomic(self.state, json.dumps({"version": version, "config": cfg, "files": files}, indent=1), 0o600)

    def check_syntax(self, cfg, main_text=None):
        """`chronyd -p` skips sourcedir files, so everything is checked as one file."""
        main_text = read_text(self.main) if main_text is None else main_text
        kept = [l for l in main_text.splitlines()
                if l.split()[:1] not in (["sourcedir"], ["confdir"], ["include"])]
        try:
            write_atomic(self.check_file, "\n".join(kept) + "\n" + render_conf(cfg) + render_sources(cfg))
            code, out = self.run(["/usr/sbin/chronyd", "-p", "-f", self.check_file], timeout=15)
        finally:
            for p in (self.check_file, self.check_file + ".tmp"):
                if os.path.exists(p):
                    os.unlink(p)
        if code:
            raise ApplyError("rejected", "chrony rejected the configuration: " + (out.strip().splitlines() or ["?"])[-1][:200])

    def _apply(self, cfg):
        self.check_syntax(cfg)
        new = {self.sources_file: render_sources(cfg), self.conf_file: render_conf(cfg)}
        old = {p: read_text(p) for p in new}
        restart = new[self.conf_file] != old[self.conf_file]
        try:
            for path, text in new.items():
                write_atomic(path, text)
            return self.activate(cfg, restart)
        except Exception as e:
            for path, text in old.items():
                if text is None:
                    if os.path.exists(path):
                        os.unlink(path)
                else:
                    write_atomic(path, text)
            code, _ = self.run(self._action(restart))
            tail = "The previous configuration was restored." if code == 0 else \
                "The previous files were restored, but chrony did not restart. Check the server over SSH."
            raise ApplyError("failed", f"{e}. {tail}") from e

    @staticmethod
    def _action(restart):
        return ["/usr/bin/systemctl", "restart", "chrony.service"] if restart else \
            ["/usr/bin/chronyc", "reload", "sources"]

    def activate(self, cfg, restart):
        """Restart or reload, then confirm chronyd answers. Returns warnings."""
        code, out = self.run(self._action(restart))
        if code:
            raise RuntimeError("chrony did not accept the change: " + (out.strip().splitlines() or ["no reason given"])[0][:200].rstrip("."))
        if restart:
            self.last_restart = time.time()
        for attempt in range(20):
            names = self.listed()
            healthy = names is not None and {"gps", "pps"} <= names
            if healthy and (attempt >= 8 or not self.unused(cfg, names)):  # some names never resolve
                return self.unused(cfg, names)
            self.sleep(0.5)
        raise RuntimeError("chrony is not responding, or has lost its GPS and PPS clocks")
