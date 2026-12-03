"""The repeat-run cache's own rules (backend/run_cache.py): which programs it skips, how it reads a run's status, and
how it stays within its memory. The cache working inside a real public server is tested in test_public.py."""
import asyncio
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.run_cache import RunCache, pack, status_of, unstable  # noqa: E402


class Unstable(unittest.TestCase):
    def test_python_programs_that_read_the_clock_or_random_numbers(self):
        for source in ["import random\nprint(random.random())\n", "from random import shuffle\n", "import os, time\n",
                       "  from datetime import date\n", "import secrets", "import uuid\n", "from os import urandom\n",
                       "m = __import__('random')\n", "import importlib\n", "exec('import random')\n", "eval(s)\n"]:
            self.assertTrue(unstable("python", source), source)

    def test_ordinary_python_programs(self):
        for source in ["x = 1\n", "from collections import deque\n", "import math, heapq\n",
                       "# O(n) time, O(1) space\ndef f(time):\n    return time\n", "s = 'import random'\n",
                       "import random_walk_helpers\n", "times = [1, 2]\n", "def evaluate(x):\n    return x\n"]:
            self.assertFalse(unstable("python", source), source)

    def test_cpp_programs_that_read_the_clock_or_random_numbers(self):
        for source in ["int main() { srand(time(0)); return rand(); }", "#include <random>\n", "#include < chrono >\n",
                       "std::mt19937 gen(42);", "std::random_device rd;", "auto t = std::chrono::steady_clock::now();",
                       "#include <ctime>\n", "long t = time (NULL);", "clock_t c = clock();"]:
            self.assertTrue(unstable("cpp", source), source)

    def test_ordinary_cpp_programs(self):
        for source in ["#include <bits/stdc++.h>\nint main() { int time_limit = 3; return time_limit; }",
                       "// O(n log n) time\nint main() {}", "#include <vector>\nint randomize = 0;"]:
            self.assertFalse(unstable("cpp", source), source)

    def test_an_unknown_language_is_never_cached(self):
        self.assertTrue(unstable("rust", "fn main() {}"))


class StatusOf(unittest.TestCase):
    def test_reads_the_run_status_not_a_value_in_the_program(self):
        trace = {"schema_version": "codeviz.trace/1.0", "source": 'print({"status":"ok"})',
                 "events": [{"stdout": '"status":"ok"', "frames": [{"locals": {"status": "fine"}}]}],
                 "status": "error", "complete": True, "error": {"type": "ValueError"}}
        self.assertEqual(status_of(json.dumps(trace, separators=(",", ":"))), "error")

    def test_no_status(self):
        self.assertIsNone(status_of('{"events":[]}'))


class Memory(unittest.TestCase):
    def test_least_recently_used_answers_go_first(self):
        cache = RunCache(800)
        for name in "abc":
            cache.put(name, b"x" * 100)
        cache.get("a")                                  # a is now the most recently used
        for name in "defghij":
            cache.put(name, b"x" * 100)
        self.assertLessEqual(cache.size, 800)
        self.assertIsNotNone(cache.get("a"))
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.status()["entries"], 8)

    def test_one_huge_answer_is_not_kept(self):
        cache = RunCache(800)
        cache.put("small", b"x" * 100)
        cache.put("huge", b"x" * 101)                   # above an eighth of the cache
        self.assertEqual((cache.get("small") is not None, cache.get("huge")), (True, None))

    def test_off(self):
        self.assertFalse(RunCache(0).on)

    def test_answers_expire_after_a_day(self):
        # The privacy page says a recording stays in memory for at most a day.
        now = [1000.0]
        cache = RunCache(10_000, max_age=24 * 3600, clock=lambda: now[0])
        cache.put("used", b"x" * 100)
        cache.put("idle", b"y" * 100)
        now[0] += 23 * 3600
        self.assertIsNotNone(cache.get("used"))          # using an answer does not make it live longer
        now[0] += 3600
        self.assertIsNone(cache.get("used"))
        self.assertEqual((cache.status()["entries"], cache.size), (0, 0))   # and the idle one was swept with it
        cache.put("used", b"x" * 100)                    # the next run of it is kept again
        self.assertIsNotNone(cache.get("used"))

    def test_answers_are_kept_compressed(self):
        text = json.dumps({"events": [{"line": i % 5, "locals": {"i": i % 5}} for i in range(2000)]})
        self.assertLess(len(pack(text)), len(text) / 20)


class Waiting(unittest.TestCase):
    def test_identical_runs_wait_for_the_first(self):
        async def scenario():
            cache, order = RunCache(10_000), []

            async def request(name):
                while True:
                    if cache.get("k") is not None:
                        order.append(name + " hit")
                        return
                    done = await cache.lead_or_wait("k")
                    if done is not None:
                        break
                order.append(name + " runs")
                await asyncio.sleep(0.05)
                cache.put("k", b"answer")
                cache.finish("k", done)

            await asyncio.gather(*(request(n) for n in ("first", "second", "third")))
            return order, cache.status()

        order, status = asyncio.run(scenario())
        self.assertEqual(order, ["first runs", "second hit", "third hit"])
        self.assertEqual((status["misses"], status["waits"], status["hits"]), (1, 2, 2))

    def test_after_an_answer_that_is_not_kept_the_next_one_runs(self):
        async def scenario():
            cache, order = RunCache(10_000), []

            async def request(name, keep):
                while True:
                    if cache.get("k") is not None:
                        order.append(name + " hit")
                        return
                    done = await cache.lead_or_wait("k")
                    if done is not None:
                        break
                order.append(name + " runs")
                await asyncio.sleep(0.05)
                if keep:
                    cache.put("k", b"answer")
                cache.finish("k", done)

            await asyncio.gather(request("first", False), request("second", True))
            return order

        self.assertEqual(asyncio.run(scenario()), ["first runs", "second runs"])


if __name__ == "__main__":
    unittest.main()
