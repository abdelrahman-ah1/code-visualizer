"""Runner: records programs taken from the Redis job queue (scaled-out mode, CODEVIZ_REDIS_URL).

    CODEVIZ_REDIS_URL=redis://redis:6379/0 python -m backend.runner

Each runner works on up to CODEVIZ_RUNNER_CONCURRENCY jobs at once (default: number of CPU cores), every one in the
bubblewrap sandbox, and announces itself with a heartbeat every few seconds (capacity, busy slots, sandbox state, free
disk). Add capacity by starting more runners, on this machine or others that reach the same Redis. A runner refuses
to start in public mode (CODEVIZ_PUBLIC=1) unless the sandbox works, and it stops taking jobs while its disk is low.
"""
import json
import logging
import os
from pathlib import Path
import signal
import socket
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import cpp_trace  # noqa: E402
import sandbox  # noqa: E402
from backend import errors, jobs  # noqa: E402
from backend.app import MIN_FREE_BYTES, PUBLIC, free_disk_bytes  # noqa: E402  (same settings as the API)
from backend.shared import HEARTBEAT_SECONDS, Shared  # noqa: E402

log = logging.getLogger("codeviz.runner")
# Touched after every heartbeat that reached Redis; the container health check requires it to be recent.
ALIVE_FILE = Path(os.environ.get("CODEVIZ_RUNNER_ALIVE_FILE", "/tmp/codeviz-runner-alive"))


class Runner:
    def __init__(self, url, concurrency=None, capture=None, capture_cpp=None):
        self.shared = Shared(url)
        self.concurrency = concurrency or int(os.environ.get("CODEVIZ_RUNNER_CONCURRENCY") or os.cpu_count() or 2)
        self.id = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self.capture, self.capture_cpp = capture, capture_cpp
        self.busy = 0
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.threads = []

    def info(self):
        box = sandbox.status()
        return {"id": self.id, "concurrency": self.concurrency, "busy": self.busy, "sandbox": box["active"],
                "free_disk": free_disk_bytes(), "min_free_disk": MIN_FREE_BYTES, "python": sys.version.split()[0],
                "at": time.time()}

    def beat(self):
        while not self.stopping.is_set():
            try:
                self.shared.heartbeat(self.id, self.info())
                try:
                    ALIVE_FILE.touch()
                except OSError:
                    pass
            except Exception as exc:   # Redis briefly unreachable: keep trying
                log.warning(json.dumps({"event": "heartbeat_failed", "runner": self.id, "error": type(exc).__name__}))
            self.stopping.wait(HEARTBEAT_SECONDS)

    def work(self):
        while not self.stopping.is_set():
            if free_disk_bytes() < MIN_FREE_BYTES:   # leave jobs for runners that have room
                self.stopping.wait(2)
                continue
            try:
                envelope = self.shared.next_job(timeout=1)
            except Exception as exc:
                log.warning(json.dumps({"event": "queue_unreachable", "runner": self.id, "error": type(exc).__name__}))
                self.stopping.wait(2)
                continue
            if envelope is None:
                continue
            self.handle(envelope)

    def handle(self, envelope):
        job_id, rid = envelope["id"], envelope.get("request_id")
        with self.lock:
            self.busy += 1
        try:
            self.shared.reply(job_id, {"started": self.id})
            result = jobs.run_job(envelope["job"], self.capture, self.capture_cpp)
            exc = result.pop("exception", None)
            if exc is not None:
                log.error(json.dumps({"event": "tracer_failed", "runner": self.id, "request_id": rid,
                                      "error": f"{type(exc).__name__}: {exc}"}))
                errors.report(exc, request_id=rid, kind="tracer_failed", language=envelope["job"].get("language"),
                              runner=self.id)
            result["runner"] = self.id
            self.shared.reply(job_id, result)
        except Exception as exc:   # never let one job kill a worker thread
            log.exception("runner failed on request %s", rid)
            errors.report(exc, request_id=rid, kind="runner_failed", runner=self.id)
            try:
                self.shared.reply(job_id, {"ok": False, "code": "tracer_failed", "message": "The runner failed unexpectedly. Try again."})
            except Exception:
                pass
        finally:
            with self.lock:
                self.busy -= 1

    def start(self):
        for target in [self.beat] + [self.work] * self.concurrency:
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)
        return self

    def stop(self, timeout=30):
        """Stop taking jobs, let running ones finish, and leave the heartbeat list."""
        self.stopping.set()
        for t in self.threads:
            t.join(timeout)
        try:
            self.shared.leave(self.id)
        except Exception:
            pass


def main():
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    url = os.environ.get("CODEVIZ_REDIS_URL")
    if not url:
        raise SystemExit("Set CODEVIZ_REDIS_URL (for example redis://redis:6379/0).")
    if PUBLIC and not sandbox.status()["active"]:
        raise SystemExit("CODEVIZ_PUBLIC=1 needs the sandbox: install bubblewrap and allow user namespaces. Refusing to start.")
    errors.init(release=os.environ.get("CODEVIZ_RELEASE"))
    runner = Runner(url)
    while not runner.shared.ping():
        log.warning(json.dumps({"event": "waiting_for_redis", "url": url.split("@")[-1]}))
        time.sleep(2)
    runner.start()
    gdb, gpp = cpp_trace.find_tools()
    log.info(json.dumps({"event": "runner_started", "runner": runner.id, "concurrency": runner.concurrency,
                         "sandbox": sandbox.status(), "python": sys.version.split()[0],
                         "gpp": cpp_trace.tool_version(gpp) if gpp else None, "gdb": cpp_trace.tool_version(gdb) if gdb else None}))
    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    done.wait()
    log.info(json.dumps({"event": "runner_stopping", "runner": runner.id, "busy": runner.busy}))
    runner.stop()


if __name__ == "__main__":
    main()
