"""Run: python3 -m unittest discover -s tests"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

os.environ["NTPDASH_SITE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site.example.conf")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "helper"))
from ntpdash_helper import auth, chronyconf, ops, server, validate  # noqa: E402
from ntpdash_helper.auth import Auth, AuthError, Users  # noqa: E402
from ntpdash_helper.chronyconf import ApplyError, ChronyConfig  # noqa: E402
from ntpdash_helper.validate import Invalid  # noqa: E402

auth.SCRYPT = {"n": 2 ** 10, "r": 8, "p": 1}  # fast; the real cost is timed on the Pi
PASSWORD = "correct horse battery"
MAIN = "sourcedir /etc/chrony/sources.d\nconfdir /etc/chrony/conf.d\ndriftfile /tmp/drift\nmakestep 1 3\n"


def src(address, kind="server", **flags):
    return {"type": kind, "address": address, "enabled": True, "nts": False, "prefer": False,
            "trust": False, "noselect": False, **flags}


CFG = {"sources": [src(f"ntp{i}.example.org") for i in range(4)] + [src("pool.example.org", "pool")],
       "refclocks": {"gps_offset": 0.105, "pps_offset": 0.0}, "allow": ["10.0.0.0/24"]}


class Validation(unittest.TestCase):
    def test_bad_addresses(self):
        for bad in ("", "a b", "a\nserver evil", "-x.org", "a..b", "a_b.org", "x.org\n", "1.2.3.999", "127.0.0.1",
                    "::1", "0.0.0.0", "224.0.0.1", "fe80::1%eth0", "localhost", "a;b", "$(id)", "é.org", 5, None,
                    "a" * 64 + ".org", "x" * 300, "ntp.org#c", "ntp.org."):
            with self.subTest(bad), self.assertRaises(Invalid):
                validate.address(bad)

    def test_good_addresses(self):
        for given, want in (("NTP1.npl.co.uk", "ntp1.npl.co.uk"), ("192.0.2.1", "192.0.2.1"),
                            ("2001:DB8::1", "2001:db8::1"), ("router", "router")):
            self.assertEqual(validate.address(given), want)

    def test_source_rules(self):
        for bad in ([], "x", [src("a.org"), src("A.org")], [src("192.0.2.1", nts=True)], [src("192.0.2.1", "pool")],
                    [src("a.org", noselect=True, prefer=True)], [src("a.org", enabled=False)], [src("a.org", nts=1)],
                    [src("a.org", "peer")], [{**src("a.org"), "x": 1}], [src(f"a{i}.org") for i in range(33)]):
            with self.subTest(bad), self.assertRaises(Invalid):
                validate.sources(bad)

    def test_offsets(self):
        ok = validate.refclocks({"gps_offset": 0.149, "pps_offset": 0})
        self.assertEqual(ok, {"gps_offset": 0.149, "pps_offset": 0.0})
        for bad in ("0.1", True, float("nan"), float("inf"), 1.5, None):
            with self.subTest(bad), self.assertRaises(Invalid):
                validate.refclocks({"gps_offset": bad, "pps_offset": 0})

    def test_ranges(self):
        for bad in ([], ["0.0.0.0/0"], ["8.8.8.0/24"], ["10.0.0.5/24"], ["10.0.0.0/24\n"], ["all"], [1],
                    ["10.0.0.0/8", "10.0.0.0/8"], ["192.168.0.0/15"]):
            with self.subTest(bad), self.assertRaises(Invalid):
                validate.allow(bad)
        self.assertEqual(len(validate.allow_warnings(["10.0.0.0/25", "10.0.0.0/8"])), 1)

    def test_other(self):
        for f, bad in ((validate.package, "a;b"), (validate.package, "-y"), (validate.package, "a/../b"),
                       (validate.clock_time, "24:00"), (validate.clock_time, "3:30"), (validate.username, "Root")):
            with self.subTest(bad), self.assertRaises(Invalid):
                f(bad)
        self.assertEqual(ops.escape_unit("libstdc++-6.1"), "libstdc\\x2b\\x2b\\x2d6.1")


class Fake:
    """Stands in for systemctl, chronyc and chronyd."""
    def __init__(self, box):
        self.box, self.calls, self.fail, self.hide = box, [], None, set()

    def __call__(self, argv, timeout=60):
        self.calls.append(argv)
        if self.fail and self.fail in argv:
            if self.fail != "restart" or self.calls.count(argv) == 1:
                return 1, "boom"
        if argv[0].endswith("chronyd"):
            real = shutil.which("chronyd")
            if real:
                r = subprocess.run([real, *argv[1:]], capture_output=True, text=True)
                return r.returncode, r.stdout + r.stderr
        if "sources" in argv and "-c" in argv:
            with open(self.box.sources_file) as fh:
                names = [l.split()[1] for l in fh if l[0] != "#"]
            return 0, "".join(f"^,?,{n},1\n" for n in ["GPS", "PPS", *names] if n not in self.hide)
        if "show" in argv:
            return 0, "ActiveState=inactive\nResult=success\nExecMainStatus=0\nInvocationID=\n"
        return 0, ""


class Box(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for d in ("etc/sources.d", "etc/conf.d", "state/jobs"):
            os.makedirs(f"{self.dir}/{d}")
        self.cc = ChronyConfig(f"{self.dir}/etc", f"{self.dir}/state", None, lambda s: None)
        self.fake = self.cc.run = Fake(self.cc)
        with open(self.cc.main, "w") as fh:
            fh.write(MAIN)
        for path, text in ((self.cc.sources_file, chronyconf.render_sources(CFG)),
                           (self.cc.conf_file, chronyconf.render_conf(CFG))):
            with open(path, "w") as fh:
                fh.write(text)
        self.cc._save(CFG, 1)

    def text(self, path):
        with open(path) as fh:
            return fh.read()

    def ran(self, word):
        return any(word in c for c in self.fake.calls)


class Chrony(Box):
    def test_round_trip(self):
        both = chronyconf.render_sources(CFG) + chronyconf.render_conf(CFG)
        self.assertEqual(chronyconf.parse_existing(both), CFG)

    def test_main_without_moved(self):
        with open(os.path.join(os.path.dirname(__file__), "../config/pi/etc/chrony/chrony.conf")) as fh:
            shipped = fh.read()
        self.assertEqual(chronyconf.main_without_moved(shipped), shipped)
        old = "server a.example iburst\nallow 10.0.0.0/24\n# my note\nmakestep 1 3\n"
        new = "\n".join(chronyconf.MOVED_NOTE) + "\n# my note\nmakestep 1 3\n"
        self.assertEqual(chronyconf.main_without_moved(old), new)

    def test_sources_reload_not_restart(self):
        r = self.cc.change("sources", CFG["sources"] + [src("new.example.org", nts=True)], 1)
        self.assertIn("server new.example.org iburst nts\n", self.text(self.cc.sources_file))
        self.assertTrue(self.ran("reload") and not self.ran("restart"))
        self.assertEqual((self.cc.load()["version"], r["warnings"]), (2, []))

    def test_offset_restarts(self):
        self.cc.change("refclocks", {"gps_offset": 0.149, "pps_offset": -0.000001}, 1)
        self.assertIn("offset 0.149 ", self.text(self.cc.conf_file))
        self.assertIn("prefer offset -0.000001\n", self.text(self.cc.conf_file))
        self.assertTrue(self.ran("restart"))

    def test_disabled_source_kept_but_not_rendered(self):
        self.cc.change("sources", CFG["sources"] + [src("off.example.org", enabled=False)], 1)
        self.assertNotIn("off.example.org", self.text(self.cc.sources_file))
        self.assertEqual(self.cc.describe()["sources"][-1]["address"], "off.example.org")

    def test_failures_roll_back(self):
        before = self.text(self.cc.conf_file), self.text(self.cc.sources_file)
        for what in ("restart", "-p"):
            self.fake.fail, self.fake.calls = what, []
            with self.assertRaises(ApplyError):
                self.cc.change("allow", ["10.0.0.0/25"], 1)
            self.assertEqual((self.text(self.cc.conf_file), self.text(self.cc.sources_file)), before)
        self.assertEqual(self.cc.load()["version"], 1)
        self.assertEqual(sorted(os.listdir(f"{self.dir}/etc/conf.d")), ["ntpdash.conf"])

    def test_lost_refclock_rolls_back(self):
        self.fake.hide = {"PPS"}
        with self.assertRaisesRegex(ApplyError, "GPS and PPS"):
            self.cc.change("refclocks", {"gps_offset": 0, "pps_offset": 0}, 1)
        self.assertIn("offset 0.105", self.text(self.cc.conf_file))

    def test_stale_version_and_hand_edit(self):
        with self.assertRaises(ApplyError) as e:
            self.cc.change("allow", ["10.0.0.0/25"], 7)
        self.assertEqual(e.exception.code, "conflict")
        with open(self.cc.sources_file, "a") as fh:
            fh.write("server hand.example.org\n")
        with self.assertRaises(ApplyError) as e:
            self.cc.change("allow", ["10.0.0.0/25"], 1)
        self.assertEqual(e.exception.code, "drift")
        self.cc.change("allow", ["10.0.0.0/25"], 1, force=True)
        self.assertNotIn("hand.example.org", self.text(self.cc.sources_file))

    def test_unused_names_are_reported(self):
        self.fake.hide = {"ntp1.example.org"}
        r = self.cc.change("sources", CFG["sources"][:4], 1)
        self.assertIn("ntp1.example.org", r["warnings"][0])
        self.assertIn("ntp1.example.org", self.cc.describe()["warnings"][0])

    def test_revert(self):
        self.cc.change("sources", CFG["sources"][:4], 1)
        self.cc.revert(2)
        self.assertEqual(self.cc.load()["config"], CFG)

    @unittest.skipUnless(shutil.which("chronyd"), "needs chronyd")
    def test_real_chronyd_rejects_bad_main(self):
        with open(self.cc.main, "a") as fh:
            fh.write("nonsense 1\n")
        with self.assertRaisesRegex(ApplyError, "rejected"):
            self.cc.check_syntax(CFG)


class Login(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.now = 1000.0
        self.users = Users(d + "/users.json")
        self.users.set("operator", PASSWORD)
        self.wall = 1.8e9
        self.file = os.path.dirname(self.users.path) + "/sessions.json"
        self.auth = self.restart()

    def code(self, *a):
        with self.assertRaises(AuthError) as e:
            self.auth.login(*a)
        return e.exception.code

    def restart(self):
        return Auth(self.users, lambda: self.now, self.file, lambda: self.wall)

    def test_remembered(self):
        out = self.auth.login("operator", PASSWORD, "a", True)
        t = out["token"]
        plain = self.auth.login("operator", PASSWORD, "a")
        self.assertEqual((out["max_age"], "max_age" in plain), (30 * 86400, False))
        with open(self.file) as fh:
            text = fh.read()
        self.assertEqual(os.stat(self.file).st_mode & 0o777, 0o600)
        self.assertEqual(len(json.loads(text)), 1)
        for secret in (t, self.users.load()["operator"]["hash"]):
            self.assertNotIn(secret, text)
        self.now, self.wall = 5, self.wall + 29 * 86400  # a reboot, much later
        self.auth = self.restart()
        self.assertEqual(self.auth.check(t)["csrf"], out["csrf"])
        self.assertRaises(AuthError, self.auth.check, plain["token"])
        self.wall += 86400
        self.assertRaises(AuthError, self.auth.check, t)
        with open(self.file) as fh:
            self.assertEqual(fh.read(), "{}")

    def test_remembered_ends(self):
        for act in (lambda t: self.users.set("operator", PASSWORD), lambda t: self.auth.logout(t)):
            t = self.auth.login("operator", PASSWORD, "a", True)["token"]
            act(t)
            self.auth = self.restart()
            self.assertRaises(AuthError, self.auth.check, t)
        t, other = (self.auth.login("operator", PASSWORD, "a", True)["token"] for _ in range(2))
        self.auth.change_password(t, PASSWORD + "2")
        self.auth = self.restart()
        self.auth.check(t)
        self.assertRaises(AuthError, self.auth.check, other)
        for bad in ("[]", "{", '{"a": 1}'):
            with open(self.file, "w") as fh:
                fh.write(bad)
            self.assertEqual(self.restart().sessions, {})

    def test_store(self):
        self.assertEqual(os.stat(self.users.path).st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            self.users.set("operator", "short")

    def test_wrong_and_unknown_look_the_same(self):
        got = []
        for name in ("operator", "nobody"):
            with self.assertRaises(AuthError) as e:
                self.auth.login(name, "x" * 12, "a" + name)
            got.append((e.exception.code, str(e.exception)))
        self.assertEqual(got[0], got[1])
        for odd in (None, 5, [], "\ud800", "x" * 10000):
            self.assertEqual(self.code("operator", odd, "odd"), "denied")

    def test_throttle(self):
        for _ in range(5):
            self.assertEqual(self.code("operator", "wrong wrong wrong", "1.1.1.1"), "denied")
        self.assertEqual(self.code("operator", PASSWORD, "1.1.1.1"), "throttled")
        self.auth.login("operator", PASSWORD, "2.2.2.2")
        self.now += 31
        self.auth.login("operator", PASSWORD, "1.1.1.1")

    def test_throttle_overall(self):
        for i in range(20):
            self.code("operator", "wrong wrong wrong", f"10.0.0.{i}")
        self.assertEqual(self.code("operator", PASSWORD, "9.9.9.9"), "throttled")

    def test_idle_background_and_absolute(self):
        t = self.auth.login("operator", PASSWORD, "a")["token"]
        self.now += 800
        self.auth.check(t)
        self.now += 800
        self.auth.check(t, background=True)
        self.now += 200
        self.assertRaises(AuthError, self.auth.check, t)
        t = self.auth.login("operator", PASSWORD, "a")["token"]
        for _ in range(35):
            self.now += 800
            self.auth.check(t)
        self.now += 800
        self.assertRaises(AuthError, self.auth.check, t)

    def test_password_change_and_delete_end_sessions(self):
        for act in (lambda: self.users.set("operator", PASSWORD), lambda: self.users.delete("operator")):
            t = self.auth.login("operator", PASSWORD, "a")["token"]
            self.auth.check(t)
            act()
            self.assertRaises(AuthError, self.auth.check, t)

    def test_token_not_stored(self):
        t = self.auth.login("operator", PASSWORD, "a")["token"]
        self.assertNotIn(t, repr(self.auth.sessions))


class Socket(Box):
    """Through a real Unix socket, as the web process sees it."""
    def setUp(self):
        super().setUp()
        users = Users(f"{self.dir}/state/users.json")
        users.set("operator", PASSWORD)
        self.log = f"{self.dir}/audit.log"
        self.ops = ops.Ops(Auth(users), self.cc, ops.Audit(self.log), self.fake, f"{self.dir}/state",
                           f"{self.dir}/scheduled")
        self.uids = {os.getuid()}
        self.path = f"{self.dir}/s"
        s = socket.socket(socket.AF_UNIX)
        s.bind(self.path)
        s.listen()
        threading.Thread(target=server.serve, args=(self.ops, s, self.uids), daemon=True).start()
        out, sys.stdout = sys.stdout, open(os.devnull, "w")  # audit lines
        self.addCleanup(setattr, sys, "stdout", out)
        self.addCleanup(sys.stdout.close)

    def raw(self, data):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path)
            try:
                s.sendall(data)
                s.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            return json.loads(s.makefile().readline())

    def ask(self, op, args=None, **kw):
        return self.raw(json.dumps({"op": op, "args": args or {}, "addr": "10.0.0.9", **kw}).encode() + b"\n")

    def login(self):
        d = self.ask("login", {"user": "operator", "password": PASSWORD})["data"]
        return {"token": d["token"], "csrf": d["csrf"]}

    def test_changelog(self):
        s = self.login()
        with open(f"{self.dir}/state/updates.json", "w") as fh:
            json.dump({"checked": 1, "packages": [{"name": "sudo"}]}, fh)
        gone = "Changelog unavailable for sudo=1.9-3+deb13u9"
        for log, ok, text in (
                ("sudo (1.9-3) trixie; urgency=high\n\n  * Fix E: this\n", True, "sudo (1.9-3)"),
                (f"Err:1 https://x sudo\n  {gone} (404  Not Found [IP: 192.0.2.1 443])\nE: Failed to fetch https://x/sudo  {gone} (404  Not Found [IP: 192.0.2.1 443])\n", False, "No changelog is available"),
                (f"E: Failed to fetch changelog:/sudo.changelog  {gone}\n", False, "No changelog is available"),
                (f"E: Failed to fetch https://x/sudo  {gone} (Could not resolve 'x')\n", False, "could not be downloaded")):
            with open(f"{self.dir}/state/jobs/changelog.log", "w") as fh:
                fh.write(log)
            d = self.ask("updates.changelog", {"package": "sudo"}, **s)["data"]
            self.assertEqual((d["ok"], text in d["text"]), (ok, True), d)
        self.fake.fail = "start"  # for example, a timeout
        self.assertIn("could not be downloaded", self.ask("updates.changelog", {"package": "sudo"}, **s)["data"]["text"])
        self.assertEqual(self.ask("updates.changelog", {"package": "bash"}, **s)["code"], "invalid")

    def test_every_operation_needs_a_session(self):
        for op in list(ops.Ops.TABLE) + ["session", "logout"]:
            self.assertEqual(self.ask(op)["code"], "unauthenticated", op)
            self.assertEqual(self.ask(op, token="x")["code"], "unauthenticated", op)

    def test_every_change_needs_csrf(self):
        token = self.login()["token"]
        for op, (_, changes, _) in ops.Ops.TABLE.items():
            if changes:
                self.assertEqual(self.ask(op, token=token)["code"], "forbidden", op)
        self.assertEqual(self.fake.calls, [])

    def test_install_and_reboot_need_password(self):
        s = self.login()
        for op in ("updates.install", "system.reboot", "cert.install", "cert.self_sign"):
            self.assertEqual(self.ask(op, **s)["code"], "forbidden")
            self.assertEqual(self.ask(op, password="wrong wrong wrong", **s)["code"], "forbidden")
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(self.ask("updates.install", password=PASSWORD, **s)["ok"])
        self.assertIn(["/usr/bin/systemctl", "start", "--no-block", "ntpdash-apt-upgrade.service"], self.fake.calls)
        self.assertTrue(self.ask("system.reboot", password=PASSWORD, **s)["ok"])
        self.assertIn(["/usr/bin/systemctl", "--no-block", "reboot"], self.fake.calls)

    def test_change_own_password(self):
        new, op = "another long password", "account.set_password"
        s, other = self.login(), self.login()
        self.assertEqual(self.ask(op, {"new": new}, **s)["code"], "forbidden")
        self.assertEqual(self.ask(op, {"new": new}, password="wrong wrong wrong", **s)["code"], "forbidden")
        for bad in ("short", "x" * 257, None, 5, ["x" * 12]):
            self.assertEqual(self.ask(op, {"new": bad}, password=PASSWORD, **s)["code"], "invalid")
        self.assertEqual(self.ask(op, {"new": new, "user": "root"}, password=PASSWORD, **s)["code"], "invalid")
        self.assertTrue(self.ask("config.get", **other)["ok"])
        self.assertTrue(self.ask(op, {"new": new}, password=PASSWORD, **s)["ok"])
        self.assertEqual(self.ask("config.get", **s)["data"]["firewall"],
                         {"lan": "10.0.0.0/24", "ntp_only": ["10.0.20.0/24", "10.0.30.0/24"]})
        self.assertEqual(self.ask("config.get", **other)["code"], "unauthenticated")
        self.assertEqual(self.ask("login", {"user": "operator", "password": PASSWORD})["code"], "denied")
        self.assertTrue(self.ask("login", {"user": "operator", "password": new})["ok"])
        self.assertNotIn(new, self.text(self.log))

    def test_restore_settings(self):
        s, op = self.login(), "config.restore"
        good = {"format": "ntpdash-settings", "format_version": 1, "saved": "2026-12-22T10:00:00Z",
                "config": {**CFG, "sources": CFG["sources"][:4], "allow": ["10.0.0.0/25"]}}
        before = self.text(self.cc.sources_file), self.text(self.cc.conf_file)
        for bad in ({}, [], None, CFG, {**good, "format": "x"}, {**good, "format_version": 2},
                    {**good, "format_version": True}, {**good, "extra": 1}, {**good, "config": None},
                    {**good, "config": {"sources": CFG["sources"]}}, {**good, "config": {**CFG, "main": "x"}},
                    {**good, "config": {**CFG, "sources": [src("a b\nserver evil.example.org")]}},
                    {**good, "config": {**CFG, "allow": ["0.0.0.0/0"]}}):
            self.assertEqual(self.ask(op, {"settings": bad, "version": 1}, **s)["code"], "invalid", bad)
        self.assertEqual((self.text(self.cc.sources_file), self.text(self.cc.conf_file)), before)
        self.assertEqual(self.ask(op, {"settings": good, "version": 9}, **s)["code"], "conflict")
        r = self.ask(op, {"settings": good, "version": 1}, **s)["data"]
        self.assertEqual((r["allow"], len(r["sources"]), r["version"]), (["10.0.0.0/25"], 4, 2))
        self.assertIn("allow 10.0.0.0/25", self.text(self.cc.conf_file))
        self.assertIn('"op": "config.restore", "result": "ok", "detail": {"sources"', self.text(self.log))
        self.assertEqual(self.ask("config.revert", {"version": 2}, **s)["data"]["allow"], CFG["allow"])

    def test_start_and_stop_services(self):
        s, ctl = self.login(), "/usr/bin/systemctl"
        self.assertEqual(self.ask("service.stop", {"service": "gpsd"}, **s)["code"], "forbidden")
        for name in ("nginx", "ssh", "chrony.service", ["chrony"]):
            self.assertEqual(self.ask("service.start", {"service": name}, **s)["code"], "invalid")
            self.assertEqual(self.ask("service.stop", {"service": name}, password=PASSWORD, **s)["code"], "invalid")
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(self.ask("service.stop", {"service": "gpsd"}, password=PASSWORD, **s)["ok"])
        self.assertTrue(self.ask("service.start", {"service": "gpsd"}, **s)["ok"])
        self.assertTrue(self.ask("service.stop", {"service": "chrony"}, password=PASSWORD, **s)["ok"])
        self.assertEqual(self.fake.calls, [[ctl, "stop", "gpsd.socket", "gpsd.service"],
                                           [ctl, "start", "gpsd.socket", "gpsd.service"],
                                           [ctl, "stop", "chrony.service"]])
        self.assertIn('"op": "service.stop", "result": "ok", "detail": {"service": "gpsd"}', self.text(self.log))

    def test_power_off(self):
        s = self.login()
        self.assertEqual(self.ask("system.power_off", {"at": "03:30"}, password=PASSWORD, **s)["code"], "invalid")
        self.assertEqual(self.ask("system.power_off", **s)["code"], "forbidden")
        self.assertEqual(self.ask("system.power_off", password="wrong wrong wrong", **s)["code"], "forbidden")
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(self.ask("system.power_off", password=PASSWORD, **s)["ok"])
        self.assertIn(["/usr/bin/systemctl", "--no-block", "poweroff"], self.fake.calls)

    def test_scheduled_reboot_blocks_install(self):
        with open(f"{self.dir}/scheduled", "w") as fh:
            fh.write("USEC=1800000000000000\nMODE=reboot\n")
        r = self.ask("updates.install", password=PASSWORD, **self.login())
        self.assertEqual(r["code"], "busy")

    def test_bad_input(self):
        s = self.login()
        for data in (b"\n", b"[]\n", b"{\n", b"[" * 60000, b"x" * 70000, b'{"op":1}\n', b'{"op":"login","x":1}\n'):
            self.assertEqual(self.raw(data)["ok"], False)
        for op, args in (("nope", {}), ("handle", {}), ("service.restart", {"service": "ssh"}),
                         ("service.restart", {"service": ["chrony"]}), ("config.get", {"x": 1}),
                         ("updates.changelog", {"package": "bash"}), ("job.log", {"job": "../x", "offset": 0}),
                         ("job.log", {"job": "update", "offset": -1}), ("job.log", {"job": [], "offset": 0})):
            self.assertEqual(self.ask(op, args, **s)["code"], "invalid", op)

    def test_service_status(self):
        from unittest import mock
        from ntpdash_helper.ops import Ops
        out = ("Id=chrony.service\nActiveState=active\nActiveEnterTimestamp=@1797938004\n\n"
               "Id=gpsd.service\nActiveState=failed\nActiveEnterTimestamp=\n")
        fake = mock.Mock(run=lambda argv: (0, out))
        got = {s["name"]: (s["active"], s["since"]) for s in Ops.service_status(fake, {}, {})["services"]}
        self.assertEqual(got, {"chrony": (True, 1797938004), "gpsd": (False, None), "nginx": (False, None),
                               "ntpdash-collector": (False, None)})
        self.assertEqual(self.ask("service.status", {"service": "ssh"}, **self.login())["code"], "invalid")

    def test_audit_pages_and_clear(self):
        import gzip
        who = self.login()
        with open(self.log, "w") as fh:
            fh.writelines(json.dumps({"n": n}) + "\n" for n in range(40, 60))
            fh.write('{"cut\n')
        with open(self.log + ".1", "w") as fh:
            fh.writelines(json.dumps({"n": n}) + "\n" for n in range(20, 40))
        for i, r in ((2, range(10, 20)), (10, range(10))):
            with gzip.open(f"{self.log}.{i}.gz", "wt") as fh:
                fh.writelines(json.dumps({"n": n}) + "\n" for n in r)

        def page(**args):
            return self.ask("audit.list", args, **who)["data"]
        self.assertEqual((page()["total"], [e["n"] for e in page(offset=1, count=20)["entries"]]), (61, list(range(59, 39, -1))))
        self.assertEqual([e["n"] for e in page(offset=41, count=20)["entries"]], list(range(19, -1, -1)))
        self.assertEqual(page(offset=61, count=20)["entries"], [])
        self.assertEqual(page()["size"], sum(os.path.getsize(f"{self.dir}/{f}") for f in os.listdir(self.dir) if f.startswith("audit.log")))
        for bad in ({"count": 21}, {"offset": -1}, {"offset": True}, {"offset": "1"}, {"x": 1}):
            self.assertEqual(self.ask("audit.list", bad, **who)["code"], "invalid")
        self.assertEqual(self.ask("audit.clear", password="wrong wrong wrong", **who)["code"], "forbidden")
        self.assertEqual(page()["total"], 62)
        self.assertTrue(self.ask("audit.clear", password=PASSWORD, **who)["ok"])
        left = page()
        self.assertEqual(left["size"], os.path.getsize(self.log))
        self.assertLessEqual(left["disk_free"], left["disk_total"])
        self.assertEqual((left["total"], left["entries"][0]["op"], left["entries"][0]["detail"]), (1, "audit.clear", {"cleared": 62}))
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith("audit.log")], ["audit.log"])

    def test_change_is_audited_without_secrets(self):
        s = self.login()
        self.assertTrue(self.ask("config.set_allow", {"allow": ["10.0.0.0/25"], "version": 1}, **s)["ok"])
        self.ask("login", {"user": "hunter2-typed-here", "password": "p" * 12})
        self.assertTrue(self.ask("logout", **s)["ok"])
        self.assertEqual(self.ask("config.get", **s)["code"], "unauthenticated")
        log = self.text(self.log)
        for secret in (PASSWORD, s["token"], s["csrf"], "hunter2"):
            self.assertNotIn(secret, log)
        self.assertIn('"after": ["10.0.0.0/25"]', log)

    def test_job_log_offsets(self):
        s = self.login()
        with open(f"{self.dir}/state/jobs/update.log", "w") as fh:
            fh.write("hello world")
        self.assertEqual(self.ask("job.log", {"job": "update", "offset": 6}, **s)["data"]["text"], "world")
        self.assertEqual(self.ask("job.log", {"job": "update", "offset": 99}, **s)["data"]["offset"], 11)

    def test_other_uid_refused(self):
        self.uids.clear()
        self.assertEqual(self.ask("login", {"user": "operator", "password": PASSWORD})["code"], "forbidden")


class FirewallRangeTests(unittest.TestCase):
    def test_every_range_the_firewall_admits_gives_no_warning(self):
        nets = ["10.0.0.0/24", "10.0.20.0/24", "10.0.30.0/25"]
        self.assertEqual(validate.allow_warnings(nets), [])
        self.assertEqual(len(validate.allow_warnings(["10.0.50.0/24", "10.0.0.0/16"])), 2)


if __name__ == "__main__":
    unittest.main()
