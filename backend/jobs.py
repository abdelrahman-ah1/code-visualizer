"""Run one recording job. Shared by the API (single-process mode) and the runners (backend/runner.py).

A job is a plain dict: {language, source, stdin, timeout, max_events, pooled}. The result is a plain dict too, so it
can travel through Redis as JSON:
  {"ok": True, "body": <trace JSON text>, "status": ..., "capture_ms": ..., "encode_ms": ...}
  {"ok": False, "code": "too_large" | "sandbox_unavailable" | "tracer_failed" | "low_disk", "message": ...}
"""
import json
import time

import cpp_trace
import sandbox
import trace_capture

DEFAULT_TIMEOUT = {"python": 2.0, "cpp": 5.0}


def job_of(req):
    """The job for a TraceRequest (or anything with the same attributes)."""
    return {"language": req.language, "source": req.source, "stdin": req.stdin, "timeout": req.timeout,
            "max_events": req.max_events, "pooled": req.pooled}


def wait_seconds(job):
    """How long a recording may take, end to end, before something is wrong with the machine running it.
    C++ compiles twice (trace build and sanitizer build, up to COMPILE_TIMEOUT each, partly in parallel)."""
    run = job.get("timeout") or DEFAULT_TIMEOUT[job["language"]]
    return run + 2 * cpp_trace.COMPILE_TIMEOUT + 15 if job["language"] == "cpp" else run + 10


def final_fields(result):
    """The trace's run-level fields (status, limit_hit, diagnostics...) without parsing the events.

    The Python launcher returns the trace as a JSON string that ends with those fields (trace_capture splices the
    worker's final record after the events). Every quote inside a JSON string value is escaped, so the last unescaped
    `"status":"` in the text is that final record's key, and parsing from there is cheap (stdout/stderr are capped)."""
    if isinstance(result, dict):
        return result
    at = result.rfind('"status":"')
    try:
        return json.loads("{" + result[at:]) if at > 0 else {}
    except ValueError:
        return {}


def run_job(job, capture=None, capture_cpp=None):
    """Record one program. Never raises for problems with the job itself; returns the result dict.
    An unexpected exception from a launcher comes back as code "tracer_failed" with the exception in "exception"
    (not serialisable: callers report it, then drop it before sending the result anywhere)."""
    capture = capture or trace_capture.capture
    capture_cpp = capture_cpp or cpp_trace.capture_cpp
    timeout = job.get("timeout") or DEFAULT_TIMEOUT[job["language"]]
    started = time.perf_counter()
    try:
        if job["language"] == "cpp":
            result = capture_cpp(job["source"], job.get("stdin", ""), timeout, job["max_events"])
        else:
            result = capture(job["source"], job.get("stdin", ""), timeout, job["max_events"], as_json=True,
                             pooled=bool(job.get("pooled")))
    except ValueError as exc:   # size limits, checked in bytes by the launchers
        return {"ok": False, "code": "too_large", "message": str(exc)}
    except sandbox.SandboxUnavailable:
        return {"ok": False, "code": "sandbox_unavailable",
                "message": "The server cannot isolate programs right now, so it is not running them."}
    except Exception as exc:   # a launcher bug must not take the process down
        return {"ok": False, "code": "tracer_failed", "exception": exc,
                "message": f"The tracer failed unexpectedly ({type(exc).__name__}). The server is still running; try again."}
    captured = time.perf_counter()
    # json.dumps directly: returning the dict would make FastAPI walk all ~100k values first.
    body = result if isinstance(result, str) else json.dumps(result, ensure_ascii=True, allow_nan=False)
    encoded = time.perf_counter()
    final = final_fields(result)
    return {"ok": True, "body": body, "status": final.get("status", "unknown"),
            "limit": (final.get("limit_hit") or {}).get("kind"),
            "capture_ms": round((captured - started) * 1000, 1), "encode_ms": round((encoded - captured) * 1000, 1)}
