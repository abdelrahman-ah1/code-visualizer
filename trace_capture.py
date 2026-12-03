"""Local-only trace launcher. Run trusted programs, never public submissions."""
import argparse
import atexit
import contextlib
import json
import logging
import marshal
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import select

import sandbox

SCHEMA = "codeviz.trace/1.0"


def _wait_or_cancel(proc, timeout, cancel):
    """Like _wait, but also gives up as soon as `cancel` (a threading.Event) is set: the browser left, nobody wants the result."""
    if cancel is None:
        return _wait(proc, timeout)
    deadline = time.monotonic() + timeout
    while not cancel.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        if _wait(proc, min(0.1, left)):
            return True
    return False


def _wait(proc, timeout):
    """True when the process ended within `timeout` seconds. No timer thread, nothing to cancel.

    Popen.wait(timeout=...) polls with sleeps that grow to 50 ms, so a fast run was noticed up to 50 ms late. On Linux a
    pidfd is readable exactly when the process ends, which gives an exact wait. The process is not reaped here, so its
    process-group id cannot be reused before _kill_group runs. Elsewhere: a short fixed poll (at most 2 ms).
    """
    if hasattr(os, "pidfd_open"):
        try:
            fd = os.pidfd_open(proc.pid)
        except OSError:
            fd = None
        if fd is not None:
            try:
                ready, _, _ = select.select([fd], [], [], timeout)
            finally:
                os.close(fd)
            return bool(ready)
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(0.002, left))
    return True


def _kill_group(proc):
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)   # the worker runs in its own session (start_new_session), so this is its group only
        except ProcessLookupError:
            pass
    elif proc.poll() is None:
        proc.kill()   # Windows: no process groups here; only the worker itself is ended


class WarmPool:
    """Workers started ahead of time, so a run does not wait for a new interpreter and the worker's imports (about 30 ms
    of a 46 ms small run). Each one is started exactly as a cold worker (the same sandbox, a fresh temporary folder of its
    own, its own session), loads its imports, and then waits on a pipe. A run writes its request into that worker's
    folder and sends "go"; the worker then reads the request, applies its limits and runs, as before. Every worker serves
    one run and ends, so runs share nothing; a replacement starts in the background as soon as one is taken.

    Off unless keep_warm() is called (the backend does in public mode). A worker started under other settings (the
    sandbox mode, the environment) is thrown away instead of used.

    One long-lived thread per pool starts the workers. It must outlive them: the sandbox ends a worker when the thread
    that started it ends (bwrap --die-with-parent follows the starting thread, not the whole process), so a worker
    started by a short-lived thread could be killed in the middle of a run."""
    def __init__(self, script, prefix):
        self.script, self.prefix = script, prefix
        self.size = 0
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self.ready = []          # (signature, process, folder, log file)
        self.starting = 0
        self.failed = False      # the last start failed: wait for the next take() or resize() before trying again
        self.keeper = None

    @staticmethod
    def signature():
        return (sandbox.mode(), sandbox.active(), sys.executable, tuple(sorted(_child_env().items())))

    def take(self):
        """A waiting worker (signature, process, folder, log file), or None: start a cold one."""
        if self.size <= 0:
            return None
        found, stale, now = None, [], self.signature()
        with self.lock:
            while self.ready and found is None:
                entry = self.ready.pop()
                if entry[0] == now and entry[1].poll() is None:
                    found = entry
                else:
                    stale.append(entry)
        for entry in stale:
            self.discard(entry)
        self.fill_later()
        return found

    def fill_later(self):
        """Have the keeper thread top the pool up (it is started here the first time)."""
        with self.lock:
            self.failed = False
            if self.keeper is None or not self.keeper.is_alive():
                self.keeper = threading.Thread(target=self.keep, name="codeviz-warm-workers", daemon=True)
                self.keeper.start()
            self.wake.notify()

    def keep(self):
        while True:
            with self.lock:
                while self.failed or len(self.ready) + self.starting >= self.size:
                    self.wake.wait()
                self.starting += 1
            entry, extra = None, None
            try:
                entry = self.start()
            except Exception:                       # the sandbox stopped working, no disk...: runs start cold instead
                logging.getLogger("codeviz.trace").warning("Could not start a warm worker", exc_info=True)
            finally:
                with self.lock:
                    self.starting -= 1
                    if entry is None:
                        self.failed = True
                    elif len(self.ready) < self.size:
                        self.ready.append(entry)
                    else:
                        extra = entry               # stopped or made smaller meanwhile
            if extra is not None:
                self.discard(extra)

    def start(self):
        root = Path(tempfile.mkdtemp(prefix=self.prefix))
        log = (root / "worker.log").open("wb")
        try:
            cmd, readable = _worker_command(self.script, "--wait", root)
            proc = subprocess.Popen(sandbox.wrap(cmd, writable=[root], readable=readable, cwd=root), cwd=root,
                                    env=_child_env(), stdin=subprocess.PIPE, stdout=log, stderr=log,
                                    start_new_session=(os.name == "posix"))
        except BaseException:
            log.close()
            shutil.rmtree(root, ignore_errors=True)
            raise
        return self.signature(), proc, root, log

    @staticmethod
    def discard(entry):
        _, proc, root, log = entry
        try:
            _kill_group(proc)
        finally:
            proc.wait()
            with contextlib.suppress(OSError):
                proc.stdin.close()
            log.close()
            shutil.rmtree(root, ignore_errors=True)

    def resize(self, size):
        with self.lock:
            self.size = max(0, int(size))
            extra = self.ready[self.size:]
            del self.ready[self.size:]
        for entry in extra:
            self.discard(entry)
        if self.size:
            self.fill_later()


