"""The default C++ time limit grows with the step limit, so a long run stops at its step limit, not its time limit."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

try:
    from fastapi.testclient import TestClient
    from backend import app as backend
except ImportError:
    TestClient = None
HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
LOOP = ("#include <vector>\nint main() {\n    std::vector<int> v;\n    long s = 0;\n    for (int i = 0; i < 5000; i++) {\n"
        "        v.push_back(i);\n        s += v[i];\n    }\n    return 0;\n}\n")


@unittest.skipIf(TestClient is None, "backend dependencies not installed")
class DefaultTimeout(unittest.TestCase):
    def test_the_rule(self):
        self.assertEqual([backend.cpp_default_timeout(n) for n in (100, 500, 1000, 2000)], [5.0, 5.0, 10.0, 10.0])

    @unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
    def test_2000_steps_end_at_the_step_limit(self):
        client = TestClient(backend.app, base_url="http://127.0.0.1:8000")
        r = client.post("/api/trace", content=json.dumps({"source": LOOP, "language": "cpp", "max_events": 2000}),
                        headers={"content-type": "application/json"}).json()
        self.assertEqual((r["status"], r["limit_hit"], r["limits"]["wall_seconds"]), ("trace_limit", {"kind": "events", "limit": 2000}, 10.0))


if __name__ == "__main__":
    unittest.main()
