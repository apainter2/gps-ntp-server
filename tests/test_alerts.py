import copy
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from email import message_from_string, policy
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.join(os.path.dirname(__file__), "..")
os.environ["NTPDASH_SITE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site.example.conf")
for d in ("alerts", "collector", "helper"):
    sys.path.insert(0, os.path.join(ROOT, d))
import notify  # noqa: E402
import problems  # noqa: E402
from ntpdash_helper.alerts import Alerts  # noqa: E402
from ntpdash_helper.chronyconf import ApplyError  # noqa: E402
from ntpdash_helper.validate import Invalid  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))
import smtpd  # noqa: E402

TOKEN = "123456789:" + "A" * 35


def source(name, state="-", mode="^"):
    return {"name": name, "state": state, "mode": mode}


GOOD = {"now": 1000.0,
        "chrony": {"tracking": {"stratum": 1, "leap": "Normal"},
                   "sources": [source("GPS", "-", "#"), source("PPS", "*", "#"), source("a.test"), source("b.test")]},
        "gps": {"connected": True, "age": 1, "mode": 3}, "pps": {"present": True, "age": 0.5},
        "system": {"temp_c": 59.0, "disk_free_pct": 87.0}}


def state(**changes):
    """state(gps__mode=1) changes one value in a copy of GOOD."""
    s = copy.deepcopy(GOOD)
    for k, v in changes.items():
        *path, last = k.split("__")
        d = s
        for p in path:
            d = d[p]
        d[last] = v
    return s


def faults(s, active=()):
    return {k for k, v in problems.check(s, active).items() if v}


class Rules(unittest.TestCase):
    def test_each_fault(self):
        src = GOOD["chrony"]["sources"]
        for want, s in (
                (set(), GOOD),
                ({"clock"}, state(chrony__tracking__leap="Not synchronised")),
                ({"clock"}, state(chrony={"sources": []})),
                ({"gps"}, state(gps__mode=1)), ({"gps"}, state(gps__age=60)), ({"gps"}, state(gps__age=None)),
                ({"gps"}, state(gps__connected=False)),
                ({"pulse"}, state(pps={"present": False})), ({"pulse"}, state(pps__age=9)),
                ({"pps"}, state(chrony__sources=[src[0], source("PPS", "?", "#"), source("a.test", "*")])),
                ({"disagree"}, state(chrony__sources=src + [source("c.test", "x")])),
                ({"internet"}, state(chrony__sources=src[:2] + [source("a.test", "?")])),
                ({"heat"}, state(system__temp_c=75.0)), ({"disk"}, state(system__disk_free_pct=9.9)),
                (set(), state(system={"temp_c": None}))):
            self.assertEqual(faults(s), want, s)

    def test_no_flapping_around_a_limit(self):
        self.assertEqual(faults(state(system__temp_c=72.0)), set())
        self.assertEqual(faults(state(system__temp_c=72.0), {"heat"}), {"heat"})

    def test_hold_and_clear(self):
        w = problems.Watch()
        bad = state(gps__mode=0, now=5000.0)
        self.assertEqual(w.update(bad, 0)[0], [])
        self.assertEqual(w.update(GOOD, 100)[0], [])
        w.update(bad, 200)
        self.assertEqual(w.update(bad, 499)[0], [])
        got, clear = w.update(bad, 500)
        self.assertEqual([(p["id"], p["since"]) for p in got], [("gps", 4700)])
        self.assertNotIn("gps", clear)
        self.assertEqual(len(w.update(GOOD, 510)[0]), 1)
        w.update(bad, 600)
        w.update(GOOD, 610)
        got, clear = w.update(GOOD, 730)
        self.assertEqual(got, [])
        self.assertIn("gps", clear)

    def test_unknown_is_neither_a_fault_nor_clear(self):
        w = problems.Watch()
        for t in (0, 1000, 2000):
            got, clear = w.update(state(chrony={"sources": []}), t)
        self.assertEqual([p["id"] for p in got], ["clock"])
        self.assertFalse({"pps", "disagree", "internet"} & set(clear))


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(setattr, notify, "OUT", notify.OUT)
        notify.OUT = self.dir
        null = open(os.devnull, "w")
        self.addCleanup(null.close)
        for name in ("stdout", "stderr"):
            self.addCleanup(setattr, sys, name, getattr(sys, name))
            setattr(sys, name, null)


