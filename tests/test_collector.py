import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))
import collector  # noqa: E402

ADDR = ["#,*,PPS,0,4,377,9,0,0,0", "^,-,192.0.2.1,2,6,377,9,0,0,0", "^,-,192.0.2.2,1,6,377,9,0,0,0"]
NAME = ["#,*,PPS,0,4,377,9,0,0,0", "^,-,pool.test,2,6,377,9,0,0,0", "^,-,pool.test,1,6,377,9,0,0,0"]
TRACK = "C0000201,192.0.2.1,2,0,0,0,0,0,0,0,0,0,64,Normal"
CLIENTS = ["10.0.0.3,1,0,127,127,15,0,0,127,4294967295", "10.0.0.4,9,0,6,127,15,0,0,127,4294967295"]


class Names(unittest.TestCase):
    def setUp(self):
        self.named = NAME
        real = collector.chronyc
        self.addCleanup(setattr, collector, "chronyc", real)

        def fake(cmd, names="-n"):
            rows = {"sources": self.named if names == "-N" else ADDR, "tracking": [TRACK], "clients": CLIENTS}
            return [r.split(",") for r in rows.get(cmd, [])]
        collector.chronyc = fake

    def test_cpu_percent(self):
        collector.cpu_last = None
        self.assertIsNone(collector.cpu_percent("cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1"))
        self.assertEqual(collector.cpu_percent("cpu  150 0 150 850 150 0 0 0 0 0"), 33.3)
        self.assertIsNone(collector.cpu_percent("cpu  150 0 150 850 150 0 0 0 0 0"))  # no time has passed
        self.assertIsNone(collector.cpu_percent(""))

    def test_names_and_addresses(self):
        s = collector.chrony_state()
        self.assertEqual([(x["name"], x["address"]) for x in s["sources"]],
                         [("PPS", "PPS"), ("pool.test", "192.0.2.1"), ("pool.test", "192.0.2.2")])
        self.assertEqual(s["tracking"]["ref_name"], "pool.test")

    def test_falls_back_to_addresses_when_lists_differ(self):
        self.named = NAME[:2]
        self.assertEqual(collector.chrony_state()["sources"][1]["name"], "192.0.2.1")

    def test_unknown_interval(self):
        self.assertEqual({c["addr"]: c["interval"] for c in collector.chrony_state()["clients"]["list"]},
                         {"10.0.0.3": None, "10.0.0.4": 6})


if __name__ == "__main__":
    unittest.main()
