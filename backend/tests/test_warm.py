"""Warm workers (trace_capture.WarmPool): Python workers started ahead of time give the same answers as new ones, take
their input only from the request, are replaced after each run, and are never used when started under other settings."""
import concurrent.futures
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import sandbox  # noqa: E402
import trace_capture  # noqa: E402
from trace_capture import capture, count, keep_warm  # noqa: E402

PROGRAMS = {
    "list": ("a = [3, 1, 2]\na.sort()\nprint(a)\n", ""),
    "input": ("name = input()\nprint('hi', name)\n", "Ada\n"),
    "error": ("def f():\n    return 1 / 0\nf()\n", ""),
    "steps": ("for i in range(1000):\n    pass\n", ""),
    "syntax": ("def f(:\n", ""),
}


def pool():
    return trace_capture._pool("worker.py")


def wait_ready(size, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if len(pool().ready) >= size:
            return True
        time.sleep(0.02)
    return False


@unittest.skipUnless(os.name == "posix", "warm workers use process groups")
class Warm(unittest.TestCase):
    def tearDown(self):
        keep_warm(0)

    def answers(self):
        out = {}
        for name, (source, stdin) in PROGRAMS.items():
            out[name] = capture(source, stdin, 5, 200, as_json=True, pooled=True)
            out[name + " count"] = dict(count(source, stdin), ms=None)
        return out

    def test_same_answers_as_new_workers(self):
        cold = self.answers()
        keep_warm(1)
        self.assertTrue(wait_ready(1))
        self.assertEqual(self.answers(), cold)

    def test_a_worker_is_used_once_and_replaced(self):
        keep_warm(2)
        self.assertTrue(wait_ready(2))
        first = {entry[1].pid for entry in pool().ready}
        capture("x = 1\n", "", 5, 50)
        self.assertTrue(wait_ready(2))
        now = {entry[1].pid for entry in pool().ready}
        self.assertEqual(len(first & now), 1)              # one was used up; a new one took its place

    def test_waiting_workers_stay_alive(self):
        # The sandbox ends a worker when the thread that started it ends, so the pool starts them from a thread that
        # lives on. Started from short-lived threads, some died while waiting, or in the middle of a run.
        keep_warm(2)
        self.assertTrue(wait_ready(2))
        time.sleep(0.5)
        self.assertEqual([entry[1].poll() for entry in pool().ready], [None, None])

    def test_many_runs_at_once_all_finish(self):
        keep_warm(2)
        self.assertTrue(wait_ready(2))
        with concurrent.futures.ThreadPoolExecutor(8) as runs:
            statuses = list(runs.map(lambda i: capture(f"x = {i}\n", "", 5, 50)["status"], range(48)))
        self.assertEqual(statuses, ["ok"] * 48)

    def test_the_program_cannot_read_the_pipe(self):
        # Its input is the request's stdin; the pipe the "go" came through is replaced by /dev/null, as in a cold start.
        keep_warm(1)
        self.assertTrue(wait_ready(1))
        trace = capture("import os\nprint(os.read(0, 100))\n", "", 5, 50)
        self.assertEqual(trace["status"], "ok", trace)
        self.assertEqual(trace["events"][-1]["stdout"], "b''\n")

    def test_timeouts_and_limits_still_apply(self):
        keep_warm(1)
        self.assertTrue(wait_ready(1))
        started = time.monotonic()
        self.assertEqual(capture("x = sum(range(10 ** 10))\n", "", 0.3, 50)["status"], "timeout")
        self.assertLess(time.monotonic() - started, 2)
        self.assertTrue(wait_ready(1))
        self.assertEqual(capture("x = [0] * (10 ** 9)\n", "", 5, 50)["error"]["type"], "MemoryError")

    @unittest.skipUnless(sandbox.works(), "needs a working sandbox to switch it off")
    def test_a_worker_started_under_other_settings_is_not_used(self):
        before = os.environ.get("CODEVIZ_SANDBOX")
        os.environ["CODEVIZ_SANDBOX"] = "on"
        try:
            keep_warm(1)
            self.assertTrue(wait_ready(1))
            stale = pool().ready[0][1]
            os.environ["CODEVIZ_SANDBOX"] = "off"
            self.assertEqual(capture("x = 1\n", "", 5, 50)["status"], "ok")
            self.assertIsNotNone(stale.poll())              # thrown away, not used
        finally:
            if before is None:
                os.environ.pop("CODEVIZ_SANDBOX", None)
            else:
                os.environ["CODEVIZ_SANDBOX"] = before

    def test_stopping_ends_the_waiting_workers(self):
        keep_warm(2)
        self.assertTrue(wait_ready(2))
        waiting = list(pool().ready)
        keep_warm(0)
        for _, proc, folder, _ in waiting:
            self.assertIsNotNone(proc.poll())
            self.assertFalse(folder.exists())
        self.assertIsNone(pool().take())


if __name__ == "__main__":
    unittest.main()
