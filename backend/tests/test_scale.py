"""Scaled-out mode: API -> Redis job queue -> runners, shared cache and rate limits, heartbeats, readiness, metrics.

Starts a real redis-server on a free port (skipped when it is not installed) and runs runners in this process.
    python -m pytest -q backend/tests/test_scale.py
"""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    from fastapi.testclient import TestClient
    from backend import app as backend
    from backend import auth, runner as runner_mod
    from backend.shared import Shared, SharedRateLimiter
except ImportError as exc:
    raise unittest.SkipTest(f"backend dependencies not installed ({exc})")

REDIS = shutil.which("redis-server")
JSON = {"content-type": "application/json"}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def setUpModule():
    global redis_proc, URL
    if not REDIS:
        raise unittest.SkipTest("redis-server is not installed")
    port = free_port()
    redis_proc = subprocess.Popen([REDIS, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no",
                                   "--maxmemory-policy", "volatile-lru"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  cwd=tempfile.mkdtemp(prefix="codeviz-redis-"))
    URL = f"redis://127.0.0.1:{port}/0"
    deadline = time.time() + 10
    while not Shared(URL).ping():
        if time.time() > deadline:
            raise RuntimeError("redis-server did not start")
        time.sleep(0.05)


def tearDownModule():
    redis_proc.terminate()
    redis_proc.wait(5)


class ScaledOut(unittest.TestCase):
    """The API module switched to scaled-out mode against the test Redis."""

    def setUp(self):
        self.shared = Shared(URL)
        self.shared.r.flushdb()
        cache = backend.SharedTraceCache(self.shared, max_bytes=1, max_entry_bytes=8 * 1024 * 1024, ttl_seconds=60)
        patches = [mock.patch.object(backend, "shared", self.shared), mock.patch.object(backend, "cache", cache),
                   mock.patch.object(backend, "QUEUE_WAIT", 1.5), mock.patch.object(backend, "_runner_view", {"at": 0.0, "value": []})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(backend.app, base_url="http://127.0.0.1:8000")
        self.runners = []

    def start_runner(self, concurrency=2, **kwargs):
        r = runner_mod.Runner(URL, concurrency=concurrency, **kwargs).start()
        self.runners.append(r)
        self.addCleanup(r.stop, 10)
        deadline = time.time() + 5
        while r.id not in {x["id"] for x in self.shared.runners()} and time.time() < deadline:
            time.sleep(0.05)
        backend._runner_view["at"] = 0.0
        return r

    def post(self, body, **headers):
        return self.client.post("/api/trace", content=json.dumps(body), headers={**JSON, **headers})


class Queue(ScaledOut):
    def test_python_and_cpp_runs_go_through_a_runner(self):
        r = self.start_runner()
        py = self.post({"source": "a = [3, 1, 2]\na.sort()\nprint(a)\n"})
        self.assertEqual(py.status_code, 200, py.text)
        self.assertEqual((py.json()["status"], py.json()["stdout"]), ("ok", "[1, 2, 3]\n"))
        self.assertIn("capture;dur=", py.headers["server-timing"])
        if all(backend.find_tools()):
            cpp = self.post({"language": "cpp", "source": "#include <cstdio>\nint main() {\n  printf(\"%d\\n\", 6 * 7);\n}\n"})
            self.assertEqual((cpp.status_code, cpp.json()["status"], cpp.json()["stdout"]), (200, "ok", "42\n"))
        self.assertEqual(self.shared.queue_length(), 0)
        self.assertEqual(r.busy, 0)

    def test_errors_in_the_program_are_recordings_not_failures(self):
        self.start_runner()
        r = self.post({"source": "x = 1 / 0\n"})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["error"]["type"]), (200, "error", "ZeroDivisionError"))

    def test_no_runner_means_busy_quickly_and_the_job_is_withdrawn(self):
        started = time.time()
        r = self.post({"source": "x = 1\n"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "busy"))
        self.assertLess(time.time() - started, 4)
        self.assertEqual(self.shared.queue_length(), 0, "the job must not wait for a runner that arrives later")

    def test_full_queue_answers_busy_at_once(self):
        with mock.patch.object(backend, "MAX_QUEUE", 0):
            started = time.time()
            r = self.post({"source": "x = 1\n"})
        self.assertEqual(r.json()["error"]["code"], "busy")
        self.assertLess(time.time() - started, 1)

    def test_more_requests_than_slots_wait_their_turn(self):
        self.start_runner(concurrency=1)
        results = []
        with mock.patch.object(backend, "QUEUE_WAIT", 20):
            threads = [threading.Thread(target=lambda i=i: results.append(self.post({"source": f"x = {i}\n"}).status_code))
                       for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual(sorted(results), [200, 200, 200, 200])

    def test_two_runners_share_the_work(self):
        a, b = self.start_runner(concurrency=1), self.start_runner(concurrency=1)
        seen, lock = [], threading.Lock()
        real = backend.jobs.run_job

        def slow(job, *args):
            time.sleep(0.4)
            return real(job, *args)

        with mock.patch.object(runner_mod.jobs, "run_job", slow), mock.patch.object(backend, "QUEUE_WAIT", 10), \
                self.assertLogs("codeviz.backend", "INFO") as logged:
            def one(i):
                r = self.post({"source": f"y = {i}\n"})
                with lock:
                    seen.append(r.status_code)
            threads = [threading.Thread(target=one, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(seen, [200] * 4)
        runs = [json.loads(m.split(":", 2)[2]) for m in logged.output if '"event": "run"' in m]
        self.assertEqual({r["runner"] for r in runs}, {a.id, b.id}, "both runners should have recorded programs")

    def test_a_runner_drops_jobs_whose_caller_gave_up(self):
        self.shared.r.lpush("codeviz:jobs", json.dumps({"id": "old", "request_id": "r", "job": {}, "start_by": time.time() - 1}))
        self.assertIsNone(self.shared.next_job(timeout=1))
        self.assertEqual(json.loads(self.shared.r.lpop("codeviz:reply:old")), {"ok": False, "code": "busy"})

    def test_runner_failure_is_a_500_with_no_details(self):
        self.start_runner(capture=mock.Mock(side_effect=RuntimeError("secret detail")))
        with self.assertLogs("codeviz.runner", "ERROR"), self.assertLogs("codeviz.backend", "ERROR"):
            r = self.post({"source": "x = 1\n"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (500, "tracer_failed"))
        self.assertNotIn("secret detail", r.text)

    def test_a_runner_that_never_answers_is_a_504(self):
        def stuck(*a, **k):
            time.sleep(5)
            raise RuntimeError("too late")
        self.start_runner(capture=stuck)
        with mock.patch.object(backend.jobs, "wait_seconds", return_value=1), self.assertLogs("codeviz.backend", "ERROR"):
            r = self.post({"source": "x = 1\n"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (504, "runner_lost"))

    def test_a_runner_that_disappears_is_noticed_long_before_the_time_budget(self):
        r = self.start_runner(capture=lambda *a, **k: time.sleep(30))
        def vanish():   # the machine goes away: no more heartbeats, the key expires
            time.sleep(1)
            r.stopping.set()
            self.shared.leave(r.id)
        threading.Thread(target=vanish, daemon=True).start()
        started = time.time()
        with mock.patch.object(backend.jobs, "wait_seconds", return_value=60), self.assertLogs("codeviz.backend", "ERROR"):
            resp = self.post({"source": "x = 1\n"})
        self.assertEqual(resp.json()["error"]["code"], "runner_lost")
        self.assertLess(time.time() - started, 10)

    def test_a_runner_low_on_disk_leaves_jobs_alone(self):
        with mock.patch.object(runner_mod, "free_disk_bytes", return_value=0):
            self.start_runner()
            r = self.post({"source": "x = 1\n"})
        self.assertEqual(r.json()["error"]["code"], "busy")

    def test_stopping_a_runner_removes_its_heartbeat(self):
        r = self.start_runner()
        self.assertIn(r.id, {x["id"] for x in self.shared.runners()})
        r.stop(10)
        self.assertNotIn(r.id, {x["id"] for x in self.shared.runners()})


class SharedState(ScaledOut):
    def test_cache_is_shared_through_redis(self):
        self.start_runner()
        first = self.post({"source": "b = [1, 2]\n"})
        self.assertEqual(first.headers["x-codeviz-cache"], "miss")
        self.assertTrue(list(self.shared.r.scan_iter(match="codeviz:cache:*")))
        # Another API process (same Redis) answers from the cache, even with no runner left.
        for r in self.runners:
            r.stop(10)
        second = self.post({"source": "b = [1, 2]\n"})
        self.assertEqual((second.headers["x-codeviz-cache"], second.content), ("hit", first.content))

    def test_rate_limits_are_shared_between_api_processes(self):
        a = SharedRateLimiter(self.shared, "test", 2, 60)
        b = SharedRateLimiter(Shared(URL), "test", 2, 60)   # a second process's limiter
        self.assertEqual([a.hit("user-1"), b.hit("user-1")], [0, 0])
        self.assertGreater(a.hit("user-1"), 0)
        self.assertEqual(b.hit("user-2"), 0)
        a.clear()
        self.assertEqual(b.hit("user-1"), 0)

    def test_looking_does_not_count(self):
        for limiter in (auth.RateLimiter(2, 60), SharedRateLimiter(self.shared, "peek", 2, 60)):
            self.assertEqual([limiter.blocked("k") for _ in range(5)], [0] * 5)
            limiter.hit("k"), limiter.hit("k")
            self.assertGreater(limiter.blocked("k"), 0)

    def test_shared_limiter_matches_the_in_memory_one(self):
        local, remote = auth.RateLimiter(3, 60), SharedRateLimiter(self.shared, "same", 3, 60)
        self.assertEqual([local.hit("k") == 0 for _ in range(4)], [remote.hit("k") == 0 for _ in range(4)])


class Visibility(ScaledOut):
    def test_ready_needs_redis_and_a_sandboxed_runner(self):
        not_ready = self.client.get("/api/ready")
        self.assertEqual(not_ready.status_code, 503)
        self.assertFalse(not_ready.json()["checks"]["runners"])
        self.start_runner(concurrency=3)
        backend._runner_view["at"] = 0.0
        ok = self.client.get("/api/ready").json()
        self.assertTrue(ok["checks"]["redis"] and ok["checks"]["runners"])
        self.assertEqual((ok["runners"], ok["slots"]), (1, 3))

    def test_metrics_and_health_describe_the_runners(self):
        self.start_runner(concurrency=2)
        self.start_runner(concurrency=3)
        backend._runner_view["at"] = 0.0
        text = self.client.get("/api/metrics").text
        self.assertIn("codeviz_runners 2", text)
        self.assertIn("codeviz_run_slots 5", text)
        self.assertIn("codeviz_queue_waiting 0", text)
        box = self.client.get("/api/health").json()["sandbox"]
        self.assertEqual((box["mode"], box["runners"]), ("runners", 2))

    def test_public_api_does_not_need_its_own_sandbox_when_runners_record(self):
        with mock.patch.object(backend, "PUBLIC", True), mock.patch.object(backend, "PUBLIC_ORIGIN", "https://c.example"), \
                mock.patch.object(backend.sandbox, "available", return_value=False):
            backend.self_check()   # does not raise: runners enforce the sandbox
        with mock.patch.dict(os.environ, {"CODEVIZ_PUBLIC": "1"}), mock.patch.object(runner_mod, "PUBLIC", True), \
                mock.patch.object(runner_mod.sandbox, "available", return_value=False), \
                mock.patch.dict(os.environ, {"CODEVIZ_REDIS_URL": URL, "CODEVIZ_SANDBOX": "auto"}):
            with self.assertRaises(SystemExit):
                runner_mod.main()


if __name__ == "__main__":
    unittest.main()
