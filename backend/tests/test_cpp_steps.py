"""Which steps a C++ recording contains must not depend on the g++ or gdb version.

Newer toolchains changed the steps without any test noticing (see CPP_LIMITS.md, "Compiler and debugger versions"):
g++ 13 and later lost the step back in the caller after a return, and library code with debug information
(libstdc++ headers, or glibc when libc6-dbg is installed) added a second step for one line.

The first two tests are worked out by hand from the program text. The last one compares every bundled C++ example
with its recording in frontend/public/examples/: only the steps (event kind, line, call depth) and the run status,
because addresses, heap layout and tool versions legitimately differ between machines. If it fails after a
deliberate tracer change, check the new steps by hand and re-record with `python3.12 make_examples.py --cpp`.

CI runs this file once per supported g++ (CODEVIZ_GPP picks the compiler). Needs g++ and gdb; skipped otherwise.
"""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

EXAMPLES = ROOT / "backend" / "cpp_examples"
RECORDINGS = ROOT / "frontend" / "public" / "examples"
HAVE_TOOLS = all(cpp_trace.find_tools())


def trace(name):
    return cpp_trace.capture_cpp((EXAMPLES / f"{name}.cpp").read_text(encoding="utf-8"), "", 5.0, 500)


def steps(result):
    return [(e["event"], e["line"], len(e["frames"])) for e in result["events"]]


@unittest.skipUnless(HAVE_TOOLS, "needs g++ and gdb on PATH")
class CppSteps(unittest.TestCase):
    def test_recursion_shows_the_caller_finishing_its_line(self):
        # 2: if (n <= 1) return 1;   3: return n * fact(n - 1);   4: }   6: int r = fact(4);   7: return ...;
        # After each inner call returns, the caller is shown on line 3 again (where it multiplies), then returns.
        result = trace("03_recursion")
        self.assertEqual(result["status"], "ok")
        down = [("call", 6, 1)] + [s for depth in (2, 3, 4) for s in (("call", 2, depth), ("line", 3, depth))] + [("call", 2, 5)]
        up = [("return", 4, 5)] + [s for depth in (4, 3, 2) for s in (("line", 3, depth), ("return", 4, depth))]
        self.assertEqual(steps(result), down + up + [("line", 7, 1), ("return", 8, 1)])

    def test_library_calls_do_not_repeat_a_line(self):
        # fopen, fputs, fclose and fgets run inside one step each, however much debug information the C library has.
        # Line 7 (char line[16];) has no code; line 9 is a loop on a single line and the file holds one line.
        lines = [e["line"] for e in trace("10_writes_a_file")["events"] if e["event"] == "line"]
        self.assertEqual(lines, [3, 4, 5, 6, 8, 9, 10, 11, 12])

    def test_examples_step_like_the_bundled_recordings(self):
        for path in sorted(EXAMPLES.glob("*.cpp")):
            with self.subTest(example=path.stem):
                recorded = json.loads((RECORDINGS / f"cpp_{path.stem}.trace.json").read_text(encoding="utf-8"))
                result = trace(path.stem)
                self.assertEqual(result["status"], recorded["status"])
                self.assertEqual(steps(result), steps(recorded))


if __name__ == "__main__":
    unittest.main()