_POOLS = {}


def _pool(script):
    script = Path(__file__).with_name(script).resolve()
    if script not in _POOLS:
        _POOLS[script] = WarmPool(script, "codeviz-count-" if script.name == "count_worker.py" else "codeviz-")
    return _POOLS[script]


def keep_warm(size):
    """Keep `size` recording workers and `size` counting workers started and waiting (0 stops). See WarmPool."""
    for script in ("worker.py", "count_worker.py"):
        _pool(script).resize(size)


@atexit.register
def _stop_warm():
    for pool in _POOLS.values():
        pool.resize(0)


# The workers' code, compiled once per server process. Run as a script, worker.py was compiled again on every run (about
# 12 ms of processor time, a quarter of a small run). A two-line stub now executes the compiled form (marshal, the format
# of .pyc files) with the script's own name, so tracebacks and the program's view of sys.argv stay the same.
_STUB = ("import marshal, sys\n"
         "script, code = sys.argv[1:3]\n"
         "sys.argv = [script] + sys.argv[3:]\n"
         "with open(code, 'rb') as f:\n"
         "    code = marshal.load(f)\n"
         "exec(code, {'__name__': '__main__', '__file__': script, '__builtins__': __builtins__})\n")
_COMPILED = {}               # script -> (its mtime and size when compiled, the compiled file)
_COMPILED_LOCK = threading.Lock()
_compiled_dir = None


def _compiled(script):
    """A file holding `script` compiled, made the first time and again only when the script changes."""
    global _compiled_dir
    script = str(script)
    st = os.stat(script)
    with _COMPILED_LOCK:
        known = _COMPILED.get(script)
        if known and known[0] == (st.st_mtime_ns, st.st_size) and os.path.exists(known[1]):
            return known[1]
        if _compiled_dir is None or not os.path.isdir(_compiled_dir):
            _compiled_dir = tempfile.mkdtemp(prefix="codeviz-code-")
        with open(script, "rb") as f:
            code = compile(f.read(), script, "exec", dont_inherit=True)
        target = os.path.join(_compiled_dir, "%s-%d.marshal" % (Path(script).stem, st.st_mtime_ns))
        with open(target + ".tmp", "wb") as f:
            marshal.dump(code, f)
        os.replace(target + ".tmp", target)
        _COMPILED[script] = ((st.st_mtime_ns, st.st_size), target)
        return target


@atexit.register
def _remove_compiled():
    if _compiled_dir:
        shutil.rmtree(_compiled_dir, ignore_errors=True)


def _worker_command(script, *args):
    """(the command line that starts `script` with `args`, the files the sandbox must let it read)."""
    code = _compiled(script)
    return [sys.executable, "-I", "-c", _STUB, str(script), code, *map(str, args)], [script, code]


def _child_env():
    # A fresh interpreter, temp cwd, no inherited PYTHONPATH or secret env vars.
    return {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "LANG") if k in os.environ}


