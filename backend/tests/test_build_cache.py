"""C++ build cache (cpp_trace.build): an identical program reuses its earlier build, and nothing else changes."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
SRC = "#include <cstdio>\nint main() {\n    int* p = new int(3);\n    delete p;\n    printf(\"%d\\n\", *p);\n    return 0;\n}\n"


def view(r):
    """What a recording shows, without timings and the cache flag."""
    return (r["status"], [(e["line"], e["frames"][-1]["locals"]) for e in r["events"]], sorted(d["kind"] for d in r.get("diagnostics", [])))


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class BuildCache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="codeviz-cache-test-")
        self.old = os.environ.get("CODEVIZ_BUILD_CACHE")
        os.environ["CODEVIZ_BUILD_CACHE"] = self.dir.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("CODEVIZ_BUILD_CACHE", None)
        else:
            os.environ["CODEVIZ_BUILD_CACHE"] = self.old
        self.dir.cleanup()

    def test_a_repeated_run_reuses_the_build_and_records_the_same(self):
        first, second = cpp_trace.capture_cpp(SRC), cpp_trace.capture_cpp(SRC)
        self.assertEqual((first["compile_cached"], second["compile_cached"]), (False, True))
        self.assertEqual(view(first), view(second))
        self.assertIn("asan-heap-use-after-free", view(second)[2])       # the memory check's build is reused too
        os.environ["CODEVIZ_BUILD_CACHE"] = "off"
        self.assertEqual(view(cpp_trace.capture_cpp(SRC)), view(first))  # and the same as without any cache

    def test_a_changed_program_is_built_again(self):
        cpp_trace.capture_cpp(SRC)
        other = cpp_trace.capture_cpp(SRC.replace("new int(3)", "new int(4)"))
        self.assertFalse(other["compile_cached"])
        # The new program ran: its block holds 4. (Not its output: it prints the int after delete, which is undefined.)
        held = [n["fields"]["value"]["value"] for e in other["events"] for n in e["heap"].values() if "fields" in n]
        self.assertEqual(held[:1], [4])

    def test_two_runs_of_one_new_program_at_once(self):
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: cpp_trace.capture_cpp(SRC), range(2))
        self.assertEqual(view(a), view(b))
        self.assertEqual(sorted([a["compile_cached"], b["compile_cached"]]), [False, True])   # one compiled, one waited and reused

    def test_counting_runs_keep_their_own_counters(self):
        fib = "int fib(int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }\nint main() { return fib(N) > 0 ? 0 : 1; }\n"
        runs = [cpp_trace.count_cpp(fib.replace("N", "10"), "", 5.0) for _ in range(3)]
        self.assertEqual([r["calls"] for r in runs], [177, 177, 177])     # counters never add up across runs of one build
        with ThreadPoolExecutor(2) as pool:
            together = list(pool.map(lambda _: cpp_trace.count_cpp(fib.replace("N", "12"), "", 5.0), range(2)))
        self.assertEqual([r["calls"] for r in together], [465, 465])

    def test_old_builds_are_removed_beyond_the_limit(self):
        old = cpp_trace.BUILD_CACHE_MAX
        cpp_trace.BUILD_CACHE_MAX = 2
        try:
            for k in range(4):
                cpp_trace.count_cpp("int main() { return %d; }\n" % k, "", 5.0)
            self.assertLessEqual(len([e for e in Path(self.dir.name).iterdir() if e.is_dir()]), 2)
        finally:
            cpp_trace.BUILD_CACHE_MAX = old

    def test_builds_unused_for_a_day_are_removed(self):
        # Each build folder holds a program's source; the privacy page says it is gone after a day without use.
        cache = Path(self.dir.name)
        stale, fresh = cache / "stale", cache / "fresh"
        for folder in (stale, fresh):
            folder.mkdir()
            (folder / cpp_trace.SOURCE_NAME).write_text("int main() {}\n")
        day_old = cpp_trace.time.time() - cpp_trace.BUILD_CACHE_HOURS * 3600 - 60
        os.utime(stale, (day_old, day_old))
        cpp_trace._last_sweep[0] = 0.0                  # as if no sweep had run for a minute
        self.assertEqual(cpp_trace.capture_cpp(SRC)["status"], "ok")
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.exists())


if __name__ == "__main__":
    unittest.main()
