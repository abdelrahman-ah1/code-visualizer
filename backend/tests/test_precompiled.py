"""Precompiled <bits/stdc++.h> (cpp_trace.precompiled_stdcxx): made once per compiler and kind of build, used only by
programs that include it, and a program records exactly the same with it as without it."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
SRC = ("#include <bits/stdc++.h>\nusing namespace std;\nint main() {\n    vector<int> v = {3, 1};\n    v.push_back(2);\n"
       "    sort(v.begin(), v.end());\n    int* p = new int(5);\n    delete p;\n    return *p;\n}\n")


def view(r):
    return (r["status"], [(e["line"], e["frames"][-1]["locals"]) for e in r["events"]], sorted(d["kind"] for d in r.get("diagnostics", [])))


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class Precompiled(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(prefix="codeviz-pch-test-")
        cls.old = os.environ.get("CODEVIZ_BUILD_CACHE")
        os.environ["CODEVIZ_BUILD_CACHE"] = cls.dir.name
        cpp_trace.warm_precompiled_headers()

    @classmethod
    def tearDownClass(cls):
        if cls.old is None:
            os.environ.pop("CODEVIZ_BUILD_CACHE", None)
        else:
            os.environ["CODEVIZ_BUILD_CACHE"] = cls.old
        cls.dir.cleanup()

    def test_one_per_kind_of_build(self):
        made = sorted(Path(self.dir.name).glob("pch-*/stdc++.h.gch"))
        self.assertEqual(len(made), len(cpp_trace.BUILD_FLAGS))

    def test_used_by_a_program_that_includes_it_and_records_the_same(self):
        started = time.perf_counter()
        with_pch = cpp_trace.capture_cpp(SRC)
        fast = time.perf_counter() - started
        self.assertTrue(with_pch["compile_precompiled"])
        os.environ["CODEVIZ_BUILD_CACHE"] = "off"                 # no cache folder: no precompiled header
        try:
            started = time.perf_counter()
            without = cpp_trace.capture_cpp(SRC)
            slow = time.perf_counter() - started
        finally:
            os.environ["CODEVIZ_BUILD_CACHE"] = self.dir.name
        self.assertFalse(without["compile_precompiled"])
        self.assertEqual(view(with_pch), view(without))
        self.assertIn("asan-heap-use-after-free", view(with_pch)[2])
        self.assertLess(fast, slow)

    def test_counting_works_with_it(self):
        fib = "#include <bits/stdc++.h>\nint fib(int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }\nint main() { return fib(10) > 0 ? 0 : 1; }\n"
        self.assertEqual(cpp_trace.count_cpp(fib, "", 5.0)["calls"], 177)

    def test_a_program_without_it_is_compiled_as_before(self):
        r = cpp_trace.capture_cpp("#include <vector>\nint main() {\n    std::vector<int> v = {1};\n    return 0;\n}\n")
        self.assertEqual(r["status"], "ok")
        # without <bits/stdc++.h> nothing else is pulled in: a missing include is still an error
        r = cpp_trace.capture_cpp("int main() {\n    std::vector<int> v = {1};\n    return 0;\n}\n")
        self.assertEqual(r["status"], "error")


if __name__ == "__main__":
    unittest.main()
