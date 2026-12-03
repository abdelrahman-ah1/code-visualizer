"""Backend: a thin FastAPI layer over the recorders (trace_capture.capture(), cpp_trace.capture_cpp()).

What it does: receive source code, run the recorder once, return the trace JSON.
What it does NOT do: lay anything out or keep state between requests.

Two ways to run it (see README):
- Local (default): bound to 127.0.0.1 for one person. Because a web page you visit could try to POST code to localhost,
  every /api request needs a local Host header, an allowed Origin when present, and this session's token.
- Public (CODEVIZ_PUBLIC=1): a server for anyone. Every run is sandboxed (sandbox.py; the server will not start without
  a working sandbox), each visitor gets a limited number of runs, runs wait briefly in a queue when all slots are busy,
  and the built frontend is served from the same address.
"""
import asyncio
import base64
import gzip
import hashlib
import hmac
import json
import logging
import os
import secrets
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from typing import Literal, Optional

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from trace_capture import capture, count, keep_warm  # noqa: E402  (needs ROOT on sys.path first)
from cpp_trace import NATIVE_WINDOWS, capture_cpp, count_cpp, find_gcov, find_tools, tool_version, warm_precompiled_headers  # noqa: E402
import sandbox  # noqa: E402
import trace_pool  # noqa: E402
from backend.run_cache import KEPT_STATUSES, RunCache, pack, status_of, unstable  # noqa: E402

# Where the example programs live. Each .py file is one example.
EXAMPLE_DIRS = [ROOT / "fixtures", ROOT / "frontend" / "programs", ROOT / "backend" / "examples"]
CPP_EXAMPLE_DIR = ROOT / "backend" / "cpp_examples"
# Hosts the browser may use to reach this server, and pages allowed to call it.
# The Vite dev server proxies /api, so the Origin is the dev server's address.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173",
                   "http://127.0.0.1:4173", "http://localhost:4173"]
MAX_BODY_BYTES = 300_000          # source is capped at 64 KiB and stdin at 8 KiB by capture()
PUBLIC = os.environ.get("CODEVIZ_PUBLIC", "").strip().lower() in ("1", "true", "yes", "on")
# Runs at once on the whole server: 2 keeps a laptop responsive; a public server uses its processors.
MAX_CONCURRENT_RUNS = int(os.environ.get("CODEVIZ_MAX_RUNS") or (max(2, os.cpu_count() or 2) if PUBLIC else 2))
# Public only: how long a run waits for a free slot before "busy", runs at once per visitor, runs per visitor per minute.
QUEUE_SECONDS = float(os.environ.get("CODEVIZ_QUEUE_SECONDS") or (20 if PUBLIC else 0))
RUNS_PER_CLIENT = int(os.environ.get("CODEVIZ_RUNS_PER_CLIENT") or 2)
RUNS_PER_MINUTE = int(os.environ.get("CODEVIZ_RUNS_PER_MINUTE") or 60)
# Public only: the same two limits for everyone behind one network address. Many visitors can share an address (a campus
# or lab network, a mobile carrier), and each visitor is told apart by an anonymous cookie, so these are much larger.
RUNS_PER_ADDRESS = int(os.environ.get("CODEVIZ_RUNS_PER_ADDRESS") or 32)
RUNS_PER_ADDRESS_MINUTE = int(os.environ.get("CODEVIZ_RUNS_PER_ADDRESS_MINUTE") or 600)
# Signs the visitor cookie. Random at each start by default (visitors then get new ids after a restart); servers behind
# one address share their visitors only if they are given the same CODEVIZ_SECRET.
VISITOR_SECRET = os.environ.get("CODEVIZ_SECRET", "").encode() or secrets.token_bytes(32)
VISITOR_COOKIE = "codeviz_visitor"
STATIC_DIR = Path(os.environ.get("CODEVIZ_STATIC") or ROOT / "frontend" / "dist")
# Memory for the repeat-run cache (backend/run_cache.py), in MB. On by default in public mode only: a local program may
# read your own files, which can change between two runs of the same source.
CACHE_MB = float(os.environ.get("CODEVIZ_CACHE_MB") or (64 if PUBLIC else 0))