class Sending(Temp):
    def setUp(self):
        super().setUp()
        self.sent, self.fail = [], None
        self.n = self.make()

    def make(self, chat=7):
        def send(cred, subject, text):
            if self.fail:
                raise self.fail
            self.sent.append(text)
        return notify.Notifier({"token": TOKEN, "chat": chat}, send)

    def snap(self, t, bad=(), clear=()):
        return {"now": t, "clear": list(clear), "problems": [{"id": i, "text": f"{i} fault.", "since": 0} for i in bad]}

    def test_fault_and_recovery_once_each(self):
        for t in range(0, 50, 10):
            self.n.step(self.snap(t + 1, ["gps"]), t)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("gps fault.", self.sent[0])
        self.n.step(self.snap(60), 60)  # no longer listed, but not known to be fine: a collector restart
        self.assertEqual(len(self.sent), 1)
        self.n = self.make()            # our own restart
        self.n.step(self.snap(70, ["gps"]), 70)
        self.assertEqual(len(self.sent), 1)
        self.n.step(self.snap(80, [], ["gps", "pulse"]), 80)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Over: gps fault.", self.sent[1])

    def test_new_chat_starts_afresh(self):
        self.n.step(self.snap(1, ["gps"]), 0)
        self.make(chat=8).step(self.snap(2, [], ["gps"]), 10)
        self.assertEqual(len(self.sent), 1)

    def test_retry_waits_longer_each_time(self):
        self.fail, tries = notify.SendError("no"), []
        self.n.send = lambda c, x, y: tries.append(now) or (_ for _ in ()).throw(self.fail)
        for now in range(0, 400, 10):
            self.n.step(self.snap(now + 1, ["gps"]), now)
        self.assertEqual(tries, [0, 30, 90, 210])
        self.assertEqual(notify.read(self.dir + "/status.json")["error"], "no")

    def test_stopped_collector(self):
        for t in range(0, 200, 10):
            self.n.step(self.snap(5), t)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("stopped collecting", self.sent[0])
        self.n.step(self.snap(6), 210)
        self.assertIn("Over:", self.sent[1])

    def test_no_state_at_all(self):
        for t in range(0, 200, 10):
            self.n.step(None, t)
        self.assertEqual(len(self.sent), 1)


class Telegram(BaseHTTPRequestHandler):
    updates, seen, code = [], [], 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = self.path.rsplit("/", 1)[1]
        self.seen.append((method, body))
        data = {"getMe": {"username": "my_bot"}, "getUpdates": self.updates, "sendMessage": {}}[method]
        self.send_response(self.code)
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "result": data, "parameters": {"retry_after": 99}}).encode())

    def log_message(self, *a):
        pass


def message(text, chat=42, kind="private", **who):
    return {"message": {"text": text, "chat": {"id": chat, "type": kind, **who}}}


class Helper(Temp):
    """An Alerts object whose systemctl runs the sender in this process."""
    def connect_helper(self):
        os.mkdir(self.dir + "/once")
        notify.OUT = self.dir + "/once"
        self.calls = []
        self.a = Alerts(self.dir, self.dir, self.systemctl)

    def systemctl(self, argv, timeout=60):
        self.calls.append(argv[1:])
        if argv[1] == "start":
            name = argv[2].removeprefix("ntpdash-alert-once@").removesuffix(".service")
            cred = notify.read(f"{self.dir}/{name}.json")
            notify.write("result.json", {"name": name, "time": notify.time.time(), **notify.once(name, cred)})
        return 0, ""

    def refused(self, fn, text):
        with self.assertRaisesRegex(ApplyError, text) as e:
            fn()
        return str(e.exception)


