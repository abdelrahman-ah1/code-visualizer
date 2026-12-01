"""Recording from a chosen line (start_line), for Python and C++, and through POST /api/trace.

The main check: a recording that starts at line L is the end of the full recording, from the first step at L on. Every
step after the first is identical (same line, frames, values and output). The first step is a `line` step even where
the full recording had a `call`, since its frames were already running when recording began.
"""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from trace_capture import capture  # noqa: E402
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS

PY = """def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

items = [1, 2]
total = fib(3)
items.append(total)
print(items)
"""
CPP = """#include <cstdio>
int fib(int n) {
    if (n < 2) return n;
    return fib(n - 1) + fib(n - 2);
}
int main() {
    int* p = new int(5);
    int f = fib(3);
    printf("%d %d\\n", *p, f);
    delete p;
    return 0;
}
"""


def view(event):
    """What a step shows, without the fields that are only bookkeeping (step numbers)."""
    return (event["line"], [(fr.get("function"), fr["line"], fr["locals"]) for fr in event["frames"]],
            event.get("stdout"), event.get("heap"))


class Shared:
    def tail_check(self, full, part, line):
        first = next(i for i, e in enumerate(full) if e["line"] == line and e["event"] in ("line", "call"))
        self.assertEqual(part[0]["event"], "line")
        self.assertEqual(len(part), len(full) - first)
        self.assertEqual([view(e) for e in part], [view(e) for e in full[first:]])
        self.assertEqual([e["event"] for e in part[1:]], [e["event"] for e in full[first + 1:]])


class PythonStartLine(unittest.TestCase, Shared):
    def test_the_recording_is_the_end_of_the_full_one(self):
        full = capture(PY)
        for line in (3, 4, 7, 8):
            with self.subTest(line=line):
                part = capture(PY, start_line=line)
                self.assertEqual((part["status"], part["start_line"]), ("ok", line))
                self.tail_check(full["events"], part["events"], line)

    def test_steps_before_the_line_use_no_budget(self):
        src = "total = 0\nfor i in range(100000):\n    total += i\nitems = [total]\nprint(items)\n"
        self.assertEqual(capture(src)["status"], "trace_limit")
        part = capture(src, start_line=4)
        self.assertEqual((part["status"], [e["line"] for e in part["events"]]), ("ok", [4, 5, 5]))
        self.assertEqual(part["events"][0]["frames"][-1]["locals"]["total"]["value"], 4999950000)

    def test_a_line_that_never_runs(self):
        r = capture("x = 1\nif x > 5:\n    x = 2\nprint(x)\n", start_line=3)
        self.assertEqual((r["status"], r["events"]), ("ok", []))
        self.assertEqual(r["diagnostics"][0]["kind"], "start-line-not-reached")
        self.assertEqual(r["stdout"], "1\n")

    def test_pooled_answer_carries_the_start_line(self):
        r = json.loads(capture(PY, start_line=8, as_json=True, pooled=True))
        self.assertEqual((r["status"], r["start_line"], [e["line"] for e in r["events"]]), ("ok", 8, [8, 9, 9]))

    def test_bounds(self):
        with self.assertRaises(ValueError):
            capture(PY, start_line=0)


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class CppStartLine(unittest.TestCase, Shared):
    def test_the_recording_is_the_end_of_the_full_one(self):
        full = cpp_trace.capture_cpp(CPP)
        for line in (3, 4, 8, 9):
            with self.subTest(line=line):
                part = cpp_trace.capture_cpp(CPP, start_line=line)
                self.assertEqual((part["status"], part["start_line"]), ("ok", line))
                self.tail_check(full["events"], part["events"], line)

    def test_steps_before_the_line_run_at_full_speed(self):
        src = ("#include <cstdio>\nint main() {\n    long t = 0;\n    for (int i = 0; i < 1000000; i++) {\n        t += i;\n"
               "    }\n    printf(\"%ld\\n\", t);\n    return 0;\n}\n")
        r = cpp_trace.capture_cpp(src, start_line=7)
        self.assertEqual((r["status"], [e["line"] for e in r["events"]]), ("ok", [7, 8, 9]))
        self.assertEqual(r["events"][0]["frames"][-1]["locals"]["t"]["value"], 499999500000)

    def test_a_line_that_never_runs(self):
        src = "int main() {\n    int x = 1;\n    if (x > 5) {\n        x = 2;\n    }\n    return 0;\n}\n"
        r = cpp_trace.capture_cpp(src, start_line=4)
        self.assertEqual((r["status"], r["events"]), ("ok", []))
        self.assertIn("start-line-not-reached", [d["kind"] for d in r["diagnostics"]])

    def test_a_crash_before_the_line(self):
        src = "int main() {\n    int* p = nullptr;\n    int x = *p;\n    return x;\n}\n"
        r = cpp_trace.capture_cpp(src, start_line=4)
        self.assertEqual((r["status"], r["error"]["type"], r["events"]), ("error", "SIGSEGV", []))
        self.assertIn("start-line-not-reached", [d["kind"] for d in r["diagnostics"]])


try:
    from fastapi.testclient import TestClient
    from backend import app as backend
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "backend dependencies not installed")
class StartLineApi(unittest.TestCase):
    def post(self, body):
        client = TestClient(backend.app, base_url="http://127.0.0.1:8000")
        return client.post("/api/trace", content=json.dumps(body), headers={"content-type": "application/json"})

    def test_python(self):
        r = self.post({"source": PY, "start_line": 8, "pooled": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()["start_line"], r.json()["events"][0]["line"]), (8, 8))

    @unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
    def test_cpp(self):
        r = self.post({"source": CPP, "language": "cpp", "start_line": 9})
        self.assertEqual((r.status_code, r.json()["start_line"], r.json()["events"][0]["line"]), (200, 9, 9))

    def test_bounds(self):
        self.assertEqual(self.post({"source": PY, "start_line": 0}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
