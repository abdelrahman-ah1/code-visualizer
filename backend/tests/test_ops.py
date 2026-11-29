"""Operations: Prometheus metrics, optional error reporting, backups, run-log retention, admin audit and activity,
and the /api/about facts behind the privacy notice.

    python -m pytest -q backend/tests/test_ops.py
"""
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from backend import app as backend
    from backend import admin, errors, metrics
    from backend.db import Store
except ImportError as exc:
    raise unittest.SkipTest(f"backend dependencies not installed ({exc})")

LOCAL = TestClient(backend.app, base_url="http://127.0.0.1:8000")
JSON = {"content-type": "application/json"}


def scrape(client=LOCAL, **headers):
    return client.get("/api/metrics", headers=headers)


def sample(text, name, **labels):
    """The value of one metric line, or None."""
    want = name + ("{" + ",".join(f'{k}="{v}"' for k, v in labels.items()) + "}" if labels else "")
    for line in text.splitlines():
        if line.startswith(want + " "):
            return float(line.rsplit(" ", 1)[1])
    return None


class Metrics(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(backend.cache, "max_bytes", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_readable_from_the_server_itself(self):
        r = scrape()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/plain; version=0.0.4"))
        for name in ("codeviz_runs_in_progress", "codeviz_run_slots", "codeviz_queue_waiting", "codeviz_free_disk_bytes",
                     "codeviz_sandbox_active", "codeviz_start_time_seconds"):
            self.assertIsNotNone(sample(r.text, name), name)

    def test_hidden_from_browsers_and_other_hosts(self):
        self.assertEqual(scrape(origin="http://127.0.0.1:5173").status_code, 404)        # a page's fetch
        other = TestClient(backend.app, base_url="http://api:8000")
        self.assertEqual(scrape(other).status_code, 404)
        with mock.patch.object(backend, "PUBLIC", True), mock.patch.object(backend, "PUBLIC_ORIGIN", "https://c.example"):
            public = TestClient(backend.app, base_url="https://c.example")
            self.assertEqual(scrape(public).status_code, 404)

    def test_token_lets_a_scraper_in_from_anywhere(self):
        other = TestClient(backend.app, base_url="http://api:8000")
        with mock.patch.object(backend, "METRICS_TOKEN", "t0ken-for-prometheus"):
            self.assertEqual(scrape(other, authorization="Bearer t0ken-for-prometheus").status_code, 200)
            self.assertEqual(scrape(other, authorization="Bearer wrong").status_code, 404)
        with mock.patch.object(backend, "METRICS_TOKEN", ""):   # no token configured: the header opens nothing
            self.assertEqual(scrape(other, authorization="Bearer ").status_code, 404)

    def test_runs_and_refusals_are_counted(self):
        before = scrape().text
        LOCAL.post("/api/trace", content=json.dumps({"source": "x = 1 / 0\n"}), headers=JSON)
        with mock.patch.object(backend, "free_disk_bytes", return_value=0):
            LOCAL.post("/api/trace", content=json.dumps({"source": "x = 2\n"}), headers=JSON)
        after = scrape().text
        delta = lambda name, **kw: (sample(after, name, **kw) or 0) - (sample(before, name, **kw) or 0)  # noqa: E731
        self.assertEqual(delta("codeviz_runs_total", language="python", status="error", cache="miss"), 1)
        self.assertEqual(delta("codeviz_refused_total", reason="low_disk"), 1)
        self.assertEqual(delta("codeviz_run_duration_seconds_count", language="python"), 1)
        self.assertEqual(sample(after, "codeviz_run_duration_seconds_bucket", language="python", le="+Inf"),
                         sample(after, "codeviz_run_duration_seconds_count", language="python"))

    def test_unhandled_errors_are_counted(self):
        quiet = TestClient(backend.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
        before = metrics.errors.get(kind="internal_error")
        with mock.patch.object(backend, "cpp_status", side_effect=RuntimeError("x")), self.assertLogs("codeviz.backend", "ERROR"):
            quiet.get("/api/health")
        self.assertEqual(metrics.errors.get(kind="internal_error"), before + 1)

    def test_text_format_escaping_and_histogram_buckets(self):
        reg = metrics.Registry()
        c = reg.counter("t_total", "help", ("a",))
        c.inc(a='quote" back\\slash\nnewline')
        h = reg.histogram("t_seconds", "help", (1, 5))
        for v in (0.5, 3, 7):
            h.observe(v)
        reg.gauge("t_broken", "help", lambda: 1 / 0)   # must not break the scrape
        text = reg.render()
        self.assertIn('t_total{a="quote\\" back\\\\slash\\nnewline"} 1', text)
        self.assertIn('t_seconds_bucket{le="1"} 1', text)
        self.assertIn('t_seconds_bucket{le="5"} 2', text)
        self.assertIn('t_seconds_bucket{le="+Inf"} 3', text)
        self.assertIn("t_seconds_sum 10.5", text)
        self.assertIn("# TYPE t_broken gauge", text)


class FakeSentry(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        if self.headers.get("content-encoding") == "gzip":
            body = gzip.decompress(body)
        FakeSentry.received.append(body)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class ErrorReporting(unittest.TestCase):
    def test_off_without_a_dsn(self):
        with mock.patch.dict("os.environ", {"CODEVIZ_SENTRY_DSN": ""}):
            self.assertFalse(errors.init())
        errors.report(RuntimeError("ignored"))   # a no-op, never raises

    def test_reports_the_error_without_the_program_or_its_variables(self):
        server = HTTPServer(("127.0.0.1", 0), FakeSentry)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        FakeSentry.received.clear()
        dsn = f"http://publickey@127.0.0.1:{server.server_port}/1"
        with mock.patch.dict("os.environ", {"CODEVIZ_SENTRY_DSN": dsn}):
            self.assertTrue(errors.init(release="test"))
        self.addCleanup(lambda: setattr(errors, "_sdk", None))
        quiet = TestClient(backend.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
        secret = "user_program_secret = 777000777000777"
        with mock.patch.object(backend.cache, "max_bytes", 0), \
                mock.patch.object(backend, "capture", side_effect=RuntimeError("launcher broke")), \
                self.assertLogs("codeviz.backend", "ERROR"):
            r = quiet.post("/api/trace", content=json.dumps({"source": secret}), headers={**JSON, "x-request-id": "rep-1"})
        self.assertEqual(r.json()["error"]["code"], "tracer_failed")
        errors.flush()
        deadline = time.time() + 5
        while not FakeSentry.received and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(FakeSentry.received, "no report arrived")
        payload = b"".join(FakeSentry.received).decode("utf-8", "replace")
        self.assertIn("launcher broke", payload)
        self.assertIn("rep-1", payload)            # the request id, to match the server log
        self.assertNotIn("user_program_secret", payload)
        self.assertNotIn("777000777000777", payload)


class Backups(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="codeviz-ops-"))
        self.store = Store(self.folder / "live.db")

    def test_backup_is_a_checked_complete_copy_and_old_ones_rotate(self):
        _, code = self.store.create_invite(uses=2)
        uid = self.store.redeem(code)
        made = []
        for i in range(4):
            with mock.patch("time.strftime", return_value=f"codeviz-2026010{i}-000000.db"):
                made.append(self.store.backup(self.folder / "b", keep=2))
        left = sorted(p.name for p in (self.folder / "b").iterdir())
        self.assertEqual(left, ["codeviz-20260102-000000.db", "codeviz-20260103-000000.db"])
        copy = sqlite3.connect(made[-1])
        self.assertEqual(copy.execute("SELECT id FROM users").fetchall(), [(uid,)])
        self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_restore_brings_back_the_backed_up_state(self):
        _, kept = self.store.create_invite(label="before")
        backup = self.store.backup(self.folder / "b")
        self.store.create_invite(label="after")
        self.assertEqual(len(self.store.list_invites()), 2)
        out = io.StringIO()
        self.assertEqual(admin.main(["--db", str(self.folder / "live.db"), "restore", str(backup)], out=out), 1)   # needs --yes
        self.assertEqual(admin.main(["--db", str(self.folder / "live.db"), "restore", str(backup), "--yes"], out=out), 0)
        self.assertEqual([i["label"] for i in self.store.list_invites()], ["before"])
        self.assertIsNotNone(self.store.redeem(kept))
        self.assertEqual(self.store.actions()[0]["action"], "restore")

    def test_a_damaged_backup_is_refused_and_nothing_changes(self):
        self.store.create_invite(label="live")
        bad = self.folder / "bad.db"
        bad.write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
        with self.assertRaises(Exception):
            self.store.restore(bad)
        self.assertEqual([i["label"] for i in self.store.list_invites()], ["live"])

    def test_admin_backup_command_prunes_the_run_log(self):
        _, code = self.store.create_invite()
        uid = self.store.redeem(code)
        self.store.record_run(uid, "python", "ok", 5.0)
        with self.store.connect() as con:
            con.execute("UPDATE runs SET at = ?", (time.time() - 100 * 86400,))
        self.store.record_run(uid, "python", "ok", 5.0)
        out = io.StringIO()
        code_ = admin.main(["--db", str(self.folder / "live.db"), "backup", str(self.folder / "b"), "--prune-days", "90"], out=out)
        self.assertEqual(code_, 0)
        line = json.loads(out.getvalue())
        self.assertEqual((line["event"], line["run_log_pruned"]), ("backup", 1))
        self.assertTrue(Path(line["file"]).exists())
        self.assertEqual(self.store.runs_since(uid, 0), 1)


class AdminAudit(unittest.TestCase):
    def setUp(self):
        self.db = str(Path(tempfile.mkdtemp(prefix="codeviz-audit-")) / "a.db")

    def cli(self, *args):
        out = io.StringIO()
        return admin.main(["--db", self.db, "--as", "ana", *args], out=out), out.getvalue()

    def test_changes_are_audited_with_who_did_them(self):
        _, text = self.cli("invite", "create", "--uses", "3", "--label", "lab")
        uid = Store(self.db).redeem(text.strip().splitlines()[-1])
        self.cli("user", "disable", str(uid))
        self.cli("invite", "revoke", "1")
        self.cli("invite", "list")                       # reading is not audited
        actions = [(a["actor"], a["action"], a["target"]) for a in Store(self.db).actions()]
        self.assertEqual(actions, [("ana", "invite.revoke", "1"), ("ana", "user.disable", str(uid)), ("ana", "invite.create", "1")])
        self.assertIn("user.disable", self.cli("audit")[1])

    def test_deleting_a_user_removes_the_account_and_its_run_log(self):
        store = Store(self.db)
        _, code = store.create_invite(uses=2)
        gone, kept = store.redeem(code), store.redeem(code)
        for uid in (gone, kept):
            store.record_run(uid, "python", "ok", 1.0)
        self.assertEqual(self.cli("user", "delete", str(gone))[0], 0)
        self.assertIsNone(store.get_user(gone))
        self.assertEqual((store.runs_since(gone, 0), store.runs_since(kept, 0)), (0, 1))
        self.assertEqual(store.actions()[0]["action"], "user.delete")
        self.assertEqual(self.cli("user", "delete", str(gone))[0], 1)

    def test_activity_lists_the_busiest_users_with_their_timeouts(self):
        store = Store(self.db)
        _, code = store.create_invite(uses=2)
        a, b = store.redeem(code), store.redeem(code)
        for status in ("ok", "timeout", "timeout"):
            store.record_run(a, "python", status, 2000.0)
        store.record_run(b, "cpp", "ok", 100.0)
        rows = store.activity(0)
        self.assertEqual([(r["user_id"], r["runs"], r["timeouts"]) for r in rows], [(a, 3, 2), (b, 1, 0)])
        self.assertIn("timeouts", self.cli("activity", "--days", "1")[1])


class About(unittest.TestCase):
    def test_reports_this_servers_own_settings(self):
        with mock.patch.object(backend, "OPERATOR", "CS department"), mock.patch.object(backend, "CONTACT", "help@example.org"), \
                mock.patch.object(backend, "RUN_LOG_DAYS", 30):
            body = LOCAL.get("/api/about").json()
        self.assertEqual((body["operator"], body["contact"], body["run_log_days"]), ("CS department", "help@example.org", 30))
        self.assertIn("runs_per_day", body["limits"])

    def test_old_run_log_entries_are_removed_at_startup_retention(self):
        store = Store(Path(tempfile.mkdtemp(prefix="codeviz-ret-")) / "r.db")
        _, code = store.create_invite()
        uid = store.redeem(code)
        store.record_run(uid, "python", "ok", 1.0)
        self.assertEqual(store.prune_runs(time.time() + 1), 1)
        self.assertEqual(store.runs_since(uid, 0), 0)


if __name__ == "__main__":
    unittest.main()
