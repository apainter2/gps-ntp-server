import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EXAMPLE = os.path.join(ROOT, "site.example.conf")
os.environ["NTPDASH_SITE"] = EXAMPLE
sys.path.insert(0, os.path.join(ROOT, "helper"))
from ntpdash_helper import siteconf  # noqa: E402

GOOD = {"NAME": "ntp.example.com", "ADDRESS": "10.0.0.11", "LAN": "10.0.0.0/24", "NTP_ONLY": "10.0.20.0/24"}
TEMPLATES = ("deploy/ntpdash.nginx", "deploy/systemd/ntpdash-admin.service", "config/pi/etc/nftables.conf",
             "config/pi/etc/chrony/conf.d/ntpdash.conf")


def text(**change):
    return "\n".join(f"{k}={v}" for k, v in {**GOOD, **change}.items())


class SiteConf(unittest.TestCase):
    def test_example(self):
        site = siteconf.load(EXAMPLE)
        self.assertEqual((site["name"], site["address"], str(site["lan"])), ("ntp.example.com", "10.0.0.11", "10.0.0.0/24"))
        self.assertEqual(len(site["ntp_only"]), 2)

    def test_bad_values(self):
        for bad in ({"NAME": "ntp"}, {"NAME": "NTP.example.com"}, {"NAME": "a.example.com; evil"}, {"NAME": "10.0.0.11"},
                    {"NAME": "@LAN@.example.com"}, {"ADDRESS": "10.0.50.11"}, {"ADDRESS": "x"}, {"LAN": "10.0.0.1/24"},
                    {"LAN": "0.0.0.0/0"}, {"LAN": "8.8.8.0/24"}, {"NTP_ONLY": "10.0.0.0/25"},
                    {"NTP_ONLY": "10.0.20.0/24 10.0.20.0/24"}, {"NTP_ONLY": "10.0.20.0/24;"}):
            with self.subTest(bad), self.assertRaises(siteconf.SiteError):
                siteconf.parse(text(**bad))
        for bad in ("", "NAME=ntp.example.com", text() + "\nLAN=10.0.0.0/24", text() + "\nOTHER=1", text() + "\nnonsense"):
            with self.subTest(bad), self.assertRaises(siteconf.SiteError):
                siteconf.parse(bad)

    def test_missing_file(self):
        with self.assertRaisesRegex(SystemExit, "site.example.conf"):
            siteconf.load("/nonexistent")

    def test_every_template_is_filled_in(self):
        for name in TEMPLATES:
            out = subprocess.run([sys.executable, "-I", "-B", f"{ROOT}/deploy/render.py", EXAMPLE, f"{ROOT}/{name}"],
                                 capture_output=True, text=True, check=True).stdout
            self.assertIsNone(re.search(r"@[A-Z_]+@", out), name)
            self.assertIn("10.0.0.", out, name)

    def test_rules_with_and_without_other_networks(self):
        self.assertIn("ip saddr { 10.0.20.0/24 } udp dport 123 accept", siteconf.render("@NTP_ONLY_RULE@", siteconf.parse(text())))
        alone = siteconf.parse(text(NTP_ONLY=""))
        self.assertTrue(siteconf.render("@NTP_ONLY_RULE@", alone).startswith("#"))
        self.assertEqual(siteconf.render("@ALLOW@", alone), "allow 10.0.0.0/24")

    def test_unknown_placeholder(self):
        with self.assertRaises(siteconf.SiteError):
            siteconf.render("@NOPE@", siteconf.parse(text()))


if __name__ == "__main__":
    unittest.main()
