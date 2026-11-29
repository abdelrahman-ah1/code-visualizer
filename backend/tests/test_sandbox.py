"""The bubblewrap sandbox around user programs (sandbox.py). Run from the repo root:
    python -m pytest -q backend/tests/test_sandbox.py

Escape tests run real programs and are skipped where bwrap cannot create a sandbox. Mode tests need no bwrap.
"""
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
import sys  # noqa: E402
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402
import sandbox  # noqa: E402
from trace_capture import capture  # noqa: E402

needs_sandbox = unittest.skipUnless(sandbox.available(), "bubblewrap cannot create a sandbox here")
needs_cpp = unittest.skipUnless(all(cpp_trace.find_tools()), "g++ and gdb are required")


def run_py(source):
    with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}):
        return capture(source, timeout=5.0)


@needs_sandbox
class PythonEscapes(unittest.TestCase):
    def test_sees_only_its_tracer_and_runs_as_nobody(self):
        r = run_py("import os\n"
                   f"print(os.listdir({str(ROOT)!r}))\n"
                   "print(os.path.exists('/root'), os.path.exists('/etc/passwd'), os.path.exists('/etc/shadow'))\n"
                   "print(os.getuid())\n")
        self.assertEqual(r["status"], "ok", r.get("error"))
        listing, flags, uid = r["stdout"].splitlines()
        # Not the repo, not the session token. A venv inside the repo (as in CI) is visible read-only, because the
        # interpreter cannot start without it; it holds installed packages, nothing private.
        venvs = {Path(p).relative_to(ROOT).parts[0] for p in sandbox._interpreter_paths() if Path(p).is_relative_to(ROOT)}
        self.assertEqual(set(eval(listing)), {"worker.py"} | venvs)
        self.assertEqual(flags, "False False False")
        self.assertEqual(uid, str(sandbox.UID))

    def test_has_no_network(self):
        r = run_py("import socket\nsocket.create_connection(('1.1.1.1', 80), timeout=2)\n")
        self.assertEqual((r["status"], r["error"]["type"]), ("error", "OSError"))

    def test_cannot_write_outside_its_work_folder(self):
        for target in ("/usr/codeviz-test", f"{ROOT}/codeviz-test", "/etc/codeviz-test"):
            with self.subTest(target=target):
                r = run_py(f"open({target!r}, 'w').write('x')\n")
                self.assertEqual((r["status"], r["error"]["type"]), ("error", "OSError"))
                self.assertFalse(Path(target).exists())

    def test_private_tmp_is_capped(self):
        r = run_py("import os\nchunk = b'x' * (1024 * 1024)\n"
                   "for i in range(40):\n    open('/tmp/f%d' % i, 'wb').write(chunk)\n")
        self.assertEqual((r["status"], r["error"]["type"]), ("error", "OSError"))

    def test_tmp_is_private_and_empty(self):
        marker = Path("/tmp/codeviz-sandbox-marker")
        marker.write_text("host")
        self.addCleanup(marker.unlink)
        r = run_py("import os\nprint(os.path.exists('/tmp/codeviz-sandbox-marker'))\nopen('/tmp/mine', 'w').write('x')\n")
        self.assertEqual(r["stdout"], "False\n")
        self.assertFalse(Path("/tmp/mine").exists())

    def test_cannot_see_host_processes(self):
        r = run_py("import os\nprint(len([p for p in os.listdir('/proc') if p.isdigit()]) < 10)\n")
        self.assertEqual(r["stdout"], "True\n")

    def test_background_children_die_with_the_run(self):
        # A program that starts long-lived children and then hangs: after the timeout nothing of it may survive.
        tag = "codeviz-survivor-%d" % os.getpid()
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}):
            r = capture("import subprocess\n"
                        "for _ in range(3):\n    subprocess.Popen(['/bin/bash', '-c', 'exec -a %s sleep 300'])\n"
                        "while True:\n    pass\n" % tag, timeout=1.0, max_events=2000)
        self.assertIn(r["status"], ("timeout", "trace_limit"))
        time.sleep(0.3)
        left = subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True).stdout.split()
        self.assertEqual(left, [], "processes outlived the run")