class Setup(Helper):
    """The helper and the sender together, against a stand-in for Telegram."""
    def setUp(self):
        super().setUp()
        srv = HTTPServer(("127.0.0.1", 0), Telegram)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(setattr, notify, "API", notify.API)
        notify.API = f"http://127.0.0.1:{srv.server_port}"
        Telegram.updates, Telegram.seen, Telegram.code = [], [], 200
        self.connect_helper()

    def test_connect_test_disconnect(self):
        for bad in ("", None, 5, "x", TOKEN + "/../x", TOKEN + "\nx", "1:" + "A" * 35):
            self.assertRaises(Invalid, self.a.connect, bad)
        self.a.connect(f" {TOKEN} ")
        code = self.a.describe()["telegram"]["pending"]["code"]
        self.assertRegex(code, r"^\d{8}$")
        Telegram.updates = [message("hello", 1), message(code, 2, "group"), message("00000000x", 3), {"other": 1}]
        self.refused(self.a.confirm, "has not reached @my_bot")
        Telegram.updates.insert(0, message("/start " + code, 42, first_name="Ann", last_name="Other"))
        self.a.confirm()
        d = self.a.describe()["telegram"]
        self.assertEqual((d["connected"], d["bot"], d["to"], d["pending"]), (True, "my_bot", "Ann Other", None))
        self.assertNotIn(TOKEN, json.dumps(d))
        self.assertEqual(os.stat(self.a.path("telegram")).st_mode & 0o777, 0o600)
        self.assertEqual(self.calls[-1], ["restart", "ntpdash-alert@telegram.service"])
        self.assertEqual(Telegram.seen[-1][1]["chat_id"], 42)
        self.assertIn("/status: ", Telegram.seen[-1][1]["text"])
        self.a.test("telegram")
        self.assertRaises(Invalid, self.a.test, "../telegram")
        self.assertRaises(Invalid, self.a.disconnect, "users")
        self.a.disconnect("telegram")
        self.assertFalse(os.path.exists(self.a.path("telegram")))
        self.refused(lambda: self.a.test("telegram"), "not connected")

    def test_errors_never_show_the_token(self):
        self.a.connect(TOKEN)
        for code, text in ((401, "bot token"), (403, "not allowed"), (409, "another program"), (429, "wait"), (500, "error 500")):
            Telegram.code = code
            with self.assertRaisesRegex(ApplyError, text) as e:
                self.a.confirm()
            self.assertNotIn(TOKEN, str(e.exception))
        self.addCleanup(setattr, notify, "RETRY_FOR", notify.RETRY_FOR)
        notify.RETRY_FOR = 0
        notify.API = "http://127.0.0.1:1"
        self.refused(self.a.confirm, "could not be reached")

    def test_a_reset_connection_is_tried_again(self):
        real, tries = notify.urllib.request.urlopen, []
        self.addCleanup(setattr, notify.urllib.request, "urlopen", real)
        self.addCleanup(setattr, notify, "RETRY_GAP", notify.RETRY_GAP)
        notify.RETRY_GAP = 0

        def flaky(*a, **kw):
            tries.append(1)
            if len(tries) < 3:
                raise notify.urllib.error.URLError(ConnectionResetError())
            return real(*a, **kw)
        notify.urllib.request.urlopen = flaky
        notify.telegram({"token": TOKEN, "chat": 1}, "a", "b")
        self.assertEqual((len(tries), len(Telegram.seen)), (3, 1))

    def test_code_expires(self):
        self.a.connect(TOKEN)
        self.a.clock = lambda: notify.time.time() + 901
        self.refused(self.a.confirm, "expired")

    def test_untrusted_results(self):
        self.a.connect(TOKEN)
        now = notify.time.time() + 5
        for r in ({}, [], {"name": "telegram-pending", "time": 0, "ok": True}, {"name": "telegram", "time": now, "ok": True},
                  {"name": "telegram-pending", "time": now, "ok": True, "chat": "1", "to": "x", "bot": "abc"},
                  {"name": "telegram-pending", "time": now, "ok": True, "chat": 1, "to": "x", "bot": "a b/c"}):
            self.a.run = lambda argv, r=r: notify.write("result.json", r) or (0, "")
            self.assertRaises(ApplyError, self.a.confirm)
        os.unlink(self.dir + "/once/result.json")
        os.symlink("/etc/passwd", self.dir + "/once/result.json")
        self.assertEqual(self.a._result("once/result.json"), {})
        os.unlink(self.dir + "/once/result.json")
        os.mkfifo(self.dir + "/once/result.json")
        self.assertEqual(self.a._result("once/result.json"), {})
        self.assertFalse(self.a.describe()["telegram"]["connected"])