log = logging.getLogger("codeviz.backend")


def allowed_origins():
    extra = os.environ.get("CODEVIZ_ORIGINS", "")
    return set(DEFAULT_ORIGINS) | {o.strip() for o in extra.split(",") if o.strip()}


# One tracer run is a whole Python process. A small cap keeps a laptop responsive.
# acquire(blocking=False) means extra requests get a quick 429 instead of piling up.
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)

# Per-session token. At startup the server makes a random token and writes it to a file only
# your user can read; the Vite dev/preview proxy reads that file and adds it to every /api
# request. A web page cannot read your files, so a page that reaches the backend without going
# through your own proxy (for example another local app on an allowed port) is refused.
# This does not stop programs already running as your user: they can read the file too.
TOKEN_HEADER = "x-codeviz-token"


def token_path():
    return Path(os.environ.get("CODEVIZ_TOKEN_FILE") or ROOT / ".codeviz-token")


def acquire_token_file(path):
    """Make a random token and write it to `path`, holding an exclusive lock on the file for as long
    as this process lives. The operating system drops the lock when the process ends, even if it
    crashes, so there is no pid to go stale and two backends cannot both own one file.
    Returns (token, open file descriptor). Raises RuntimeError when another backend holds it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            # Lock one byte far past the token, so reading the token (the Vite proxy) stays possible.
            os.lseek(fd, 1 << 20, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            os.lseek(fd, 0, os.SEEK_SET)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise RuntimeError(
            f"Another Code Visualizer backend is already running with the token file {path}. "
            "Stop it, or give this one its own CODEVIZ_TOKEN_FILE and start its Vite server with the same variable.")
    token = secrets.token_urlsafe(32)
    os.ftruncate(fd, 0)
    os.write(fd, token.encode("ascii"))
    return token, fd


# Make the precompiled <bits/stdc++.h> (cpp_trace.precompiled_stdcxx) in the background at start, so the first visitor
# whose program includes it does not wait about 10 s for it. On by default in public mode; CODEVIZ_WARM=1/0 overrides.
WARM_AT_START = os.environ.get("CODEVIZ_WARM", "1" if PUBLIC else "0").strip().lower() in ("1", "true", "yes", "on")
# Python workers kept started and waiting (trace_capture.WarmPool), for recording and for counting each: a small run then
# skips the interpreter start and the worker's imports. Each still serves one run and ends. 2 by default in public mode.
WARM_WORKERS = int(os.environ.get("CODEVIZ_WARM_WORKERS") or (2 if PUBLIC else 0))


@asynccontextmanager
async def lifespan(_app):
    if WARM_AT_START:
        threading.Thread(target=warm_precompiled_headers, name="codeviz-warm", daemon=True).start()
    if PUBLIC:
        # Nothing to share with a local proxy: no token. But never run strangers' code outside the sandbox.
        if not sandbox.works() or sandbox.mode() == "off":
            raise RuntimeError("CODEVIZ_PUBLIC=1 needs a working sandbox, and bubblewrap cannot start one here "
                               "(see backend/README.md, Deploying). The server will not start without it.")
        os.environ["CODEVIZ_SANDBOX"] = "on"     # and if it stops working later, runs are refused, never unsandboxed
        _app.state.token = None
        keep_warm(WARM_WORKERS)
        try:
            yield
        finally:
            keep_warm(0)
        return
    token, fd = acquire_token_file(token_path())
    _app.state.token = token
    keep_warm(WARM_WORKERS)
    try:
        yield
    finally:
        keep_warm(0)
        # The file stays on exit (a leftover token opens nothing without a backend); closing the
        # descriptor releases the lock so the next backend can take over.
        _app.state.token = None
        os.close(fd)


app = FastAPI(title="Code Visualizer local backend", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)
# Traces are repetitive JSON (about 4 MB for 1,800 events), so compression pays off.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)


def fail(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def same_origin(request: Request, origin: str):
    """Is `origin` the address this request was sent to (the page this server serves)?"""
    parts = urlsplit(origin)
    return bool(parts.netloc) and parts.netloc.lower() == (request.headers.get("host") or "").lower()


def refusal(request: Request):
    """Why this request is refused (a JSON error response), or None. Local mode: a CSRF / DNS-rebinding defence, so only
    requests that came from a local page, with this session's token, get through. Public mode: pages on other sites
    (other Origins) cannot use this server from their visitors' browsers."""
    if PUBLIC:
        origin = request.headers.get("origin")
        if origin is not None and not same_origin(request, origin) and origin not in allowed_origins():
            return fail(403, "bad_origin", "This page is not allowed to call this server.")
        return body_refusal(request)
    host = urlsplit("//" + (request.headers.get("host") or "")).hostname  # drops the port, handles [::1]
    if host not in LOCAL_HOSTS:
        return fail(403, "bad_host", "This server only answers requests addressed to localhost.")
    origin = request.headers.get("origin")
    if origin is not None and origin not in allowed_origins():
        return fail(403, "bad_origin", "This page is not allowed to call the local backend.")
    token = getattr(request.app.state, "token", None)
    if token is not None and not hmac.compare_digest(
            (request.headers.get(TOKEN_HEADER) or "").encode(), token.encode()):
        return fail(401, "bad_token", "Missing or wrong session token. Use the page served by npm run dev "
                                      "(or npm run preview) from this repository, and restart both after restarting the backend.")
    return body_refusal(request)


