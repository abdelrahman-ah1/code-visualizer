"""trace_pool: the compact form written from a plain recording (C++), and the backend's choice of the smaller form."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402
import trace_capture  # noqa: E402
import trace_pool  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
LIST = ("#include <cstdio>\nstruct Node { int v; Node* next; };\nint main() {\n    Node* head = nullptr;\n"
        "    for (int i = 0; i < 40; i++) {\n        head = new Node{i, head};\n        printf(\"%d \\u00e9\\n\", i);\n    }\n    return 0;\n}\n")


def through_json(x):
    return json.loads(json.dumps(x))


class Encoding(unittest.TestCase):
    def test_round_trip_with_deltas_frames_and_unicode_output(self):
        trace = {"schema_version": "codeviz.trace/1.0", "status": "ok", "events": [
            {"step": 0, "event": "line", "line": 1, "frames": [{"function": "main"}], "heap": {"o1": {"type": "list", "items": [1], "length": 1}},
             "stdout": "", "stderr": ""},
            {"step": 1, "event": "line", "line": 2, "frames": [{"function": "main"}], "heap": {"o1": {"type": "list", "items": [1, 2], "length": 2}},
             "stdout": "hé\U0001F600", "stderr": ""},
            {"step": 2, "event": "line", "line": 3, "frames": [{"function": "f"}], "heap": {"o1": {"type": "list", "items": [9], "length": 1}},
             "stdout": "hé\U0001F600!", "stderr": "x"}]}
        enc = through_json(trace_pool.encode(trace))
        self.assertEqual(enc["node_pool"][1], {"delta_of": 0, "set": {"length": 2}, "append": [2]})   # grew: stored as a change
        self.assertEqual(enc["node_pool"][2], {"type": "list", "items": [9], "length": 1})            # replaced: stored whole
        self.assertEqual([e["stdout"] for e in enc["events"]], [0, 4, 5])                              # UTF-16 units
        self.assertEqual(len(enc["frame_pool"]), 2)
        self.assertEqual(trace_pool.decode(enc), trace)

    def test_a_run_with_nothing_to_share_is_sent_plain(self):
        trace = json.loads(trace_capture.capture("total = 0\nfor i in range(300):\n    total += i\n", max_events=2000, as_json=True))
        text, encoding = trace_pool.smaller(trace)
        self.assertIsNone(encoding)
        self.assertEqual(json.loads(text), trace)

    @unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
    def test_a_cpp_recording_round_trips_and_shrinks(self):
        trace = cpp_trace.capture_cpp(LIST, "", 10.0, 2000)
        text, encoding = trace_pool.smaller(trace)
        self.assertEqual(encoding, "node-pool/3")
        self.assertLess(len(text) * 3, len(json.dumps(trace, separators=(",", ":"))))
        self.assertEqual(trace_pool.decode(json.loads(text)), through_json(trace))


if __name__ == "__main__":
    unittest.main()