class Questions(Temp):
    FULL = {"now": 1000.0, "problems": [],
            "chrony": {"tracking": {"stratum": 1, "leap": "Normal", "ref_name": "PPS", "system_offset": -1.4e-6,
                                    "rms_offset": 2e-6, "freq_ppm": 9.9, "root_delay": 1e-9, "root_dispersion": 1.1e-5},
                       "sources": GOOD["chrony"]["sources"] + [source("c.test", "?")], "clients": {"active_1h": 2, "total": 5, "list": [{"addr": "10.0.0.71"}]}, "server": {"ntp_rx": 1234, "ntp_drop": 0}},
            "pps": {"present": True, "age": 0.5},
            "gps": {"mode": 3, "sats_used": 13, "sats_seen": 31, "hdop": 0.8,
                    "sats": [{"gnss": "GPS", "used": True, "snr": 40}, {"gnss": "GPS", "used": False, "snr": None}, {"gnss": "GLONASS", "used": True, "snr": 22}], "pos": {"lat": 12.3, "lon": -45.6}},
            "system": {"temp_c": 59.1, "disk_free_pct": 83.9, "uptime": 93784, "hostname": "ntp", "updates": 3,
                       "load": [0.3, 0.2, 0.1], "mem_avail_mb": 700, "mem_total_mb": 954, "reboot_required": True}}

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, notify, "STATE", notify.STATE)
        self.addCleanup(setattr, notify, "call", notify.call)
        notify.STATE = self.dir + "/state.json"
        notify.write("state.json", self.FULL)
        self.updates, self.asked, self.sent = [], [], []

        def call(token, method, args, timeout=10):
            if method == "sendMessage":
                self.sent.append((args["chat_id"], args["text"]))
                return {}
            self.asked.append(args)
            return self.updates
        notify.call = call
        self.l = notify.Listener({"token": TOKEN, "chat": 42}, call, lambda: 1005)

    def ask(self, text, chat=42, date=1000, n=[0]):
        n[0] += 1
        self.updates = [{"update_id": n[0], "message": {"text": text, "date": date, "chat": {"id": chat}}}]
        self.sent.clear()
        self.l.poll()
        return self.sent[0][1] if self.sent else None

    def test_status(self):
        for text in ("/status", "/STATUS@my_bot", "status please"):
            got = self.ask(text)
            for want in ("No faults", "following PPS, stratum 1, offset -1.4 µs", "3D fix, 13 of 31", "2 of 3 usable", "hour: 2",
                         "59.1 °C", "available: 3", "reboot is needed"):
                self.assertIn(want, got)
            for private in ("10.0.0.", "12.3", "45.6"):
                self.assertNotIn(private, got)
        for text in ("/start", "/start 12345678"):
            got = self.ask(text)
            self.assertIn("Welcome", got)
            for name in notify.MENU:
                self.assertIn(f"/{name}: ", got)
        self.assertIn("/gps: ", self.ask("/reboot"))

    def test_every_other_command(self):
        for name, wants in {"clock": ["PPS signal: present", "9.900 ppm", "error: 11.0 µs"], "gps": ["GLONASS: 1 of 1", "GPS: 1 of 2", "22 to 40"],
                            "sources": ["PPS: in use", "c.test: no reply"], "clients": ["last hour: 2", "1,234"],
                            "system": ["84%", "1 d 2 h", "700 of 954"], "updates": ["available: 3", "reboot"]}.items():
            got = self.ask("/" + name)
            for want in wants:
                self.assertIn(want, got)
            self.assertNotIn("10.0.0.", got)
        self.assertEqual(set(notify.MENU) - set(notify.SHOW), {"mute", "unmute", "help"})

    def test_mute_holds_alerts_back(self):
        out = []
        n = notify.Notifier(self.l.cred, lambda c, s, text: out.append(text))
        fault = {"now": 1, "problems": [{"id": "gps", "text": "No fix.", "since": 1}]}
        for bad in ("0", "-1", "99", "nan", "inf", "soon"):
            self.assertIn("number of hours", self.ask("/mute " + bad))
        self.assertIn("paused until", self.ask("/mute 0.5"))
        self.assertIn("Alerts are paused", self.ask("/status"))
        n.step(fault, 0)
        self.assertEqual(out, [])
        self.ask("/unmute")
        n.step({**fault, "now": 2}, 10)
        self.assertEqual(len(out), 1)

    def test_only_the_connected_chat_and_only_recent(self):
        self.assertIsNone(self.ask("/status", chat=43))
        self.assertIsNone(self.ask("/status", date=800))
        self.updates = [{"update_id": 9000, "channel_post": {}}, {"update_id": 9001, "message": {"date": 1000, "chat": {"id": 42}}}]
        self.l.poll()
        self.updates = []
        self.l.poll()
        self.assertEqual(self.asked[-1]["offset"], 9002)

    def test_faults_and_missing_data(self):
        text = notify.answer("status", {**self.FULL, "problems": [{"id": "gps", "text": "No fix.", "since": 1}]}, 1000)
        self.assertIn("⚠️ No fix. Since", text)
        self.assertNotIn("No faults", text)
        bare = {**self.FULL, "chrony": {"sources": []}, "system": {**self.FULL["system"], "updates": None}, "gps": {"mode": 0, "sats_used": 0, "sats_seen": 0}}
        for name in notify.SHOW:  # chrony stopped and no GPS data: every command still answers
            self.assertTrue(notify.answer(name, bare, 1000))
        self.assertIn("not synchronised", notify.answer("status", bare, 1000))
        self.assertIn("stopped collecting", notify.answer("gps", self.FULL, 1100))
        self.assertIn("stopped collecting", notify.answer("gps", None, 1100))


