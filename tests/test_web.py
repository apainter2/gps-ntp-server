"""Needs Flask (python3-flask on the Pi, or a venv)."""
import os
import sys
import unittest

try:
    import flask  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Flask not installed")

os.environ["NTPDASH_ORIGINS"] = "https://ntp.test https://10.0.0.11"
os.environ["NTPDASH_HELPER"] = "/nonexistent"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import app as web  # noqa: E402

GOOD = {"Origin": "https://ntp.test"}
REAL_ASK = web.ask


class Web(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.answer = {"ok": True, "data": {}}
        web.ask = lambda m: self.asked.append(m) or self.answer
        self.c = web.app.test_client()

    def test_other_origins_and_types_never_reach_the_helper(self):
        for h in ({}, {"Origin": "null"}, {"Origin": "https://evil.test"}, {"Origin": "http://ntp.test"}):
            self.assertEqual(self.c.post("/admin/api/op/config.get", json={}, headers=h).status_code, 403)
        for kw in ({"data": "{}"}, {"data": "a=1", "content_type": "application/x-www-form-urlencoded"}, {"json": []},
                   {"data": "{", "content_type": "application/json"}):
            self.assertEqual(self.c.post("/admin/api/op/config.get", headers=GOOD, **kw).status_code, 400)
        self.assertEqual(self.asked, [])

    def test_login_cookie(self):
        self.answer = {"ok": True, "data": {"token": "SECRET", "csrf": "c", "user": "a"}}
        r = self.c.post("/admin/api/login", json={"user": "a", "password": "p"}, headers=GOOD)
        self.assertNotIn(b"SECRET", r.data)
        cookie = r.headers["Set-Cookie"]
        for part in ("__Host-ntpdash=SECRET", "Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(part, cookie)
        self.assertNotIn("Domain", cookie)
        self.assertNotIn("Max-Age", cookie)
        self.answer = {"ok": True, "data": {"token": "SECRET", "csrf": "c", "user": "a", "max_age": 60}}
        r2 = self.c.post("/admin/api/login", json={"user": "a", "password": "p", "remember": True}, headers=GOOD)
        self.assertIn("Max-Age=60", r2.headers["Set-Cookie"])
        self.assertNotIn(b"max_age", r2.data)
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_failed_login_sets_no_cookie(self):
        self.answer = {"ok": False, "code": "denied", "message": "no"}
        r = self.c.post("/admin/api/login", json={"user": "a", "password": "p"}, headers=GOOD)
        self.assertEqual((r.status_code, r.headers.get("Set-Cookie")), (401, None))

    def test_operation_passes_only_known_fields(self):
        self.c.post("/admin/api/op/config.get", json={"args": {}, "op": "x", "token": "y", "addr": "z"}, headers=GOOD)
        self.assertEqual(set(self.asked[0]), {"token", "csrf", "addr", "background", "op", "args"})
        self.assertEqual((self.asked[0]["op"], self.asked[0]["token"]), ("config.get", None))
        self.assertEqual(self.c.post("/admin/api/op/login", json={}, headers=GOOD).status_code, 400)

    def test_helper_down_and_wrong_routes(self):
        web.ask = REAL_ASK
        self.assertEqual(self.c.get("/admin/api/session").status_code, 503)
        self.assertEqual(self.c.get("/admin/api/op/system.reboot").status_code, 405)
        self.assertEqual(self.c.post("/admin/api/login", data=b" " * 40000, content_type="application/json",
                                     headers=GOOD).status_code, 413)
