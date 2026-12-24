"""Let's Encrypt: settings, issuing, renewal and clean-up. Real openssl, with a test authority instead of lego."""
import json
import os
import sys
import time
import types
import unittest

HERE = os.path.dirname(__file__)
os.environ["NTPDASH_SITE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site.example.conf")
sys.path[:0] = [HERE, os.path.join(HERE, "..", "helper"), os.path.join(HERE, "..", "acme")]
import issue  # noqa: E402
import test_certs  # noqa: E402
from ntpdash_helper import acme, ops  # noqa: E402
from ntpdash_helper.chronyconf import ApplyError  # noqa: E402
from ntpdash_helper.validate import Invalid  # noqa: E402

SECRET = "s3cret/Token+with=signs0123456789abcdef"
GOOD = {"provider": "cloudflare", "fields": {"CF_DNS_API_TOKEN": SECRET}}


class Settings(unittest.TestCase):
    def test_every_provider_is_usable(self):
        self.assertGreater(len(acme.PROVIDERS), 240)
        for code, p in acme.PROVIDERS.items():
            with self.subTest(code):
                self.assertTrue(p["fields"] and p["name"] and p["url"].startswith("https://go-acme.github.io/"))
                for f in p["fields"]:
                    self.assertRegex(f["name"], r"^[A-Z][A-Z0-9_]+$")
                    self.assertNotRegex(f["name"], r"^(LEGO|LD|HTTPS?_PROXY|PATH$|HOME$|SSL_)")
                    self.assertIn(f["kind"], ("secret", "text", "file"))
        self.assertFalse({"exec", "manual"} & set(acme.PROVIDERS))
        self.assertEqual(acme.PROVIDERS["cloudflare"]["fields"][0]["name"], "CF_DNS_API_TOKEN")

    def test_accepted(self):
        got = acme.clean_settings({**GOOD, "fields": {"CF_DNS_API_TOKEN": f" {SECRET}\n", "CF_API_EMAIL": " "}})
        self.assertEqual(got["fields"], {"CF_DNS_API_TOKEN": SECRET})
        got = acme.clean_settings({"provider": "transip", "fields": {"TRANSIP_PRIVATE_KEY_PATH": "a\r\nb\n"}})
        self.assertEqual(got["fields"]["TRANSIP_PRIVATE_KEY_PATH"], "a\nb\n")

    def test_refused(self):
        for change, why in (({"provider": "exec"}, "Choose"), ({"provider": ["x"]}, "Choose"), ({"fields": {}}, "Fill in"), ({"fields": {"CF_DNS_API_TOKEN": " "}}, "Fill in"), ({"fields": []}, "belong"),
                            ({"fields": {"LEGO_CA_CERTIFICATES": "x"}}, "belong"), ({"fields": {"AWS_REGION": "x"}}, "belong"),
                            ({"fields": {"CF_DNS_API_TOKEN": "a\nb"}}, "characters"), ({"fields": {"CF_DNS_API_TOKEN": 5}}, "not valid"),
                            ({"fields": {"CF_DNS_API_TOKEN": "x" * 2001}}, "too long"), ({"fields": {"CF_DNS_API_TOKEN": "a" * 37}}, "Global")):
            with self.subTest(change), self.assertRaisesRegex(Invalid, why):
                acme.clean_settings({**GOOD, **change})
        self.assertRaises(Invalid, acme.clean_settings, {**GOOD, "extra": 1})


