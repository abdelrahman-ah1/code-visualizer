"""Public mode (CODEVIZ_PUBLIC=1): host/origin rules, invite sign-up, sessions, rate limits, quotas, admin CLI.

    python -m pytest -q backend/tests/test_public.py
"""
import io
import json
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from backend import app as backend
    from backend import admin, auth
    from backend.db import Store
except ImportError as exc:
    raise unittest.SkipTest(f"backend dependencies not installed ({exc})")

ORIGIN = "https://codeviz.example.org"
SECRET = "s" * 48


class PublicCase(unittest.TestCase):
    """Runs the app as a public deployment on a fresh database."""

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="codeviz-db-")
        self.store = Store(Path(folder) / "test.db")
        patches = [mock.patch.object(backend, "PUBLIC", True), mock.patch.object(backend, "PUBLIC_ORIGIN", ORIGIN),
                   mock.patch.object(backend, "store", self.store), mock.patch.object(backend, "signer", auth.Signer(SECRET)),
                   mock.patch.object(backend.cache, "max_bytes", 0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for limiter in (backend.user_runs, backend.ip_runs, backend.invite_tries):
            limiter.clear()
        # base_url gives Host: codeviz.example.org; https so the Secure cookie is sent back.
        self.client = TestClient(backend.app, base_url=ORIGIN)

    def post(self, path, body, origin=ORIGIN, client=None):
        headers = {"content-type": "application/json"}
        if origin:
            headers["origin"] = origin
        return (client or self.client).post(path, content=json.dumps(body), headers=headers)

    def sign_up(self, client=None):
        _, code = self.store.create_invite(uses=5)
        r = self.post("/api/auth/invite", {"code": code}, client=client)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["user"]["id"]


class HostAndOrigin(PublicCase):
    def test_only_the_public_host_is_answered(self):
        other = TestClient(backend.app, base_url="https://evil.example.com")
        self.assertEqual(other.get("/api/examples").json()["error"]["code"], "bad_host")
        self.assertEqual(self.client.get("/api/examples").status_code, 200)

    def test_container_health_probes_on_localhost_still_work(self):
        local = TestClient(backend.app, base_url="http://127.0.0.1:8000")
        self.assertEqual(local.get("/api/health").status_code, 200)
        self.assertEqual(local.get("/api/examples").json()["error"]["code"], "bad_host")   # nothing else from there

    def test_post_needs_the_public_origin(self):
        self.sign_up()
        for origin in (None, "https://evil.example.com", "http://codeviz.example.org"):
            with self.subTest(origin=origin):
                r = self.post("/api/trace", {"source": "x = 1"}, origin=origin)
                self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "bad_origin"))

    def test_local_session_token_is_not_used(self):
        self.sign_up()
        self.assertEqual(self.post("/api/trace", {"source": "x = 1"}).status_code, 200)


