import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collector"))
import collector  # noqa: E402
from history import History  # noqa: E402

T0 = 1_800_000_000 // 900 * 900  # start of a bucket in every range


def point(t, off=0.0, used=10, clients=1):
    return {"t": t, "off": off, "freq": 1.0, "used": used, "seen": 20, "clients": clients}


class Ranges(unittest.TestCase):
    def test_bucket_average_and_extremes(self):
        h = History()
        for i, off in enumerate([1.0, -3.0, 5.0]):
            h.add(point(T0 + i * 10, off, clients=i))
        h.add(point(T0 + 120))
        first = h.series("day")[0]
        self.assertEqual((first["t"], first["off"], first["off_min"], first["off_max"], first["clients"]),
                         (T0 + 60, 1.0, -3.0, 5.0, 2))

    def test_unfinished_bucket_is_shown(self):
        h = History()
        h.add(point(T0, 2.0))
        self.assertEqual([p["off"] for p in h.series("week")], [2.0])

    def test_unknown_values_stay_unknown(self):
        h = History()
        h.add(point(T0, used=None))
        self.assertIsNone(h.series("day")[0]["used"])

    def test_old_points_are_dropped(self):
        h = History()
        h.add(point(T0))
        h.add(point(T0 + 8 * 86400))
        h.add(point(T0 + 8 * 86400 + 900))
        self.assertEqual(len(h.recent), 2)
        self.assertGreater(h.series("week")[0]["t"], T0 + 7 * 86400)

    def test_clock_put_back(self):
        h = History()
        h.add(point(T0 + 50))
        h.add(point(T0 + 10))
        self.assertEqual([p["t"] for p in h.recent], [T0 + 10])


class Saving(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "history.json.gz")

    def test_survives_a_restart(self):
        h = History(self.path)
        for i in range(30):
            h.add(point(T0 + i * 10))
        h.save(0)
        again = History(self.path)
        self.assertEqual(again.recent, h.recent)
        self.assertEqual(again.series("day"), h.series("day"))

    def test_damaged_file_starts_empty(self):
        with open(self.path, "wb") as fh:
            fh.write(b"not gzip")
        self.assertEqual(History(self.path).recent, [])

    def test_saves_only_every_15_minutes(self):
        h = History(self.path)
        h.saved = 0
        h.save_if_due(899)
        self.assertFalse(os.path.exists(self.path))
        h.save_if_due(900)
        self.assertTrue(os.path.exists(self.path))


class Points(unittest.TestCase):
    STATE = {"now": T0 + 0.4, "chrony": {}, "gps": {"connected": True, "sats_used": 0, "sats_seen": 0}}

    def test_no_false_zero_before_the_sky_is_known(self):
        p = collector.history_point(self.STATE, have_sky=False)
        self.assertEqual((p["used"], p["seen"]), (None, None))

    def test_real_zero_is_kept(self):
        p = collector.history_point(self.STATE, have_sky=True)
        self.assertEqual((p["used"], p["seen"]), (0, 0))

    def test_server_figures(self):
        state = {**self.STATE, "system": {"temp_c": 61.0, "mem_avail_mb": 750, "mem_total_mb": 1000}}
        p = collector.history_point(state, True, [2.0, 4.0])
        self.assertEqual((p["temp"], p["cpu"], p["mem"]), (61.0, 3.0, 25.0))
        p = collector.history_point(self.STATE, True)
        self.assertEqual((p["temp"], p["cpu"], p["mem"]), (None, None, None))

    def test_buckets_that_mix_old_and_new_points(self):
        h = History()
        h.add(point(T0))  # saved before the server's figures were recorded
        h.add({**point(T0 + 10), "temp": 60.0, "cpu": 2.0, "mem": 20.0})
        h.add({**point(T0 + 20), "temp": 62.0, "cpu": 9.0, "mem": 22.0})
        p = h.series("day")[0]
        self.assertEqual((p["temp"], p["mem"], p["cpu_min"], p["cpu_max"]), (61.0, 21.0, 2.0, 9.0))


if __name__ == "__main__":
    unittest.main()