@contextlib.contextmanager
def _worker_run(script, request, timeout, cancel, prefix):
    """Run one worker to its end, its time limit or a cancel, and yield (its folder, its process, timed out?). The folder
    is removed afterwards. A waiting warm worker is used when there is one (WarmPool), else a new one is started."""
    pool = _pool(script)
    warm = pool.take()
    root = warm[2] if warm else Path(tempfile.mkdtemp(prefix=prefix))
    try:
        (root / "request.marshal").write_bytes(marshal.dumps(request))   # the worker reads it without importing json
        if warm:
            proc, log = warm[1], warm[3]
            try:
                proc.stdin.write(b"go\n")
                proc.stdin.flush()
            except OSError:
                pass                                # it ended meanwhile: no result, reported as a worker error
            finally:
                with contextlib.suppress(OSError):
                    proc.stdin.close()
        else:
            # This is process separation, NOT a security boundary (sandbox.py adds the boundary where it works).
            log = (root / "worker.log").open("wb")
            try:
                cmd, readable = _worker_command(pool.script, root)
                proc = subprocess.Popen(
                    sandbox.wrap(cmd, writable=[root], readable=readable, cwd=root), cwd=root,
                    env=_child_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    start_new_session=(os.name == "posix"),
                )
            except BaseException:
                log.close()
                raise
        try:
            timed_out = not _wait_or_cancel(proc, timeout, cancel)
            try:
                _kill_group(proc)   # also ends anything the program left running
            finally:
                proc.wait()
        finally:
            log.close()
        yield root, proc, timed_out
    finally:
        shutil.rmtree(root, ignore_errors=True)