def body_refusal(request: Request):
    if request.method == "POST":
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return fail(415, "bad_content_type", "Send application/json.")
        length = request.headers.get("content-length")
        if length is None or not length.isdigit() or int(length) > MAX_BODY_BYTES:
            return fail(413, "too_large", "Request body is missing a length or is too large.")
    return None


class Guard:
    """The guard as a plain ASGI middleware. It reads headers only, and passes the connection through untouched, so an
    endpoint can notice when the browser goes away (run_cancellable). Starlette's @app.middleware("http") wrapper hid
    that disconnect, and a cancelled run kept going to its time limit."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            if PUBLIC:
                send = with_security_headers(send)
            request = Request(scope)
            refused = refusal(request)
            if refused is not None:
                return await refused(scope, receive, send)
            if PUBLIC and scope["path"].startswith("/api/"):
                send = with_visitor(request, send)
        await self.app(scope, receive, send)


SECURITY_HEADERS = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"), (b"content-security-policy", b"frame-ancestors 'none'")]


def with_security_headers(send):
    async def wrapped(message):
        if message["type"] == "http.response.start":
            message = dict(message, headers=[*message.get("headers", []), *SECURITY_HEADERS])
        await send(message)
    return wrapped


def visitor_signature(ident):
    return base64.urlsafe_b64encode(hmac.new(VISITOR_SECRET, ident.encode(), hashlib.sha256).digest()[:18]).decode()


def visitor_from(cookie):
    """The visitor id in a cookie value made by with_visitor, or None (no cookie, a forged one, or one signed with
    another secret, for example before a restart)."""
    ident, _, signature = (cookie or "").partition(".")
    if ident and signature and hmac.compare_digest(signature.encode(), visitor_signature(ident).encode()):
        return ident
    return None


def with_visitor(request: Request, send):
    """Public mode: name the browser behind this request, so visitors who share one network address are limited one by
    one. A valid cookie names the visitor. Without one (a first visit, an old or forged cookie, or a client that drops
    cookies) a new anonymous id is made and set on the answer; such a client is a new visitor each time, so it is the
    per-address limits that bound it. The page asks /api/health when it opens, so a browser has its cookie before
    its first run."""
    ident = visitor_from(request.cookies.get(VISITOR_COOKIE))
    if ident is not None:
        request.state.visitor = ident
        return send
    ident = secrets.token_urlsafe(16)
    request.state.visitor = ident
    cookie = (f"{VISITOR_COOKIE}={ident}.{visitor_signature(ident)}; Path=/api; Max-Age=31536000; HttpOnly; SameSite=Lax"
              + ("; Secure" if request.scope.get("scheme") == "https" else ""))

    async def wrapped(message):
        if message["type"] == "http.response.start":
            message = dict(message, headers=[*message.get("headers", []), (b"set-cookie", cookie.encode())])
        await send(message)
    return wrapped


app.add_middleware(Guard)   # added after GZip, so it runs first, as the decorator did


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    return fail(422, "invalid_request", f"{where}: {first.get('msg', 'invalid value')}")


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Last line of defence for any route: log the details here, send the client only a generic JSON error.
    A traceback in a response would leak file paths and internals once this runs anywhere but your own machine."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return fail(500, "internal_error", "Something went wrong on the server. Try again.")


class TraceRequest(BaseModel):
    # Bounds mirror trace_capture.capture(); it re-validates them, this gives early clear errors.
    source: str = Field(max_length=65536)
    stdin: str = Field(default="", max_length=8192)
    language: Literal["python", "cpp"] = "python"
    timeout: Optional[float] = Field(default=None, ge=0.05, le=10)   # default: 2 s Python; C++ by step limit (cpp_default_timeout)
    max_events: int = Field(default=500, ge=1, le=10000)   # C++ at most CPP_MAX_EVENTS (checked in trace())
    pooled: bool = False   # answer in the compact form (node-pool/2 or /3) when it is smaller; default is the plain 1.0 shape
    start_line: Optional[int] = Field(default=None, ge=1, le=100000)   # record only from the first time this line is about to run


CPP_MAX_EVENTS = 2000


def python_default_timeout(max_events):
    """Python records 10,000 steps in 0.3 s (a few numbers visible) to 2.5 s (a 250-node list visible): 2 s covers 2,000
    steps of anything, 5 s covers 10,000."""
    return 2.0 if max_events <= 2000 else 5.0


def cpp_default_timeout(max_events):
    """C++ records at about 2-3 ms a step under gdb, plus about half a second to build and start. 5 s covers 500 steps;
    beyond that 5 s ran out before the step limit (2,000 steps took 4.4-4.8 s), so the run ended as a timeout instead of
    "stopped after N steps". The largest allowed limit then: 10 s."""
    return 5.0 if max_events <= 500 else 10.0


class CountRequest(BaseModel):
    # One counting run for the growth estimate: no recording, just line runs and calls (trace_capture.count, cpp_trace.count_cpp).
    source: str = Field(max_length=65536)
    stdin: str = Field(default="", max_length=8192)
    language: Literal["python", "cpp"] = "python"
    timeout: float = Field(default=5.0, ge=0.05, le=10)
    max_lines: int = Field(default=20_000_000, ge=1, le=50_000_000)   # Python only; C++ counts at native speed


def cpp_status():
    """Is the C++ toolchain installed? Looked up on every call so installing gdb needs no restart."""
    gdb, gpp = find_tools()
    out = {"available": bool(gdb and gpp), "gpp": bool(gpp), "gdb": bool(gdb), "gcov": bool(gpp and find_gcov(gpp))}
    if NATIVE_WINDOWS:
        out["unsupported_platform"] = True   # not a missing install: C++ mode needs Linux or WSL2
    return out


@app.get("/api/health")
def health():
    return {"status": "ok", "python": sys.version.split()[0], "max_concurrent_runs": MAX_CONCURRENT_RUNS, "cpp": cpp_status(),
            "public": PUBLIC, "sandbox": sandbox.status(), "cache": _cache.status(), "warm_workers": WARM_WORKERS}


def title_of(stem: str) -> str:
    return stem.replace("_", " ")


@app.get("/api/examples")
def examples():
    """Built-in example programs. The ids are file names without .py; sources are plain text."""
    found = {}
    for folder in EXAMPLE_DIRS:
        for path in sorted(folder.glob("*.py")):
            if path.stem not in found and path.stat().st_size <= 65536:
                found[path.stem] = path
    stdin = {"08_stdout_input": "Ada\n"}  # the one baseline program that reads input
    items = [{"id": stem, "title": title_of(stem), "source": path.read_text(encoding="utf-8"),
              "stdin": stdin.get(stem, ""), "language": "python"} for stem, path in sorted(found.items())]
    for path in sorted(CPP_EXAMPLE_DIR.glob("*.cpp")):
        if path.stat().st_size <= 65536:
            items.append({"id": "cpp_" + path.stem, "title": "C++ " + title_of(path.stem), "source": path.read_text(encoding="utf-8"),
                          "stdin": "", "language": "cpp"})
    return {"examples": items}


class Visitors:
    """Public mode: how many runs each visitor and each network address have going, and have started in the last minute.

    A visitor is one browser, named by its cookie (with_visitor). Each visitor has small limits (RUNS_PER_CLIENT,
    RUNS_PER_MINUTE) and each address large ones (RUNS_PER_ADDRESS, RUNS_PER_ADDRESS_MINUTE), so a class behind one
    campus address is not limited as if it were one person, while one address still cannot take the whole server.
    Behind a proxy, start uvicorn with --proxy-headers --forwarded-allow-ips=<the proxy> so the address is the
    visitor's, not the proxy's."""
    def __init__(self):
        self.lock = threading.Lock()
        self.running = {}
        self.recent = {}

    @staticmethod
    def limits(visitor, address):
        """(key, runs at once, runs per minute, message when busy, message when rate limited) for each limit a run counts
        against."""
        return [(("visitor", visitor), RUNS_PER_CLIENT, RUNS_PER_MINUTE,
                 f"You already have {RUNS_PER_CLIENT} runs going. Wait for one to finish.",
                 f"You started {RUNS_PER_MINUTE} runs in the last minute. Wait a moment and try again."),
                (("address", address), RUNS_PER_ADDRESS, RUNS_PER_ADDRESS_MINUTE,
                 f"{RUNS_PER_ADDRESS} runs are already going from your network. Try again in a moment.",
                 f"{RUNS_PER_ADDRESS_MINUTE} runs were started from your network in the last minute. Wait a moment and try again.")]

    def admit(self, visitor, address):
        """None when the run may start now (and it is counted for the visitor and the address), else the error response.
        A refused run counts against nothing."""
        now = time.monotonic()
        limits = self.limits(visitor, address)
        with self.lock:
            for key, at_once, per_minute, busy, rate_limited in limits:
                times = [t for t in self.recent.get(key, ()) if now - t < 60]
                self.recent[key] = times
                if len(times) >= per_minute:
                    return fail(429, "rate_limited", rate_limited)
                if self.running.get(key, 0) >= at_once:
                    return fail(429, "busy", busy)
            for key, *_ in limits:
                self.recent[key].append(now)
                self.running[key] = self.running.get(key, 0) + 1
            if len(self.recent) > 10000:                 # forget visitors and addresses quiet for a minute
                self.recent = {k: v for k, v in self.recent.items() if v and now - v[-1] < 60 or k in self.running}
            return None

    def leave(self, visitor, address):
        with self.lock:
            for key in (("visitor", visitor), ("address", address)):
                left = self.running.get(key, 1) - 1
                if left > 0:
                    self.running[key] = left
                else:
                    self.running.pop(key, None)


_visitors = Visitors()


def client_of(request: Request):
    return request.client.host if request.client else "unknown"


def visitor_of(request: Request):
    """The visitor named by with_visitor; a request it did not see counts as its address alone."""
    return getattr(request.state, "visitor", None) or "address:" + client_of(request)


def admit(request: Request):
    """None when this request may go on (call leave afterwards), else the error response: runs switched off, or (public
    mode) the visitor's or the network's limits reached. An answer from the repeat-run cache counts against the visitor's
    limits too, though it needs no slot."""
    if sandbox.refused():
        return fail(503, "sandbox_unavailable", "Runs are switched off: the sandbox they need is not working on this server.")
    if PUBLIC:
        return _visitors.admit(visitor_of(request), client_of(request))
    return None


def leave(request: Request):
    if PUBLIC:
        _visitors.leave(visitor_of(request), client_of(request))


async def wait_for_slot(request: Request):
    """Take one of the server's run slots: None when taken (release _slots afterwards), else the error response. Local
    mode: a free slot or 429 at once. Public mode: a wait of up to QUEUE_SECONDS, given up when the browser leaves."""
    deadline = time.monotonic() + QUEUE_SECONDS
    while not _slots.acquire(blocking=False):
        if time.monotonic() >= deadline or await request.is_disconnected():
            return fail(429, "busy", f"{MAX_CONCURRENT_RUNS} runs are already in progress. Try again in a moment.")
        await asyncio.sleep(0.1)
    return None


_cache = RunCache(CACHE_MB * 1024 * 1024)


def cache_key(endpoint, language, source, *rest):
    """The repeat-run cache's key for this run, or None when it must run every time (cache off, or a program that reads
    the clock or random numbers)."""
    if not _cache.on or unstable(language, source):
        return None
    return RunCache.key(endpoint, language, source, *rest)


def packed_response(request: Request, packed, timing, hit):
    """An answer kept gzip-compressed: sent as it is to a browser that accepts gzip (all do), so neither a repeat nor the
    first run compresses it twice; unpacked for a client that does not."""
    headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding", "X-Codeviz-Cache": "hit" if hit else "miss"}
    if timing:
        headers["Server-Timing"] = timing
    if "gzip" in (request.headers.get("accept-encoding") or "").lower():
        return Response(packed, media_type="application/json", headers=dict(headers, **{"Content-Encoding": "gzip"}))
    return Response(gzip.decompress(packed), media_type="application/json", headers=headers)


async def answer(request: Request, key, run):
    """Run a program once and answer, through the repeat-run cache when `key` is not None. `run()` returns an error
    response, or (the run's status, the answer's JSON text, a Server-Timing value or None)."""
    refused = admit(request)
    if refused is not None:
        return refused
    try:
        done = None
        while key is not None:
            packed = _cache.get(key)
            if packed is not None:
                return packed_response(request, packed, "cache;desc=hit", hit=True)
            done = await _cache.lead_or_wait(key)        # an identical run already going: wait for it, then look again
            if done is not None:
                break
        try:
            refused = await wait_for_slot(request)
            if refused is not None:
                return refused
            try:
                result = await run()
            finally:
                _slots.release()
            if isinstance(result, Response):
                return result
            status, body, timing = result
            if done is None:
                headers = {"Cache-Control": "no-store", **({"Server-Timing": timing} if timing else {})}
                return Response(body, media_type="application/json", headers=headers)
            packed = await run_in_threadpool(pack, body)
            if status in KEPT_STATUSES:
                _cache.put(key, packed)
            return packed_response(request, packed, timing, hit=False)
        finally:
            if done is not None:
                _cache.finish(key, done)
    finally:
        leave(request)


async def run_cancellable(request: Request, work):
    """Run `work(cancel)` in a worker thread. While it runs, watch the connection: when the browser goes away (Cancel,
    a closed tab, a page reload), set `cancel`, and the launchers kill the program's process group at once. Before this,
    a cancelled run kept its slot and its CPU until its own time limit, and with two slots it could block the next run."""
    cancel = threading.Event()

    async def watch():
        while not cancel.is_set():
            if await request.is_disconnected():
                cancel.set()
                return
            await asyncio.sleep(0.2)

    watcher = asyncio.create_task(watch())
    try:
        return await run_in_threadpool(work, cancel)
    finally:
        watcher.cancel()


COMPARE_BELOW = 2_000_000
ALWAYS_COMPARE_BELOW = 64_000


def smaller_python(compact):
    """The Python recorder writes the compact form while it runs. For a run whose visible state is a few numbers there is
    nothing to share and the compact form is no smaller, so send the plain one then. Rebuilding the plain form to compare
    costs about 10 ms per MB of it (35 ms for the 1,806-step loop example), so it is done only when the answer is in
    doubt: a small text, or a run without heap objects (only frames to share, and those change at every step). A run with
    heap objects shares them between steps, and its compact form was the shorter one in every example (2-6 times)."""
    if len(compact) >= COMPARE_BELOW:
        return compact
    if len(compact) >= ALWAYS_COMPARE_BELOW and '"node_pool":[]' not in compact:   # quotes inside strings are escaped
        return compact
    try:
        plain = json.dumps(trace_pool.decode(json.loads(compact)), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    except (ValueError, KeyError, IndexError, TypeError):
        return compact
    return plain if len(plain) <= len(compact) else compact


@app.post("/api/trace")
async def trace(req: TraceRequest, request: Request):
    """Run the tracer once and return the canonical trace (codeviz.trace/1.0) unchanged.

    The tracer's own statuses (error, timeout, trace_limit...) come back as HTTP 200 with that
    status inside the trace: a run that failed is still a recording the UI can replay.
    HTTP errors are reserved for requests that never reached the tracer.
    """
    if req.language == "cpp" and req.max_events > CPP_MAX_EVENTS:
        return fail(422, "invalid_request", f"max_events: C++ records at most {CPP_MAX_EVENTS} steps (about 1 ms each under gdb)")
    timeout = req.timeout or (cpp_default_timeout if req.language == "cpp" else python_default_timeout)(req.max_events)

    async def run():
        started = time.perf_counter()
        try:
            if req.language == "cpp":
                result = await run_cancellable(request, lambda cancel: capture_cpp(
                    req.source, req.stdin, timeout, req.max_events, start_line=req.start_line, cancel=cancel))
            else:
                result = await run_cancellable(request, lambda cancel: capture(
                    req.source, req.stdin, timeout, req.max_events, as_json=True, pooled=req.pooled, start_line=req.start_line, cancel=cancel))
        except sandbox.SandboxUnavailable:
            return fail(503, "sandbox_unavailable", "Runs are switched off: the sandbox they need is not working on this server.")
        except ValueError as exc:  # size limits checked in bytes by the launchers
            return fail(413, "too_large", str(exc))
        except Exception as exc:  # a launcher bug must not take the server down: report it, stay up
            log.exception("Tracer failed (language=%s)", req.language)
            return fail(500, "tracer_failed", f"The tracer failed unexpectedly ({type(exc).__name__}). The server is still running; try again.")
        captured = time.perf_counter()
        # json.dumps directly: returning the dict would make FastAPI walk all ~100k values first.
        if isinstance(result, str):
            status = status_of(result)
            body = smaller_python(result) if req.pooled else result
        else:
            status = result.get("status")
            if req.pooled:
                body = trace_pool.smaller(result)[0]        # C++: compact form made here, when it is smaller
            else:
                body = json.dumps(result, ensure_ascii=True, allow_nan=False)
        encoded = time.perf_counter()
        return status, body, f"capture;dur={(captured - started) * 1000:.1f}, encode;dur={(encoded - captured) * 1000:.1f}"

    return await answer(request, cache_key("trace", req.language, req.source, req.stdin, timeout, req.max_events, req.pooled,
                                           req.start_line), run)


@app.post("/api/count")
async def count_run(req: CountRequest, request: Request):
    """Run a program once without recording and return its counts (status, lines, calls, per_line, functions).

    The growth estimate calls this once per input size. Like /api/trace, a program's own failure (an exception, a
    timeout, a crash) comes back as HTTP 200 with that status; HTTP errors are for requests that never ran."""
    async def run():
        try:
            if req.language == "cpp":
                result = await run_cancellable(request, lambda cancel: count_cpp(req.source, req.stdin, req.timeout, cancel=cancel))
            else:
                result = await run_cancellable(request, lambda cancel: count(req.source, req.stdin, req.timeout, req.max_lines, cancel=cancel))
        except sandbox.SandboxUnavailable:
            return fail(503, "sandbox_unavailable", "Runs are switched off: the sandbox they need is not working on this server.")
        except ValueError as exc:
            return fail(413, "too_large", str(exc))
        except Exception as exc:  # a launcher bug must not take the server down
            log.exception("Counter failed (language=%s)", req.language)
            return fail(500, "counter_failed", f"The counter failed unexpectedly ({type(exc).__name__}). The server is still running; try again.")
        return result.get("status"), json.dumps(result, ensure_ascii=True, allow_nan=False), None

    return await answer(request, cache_key("count", req.language, req.source, req.stdin, req.timeout, req.max_lines), run)


# Public mode: the built frontend (npm run build) from the same address, so the page and /api share one origin. Mounted
# last, so every /api route above wins.
if PUBLIC and STATIC_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