class Issuing(test_certs.Certificates):
    """Runs the certificate tests again with the shared lock, then the Let's Encrypt ones."""
    def setUp(self):
        super().setUp()
        os.mkdir(f"{self.dir}/out")
        self.units, self.active, self.reply, self.days, self.job = [], "inactive", None, "90", None
        self.acme = acme.Acme(self.certs, f"{self.dir}/state", f"{self.dir}/out", self.systemctl)

    def systemctl(self, argv, timeout=60):
        self.units.append(argv[1:])
        if argv[1] == "show":
            return 0, f"ActiveState={self.active}\n"
        if argv[-1] == acme.ISSUE:  # what the unprivileged unit does
            with open(f"{self.dir}/state/acme-job.json") as fh:
                self.job = json.load(fh)
            self.assertEqual(os.stat(fh.name).st_mode & 0o777, 0o600)
            with open(f"{self.dir}/out/result.json", "w") as fh:
                json.dump({"time": time.time(), **(self.reply or {"ok": True, "chain": self.sign(self.job["csr"])})}, fh)
        return 0, ""

    def sign(self, csr):
        with open(f"{self.box.name}/a.csr", "w") as fh:
            fh.write(csr)
        self.sh("x509", "-req", "-in", "a.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-copy_extensions", "copy", "-days", self.days, "-out", "a.crt")
        return self.text("a.crt") + self.text("ca.crt")

    def files(self):
        return sorted(f for f in os.listdir(f"{self.dir}/state") if f.startswith("acme"))

    def status(self):
        return self.acme.describe(self.certs.describe())

    def test_issue_and_renew(self):
        self.acme.start(GOOD)
        self.assertEqual(self.units[-1], ["start", "--no-block", acme.RENEW])
        self.assertEqual((self.status()["on"], self.status()["running"]), (False, True))
        self.acme.work()
        self.assertFalse(self.status()["running"])
        d, s = self.certs.describe(), self.status()
        self.assertEqual((d["names"], d["chain"], d["missing"]), (["ntp.example.com"], 2, ["10.0.0.11"]))
        self.assertEqual((s["on"], s["provider"], s["last"]["error"]), (True, "Cloudflare", None))
        self.assertAlmostEqual(s["renews"], d["until"] - 30 * 86400, delta=5)
        self.assertNotIn("PRIVATE", repr(self.job))
        self.assertNotIn(SECRET, repr(s))
        self.assertEqual(self.files(), ["acme-last.json", "acme.json"])
        self.assertIn("ASN1 OID: prime256v1", self.certs._ssl("pkey", "-in", f"{self.dir}/live/key.pem", "-text", "-noout"))
        # not due yet, then due
        self.assertIsNone(self.acme.work())
        old = self.live()
        self.acme.clock = lambda: time.time() + 61 * 86400
        self.assertTrue(self.acme.due())
        self.acme.clock = time.time
        self.acme.due = lambda: True
        self.assertTrue(self.acme.work())
        self.assertNotEqual(self.live()[1], old[1], "each renewal makes a new key")
        self.assertTrue(self.status()["on"])

    def test_failed_first_request_keeps_nothing(self):
        before = self.live()
        self.reply = {"ok": False, "message": "No.", "detail": "provider said no"}
        self.acme.start(GOOD)
        self.assertRaisesRegex(ApplyError, "No.", self.acme.work)
        self.assertEqual((self.live(), self.files()), (before, ["acme-last.json"]))
        self.assertEqual((self.status()["last"]["error"], self.status()["last"]["detail"]), ("No.", "provider said no"))

    def test_failed_renewal_keeps_trying(self):
        self.acme.start(GOOD)
        self.acme.work()
        before = self.live()
        self.acme.due = lambda: True
        for reply in ({"ok": False, "message": "No."}, {"ok": True, "chain": self.text("good.crt")}, {"ok": True}, {"ok": True, "chain": 5}, {"time": 1, "ok": True}):
            self.reply = reply
            with self.subTest(reply), self.assertRaises((ApplyError, Invalid)):
                self.acme.work()
        self.assertEqual(self.live(), before)
        self.assertIn("acme.json", self.files())
        self.assertTrue(self.status()["on"] and self.status()["last"]["error"])

    def test_another_certificate_is_never_replaced(self):
        self.acme.start(GOOD)
        self.acme.work()
        self.certs.self_sign()  # over SSH, for example
        self.acme.clock = lambda: time.time() + 820 * 86400
        self.assertFalse(self.acme.due() or self.status()["on"])
        self.acme.off()
        self.assertEqual(self.files(), [])

    def test_through_the_helper(self):
        o = ops.Ops(None, None, None, None, certs=self.certs, acme=self.acme)
        self.assertRaisesRegex(Invalid, "Agree", o.cert_acme_start, {"settings": GOOD, "agree": False}, {})
        detail = {}
        self.assertNotIn(SECRET, repr(o.cert_acme_start({"settings": GOOD, "agree": True}, detail)))
        self.assertEqual(detail, {"provider": "cloudflare"})
        self.acme.work()
        self.assertTrue(o.cert_get({}, {})["acme"]["on"])
        self.assertIn("route53", o.cert_providers({}, {})["providers"])
        o.cert_self_sign({}, {})
        self.assertEqual(self.files(), [], "another certificate turns renewal off")

    def test_one_at_a_time(self):
        self.active = "activating"
        self.assertRaisesRegex(ApplyError, "being requested", self.acme.start, GOOD)
        self.assertEqual(self.files(), [])

    def test_result_that_is_not_a_file(self):
        os.symlink("/etc/passwd", f"{self.dir}/out/result.json")
        self.assertEqual(self.acme._result(), {})


