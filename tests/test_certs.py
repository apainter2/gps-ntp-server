"""Certificate handling, with real openssl and a stand-in for the unit that reloads nginx."""
import os
import subprocess
import sys
import tempfile
import unittest

os.environ["NTPDASH_SITE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site.example.conf")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "helper"))
from ntpdash_helper import certs  # noqa: E402
from ntpdash_helper.certs import Certs  # noqa: E402
from ntpdash_helper.chronyconf import ApplyError, read_text, run  # noqa: E402
from ntpdash_helper.validate import Invalid  # noqa: E402


@unittest.skipUnless(os.path.exists(certs.OPENSSL), "needs openssl")
class Certificates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.box.cleanup)
        cls.make("ca", "/CN=Test CA", ca=True)
        cls.make("good", "/CN=ntp", "DNS:ntp.example.com,IP:10.0.0.11", signer="ca")
        cls.make("wild", "/CN=wild", "DNS:*.example.com", signer="ca")
        cls.make("other", "/CN=other", "DNS:example.org", signer="ca")
        cls.make("old", "/CN=old", "DNS:ntp.example.com", signer="ca", dates=("20200101000000Z", "20210101000000Z"))
        cls.make("future", "/CN=future", "DNS:ntp.example.com", signer="ca", dates=("20900101000000Z", "20910101000000Z"))

    @classmethod
    def sh(cls, *args):
        subprocess.run([certs.OPENSSL, *args], cwd=cls.box.name, check=True, capture_output=True)

    @classmethod
    def make(cls, name, subject, names=None, signer=None, ca=False, dates=None):
        cls.sh("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", f"{name}.key")
        cls.sh("req", "-x509", "-new", "-key", f"{name}.key", "-subj", subject, "-out", f"{name}.crt",
               *(("-CA", f"{signer}.crt", "-CAkey", f"{signer}.key") if signer else ()),
               *(("-addext", f"subjectAltName={names}") if names else ()),
               "-addext", f"basicConstraints=critical,CA:{'TRUE' if ca else 'FALSE'}",
               *(("-not_before", dates[0], "-not_after", dates[1]) if dates else ("-days", "90")))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.commands, self.nginx = d.name, [], []
        for n in ("live", "state", "tmp"):
            os.mkdir(f"{d.name}/{n}")
        self.certs = Certs(self.run_, f"{d.name}/live", f"{d.name}/state", f"{d.name}/tmp")
        self.certs.first_time()

    def run_(self, argv, timeout=60):
        self.commands.append(argv)
        return (self.nginx.pop(0) if self.nginx else 0, "") if argv == certs.APPLY else run(argv, timeout)

    def text(self, name):
        return read_text(f"{self.box.name}/{name}")

    def live(self):
        return read_text(f"{self.dir}/live/cert.pem"), read_text(f"{self.dir}/live/key.pem")

    def test_self_signed(self):
        d = self.certs.describe()
        self.assertTrue(d["self_signed"])
        self.assertEqual((d["missing"], sorted(d["names"])), ([], sorted(certs.NAMES)))
        self.assertEqual(os.stat(f"{self.dir}/live/key.pem").st_mode & 0o777, 0o600)
        before = self.live()
        self.assertFalse(self.certs.first_time())
        self.assertEqual(self.live(), before)
        self.certs.self_sign()
        self.assertNotEqual(self.live(), before)

    def test_upload_puts_own_certificate_first(self):
        info = self.certs.install("junk\n" + self.text("ca.crt") + "junk\n" + self.text("good.crt"), self.text("good.key"))
        cert, key = self.live()
        d = self.certs.describe()
        self.assertEqual((d["fingerprint"], d["chain"], d["self_signed"]), (info["fingerprint"], 2, False))
        self.assertEqual(d["missing"], [])
        self.assertNotIn("junk", cert)
        self.assertEqual(key.split(), self.text("good.key").split())

    def test_wildcard_covers_one_level(self):
        self.certs.install(self.text("wild.crt"), self.text("wild.key"))
        self.assertEqual(self.certs.describe()["missing"], ["10.0.0.11"])
        self.assertFalse(certs.covers("a.b.example.com", ["*.example.com"]))

    def test_refused_uploads_change_nothing(self):
        before = self.live()
        self.sh("pkey", "-in", "good.key", "-aes256", "-passout", "pass:x", "-out", "locked.key")
        good, key = self.text("good.crt"), self.text("good.key")
        for cert, k, why in ((good, self.text("ca.key"), "belong together"), (good, self.text("locked.key"), "passphrase"),
                             (self.text("other.crt"), self.text("other.key"), "not for this server"),
                             (self.text("old.crt"), self.text("old.key"), "expired"), (self.text("future.crt"), self.text("future.key"), "not valid yet"),
                             (key, key, "contains a private key"), ("hello", key, "No certificate"), (good, "hello", "one private key"),
                             (good, key + key, "one private key"), (good, None, "Add the private key"), (5, key, "missing"), (good, 5, "missing"),
                             ("x" * 20001, key, "too large"), (good * 9, key, "at most"),
                             ("-----BEGIN CERTIFICATE-----\n!!\n-----END CERTIFICATE-----", key, "damaged"),
                             ("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----", key, "could not be read"),
                             (good, "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----", "could not be read")):
            with self.subTest(why), self.assertRaisesRegex(Invalid, why):
                self.certs.install(cert, k)
        self.assertEqual(self.live(), before)
        self.assertNotIn(certs.APPLY, self.commands)
        self.assertEqual(os.listdir(f"{self.dir}/tmp"), ["ntpdash-cert.lock"])

    def test_nginx_refusal_restores_the_old_pair(self):
        before = self.live()
        self.nginx = [1, 0]
        with self.assertRaisesRegex(ApplyError, "was restored"):
            self.certs.install(self.text("good.crt"), self.text("good.key"))
        self.nginx = [1, 1]
        with self.assertRaisesRegex(ApplyError, "over SSH"):
            self.certs.self_sign()
        self.assertEqual(self.live(), before)

    def test_request_then_upload_without_key(self):
        for kind in ("ec", "rsa"):
            with self.subTest(kind):
                self.certs.request(kind)
                d = self.certs.describe()
                self.assertNotIn("PRIVATE", repr(d))
                with open(f"{self.box.name}/r.csr", "w") as fh:
                    fh.write(d["csr"])
                self.sh("x509", "-req", "-in", "r.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-copy_extensions", "copy", "-days", "30", "-out", "r.crt")
                with self.assertRaisesRegex(Invalid, "last request"):
                    self.certs.install(self.text("good.crt"))
                self.nginx = [1, 0]
                self.assertRaises(ApplyError, self.certs.install, self.text("r.crt"))
                self.assertTrue(self.certs.describe()["csr"], "a failed install must keep the request")
                self.certs.install(self.text("r.crt"))
                d = self.certs.describe()
                self.assertEqual((d["missing"], d["csr"], d["self_signed"]), ([], None, False))
                self.assertFalse(os.path.exists(f"{self.dir}/state/request.key"))
        for bad in ("dsa", None, ["ec"], {}):
            self.assertRaises(Invalid, self.certs.request, bad)

    def test_keys_never_on_a_command_line(self):
        self.certs.install(self.text("good.crt"), self.text("good.key"))
        self.assertNotIn("PRIVATE", repr(self.commands))


if __name__ == "__main__":
    unittest.main()
