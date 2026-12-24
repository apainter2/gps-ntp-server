import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "orbits"))
import fetch  # noqa: E402

with open(os.path.join(HERE, "orbits_sample.json")) as fh:
    ROWS = json.load(fh)["ISS"]["sats"]


class Fetch(unittest.TestCase):
    def update(self, saved, get, now=100_000):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return fetch.update(saved, now, get)

    def test_recent_copy_is_not_downloaded_again(self):
        saved = {g: {"fetched": 99_000, "sats": ROWS} for g in fetch.GROUPS}
        self.assertEqual(self.update(saved, lambda q: self.fail("downloaded"))[0], saved)

    def test_failure_keeps_old_copy(self):
        saved = {"GPS": {"fetched": 1, "sats": ROWS}}

        def get(query):
            if "gps" in query:
                raise OSError("blocked")
            return ROWS
        data, failed = self.update(saved, get)
        self.assertEqual((data["GPS"], failed), (saved["GPS"], ["GPS"]))
        self.assertEqual(data["ISS"]["fetched"], 100_000)

    def test_only_orbit_fields_are_kept(self):
        self.assertEqual(fetch.clean([{**ROWS[0], "X": "<script>"}, {"OBJECT_NAME": "x"}, "y"]), ROWS)


if __name__ == "__main__":
    unittest.main()