class Lego(unittest.TestCase):
    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(setattr, issue, "OUT", issue.OUT)
        issue.OUT = d.name
        self.job = {"provider": "transip", "csr": "CSR", "wait": "TRANSIP_PROPAGATION_TIMEOUT", "files": ["TRANSIP_PRIVATE_KEY_PATH"],
                    "fields": {"TRANSIP_ACCOUNT_NAME": "operator", "TRANSIP_PRIVATE_KEY_PATH": "line-one-secret\nline-two-secret\n"}}

    def test_command_and_environment(self):
        def run(argv, env, **kw):
            self.argv, self.env = argv, env
            with open(env["TRANSIP_PRIVATE_KEY_PATH"]) as fh:
                self.assertIn("line-two", fh.read())
            os.makedirs(f"{issue.OUT}/lego/certificates")
            for n in ("x.crt", "x.issuer.crt"):
                with open(f"{issue.OUT}/lego/certificates/{n}", "w") as fh:
                    fh.write(n)
            return types.SimpleNamespace(returncode=0, stdout="")
        self.assertEqual(issue.issue(self.job, run), {"ok": True, "chain": "x.crt"})
        self.assertNotIn("secret", repr(self.argv))
        self.assertTrue(self.argv[self.argv.index("--dns.resolvers") + 1].startswith("127.0.0.1:"))
        self.assertEqual(self.env["TRANSIP_PROPAGATION_TIMEOUT"], "300")
        self.assertFalse(set(self.env) - set(self.job["fields"]) - {"PATH", "HOME", "LC_ALL", self.job["wait"]})

    def test_dns_goes_by_https(self):
        import socket
        asked = []

        def ask(url, query):
            asked.append(url)
            if "1.1.1.1" in url and len(asked) == 1:
                raise OSError("down")
            return query[:2] + b"answer"
        old = issue.ask, issue.TXT_HOLD
        self.addCleanup(lambda: (setattr(issue, "ask", old[0]), setattr(issue, "TXT_HOLD", old[1])))
        issue.ask = ask

        def query(kind):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(5)
                s.sendto(b"ID\1\0\0\1\0\0\0\0\0\0\1a\1b\0\0" + bytes([kind]) + b"\0\1", dns.server_address)
                return s.recv(512)
        with issue.Resolver() as dns:
            self.assertEqual(dns.server_address[0], "127.0.0.1")
            self.assertEqual(query(6), b"IDanswer")  # the second resolver answers when the first is down
            self.assertEqual(len(asked), 2)
            early = query(16)
            self.assertEqual((early[:2], early[3] & 15), (b"ID", 2))
            self.assertEqual(len(asked), 2)  # nobody was asked for the TXT record too early
            issue.TXT_HOLD = 0
            query(16), query(16)
            self.assertNotEqual(asked[2], asked[3])

    def test_messages_hide_credentials(self):
        import base64
        import urllib.parse
        self.job["fields"] = {"X": SECRET}
        said = '{"level":"INFO","msg":"hello"}\n{"level":"ERROR","msg":"Error","error":"error presenting token: ' + " ".join(
            (SECRET, urllib.parse.quote(SECRET, safe=""), base64.b64encode(SECRET.encode()).decode(), "Basic abc", "auth=" + base64.b64encode(b"user:" + SECRET.encode()).decode())) + '"}\n'
        self.job["files"] = []
        out, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            r = issue.issue(self.job, lambda *a, **k: types.SimpleNamespace(returncode=1, stdout=said))
        finally:
            sys.stderr.close()
            sys.stderr = out
        self.assertIn("did not accept", r["message"])
        self.assertEqual(r["detail"], "error presenting token: [hidden] [hidden] [hidden] Basic [hidden] [hidden]")

    def test_reasons(self):
        for said, want in (("urn:ietf:params:acme:error:rateLimited", "too many"), ("some credentials information are missing: X", "missing"),
                           ("propagation: time limit exceeded: last error: x", "in time"), ("dial tcp: lookup x: no such host", "reached"),
                           ("urn:ietf:params:acme:error:caa", "CAA"), ("cloudflare: failed to find zone a.b.: zone could not be found", "did not find the domain"), ("strange", "not issued")):
            self.assertIn(want, issue.explain(said)[0])
        nested = {"level": "ERROR", "msg": "Error", "error": "obtain certificate: resolver: one or more domains had a problem: [a.b: dns01: error presenting token (a.b): x: [status code 403] 9109: Invalid access token]"}
        self.assertEqual(issue.explain(json.dumps(nested))[1], "error presenting token (a.b): x: [status code 403] 9109: Invalid access token")


if __name__ == "__main__":
    unittest.main()
