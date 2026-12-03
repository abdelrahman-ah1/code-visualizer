"""Counting worker: run a program once and count how often each line runs and each function is called.

Internal protocol; launch it with trace_capture.count(). It takes no snapshots, so it is much faster than the
recording worker and is not held to the recording's event limit; the growth estimate runs a program at several
input sizes with it. The same process isolation and resource limits as worker.py apply (local, trusted programs only).

A line counts each time it starts running (the same moments the recorder records `line` events at); a call counts
each time a function of the program is entered (a generator resuming counts again). Output is discarded.
"""
import io
import json
from pathlib import Path
import sys

FILENAME = "<visualized>"


class TooManyLines(BaseException):
    """Raised inside the program when the line budget is used up (BaseException, so `except Exception` cannot catch it)."""


class Discard(io.TextIOBase):
    def writable(self):
        return True

    def write(self, text):
        return len(text)


def run(root):
    req = json.loads((root / "request.json").read_text(encoding="utf-8"))
    applied = False
    try:
        import resource
        cpu = max(3, int(req.get("cpu_seconds", 3)))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
        resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024**2, 16 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        applied = True
    except (ImportError, ValueError, OSError):
        pass
    out = {"status": "ok", "resource_limits_applied": applied}
    try:
        code = compile(req["source"], FILENAME, "exec")
    except (SyntaxError, ValueError) as exc:
        out.update(status="error", error={"type": type(exc).__name__, "line": getattr(exc, "lineno", None)})
        (root / "result.json").write_text(json.dumps(out), encoding="utf-8")
        return
    lines, calls, total, cap = {}, {}, [0], int(req["max_lines"])

    def local(frame, event, arg):
        if event == "line":
            n = frame.f_lineno
            lines[n] = lines.get(n, 0) + 1
            total[0] += 1
            if total[0] > cap:
                raise TooManyLines
        return local

    def entry(frame, event, arg):
        if frame.f_code.co_filename != FILENAME:
            return None                               # library code: not counted, and not traced further
        if event == "call" and frame.f_code.co_name != "<module>":
            calls[frame.f_code.co_name] = calls.get(frame.f_code.co_name, 0) + 1
        return local

    sys.stdin = io.StringIO(req.get("stdin", ""))
    sys.stdout = sys.stderr = Discard()
    sys.settrace(entry)
    try:
        exec(code, {"__name__": "__main__", "__builtins__": __builtins__})
    except TooManyLines:
        out.update(status="limit", limit_hit={"kind": "lines", "limit": cap})
    except SystemExit:
        pass
    except MemoryError:
        out.update(status="error", error={"type": "MemoryError"}, limit_hit={"kind": "memory", "limit": 256 * 1024**2})
    except BaseException as exc:                      # the program's own uncaught exception: report its type only
        out.update(status="error", error={"type": type(exc).__name__})
    finally:
        sys.settrace(None)
    out.update(lines=min(total[0], cap), calls=sum(calls.values()),
               per_line={str(k): v for k, v in sorted(lines.items())}, functions=dict(sorted(calls.items())))
    (root / "result.json").write_text(json.dumps(out), encoding="utf-8")


def wait_for_go():
    """Warm start (trace_capture.WarmPool): everything is imported, so wait for the launcher's "go" on stdin, then put
    /dev/null in its place, as in a cold start: the program's input comes from the request, never from the pipe."""
    import os
    import resource  # noqa: F401  (imported here, before the run, like the rest)
    go = sys.stdin.buffer.readline()
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    os.close(devnull)
    if go != b"go\n":                 # the launcher stopped without a run (a server shutting down)
        sys.exit(0)


if __name__ == "__main__":
    if sys.argv[1] == "--wait":
        wait_for_go()
        run(Path(sys.argv[2]))
    else:
        run(Path(sys.argv[1]))
