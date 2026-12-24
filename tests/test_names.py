import os
import socket
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))
import names  # noqa: E402


class Cache(unittest.TestCase):
    def setUp(self):
        self.now, self.asked = 0, []

        def resolve(addr):
            self.asked.append(addr)
            return None if addr.endswith(".9") else "host-" + addr.rsplit(".", 1)[1]
        self.n = names.Names(resolve, lambda: self.now)

    def test_unknown_until_looked_up(self):
        self.assertIsNone(self.n.get("192.0.2.1"))
        self.assertIsNone(self.n.get("192.0.2.1"))
        self.assertEqual(self.n.queue.qsize(), 1)  # asked once only
        self.n.resolve_next()
        self.assertEqual(self.n.get("192.0.2.1"), "host-1")

    def test_no_name_is_remembered(self):
        self.n.get("192.0.2.9")
        self.n.resolve_next()
        self.assertIsNone(self.n.get("192.0.2.9"))
        self.assertTrue(self.n.queue.empty())

    def test_asked_again_after_an_hour_and_old_name_kept_meanwhile(self):
        self.n.get("192.0.2.1")
        self.n.resolve_next()
        self.now = names.KEEP
        self.assertEqual(self.n.get("192.0.2.1"), "host-1")
        self.assertEqual(self.n.queue.qsize(), 1)

    def test_cache_is_bounded(self):
        for i in range(names.LIMIT + 5):
            self.n.get(f"198.51.{i // 250}.{i % 250}")
            self.n.resolve_next()
        self.assertEqual(len(self.n.cache), names.LIMIT)


class Lookup(unittest.TestCase):
    def check(self, result):
        with mock.patch.object(names.socket, "getnameinfo", side_effect=[result]):
            return names.lookup("192.0.2.1")

    def test_plain_name(self):
        self.assertEqual(self.check(("piaware.home.example.com", "0")), "piaware.home.example.com")

    def test_no_name(self):
        self.assertIsNone(self.check(socket.gaierror("no name")))

    def test_odd_names_are_refused(self):
        for bad in ("<b>x</b>", "a b", "-x", "x" * 300):
            self.assertIsNone(self.check((bad, "0")))


if __name__ == "__main__":
    unittest.main()