@needs_sandbox
@needs_cpp
class CppEscapes(unittest.TestCase):
    def run_cpp(self, source, timeout=5.0):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}):
            return cpp_trace.capture_cpp(source, "", timeout)

    def test_traced_program_cannot_read_the_repository(self):
        r = self.run_cpp('#include <cstdio>\nint main() {\n  FILE* f = fopen("%s/README.md", "r");\n'
                         '  printf("%%d\\n", f != nullptr);\n  return 0;\n}\n' % ROOT)
        self.assertEqual(r["status"], "ok", r.get("diagnostics"))
        self.assertEqual(r["stdout"], "0\n")

    def test_tracing_and_line_interrupts_still_work_inside_the_sandbox(self):
        # gdb sits deeper in the process tree under bwrap; the stuck-line interrupt must still reach the program.
        r = self.run_cpp("int main() {\n  int x = 0;\n  while (true) {\n    x++;\n  }\n}\n", timeout=4.0)
        self.assertEqual(r["status"], "timeout")
        self.assertTrue(r["events"])
        [stuck] = [d for d in r["diagnostics"] if d["kind"] == "timeout"]
        self.assertEqual(stuck["line"], 4)
        self.assertEqual(r["limit_hit"]["kind"], "step_time")


class Modes(unittest.TestCase):
    """How the mode setting and bwrap availability decide what happens. No real sandbox needed."""

    def test_off_never_wraps(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "off"}):
            self.assertEqual(sandbox.wrap(["python", "x.py"], rw=["/tmp"]), ["python", "x.py"])

    def test_auto_without_bwrap_runs_unsandboxed(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "auto"}), mock.patch.object(sandbox, "available", return_value=False):
            self.assertEqual(sandbox.wrap(["python"]), ["python"])
            self.assertFalse(sandbox.status()["active"])

    def test_on_without_bwrap_refuses_instead_of_running_unsandboxed(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}), mock.patch.object(sandbox, "available", return_value=False):
            with self.assertRaises(sandbox.SandboxUnavailable):
                sandbox.wrap(["python"])
            with self.assertRaises(sandbox.SandboxUnavailable):
                capture("x = 1\n")

    def test_unknown_mode_fails_safe_as_on(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "maybe"}):
            self.assertEqual(sandbox.mode(), "on")

    @needs_sandbox
    def test_wrapped_command_binds_work_folder_and_tool(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}):
            cmd = sandbox.wrap(["/opt/x/tool", "--flag"], rw=["/tmp/work"], ro=["/srv/worker.py"])
        self.assertEqual(cmd[-3:], ["--", "/opt/x/tool", "--flag"])
        self.assertIn("--unshare-all", cmd)
        joined = " ".join(cmd)
        self.assertIn("--bind /tmp/work /tmp/work", joined)
        self.assertIn("--ro-bind /srv/worker.py /srv/worker.py", joined)
        self.assertNotIn("/home", joined.replace(sys.prefix, ""))


try:
    from fastapi.testclient import TestClient
    from backend import app as backend
except ImportError:   # backend dependencies not installed
    backend = None


@unittest.skipIf(backend is None, "backend dependencies not installed")
class ServerBehaviour(unittest.TestCase):
    def client(self):
        return TestClient(backend.app, base_url="http://127.0.0.1:8000")

    def test_run_is_refused_with_503_when_the_required_sandbox_is_missing(self):
        with mock.patch.dict(os.environ, {"CODEVIZ_SANDBOX": "on"}), mock.patch.object(sandbox, "available", return_value=False), \
                mock.patch.object(backend.cache, "max_bytes", 0):
            r = self.client().post("/api/trace", content=json.dumps({"source": "x = 1  # 503 test"}),
                                   headers={"content-type": "application/json"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "sandbox_unavailable"))

    def test_public_mode_refuses_to_start_without_the_sandbox(self):
        with mock.patch.object(backend, "PUBLIC", True), mock.patch.object(sandbox, "available", return_value=False):
            with self.assertRaises(RuntimeError):
                backend.self_check()

    def test_health_reports_the_sandbox(self):
        box = self.client().get("/api/health").json()["sandbox"]
        self.assertEqual(set(box), {"mode", "available", "active"})


if __name__ == "__main__":
    unittest.main()