class Mail(Helper):
    LOGIN = ("ntp@mail.test", "s3cret-app-password")

    @classmethod
    def setUpClass(cls):
        cls.certs = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.certs)
        cls.cert = cls.certs + "/both"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
                        "-subj", "/CN=test", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", cls.certs + "/k",
                        "-out", cls.certs + "/c"], check=True, capture_output=True)
        with open(cls.cert, "w") as out:
            for name in "kc":
                with open(f"{cls.certs}/{name}") as fh:
                    out.write(fh.read())

    def setUp(self):
        super().setUp()
        self.connect_helper()
        real = ssl.create_default_context
        self.addCleanup(setattr, ssl, "create_default_context", real)
        self.trust = lambda: setattr(ssl, "create_default_context", lambda: real(cafile=self.certs + "/c"))

    def server(self, mode="none", login=None):
        s = smtpd.Server(mode=mode, login=login, cert=self.cert)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    def cred(self, s, **kw):
        user, password = s.login or ("", "")
        return {"host": "127.0.0.1", "port": s.server_address[1], "security": s.mode, "username": user, "password": password,
                "from": "ntp@mail.test", "to": ["ann@mail.test", "bob@mail.test"], **kw}

    def fails(self, cred, text):
        r = notify.once("email", cred)
        self.assertRegex(r.get("message", "sent"), text)
        self.assertNotIn(self.LOGIN[1], str(r))
        self.assertNotIn(smtpd.base64.b64encode("\0".join(("",) + self.LOGIN).encode()).decode(), str(r))

    def test_each_security_setting(self):
        self.trust()
        for mode, login in (("none", None), ("tls", self.LOGIN), ("starttls", self.LOGIN), ("tls", None)):
            s = self.server(mode, login)
            notify.email(self.cred(s), *notify.compose([{"text": "Too hot: 80 °C.", "since": 1}], []))
            m = message_from_string(s.mail[0], policy=policy.default)
            self.assertEqual((m["Subject"], m["From"], m["To"]), ("NTP server: fault", "ntp@mail.test", "ann@mail.test, bob@mail.test"))
            self.assertIn("80 °C. Since", m.get_content())
            self.assertTrue(all(secure for secure, _ in s.logins))

    def test_failures(self):
        self.fails(self.cred(self.server("tls", self.LOGIN)), "certificate is not trusted")
        self.fails(self.cred(self.server("starttls", self.LOGIN)), "certificate is not trusted")
        self.trust()
        s = self.server("tls", self.LOGIN)
        self.fails(self.cred(s, password="wrong"), "user name or password")
        self.fails(self.cred(s, username="", password=""), "needs a login")
        self.fails(self.cred(s, to=["refused@mail.test"]), "recipient")
        self.fails(self.cred(s, to=["ann@mail.test", "refused@mail.test"]), "some of the recipients")
        self.fails({**self.cred(s), "port": 1}, "could not be reached")
        plain = self.server("none", None)
        self.fails(self.cred(plain, security="tls"), "secure connection|closed the connection")
        self.fails(self.cred(plain, security="starttls", username="a", password=self.LOGIN[1]), "does not support")
        self.assertEqual(plain.logins, [])

    def test_wrong_password_waits_an_hour(self):
        self.trust()
        n = notify.Notifier(self.cred(self.server("tls", self.LOGIN), password="wrong"), notify.email)
        n.step({"now": 1, "problems": [{"id": "gps", "text": "x", "since": 1}]}, 0)
        self.assertEqual(n.retry, 3600)

    def test_settings_rules(self):
        good = {"host": "smtp.mail.test", "port": 465, "security": "tls", "username": "u", "password": "p",
                "from": "ntp@mail.test", "to": ["ann@mail.test"]}
        for bad in ({"host": "127.0.0.1"}, {"host": "a b"}, {"port": 0}, {"port": "465"}, {"port": True}, {"security": "ssl"},
                    {"username": ""}, {"password": ""}, {"security": "none"}, {"username": "u\nx"}, {"to": []}, {"to": "ann@mail.test"},
                    {"to": ["ann@mail.test"] * 6}, {"from": "ntp"}, {"from": "a@b"}, {"from": "a@10.0.0.1"}, {"extra": 1},
                    {"from": "x@mail.test\nBcc: y@mail.test"}, {"to": ["a@mail.test, b@mail.test"]}, {"from": "N <a@mail.test>"}):
            self.assertRaises(Invalid, self.a.set_email, {**good, **bad})
        self.assertEqual(self.calls, [])

    def test_saved_only_if_accepted(self):
        s = self.server()
        real = notify.SEND["email"]
        self.addCleanup(notify.SEND.__setitem__, "email", real)
        notify.SEND["email"] = lambda cred, *x: real({**cred, "host": "127.0.0.1"}, *x)  # the helper refuses loopback
        settings = {**self.cred(s), "host": "smtp.mail.test"}
        self.refused(lambda: self.a.set_email({**settings, "port": 1}), "could not be reached")
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith("email")], [])
        self.a.set_email(settings)
        self.assertIn("connected", s.mail[0])
        self.assertEqual(self.calls[-1], ["restart", "ntpdash-alert@email.service"])
        self.assertEqual(os.stat(self.a.path("email")).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(self.a.path("email-pending")))
        d = self.a.describe()["email"]
        self.assertTrue(d["connected"])
        self.assertNotIn("password", d["settings"])


if __name__ == "__main__":
    unittest.main()