def capture(source, stdin="", timeout=2.0, max_events=500, max_output=8192, as_json=False, pooled=False, start_line=None, cancel=None):
    """as_json=True returns the same trace as a JSON string, splicing the worker's event lines
    without parsing and re-encoding them (the server only forwards it)."""
    if len(source.encode("utf-8")) > 65536:
        raise ValueError("Source exceeds 64 KiB")
    if len(stdin.encode("utf-8")) > 8192:
        raise ValueError("Input exceeds 8 KiB")
    if not 0.05 <= timeout <= 10 or not 1 <= max_events <= 10000 or not 1 <= max_output <= 65536:
        raise ValueError("Limits out of range")
    if start_line is not None and not 1 <= start_line <= 100000:
        raise ValueError("Start line out of range")
    request = {"source": source, "stdin": stdin, "max_events": max_events, "max_output": max_output,
               "cpu_seconds": int(timeout) + 2, "pooled": bool(pooled and as_json), "start_line": start_line}
    with _worker_run("worker.py", request, timeout, cancel, "codeviz-") as (root, proc, timed_out):
        events = []
        raw_lines = []
        stream = root / "events.jsonl"
        if stream.exists():
            text = stream.read_text(encoding="utf-8")
            if as_json:
                # Every complete record ends with a newline; a kill can cut the last one short.
                raw_lines = text[:text.rfind("\n") + 1].splitlines() if text else []
            else:
                for line in text.splitlines():
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        break  # A kill can interrupt the final write.
        # Accesses live in their own optional file, one entry per step: the event stream keeps its old shape and a
        # killed run loses nothing it used to keep. Each entry belongs to the step whose line performed it.
        access_file = root / "accesses.jsonl"
        if access_file.exists():
            by_step = {}
            for line in access_file.read_text(encoding="utf-8").splitlines():
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    break   # A kill can interrupt the final write.
                by_step[entry["step"]] = entry["accesses"]
            if by_step and as_json:
                merged = []
                for i, line in enumerate(raw_lines):
                    if i in by_step:
                        line = json.dumps(dict(json.loads(line), accesses=by_step[i]), separators=(",", ":"))
                    merged.append(line)
                raw_lines = merged
            else:
                for i, event in enumerate(events):
                    if i in by_step:
                        event["accesses"] = by_step[i]
        final = root / "final.json"
        result = json.loads(final.read_text(encoding="utf-8")) if final.exists() else {}
        if cancel is not None and cancel.is_set():
            result = {"status": "worker_error", "complete": False, "error": {"type": "Cancelled"}}
        elif timed_out:
            result = {"status": "timeout", "complete": False, "limit_hit": {"kind": "wall_time", "limit": timeout}}
        elif not result:
            result = {"status": "worker_error", "complete": False,
                      "worker_exit_code": proc.returncode}
            # A signal ends the worker with a negative code. The two resource limits we set announce themselves this way.
            if proc.returncode == -getattr(signal, "SIGXCPU", 0):
                result["limit_hit"] = {"kind": "cpu_time", "limit": int(timeout) + 2}
            elif proc.returncode == -getattr(signal, "SIGXFSZ", 0):
                result["limit_hit"] = {"kind": "recording_size", "limit": 16 * 1024 * 1024}
        if start_line:
            result.setdefault("start_line", start_line)   # also on a timeout or worker error, which replaced the result
        if as_json and pooled:
            def whole_lines(name):
                p = root / (name + ".txt")
                t = p.read_text(encoding="utf-8") if p.exists() else ""
                return t[:t.rfind("\n") + 1].split("\n")[:-1]
            def raw_text(name):
                p = root / (name + ".txt")
                if not p.exists():
                    return ""
                with p.open(encoding="utf-8", errors="surrogatepass", newline="") as fh:
                    return fh.read()
            enc = lambda v: json.dumps(v, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            head = {"schema_version": SCHEMA,
                    "runtime": {"implementation": sys.implementation.name,
                                "version": sys.version.split()[0]},
                    "source": source,
                    "limits": {"wall_seconds": timeout, "events": max_events,
                               "output_chars": max_output}}
            tail = enc(result)
            return (enc(head)[:-1] + ',"encoding":"' + ("node-pool/3" if (root / "deltas.flag").exists() else "node-pool/2") + '","node_pool":[' + ",".join(whole_lines("nodes"))
                    + '],"frame_pool":[' + ",".join(whole_lines("frames"))
                    + '],"stdout_text":' + enc(raw_text("stdout")) + ',"stderr_text":' + enc(raw_text("stderr"))
                    + ',"events":[' + ",".join(raw_lines) + "]," + tail[1:])
        if as_json:
            head = {"schema_version": SCHEMA,
                    "runtime": {"implementation": sys.implementation.name,
                                "version": sys.version.split()[0]},
                    "source": source,
                    "limits": {"wall_seconds": timeout, "events": max_events,
                               "output_chars": max_output}}
            tail = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            return (json.dumps(head, ensure_ascii=True, allow_nan=False, separators=(",", ":"))[:-1]
                    + ',"events":[' + ",".join(raw_lines) + "]," + tail[1:])
        return {"schema_version": SCHEMA,
                "runtime": {"implementation": sys.implementation.name,
                            "version": sys.version.split()[0]},
                "source": source,
                "limits": {"wall_seconds": timeout, "events": max_events,
                           "output_chars": max_output},
                "events": events, **result}


MAX_COUNT_LINES = 50_000_000


def count(source, stdin="", timeout=5.0, max_lines=20_000_000, cancel=None):
    """Run a program once without recording and count line runs and function calls (count_worker.py).

    Returns {"status", "lines", "calls", "per_line", "functions", ...}. Status is "ok", "error" (the program raised,
    or its source does not parse), "limit" (more than max_lines line runs), "timeout", or "worker_error". The same
    isolation as capture(): a fresh interpreter, a temporary folder, resource limits, and a kill of the process group.
    Used by the growth estimate, which runs a program at several input sizes."""
    if len(source.encode("utf-8")) > 65536:
        raise ValueError("Source exceeds 64 KiB")
    if len(stdin.encode("utf-8")) > 8192:
        raise ValueError("Input exceeds 8 KiB")
    if not 0.05 <= timeout <= 10 or not 1 <= max_lines <= MAX_COUNT_LINES:
        raise ValueError("Limits out of range")
    started = time.perf_counter()
    request = {"source": source, "stdin": stdin, "max_lines": max_lines, "cpu_seconds": int(timeout) + 2}
    with _worker_run("count_worker.py", request, timeout, cancel, "codeviz-count-") as (root, proc, timed_out):
        result_file = root / "result.json"
        if cancel is not None and cancel.is_set():
            result = {"status": "worker_error", "error": {"type": "Cancelled"}}
        elif timed_out:
            result = {"status": "timeout", "limit_hit": {"kind": "wall_time", "limit": timeout}}
        elif result_file.exists():
            result = json.loads(result_file.read_text(encoding="utf-8"))
        else:
            result = {"status": "worker_error", "worker_exit_code": proc.returncode}
            if proc.returncode == -getattr(signal, "SIGXCPU", 0):
                result["limit_hit"] = {"kind": "cpu_time", "limit": int(timeout) + 2}
    result.setdefault("lines", None)
    result.setdefault("calls", None)
    result["ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=Path("trace.json"))
    parser.add_argument("--stdin-file", type=Path)
    parser.add_argument("--timeout", type=float, default=2.0)
    parser.add_argument("--max-events", type=int, default=500)
    args = parser.parse_args()
    result = capture(args.source.read_text(encoding="utf-8"),
                     args.stdin_file.read_text(encoding="utf-8") if args.stdin_file else "",
                     args.timeout, args.max_events)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False), encoding="utf-8")
    print(f"{result['status']}: {len(result['events'])} events -> {args.output}")
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
