"""What every run pays before the program's first line: the Python workers run from a compiled form and import only
modules built into the interpreter, the C++ recorder is compiled once by gdb's own Python, and the backend does not
rebuild a big recording's plain form just to compare sizes. Each test checks behaviour, not timing."""
import json
import marshal
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402
import trace_capture  # noqa: E402
from trace_capture import capture, count  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
HEAVY_MODULES = {"re", "json", "ast", "enum", "functools", "pathlib", "collections", "types", "typing"}


class PythonWorkers(unittest.TestCase):
    def test_the_program_starts_without_heavy_modules_loaded(self):
        # Importing these took about 10 ms of every run. A program that needs one imports it itself, as usual.
        probe = f"import sys\nloaded = [m for m in {sorted(HEAVY_MODULES)!r} if m in sys.modules]\nprint(loaded)\n"
        trace = capture(probe, "", 5, 50)
        self.assertEqual(trace["status"], "ok", trace)
        self.assertEqual(trace["events"][-1]["stdout"], "[]\n")

    def test_the_program_sees_the_same_interpreter_state_as_before(self):
        # Run from the compiled form through a stub: the script's own name in sys.argv, the program's own module name,
        # the standard library still importable, exit() still a builtin.
        source = ("import sys, json, collections\n"
                  "print(sys.argv[0].endswith('worker.py'), __name__, json.dumps(collections.Counter('aab')))\n"
                  "exit(4)\n")
        trace = capture(source, "", 5, 50)
        self.assertEqual(trace["events"][-1]["stdout"], 'True __main__ {"a": 2, "b": 1}\n')
        self.assertEqual((trace["status"], trace["error"]["type"], trace["error"]["message"]), ("error", "SystemExit", "4"))
        self.assertEqual(count("import json\nfor i in range(3):\n    pass\n")["status"], "ok")

    def test_the_compiled_form_follows_the_script(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "probe.py"
            script.write_text("ANSWER = 1\n")
            first = trace_capture._compiled(script)
            self.assertEqual(trace_capture._compiled(script), first)                  # made once
            with open(first, "rb") as f:
                code = marshal.load(f)
            self.assertEqual(code.co_filename, str(script))                            # tracebacks name the script
            script.write_text("ANSWER = 22\n")
            os.utime(script, ns=(time.time_ns(), time.time_ns() + 1_000_000))
            second = trace_capture._compiled(script)
            self.assertNotEqual(second, first)                                         # changed: compiled again
            namespace = {}
            with open(second, "rb") as f:
                exec(marshal.load(f), namespace)
            self.assertEqual(namespace["ANSWER"], 22)

    def test_output_files_are_the_same_as_json_writes_them(self):
        # The worker writes JSON with json's C half directly; the text must be what json.dumps wrote.
        sys.path.insert(0, str(ROOT))
        import worker
        value = {"a": [1, 2.5, "hé\U0001F600", None, True], "b": {"c": -3}}
        self.assertEqual(worker._ENCODE(value), json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")))
        self.assertEqual(worker._ENCODE_FINAL(value), json.dumps(value, ensure_ascii=True))
        with self.assertRaises(ValueError):
            worker._ENCODE({"x": float("nan")})
        with self.assertRaises(TypeError):
            worker._ENCODE({"x": object()})


@unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
class CppRecorder(unittest.TestCase):
    def test_the_recorder_is_compiled_once_by_gdb(self):
        gdb, _ = cpp_trace.find_tools()
        env = cpp_trace.child_env()
        code = cpp_trace.worker_code(gdb, env)
        self.assertIsNotNone(code)
        self.assertTrue(code.exists())
        self.assertEqual(cpp_trace.worker_code(gdb, env), code)
        r = cpp_trace.capture_cpp("#include <cstdio>\nint main() {\n    int x = 2;\n    printf(\"%d\\n\", x);\n}\n", "", 10, 100)
        self.assertEqual((r["status"], r["events"][-1]["stdout"]), ("ok", "2\n"))

    def test_without_the_compiled_recorder_gdb_reads_the_file(self):
        original = cpp_trace.worker_code
        cpp_trace.worker_code = lambda *a: None
        try:
            r = cpp_trace.capture_cpp("int main() {\n    int x = 3;\n    return x - 3;\n}\n", "", 10, 100)
        finally:
            cpp_trace.worker_code = original
        self.assertEqual(r["status"], "ok")

    def test_a_program_that_does_not_compile_stops_the_memory_check(self):
        # The memory check's build starts beside the traced build; a compile error must not leave it running.
        r = cpp_trace.capture_cpp("int main() {\n    int x = ;\n}\n", "", 10, 100)
        self.assertEqual(r["status"], "error")
        self.assertIn("compile-error", {d["kind"] for d in r["diagnostics"]})

    def test_the_memory_check_still_reports_while_the_trace_runs(self):
        r = cpp_trace.capture_cpp("int main() {\n    int* p = new int[4];\n    p[0] = 1;\n    return 0;\n}\n", "", 10, 100)
        self.assertEqual(r["status"], "ok")
        self.assertIn("memory-leak", {d["kind"] for d in r["diagnostics"]})


class SizeChoice(unittest.TestCase):
    def setUp(self):
        try:
            from backend import app as backend
        except ImportError as exc:
            self.skipTest(f"backend dependencies not installed ({exc})")
        self.smaller = backend.smaller_python
        self.limit = backend.ALWAYS_COMPARE_BELOW

    def test_a_big_run_with_heap_objects_stays_compact(self):
        compact = capture("a = []\nfor i in range(600):\n    a.append([i])\n", "", 10, 2000, as_json=True, pooled=True)
        self.assertGreater(len(compact), self.limit)
        self.assertIs(self.smaller(compact), compact)

    def test_a_big_run_of_plain_numbers_is_still_compared(self):
        compact = capture("t = 0\nfor i in range(900):\n    t += i\n", "", 10, 2000, as_json=True, pooled=True)
        self.assertGreater(len(compact), self.limit)
        self.assertIn('"node_pool":[]', compact)
        chosen = self.smaller(compact)
        self.assertNotIn('"encoding"', chosen)                        # the plain form was shorter here
        self.assertEqual(json.loads(chosen)["events"], capture("t = 0\nfor i in range(900):\n    t += i\n", "", 10, 2000)["events"])


if __name__ == "__main__":
    unittest.main()