class Invites(PublicCase):
    def test_signed_out_users_cannot_run_and_me_says_so(self):
        self.assertEqual(self.client.get("/api/auth/me").json()["error"]["code"], "signed_out")
        r = self.post("/api/trace", {"source": "x = 1"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "signed_out"))

    def test_a_valid_invite_signs_you_in_with_a_safe_cookie(self):
        _, code = self.store.create_invite(uses=1, label="class A")
        r = self.post("/api/auth/invite", {"code": code})
        self.assertEqual(r.status_code, 200)
        cookie = r.headers["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
            self.assertIn(flag.lower(), cookie.lower())
        self.assertEqual(self.client.get("/api/auth/me").json()["mode"], "invite")
        trace = self.post("/api/trace", {"source": "x = 1"})
        self.assertEqual((trace.status_code, trace.json()["status"]), (200, "ok"))

    def test_seats_run_out(self):
        _, code = self.store.create_invite(uses=1)
        self.assertEqual(self.post("/api/auth/invite", {"code": code}).status_code, 200)
        second = TestClient(backend.app, base_url=ORIGIN)
        r = self.post("/api/auth/invite", {"code": code}, client=second)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "bad_invite"))

    def test_wrong_expired_and_revoked_codes_are_refused(self):
        expired_id, expired = self.store.create_invite(uses=3, days=1)
        with self.store.connect() as con:
            con.execute("UPDATE invites SET expires_at = ? WHERE id = ?", (time.time() - 1, expired_id))
        revoked_id, revoked = self.store.create_invite(uses=3)
        self.store.revoke_invite(revoked_id)
        for code in ("not-a-code", expired, revoked):
            with self.subTest(code=code):
                self.assertEqual(self.post("/api/auth/invite", {"code": code}).json()["error"]["code"], "bad_invite")

    def test_guessing_codes_is_rate_limited(self):
        with mock.patch.object(backend, "invite_tries", auth.RateLimiter(3, 60)):
            codes = [self.post("/api/auth/invite", {"code": f"guess-{i}"}).status_code for i in range(4)]
        self.assertEqual(codes, [403, 403, 403, 429])

    def test_a_whole_class_can_sign_up_from_one_address(self):
        _, code = self.store.create_invite(uses=40)
        with mock.patch.object(backend, "invite_tries", auth.RateLimiter(3, 60)):
            codes = [self.post("/api/auth/invite", {"code": code}, client=TestClient(backend.app, base_url=ORIGIN)).status_code
                     for _ in range(30)]
        self.assertEqual(codes, [200] * 30)

    def test_logout_ends_the_session(self):
        self.sign_up()
        self.assertEqual(self.post("/api/auth/logout", {}).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_disabling_a_user_signs_them_out_at_once(self):
        uid = self.sign_up()
        self.store.set_disabled(uid)
        self.assertEqual(self.post("/api/trace", {"source": "x = 1"}).status_code, 401)

    def test_forged_or_expired_cookies_are_ignored(self):
        uid = self.sign_up()
        signer = auth.Signer(SECRET)
        for value in (signer.sign(uid)[:-2] + "00", auth.Signer("o" * 48).sign(uid),
                      signer.sign(uid, now=time.time() - auth.MAX_AGE - 10), "v1.1.2.3", ""):
            with self.subTest(value=value):
                fresh = TestClient(backend.app, base_url=ORIGIN, cookies={auth.COOKIE: value})
                self.assertEqual(fresh.get("/api/auth/me").status_code, 401)

    def test_local_mode_has_no_accounts(self):
        with mock.patch.object(backend, "PUBLIC", False):
            local = TestClient(backend.app, base_url="http://127.0.0.1:8000")
            self.assertEqual(local.get("/api/auth/me").json(), {"mode": "local"})
            r = local.post("/api/auth/invite", content=json.dumps({"code": "x"}), headers={"content-type": "application/json"})
            self.assertEqual(r.status_code, 404)


class Limits(PublicCase):
    def test_runs_per_minute_per_user(self):
        self.sign_up()
        with mock.patch.object(backend, "user_runs", auth.RateLimiter(2, 60)):
            codes = [self.post("/api/trace", {"source": f"x = {i}"}).status_code for i in range(3)]
            last = self.post("/api/trace", {"source": "x = 9"})
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(last.json()["error"]["code"], "rate_limited")
        self.assertIn("retry-after", last.headers)

    def test_runs_per_minute_per_address_across_users(self):
        with mock.patch.object(backend, "ip_runs", auth.RateLimiter(2, 60)):
            statuses = []
            for _ in range(3):
                c = TestClient(backend.app, base_url=ORIGIN)
                self.sign_up(client=c)
                statuses.append(self.post("/api/trace", {"source": "x = 1"}, client=c).status_code)
        self.assertEqual(statuses, [200, 200, 429])

    def test_daily_quota(self):
        uid = self.sign_up()
        for _ in range(3):
            self.store.record_run(uid, "python", "ok", 1.0)
        with mock.patch.object(backend, "RUNS_PER_DAY", 3):
            r = self.post("/api/trace", {"source": "x = 1"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "quota"))

    def test_runs_are_logged_without_source(self):
        uid = self.sign_up()
        self.post("/api/trace", {"source": "secret_value = 42\n"})
        with self.store.connect() as con:
            rows = [dict(r) for r in con.execute("SELECT * FROM runs")]
        self.assertEqual([(r["user_id"], r["language"], r["status"]) for r in rows], [(uid, "python", "ok")])
        self.assertNotIn("secret_value", json.dumps(rows))

    def test_forwarded_address_is_used_only_when_the_proxy_is_trusted(self):
        request = mock.Mock(headers={"x-forwarded-for": "1.1.1.1, 2.2.2.2"}, client=mock.Mock(host="10.0.0.1"))
        self.assertEqual(backend.client_address(request), "10.0.0.1")
        with mock.patch.object(backend, "TRUST_PROXY", True):
            self.assertEqual(backend.client_address(request), "2.2.2.2")   # the entry our own proxy added


class Startup(unittest.TestCase):
    def test_public_mode_needs_an_origin(self):
        with mock.patch.object(backend, "PUBLIC", True), mock.patch.object(backend, "PUBLIC_ORIGIN", ""):
            with self.assertRaises(RuntimeError):
                backend.self_check()

    def test_secret_key_must_be_strong(self):
        for weak in ("", "short"):
            with self.assertRaises(ValueError):
                auth.Signer(weak)


class Limiter(unittest.TestCase):
    def test_sliding_window(self):
        rl = auth.RateLimiter(2, 10)
        self.assertEqual([rl.hit("k", now=t) for t in (0, 1, 2)], [0, 0, 9])
        self.assertEqual(rl.hit("k", now=10.5), 0)   # the first event left the window


class AdminCli(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        code = admin.main(["--db", self.db, *args], out=out)
        return code, out.getvalue()

    def setUp(self):
        self.db = str(Path(tempfile.mkdtemp(prefix="codeviz-admin-")) / "a.db")

    def test_create_list_revoke_and_disable(self):
        code, text = self.run_cli("invite", "create", "--uses", "2", "--label", "CS101", "--days", "7")
        self.assertEqual(code, 0)
        invite_code = text.strip().splitlines()[-1]
        store = Store(self.db)
        uid = store.redeem(invite_code)
        self.assertIsNotNone(uid)
        self.assertIn("CS101", self.run_cli("invite", "list")[1])
        self.assertEqual(self.run_cli("invite", "revoke", "1")[0], 0)
        self.assertIsNone(store.redeem(invite_code))
        self.assertEqual(self.run_cli("invite", "revoke", "99")[0], 1)
        self.assertEqual(self.run_cli("user", "disable", str(uid))[0], 0)
        self.assertTrue(store.get_user(uid)["disabled"])
        self.assertIn("disabled", self.run_cli("user", "list")[1])


if __name__ == "__main__":
    unittest.main()
