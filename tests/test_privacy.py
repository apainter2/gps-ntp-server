import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_privacy


def found(text, private=(), name="a.txt"):
    return [label for _, label in check_privacy.scan(name, text.encode(), [p.encode() for p in private])]


class Privacy(unittest.TestCase):
    def test_finds_secrets_and_addresses(self):
        for text, label in (("host 10.1." + "2.3.", "private address"), ("192.168." + "7.0/24", "private address"),
                            ("aa:bb:cc:" + "dd:ee:ff", "MAC address"), ("/home/" + "someone/x", "home directory"),
                            ("me@" + "mail.co.uk", "email address"), ("glpat-" + "a" * 20, "access token"),
                            ("-----BEGIN " + "PRIVATE KEY-----\n" + "A" * 64, "private key")):
            self.assertEqual(found(text), [label], text)

    def test_allows_examples(self):
        for text in ("10.0.0.11", "10.0.30.0/24", "10.0.0.0/8 172.16.0.0/12 192.168.0.0/16", "you@example.com", "/home/operator/x", "198.51.100.7", ":".join(["AB"] * 32)):
            self.assertEqual(found(text), [], text)

    def test_private_text_in_content_or_name(self):
        self.assertEqual(found("see NTP.House.test", ["house.test"]), ["private text"])
        self.assertEqual(found("", ["house.test"], "house.test.txt"), ["private text"])


if __name__ == "__main__":
    unittest.main()
