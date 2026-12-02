"""Cancel ends the run on the backend: when the browser drops a /api/trace or /api/count request (Cancel, a closed tab),
the program's processes are killed at once and its run slot is free, instead of running on to the time limit.

A real server on its own port and token file, because only a real connection can be dropped."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402

HAVE_CPP = all(cpp_trace.find_tools()) and not cpp_trace.NATIVE_WINDOWS
try:
    import uvicorn  # noqa: F401
    HAVE_SERVER = os.name == "posix"
except ImportError:
    HAVE_SERVER = False


def processes(marker):
    """Command lines of running processes that run `marker`: the program itself, or a script given to an interpreter or
    gdb (an argument that ends with it). Matching anywhere in the line would also catch a shell whose command mentions it."""
    out = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            args = [a.decode("utf-8", "replace") for a in argv if a]
            if any(a.endswith(marker) for a in args[:6]):
                out.append(" ".join(args))
    return out


@unittest.skipUnless(HAVE_SERVER, "needs uvicorn on a POSIX system")
class Cancel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix="codeviz-cancel-")
        cls.token_file = Path(cls.folder.name) / "token"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        env = dict(os.environ, CODEVIZ_TOKEN_FILE=str(cls.token_file))
        cls.server = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", str(cls.port)],
                                      cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if cls.token_file.exists() and cls.token_file.read_text():
                try:
                    cls.get("/api/health")
                    break
                except OSError:
                    pass
            time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(timeout=10)
        cls.folder.cleanup()

    @classmethod
    def headers(cls):
        return {"host": f"127.0.0.1:{cls.port}", "content-type": "application/json", "x-codeviz-token": cls.token_file.read_text().strip()}

    @classmethod
    def get(cls, path):
        req = urllib.request.Request(f"http://127.0.0.1:{cls.port}{path}", headers=cls.headers())
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())

    def post(self, path, body):
        data = json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=self.headers(), method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())

    def start_and_drop(self, path, body, marker):
        """Send the request on a raw socket, wait until the program runs, then hang up like a cancelled fetch."""
        data = json.dumps(body).encode()
        head = "".join(f"{k}: {v}\r\n" for k, v in self.headers().items())
        sock = socket.create_connection(("127.0.0.1", self.port))
        sock.sendall(f"POST {path} HTTP/1.1\r\n{head}content-length: {len(data)}\r\nconnection: close\r\n\r\n".encode() + data)
        deadline = time.monotonic() + 15
        while not processes(marker) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(processes(marker), f"the program never started ({marker})")
        dropped = time.monotonic()
        sock.close()
        while processes(marker) and time.monotonic() < dropped + 8:
            time.sleep(0.1)
        return time.monotonic() - dropped

    def test_python_trace(self):
        took = self.start_and_drop("/api/trace", {"source": "import time\ntime.sleep(30)\n", "timeout": 10}, str(ROOT / "worker.py"))
        self.assertLess(took, 3, "the worker kept running after the browser left")
        self.assertEqual(self.post("/api/trace", {"source": "x = 1\n"})[0], 200)       # the slot is free again

    def test_python_count(self):
        took = self.start_and_drop("/api/count", {"source": "import time\ntime.sleep(30)\n", "timeout": 10}, str(ROOT / "count_worker.py"))
        self.assertLess(took, 3)

    @unittest.skipUnless(HAVE_CPP, "needs g++ and gdb")
    def test_cpp_trace_stops_the_memory_check_too(self):
        # gdb's own watchdog ends a run stuck on one line, but the memory check runs the program natively, beside gdb, with
        # no such watchdog: only Cancel stops it before its time limit. It is the program built as san.exe.
        src = "#include <unistd.h>\nint main() {\n    sleep(30);\n    return 0;\n}\n"
        took = self.start_and_drop("/api/trace", {"source": src, "language": "cpp", "timeout": 10}, "/san.exe")
        self.assertLess(took, 3, "the memory-check run kept going after the browser left")
        self.assertEqual(self.post("/api/trace", {"source": "x = 1\n"})[0], 200)


if __name__ == "__main__":
    unittest.main()
