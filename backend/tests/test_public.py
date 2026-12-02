"""Public mode (CODEVIZ_PUBLIC=1): no token, the frontend served from the same address, other sites' pages refused,
each visitor limited, a short queue when the server is busy, and no start at all without a working sandbox.

Real servers on their own ports, because the limits depend on real connections and client addresses."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import sandbox  # noqa: E402

try:
    import uvicorn  # noqa: F401
    HAVE_SERVER = os.name == "posix"
except ImportError:
    HAVE_SERVER = False

SLOW = "import time\ntime.sleep(1.5)\n"


class Server:
    def __init__(self, **env):
        self.folder = tempfile.TemporaryDirectory(prefix="codeviz-public-")
        static = Path(self.folder.name) / "dist"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Code Visualizer</title>")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        full = dict(os.environ, CODEVIZ_PUBLIC="1", CODEVIZ_STATIC=str(static),
                    CODEVIZ_TOKEN_FILE=str(Path(self.folder.name) / "token"), **env)
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", str(self.port)],
                                     cwd=ROOT, env=full, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for _ in range(100):
            if self.proc.poll() is not None:
                break
            try:
                self.get("/api/health")
                break
            except OSError:
                time.sleep(0.1)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        self.folder.cleanup()

    def request(self, path, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method="GET" if body is None else "POST",
                                     headers={"content-type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def get(self, path):
        return self.request(path)

    def run(self, source, **headers):
        status, _, body = self.request("/api/trace", {"source": source, "timeout": 5}, headers)
        return status, json.loads(body)


@unittest.skipUnless(HAVE_SERVER and (sandbox.works() or sandbox.mode() == "on"), "needs uvicorn and a working sandbox")
class Public(unittest.TestCase):
    def server(self, **env):
        s = Server(**env)
        self.addCleanup(s.close)
        self.assertIsNone(s.proc.poll(), s.proc.stderr.read().decode() if s.proc.poll() is not None else "")
        return s

    def test_serves_the_page_and_runs_without_a_token(self):
        s = self.server()
        status, headers, body = s.get("/")
        self.assertEqual((status, b"Code Visualizer" in body), (200, True))
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        health = json.loads(s.get("/api/health")[2])
        self.assertEqual((health["public"], health["sandbox"]["active"]), (True, True))
        self.assertEqual(s.run("x = 1\n")[1]["status"], "ok")
        self.assertFalse((Path(s.folder.name) / "token").exists())          # no token file in public mode

    def test_other_sites_cannot_use_it(self):
        s = self.server()
        self.assertEqual(s.run("x = 1\n", origin="https://evil.example")[0], 403)
        self.assertEqual(s.run("x = 1\n", origin=f"http://127.0.0.1:{s.port}")[0], 200)   # its own page

    def test_one_visitor_gets_a_limited_number_of_runs(self):
        s = self.server(CODEVIZ_RUNS_PER_CLIENT="1", CODEVIZ_RUNS_PER_MINUTE="3")
        slow = threading.Thread(target=s.run, args=(SLOW,))
        slow.start()
        time.sleep(0.5)
        status, body = s.run("x = 1\n")
        self.assertEqual((status, body["error"]["code"]), (429, "busy"))       # one at a time
        slow.join()
        self.assertEqual([s.run("x = 1\n")[0] for _ in range(2)], [200, 200])   # runs 2 and 3 (the refused one did not count)
        status, body = s.run("x = 1\n")                                        # the 4th within a minute
        self.assertEqual((status, body["error"]["code"]), (429, "rate_limited"))

    def test_a_busy_server_queues_runs_briefly(self):
        s = self.server(CODEVIZ_MAX_RUNS="1", CODEVIZ_QUEUE_SECONDS="10")
        slow = threading.Thread(target=s.run, args=(SLOW,))
        slow.start()
        time.sleep(0.5)
        started = time.monotonic()
        status, body = s.run("x = 1\n")                     # waits for the slow run's slot instead of a 429
        self.assertEqual((status, body["status"]), (200, "ok"))
        self.assertGreater(time.monotonic() - started, 0.5)
        slow.join()

    def test_does_not_start_without_a_working_sandbox(self):
        s = Server(CODEVIZ_BWRAP="/nonexistent/bwrap")
        self.addCleanup(s.close)
        self.assertNotEqual(s.proc.wait(timeout=20), 0)
        self.assertIn("needs a working sandbox", s.proc.stderr.read().decode())


if __name__ == "__main__":
    unittest.main()
