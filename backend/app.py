"""M4 local backend: a thin FastAPI layer over trace_capture.capture().

What it does: receive source code, run the existing tracer once, return the trace JSON.
What it does NOT do: lay anything out, keep state between requests, or sandbox code.

LOCAL ONLY, TRUSTED PROGRAMS ONLY. Traced code runs as your OS user and can read files and
use the network. Start it bound to 127.0.0.1 (see README) and never expose it publicly.
Because a web page you visit could try to POST code to localhost, every /api request is
checked for a local Host header and, when present, an allowed Origin (see guard() below).
"""
from collections import OrderedDict
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
from pathlib import Path
import sys
import tempfile
import threading
import time
import uuid
from urllib.parse import urlsplit

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from typing import Literal, Optional

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from trace_capture import capture  # noqa: E402  (needs ROOT on sys.path first)
from cpp_trace import NATIVE_WINDOWS, capture_cpp, find_tools, tool_version  # noqa: E402
import sandbox  # noqa: E402
from backend import auth, errors, jobs, metrics  # noqa: E402
from backend.db import Store  # noqa: E402

# Where the example programs live. Each .py file is one example.
EXAMPLE_DIRS = [ROOT / "fixtures", ROOT / "frontend" / "programs", ROOT / "backend" / "examples"]
CPP_EXAMPLE_DIR = ROOT / "backend" / "cpp_examples"
# Hosts the browser may use to reach this server, and pages allowed to call it.
# The Vite dev server proxies /api, so the Origin is the dev server's address.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173",
                   "http://127.0.0.1:4173", "http://localhost:4173"]
MAX_BODY_BYTES = 300_000          # source is capped at 64 KiB and stdin at 8 KiB by capture()
MAX_CONCURRENT_RUNS = int(os.environ.get("CODEVIZ_MAX_RUNS", "2"))
# A request that finds every slot busy waits up to QUEUE_WAIT seconds for one, with at most MAX_QUEUE requests
# waiting; past either limit it gets 429 with Retry-After. Read at call time so tests (and operators) can change them.
QUEUE_WAIT = float(os.environ.get("CODEVIZ_QUEUE_WAIT", "3"))
MAX_QUEUE = int(os.environ.get("CODEVIZ_MAX_QUEUE", "8"))
# Refuse new runs (503 low_disk) when the temp folder's disk has less free space than this. Each run may write up to
# 16 MiB per recording file; the disk filling up silently broke every run in one test session.
MIN_FREE_BYTES = int(os.environ.get("CODEVIZ_MIN_FREE_MB", "512")) * 1024 * 1024
# CODEVIZ_PUBLIC=1 marks a deployment reachable by other people. It refuses to start unless user code is sandboxed.
PUBLIC = os.environ.get("CODEVIZ_PUBLIC") == "1"
# The one address people use, e.g. https://codeviz.example.org. Required in public mode: only this Host is answered
# and every POST must carry this Origin.
PUBLIC_ORIGIN = os.environ.get("CODEVIZ_PUBLIC_ORIGIN", "").rstrip("/")
# Behind a reverse proxy (Caddy, nginx) the client address is the last X-Forwarded-For entry the proxy added.
# Only trust it when the proxy is the sole way in.
TRUST_PROXY = os.environ.get("CODEVIZ_TRUST_PROXY") == "1"
DB_PATH = os.environ.get("CODEVIZ_DB") or str(ROOT / "data" / "codeviz.db")
RUNS_PER_MINUTE = int(os.environ.get("CODEVIZ_RUNS_PER_MINUTE", "20"))        # per signed-in user
IP_RUNS_PER_MINUTE = int(os.environ.get("CODEVIZ_IP_RUNS_PER_MINUTE", "60"))  # per client address (a classroom shares one)
RUNS_PER_DAY = int(os.environ.get("CODEVIZ_RUNS_PER_DAY", "500"))             # per user, rolling 24 hours
# Wrong invite codes per address per minute, so codes cannot be guessed. Successful sign-ups do not count: a whole
# class behind one school network must be able to join in the same minute.
INVITE_TRIES_PER_MINUTE = int(os.environ.get("CODEVIZ_INVITE_TRIES_PER_MINUTE", "10"))
# Scaled-out mode: with a Redis URL, runs go through a job queue to runner processes (backend/runner.py), and the
# result cache and rate limits are shared by every API process. Without it, this process records runs itself.
REDIS_URL = os.environ.get("CODEVIZ_REDIS_URL", "")
if REDIS_URL:
    from backend.shared import Shared, SharedRateLimiter
    shared = Shared(REDIS_URL)
    user_runs = SharedRateLimiter(shared, "user", RUNS_PER_MINUTE, 60)
    ip_runs = SharedRateLimiter(shared, "ip", IP_RUNS_PER_MINUTE, 60)
    invite_tries = SharedRateLimiter(shared, "invite", INVITE_TRIES_PER_MINUTE, 60)
else:
    shared = None
    user_runs = auth.RateLimiter(RUNS_PER_MINUTE, 60)
    ip_runs = auth.RateLimiter(IP_RUNS_PER_MINUTE, 60)
    invite_tries = auth.RateLimiter(INVITE_TRIES_PER_MINUTE, 60)
# Prometheus scrapes /api/metrics with "Authorization: Bearer <this>"; without it only localhost may read metrics.
METRICS_TOKEN = os.environ.get("CODEVIZ_METRICS_TOKEN", "")
RUN_LOG_DAYS = int(os.environ.get("CODEVIZ_RUN_LOG_DAYS", "90"))   # run log entries older than this are deleted
# Shown in the page's privacy and terms notice: who runs this deployment and how to reach them.
OPERATOR = os.environ.get("CODEVIZ_OPERATOR", "")
CONTACT = os.environ.get("CODEVIZ_CONTACT", "")
STARTED_AT = time.time()
store = None    # backend.db.Store, set at startup in public mode
signer = None   # backend.auth.Signer, set at startup in public mode
BASELINE_PYTHON = (3, 12)   # traces (line numbers, steps) differ between Python versions


log = logging.getLogger("codeviz.backend")


def allowed_origins():
    extra = os.environ.get("CODEVIZ_ORIGINS", "")
    return set(DEFAULT_ORIGINS) | {o.strip() for o in extra.split(",") if o.strip()}


# One tracer run is a whole Python process. A small cap keeps a laptop responsive.
# acquire(blocking=False) means extra requests get a quick 429 instead of piling up.
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)
_waiting_lock = threading.Lock()
_waiting = 0
_running = 0   # runs holding a slot right now (for metrics)


def take_slot():
    """Wait (bounded) for a run slot. True when one was taken; the caller must release it."""
    global _waiting
    if _slots.acquire(blocking=False):
        return True
    with _waiting_lock:
        if _waiting >= MAX_QUEUE:
            return False
        _waiting += 1
    try:
        return _slots.acquire(timeout=QUEUE_WAIT) if QUEUE_WAIT > 0 else False
    finally:
        with _waiting_lock:
            _waiting -= 1


class TraceCache:
    """Recent trace bodies, so running the same program again (the examples, a re-run) answers at once.

    Keyed by everything that shapes the recording. Only results the same input reproduces are kept: never timeouts,
    tracer failures or limits that depend on machine load, and never programs that look like they use randomness,
    the clock or the environment (their next run would differ). Bounded by total bytes and by age."""

    NONDETERMINISTIC = re.compile(r"\b(random|randint|randrange|shuffle|uuid|secrets|urandom|time|datetime|clock|"
                                  r"rand|srand|random_device|mt19937|chrono|getenv|environ|hash|id)\b")
    STABLE_STATUSES = {"ok", "error", "unsupported", "trace_limit"}
    LOAD_DEPENDENT_LIMITS = {"wall_time", "step_time", "cpu_time", "memory"}

    def __init__(self, max_bytes, max_entry_bytes, ttl_seconds):
        self.max_bytes, self.max_entry_bytes, self.ttl = max_bytes, max_entry_bytes, ttl_seconds
        self.items, self.size, self.lock = OrderedDict(), 0, threading.Lock()

    @staticmethod
    def key(req):
        raw = json.dumps([req.language, req.source, req.stdin, req.timeout, req.max_events, req.pooled], ensure_ascii=True)
        return hashlib.sha256(raw.encode("ascii")).hexdigest()

    def cacheable_source(self, source):
        return not self.NONDETERMINISTIC.search(source)

    def cacheable_result(self, final):
        if final.get("status") not in self.STABLE_STATUSES:
            return False
        if (final.get("limit_hit") or {}).get("kind") in self.LOAD_DEPENDENT_LIMITS:
            return False
        # C++: the separate memory check can time out under load, which changes the findings.
        return not any(d.get("kind") == "check-timeout" for d in final.get("diagnostics") or [])

    def get(self, key):
        with self.lock:
            hit = self.items.get(key)
            if hit is None:
                return None
            body, stored = hit
            if time.monotonic() - stored > self.ttl:
                self._drop(key)
                return None
            self.items.move_to_end(key)
            return body

    def put(self, key, body):
        if len(body) > self.max_entry_bytes or self.max_bytes <= 0:
            return
        with self.lock:
            if key in self.items:
                self._drop(key)
            self.items[key] = (body, time.monotonic())
            self.size += len(body)
            while self.size > self.max_bytes and self.items:
                self._drop(next(iter(self.items)))

    def _drop(self, key):
        body, _ = self.items.pop(key)
        self.size -= len(body)

    def clear(self):
        with self.lock:
            self.items.clear()
            self.size = 0

    def stats(self):
        return self.size, len(self.items)


class SharedTraceCache(TraceCache):
    """The same rules, stored in Redis so every API process shares one cache. Redis bounds its memory
    (maxmemory with volatile-lru); max_bytes here only switches the cache on (> 0) or off."""

    def __init__(self, store, max_bytes, max_entry_bytes, ttl_seconds):
        super().__init__(max_bytes, max_entry_bytes, ttl_seconds)
        self.store = store

    def get(self, key):
        return self.store.cache_get(key) if self.max_bytes > 0 else None

    def put(self, key, body):
        if self.max_bytes > 0 and len(body) <= self.max_entry_bytes:
            self.store.cache_put(key, body, self.ttl)

    def clear(self):
        self.store.cache_clear()

    def stats(self):
        return None, None


_cache_args = dict(max_bytes=int(os.environ.get("CODEVIZ_CACHE_MB", "64")) * 1024 * 1024,
                   max_entry_bytes=8 * 1024 * 1024, ttl_seconds=float(os.environ.get("CODEVIZ_CACHE_TTL", "1800")))
cache = SharedTraceCache(shared, **_cache_args) if shared else TraceCache(**_cache_args)


final_fields = jobs.final_fields   # kept here: tests and older callers use backend.app.final_fields


def free_disk_bytes():
    try:
        return shutil.disk_usage(tempfile.gettempdir()).free
    except OSError:
        return 0


_runner_view = {"at": 0.0, "value": []}


def live_runners():
    """Heartbeats of the runners in scaled-out mode (cached for a second: metrics read it many times per scrape)."""
    if shared is None:
        return []
    now = time.monotonic()
    if now - _runner_view["at"] > 1:
        try:
            _runner_view["value"] = shared.runners()
        except Exception:
            _runner_view["value"] = []
        _runner_view["at"] = now
    return _runner_view["value"]


def sandbox_summary():
    """Is user code sandboxed? Locally: this process's sandbox. Scaled out: every live runner's, and at least one."""
    if shared is None:
        return sandbox.status()
    runners = live_runners()
    return {"mode": "runners", "available": bool(runners), "active": bool(runners) and all(r.get("sandbox") for r in runners),
            "runners": len(runners)}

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


def self_check():
    """Log what this server will run with, and warn about setups known to change recordings.
    Raises RuntimeError (the server does not start) when a public deployment would run code unsandboxed."""
    box = sandbox.status()
    if PUBLIC and not urlsplit(PUBLIC_ORIGIN).hostname:
        raise RuntimeError("CODEVIZ_PUBLIC=1 needs CODEVIZ_PUBLIC_ORIGIN, the address people use "
                           "(for example https://codeviz.example.org). Refusing to start.")
    if shared is not None:   # runners record the programs (and refuse to start unsandboxed); this process does not
        box = {"mode": "runners", "available": None, "active": None}
        if not shared.ping():
            log.warning("Redis at %s is not reachable yet; runs will be refused as busy until it is.", REDIS_URL.split("@")[-1])
    elif PUBLIC and not box["active"]:
        raise RuntimeError("CODEVIZ_PUBLIC=1 needs the sandbox: install bubblewrap (bwrap), make sure unprivileged user "
                           "namespaces are allowed, and do not set CODEVIZ_SANDBOX=off. Refusing to start.")
    if box["active"] is False:
        log.warning("User code is NOT sandboxed (CODEVIZ_SANDBOX=%s, bwrap available: %s). Run trusted programs only.",
                    box["mode"], box["available"])
    # Scaled out, this process runs no tools (runners log theirs); checking versions would need a sandbox here.
    gdb, gpp = find_tools() if shared is None else (None, None)
    log.info(json.dumps({"event": "startup", "python": sys.version.split()[0],
                         "gpp": tool_version(gpp) if gpp else None, "gdb": tool_version(gdb) if gdb else None,
                         "max_runs": MAX_CONCURRENT_RUNS, "max_queue": MAX_QUEUE, "queue_wait_s": QUEUE_WAIT,
                         "sandbox": box, "public": PUBLIC, "scaled_out": shared is not None}))
    if sys.version_info[:2] != BASELINE_PYTHON:
        log.warning("Python %s is not the %d.%d baseline: recorded line numbers and steps can differ from the "
                    "committed examples.", sys.version.split()[0], *BASELINE_PYTHON)
    if free_disk_bytes() < MIN_FREE_BYTES:
        log.warning("Less than %d MB free for recordings in %s; runs will be refused until space is freed.",
                    MIN_FREE_BYTES // 1048576, tempfile.gettempdir())


@asynccontextmanager
async def lifespan(_app):
    if not log.handlers:   # one JSON object per line on stderr, next to uvicorn's own log
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    self_check()
    if errors.init(release=os.environ.get("CODEVIZ_RELEASE")):
        log.info(json.dumps({"event": "error_reporting", "enabled": True}))
    if PUBLIC:
        global store, signer
        signer = auth.Signer(os.environ.get("CODEVIZ_SECRET_KEY", ""))   # raises (no start) without a strong key
        store = Store(DB_PATH)
        removed = store.prune_runs(time.time() - RUN_LOG_DAYS * 86400)
        if removed:
            log.info(json.dumps({"event": "run_log_pruned", "removed": removed, "older_than_days": RUN_LOG_DAYS}))
        _app.state.token = None   # public mode signs people in with invite sessions, not the local token file
        yield
        return
    token, fd = acquire_token_file(token_path())
    _app.state.token = token
    try:
        yield
    finally:
        # The file stays on exit (a leftover token opens nothing without a backend); closing the
        # descriptor releases the lock so the next backend can take over.
        _app.state.token = None
        os.close(fd)


app = FastAPI(title="Code Visualizer local backend", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)
# Traces are repetitive JSON (about 4 MB for 1,800 events), so compression pays off.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)


def fail(status, code, message, request_id=None, headers=None):
    body = {"code": code, "message": message}
    if request_id:
        body["request_id"] = request_id   # lets a user quote it in a report; the server log has the same id
    return JSONResponse({"error": body}, status_code=status, headers=headers)


REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def request_id_of(request):
    return getattr(request.state, "request_id", None)


@app.middleware("http")
async def guard(request: Request, call_next):
    """Reject requests that did not come from a local page. This is CSRF / DNS-rebinding defence.
    In public mode: only the public Host, only the public Origin, and a POST must say where it comes from."""
    host = urlsplit("//" + (request.headers.get("host") or "")).hostname  # drops the port, handles [::1]
    if request.url.path == "/api/metrics":
        # Never for browsers: a scraper with the metrics token, or someone on the server itself (no Origin).
        bearer = request.headers.get("authorization", "")
        by_token = bool(METRICS_TOKEN) and hmac.compare_digest(bearer.encode(), f"Bearer {METRICS_TOKEN}".encode())
        local = host in LOCAL_HOSTS and request.headers.get("origin") is None and request.method == "GET"
        return await call_next(request) if by_token or local else fail(404, "not_found", "Not found.")
    if PUBLIC:
        probe = request.method == "GET" and request.url.path in ("/api/health", "/api/ready") and host in LOCAL_HOSTS
        if host != urlsplit(PUBLIC_ORIGIN).hostname and not probe:   # probe: the container's own health check
            return fail(403, "bad_host", "Unknown host.")
        origin = request.headers.get("origin")
        if (origin is not None or request.method == "POST") and origin != PUBLIC_ORIGIN:
            return fail(403, "bad_origin", "This page is not allowed to call the server.")
        request.state.user = signed_in_user(request)
        return await checked_body(request, call_next)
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
    return await checked_body(request, call_next)


async def checked_body(request, call_next):
    if request.method == "POST":
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return fail(415, "bad_content_type", "Send application/json.")
        length = request.headers.get("content-length")
        if length is None or not length.isdigit() or int(length) > MAX_BODY_BYTES:
            return fail(413, "too_large", "Request body is missing a length or is too large.")
    return await call_next(request)


def signed_in_user(request):
    """The enabled user named by a valid session cookie, else None."""
    uid = signer.verify(request.cookies.get(auth.COOKIE)) if signer else None
    user = store.get_user(uid) if uid is not None and store else None
    return user if user and not user["disabled"] else None


def client_address(request):
    if TRUST_PROXY:
        forwarded = [part.strip() for part in (request.headers.get("x-forwarded-for") or "").split(",") if part.strip()]
        if forwarded:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"


def public_user(user):
    return {"id": user["id"], "label": user["label"]}


@app.middleware("http")
async def tag_request(request: Request, call_next):
    """Give every request an id (or keep a well-formed one from a proxy) and echo it back. Added after guard(), so it
    runs first and even refused requests carry it."""
    incoming = request.headers.get("x-request-id") or ""
    request.state.request_id = incoming if REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    return fail(422, "invalid_request", f"{where}: {first.get('msg', 'invalid value')}")


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Last line of defence for any route: log the details here, send the client only a generic JSON error.
    A traceback in a response would leak file paths and internals once this runs anywhere but your own machine."""
    rid = request_id_of(request)
    log.exception("Unhandled error on %s %s (request %s)", request.method, request.url.path, rid)
    metrics.errors.inc(kind="internal_error")
    errors.report(exc, request_id=rid, path=request.url.path, kind="internal_error")
    return fail(500, "internal_error", "Something went wrong on the server. Try again.", rid,
                headers={"X-Request-Id": rid} if rid else None)


class InviteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=200)


@app.get("/api/auth/me")
def me(request: Request):
    """Who is signed in. Local mode has no accounts: {"mode": "local"}. Public mode: the user, or 401 signed_out."""
    if not PUBLIC:
        return {"mode": "local"}
    user = request.state.user
    if user is None:
        return fail(401, "signed_out", "Sign in with your invite code to run programs.", request_id_of(request))
    return {"mode": "invite", "user": public_user(user)}


@app.post("/api/auth/invite")
def redeem_invite(body: InviteRequest, request: Request):
    """Turn an invite code into a session (a signed, HttpOnly cookie). Each successful use takes one seat."""
    rid = request_id_of(request)
    if not PUBLIC:
        return fail(404, "not_public", "This server has no accounts.", rid)
    address = client_address(request)
    wait = invite_tries.blocked(address)
    if wait:
        return fail(429, "rate_limited", "Too many wrong invite codes. Wait a minute and try again.", rid,
                    headers={"Retry-After": str(wait)})
    uid = store.redeem(body.code)
    if uid is None:
        invite_tries.hit(address)
        log.warning(json.dumps({"event": "invite_rejected", "request_id": rid}))
        metrics.invites_rejected.inc()
        return fail(403, "bad_invite", "That invite code is not valid, has expired or has no seats left.", rid)
    log.info(json.dumps({"event": "signed_up", "request_id": rid, "user": uid}))
    metrics.signups.inc()
    response = JSONResponse({"mode": "invite", "user": public_user(store.get_user(uid))})
    response.set_cookie(auth.COOKIE, signer.sign(uid), max_age=auth.MAX_AGE, httponly=True, samesite="lax",
                        secure=PUBLIC_ORIGIN.startswith("https://"), path="/")
    return response


@app.post("/api/auth/logout")
def logout(request: Request):
    if not PUBLIC:
        return fail(404, "not_public", "This server has no accounts.", request_id_of(request))
    response = JSONResponse({"mode": "invite", "user": None})
    response.delete_cookie(auth.COOKIE, path="/", httponly=True, samesite="lax", secure=PUBLIC_ORIGIN.startswith("https://"))
    return response


def over_limit(request, user, rid):
    """A 429 response when this public request is over a rate limit or the daily quota, else None."""
    for limiter, key, what in ((user_runs, user["id"], "runs per minute"), (ip_runs, client_address(request), "runs per minute from your network")):
        wait = limiter.hit(key)
        if wait:
            metrics.refused.inc(reason="rate_limited")
            return fail(429, "rate_limited", f"Too many {what}. Try again in {wait} s.", rid, headers={"Retry-After": str(wait)})
    if store.runs_since(user["id"], time.time() - 86400) >= RUNS_PER_DAY:
        metrics.refused.inc(reason="quota")
        return fail(429, "quota", f"You have used today's {RUNS_PER_DAY} runs. Try again tomorrow.", rid,
                    headers={"Retry-After": "3600"})
    return None


class TraceRequest(BaseModel):
    # Bounds mirror trace_capture.capture(); it re-validates them, this gives early clear errors.
    source: str = Field(max_length=65536)
    stdin: str = Field(default="", max_length=8192)
    language: Literal["python", "cpp"] = "python"
    timeout: Optional[float] = Field(default=None, ge=0.05, le=10)   # default: 2 s Python, 5 s C++
    max_events: int = Field(default=500, ge=1, le=2000)
    pooled: bool = False   # Python only: answer in node-pool/2 (each distinct node written once); default is the plain 1.0 shape


def cpp_status():
    """Is the C++ toolchain installed? Looked up on every call so installing gdb needs no restart."""
    gdb, gpp = find_tools()
    out = {"available": bool(gdb and gpp), "gpp": bool(gpp), "gdb": bool(gdb)}
    if NATIVE_WINDOWS:
        out["unsupported_platform"] = True   # not a missing install: C++ mode needs Linux or WSL2
    return out


@app.get("/api/health")
def health():
    """Liveness: the process answers. Cheap; use /api/ready to decide whether to send it work."""
    return {"status": "ok", "python": sys.version.split()[0], "max_concurrent_runs": MAX_CONCURRENT_RUNS, "cpp": cpp_status(),
            "sandbox": sandbox_summary(), "public": PUBLIC}


def temp_writable():
    try:
        with tempfile.NamedTemporaryFile(prefix="codeviz-ready-"):
            return True
    except OSError:
        return False


@app.get("/api/ready")
def ready():
    """Readiness: can this server take a run right now? 503 with the failing checks when not. C++ missing is
    reported but does not make the server unready (Python still works)."""
    if shared is not None:
        runners, reachable = live_runners(), shared.ping()
        waiting = shared.queue_length() if reachable else 0
        checks = {"redis": reachable, "runners": bool(runners),
                  "disk": any(r["free_disk"] >= r["min_free_disk"] for r in runners),
                  "queue": waiting < MAX_QUEUE, "sandbox": sandbox_summary()["active"] or not PUBLIC}
        body = {"ready": all(checks.values()), "checks": checks, "runners": len(runners),
                "slots": sum(r["concurrency"] for r in runners), "busy": sum(r["busy"] for r in runners), "waiting": waiting}
        return JSONResponse(body, status_code=200 if body["ready"] else 503)
    free = free_disk_bytes()
    box = sandbox.status()
    checks = {"disk": free >= MIN_FREE_BYTES, "temp_writable": temp_writable(), "queue": _waiting < MAX_QUEUE,
              "sandbox": box["active"] or box["mode"] == "off" and not PUBLIC}
    body = {"ready": all(checks.values()), "checks": checks, "free_disk_mb": free // 1048576,
            "waiting": _waiting, "cpp": cpp_status()}
    return JSONResponse(body, status_code=200 if body["ready"] else 503)


def _user_counts():
    if not (PUBLIC and store):
        return None
    users = store.list_users()
    return [(("active",), sum(1 for u in users if not u["disabled"])), (("disabled",), sum(1 for u in users if u["disabled"]))]


for _name, _help, _read, _labels in (
        ("codeviz_runs_in_progress", "Runs being recorded right now.",
         lambda: sum(r["busy"] for r in live_runners()) if shared else _running, ()),
        ("codeviz_run_slots", "Runs that may be recorded at once (CODEVIZ_MAX_RUNS, or the runners' total).",
         lambda: sum(r["concurrency"] for r in live_runners()) if shared else MAX_CONCURRENT_RUNS, ()),
        ("codeviz_runners", "Live runners (scaled-out mode).", lambda: len(live_runners()) if shared else None, ()),
        ("codeviz_queue_waiting", "Requests waiting for a free slot.", lambda: shared.queue_length() if shared else _waiting, ()),
        ("codeviz_queue_capacity", "Requests allowed to wait (CODEVIZ_MAX_QUEUE).", lambda: MAX_QUEUE, ()),
        ("codeviz_free_disk_bytes", "Free space where run folders are written (scaled out: the fullest runner).",
         lambda: min((r["free_disk"] for r in live_runners()), default=None) if shared else free_disk_bytes(), ()),
        ("codeviz_min_free_disk_bytes", "Below this free space runs are refused (CODEVIZ_MIN_FREE_MB).", lambda: MIN_FREE_BYTES, ()),
        ("codeviz_data_free_disk_bytes", "Free space where the database and its backups live (public mode).",
         lambda: shutil.disk_usage(os.path.dirname(DB_PATH)).free if PUBLIC else None, ()),
        ("codeviz_sandbox_active", "1 when user programs run inside the bubblewrap sandbox (scaled out: on every runner).",
         lambda: 1 if sandbox_summary()["active"] else 0, ()),
        ("codeviz_cache_bytes", "Bytes held by the in-process result cache.", lambda: cache.stats()[0], ()),
        ("codeviz_cache_entries", "Recordings held by the in-process result cache.", lambda: cache.stats()[1], ()),
        ("codeviz_users", "Accounts in the database (public mode).", _user_counts, ("state",)),
        ("codeviz_start_time_seconds", "When this server process started (unix time).", lambda: STARTED_AT, ()),
        ("codeviz_info", "Constant 1, labelled with the runtime this server records with.",
         lambda: [((sys.version.split()[0], "1" if PUBLIC else "0"), 1)], ("python", "public"))):
    metrics.registry.gauge(_name, _help, _read, _labels)


@app.get("/api/about")
def about():
    """Facts for the page's privacy and terms notice, taken from this server's own settings."""
    return {"public": PUBLIC, "operator": OPERATOR, "contact": CONTACT, "run_log_days": RUN_LOG_DAYS,
            "error_reporting": errors.enabled(), "sandbox": bool(sandbox_summary()["active"]),
            "cache_minutes": round(cache.ttl / 60) if cache.max_bytes > 0 else 0,
            "limits": {"runs_per_minute": RUNS_PER_MINUTE, "runs_per_day": RUNS_PER_DAY,
                       "time_limit_seconds": 10, "source_bytes": 65536}}


@app.get("/api/metrics")
def metrics_endpoint():
    """Prometheus text format. Reachable only with CODEVIZ_METRICS_TOKEN or from the server itself (see guard)."""
    return Response(metrics.registry.render(), media_type=metrics.CONTENT_TYPE, headers={"Cache-Control": "no-store"})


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


def dispatch(job, rid):
    """Record one job: through the runners when scaled out, else here (bounded wait for one of this process's slots)."""
    if shared is not None:
        try:
            return shared.submit(job, rid, QUEUE_WAIT, MAX_QUEUE, jobs.wait_seconds(job))
        except Exception as exc:   # Redis unreachable: nothing can run, but this is not the user's fault
            log.error(json.dumps({"event": "queue_unreachable", "request_id": rid, "error": type(exc).__name__}))
            return {"ok": False, "code": "busy"}
    if free_disk_bytes() < MIN_FREE_BYTES:
        return {"ok": False, "code": "low_disk"}
    if not take_slot():
        return {"ok": False, "code": "busy"}
    global _running
    with _waiting_lock:
        _running += 1
    try:
        return jobs.run_job(job, capture, capture_cpp)   # this module's names, so tests can swap the launchers
    finally:
        with _waiting_lock:
            _running -= 1
        _slots.release()


def refusal(result, req, rid):
    """The HTTP answer for a job that did not produce a recording."""
    code = result["code"]
    if code == "busy":
        log.warning(json.dumps({"event": "refused", "request_id": rid, "reason": "busy"}))
        metrics.refused.inc(reason="busy")
        what = "Every runner is busy" if shared is not None else f"{MAX_CONCURRENT_RUNS} runs are already in progress"
        return fail(429, "busy", f"{what}. Try again in a moment.", rid, headers={"Retry-After": "2"})
    if code == "low_disk":
        log.error(json.dumps({"event": "refused", "request_id": rid, "reason": "low_disk"}))
        metrics.refused.inc(reason="low_disk")
        return fail(503, "low_disk", "The server is low on disk space and cannot record runs right now. Try again later.",
                    rid, headers={"Retry-After": "60"})
    if code == "too_large":
        metrics.refused.inc(reason="too_large")
        return fail(413, "too_large", result.get("message", "Too large."), rid)
    if code == "sandbox_unavailable":
        log.error(json.dumps({"event": "refused", "request_id": rid, "reason": "sandbox_unavailable"}))
        metrics.refused.inc(reason="sandbox_unavailable")
        return fail(503, "sandbox_unavailable", result["message"], rid, headers={"Retry-After": "60"})
    if code == "runner_lost":
        log.error(json.dumps({"event": "runner_lost", "request_id": rid, "language": req.language}))
        metrics.errors.inc(kind="runner_lost")
        return fail(504, "runner_lost", "The run did not finish on the server in time. Try again.", rid)
    exc = result.get("exception")
    log.error("Tracer failed (language=%s, request %s)", req.language, rid, exc_info=exc)
    metrics.errors.inc(kind="tracer_failed")
    if exc is not None:   # scaled out, the runner reports its own exceptions
        errors.report(exc, request_id=rid, path="/api/trace", kind="tracer_failed", language=req.language)
    return fail(500, "tracer_failed", result.get("message", "The tracer failed unexpectedly. Try again."), rid)


@app.post("/api/trace")
def trace(req: TraceRequest, request: Request):
    """Run the tracer once and return the canonical trace (codeviz.trace/1.0) unchanged.

    The tracer's own statuses (error, timeout, trace_limit...) come back as HTTP 200 with that
    status inside the trace: a run that failed is still a recording the UI can replay.
    HTTP errors are reserved for requests that never reached the tracer.
    """
    rid = request_id_of(request)
    user = getattr(request.state, "user", None) if PUBLIC else None
    if PUBLIC:
        if user is None:
            metrics.refused.inc(reason="signed_out")
            return fail(401, "signed_out", "Sign in with your invite code to run programs.", rid)
        refused = over_limit(request, user, rid)
        if refused is not None:
            log.warning(json.dumps({"event": "refused", "request_id": rid, "reason": "rate_limited", "user": user["id"]}))
            return refused
    key = cache.key(req) if cache.cacheable_source(req.source) else None
    body = cache.get(key) if key else None
    if body is not None:
        log.info(json.dumps({"event": "run", "request_id": rid, "language": req.language, "cache": "hit", "bytes": len(body),
                             "user": user["id"] if user else None}))
        if user:
            store.record_run(user["id"], req.language, "cached", 0.0)
        metrics.runs.inc(language=req.language, status=final_fields(body).get("status", "unknown"), cache="hit")
        return Response(body, media_type="application/json", headers={"Cache-Control": "no-store", "X-Codeviz-Cache": "hit"})
    job = jobs.job_of(req)
    result = dispatch(job, rid)
    if not result.get("ok"):
        return refusal(result, req, rid)
    body, status = result["body"], result["status"]
    stored = bool(key) and cache.cacheable_result(final_fields(body))
    if stored:
        cache.put(key, body)
    capture_ms, encode_ms = result["capture_ms"], result["encode_ms"]
    metrics.runs.inc(language=req.language, status=status, cache="miss")
    metrics.run_seconds.observe(capture_ms / 1000, language=req.language)
    if user:
        store.record_run(user["id"], req.language, status, capture_ms)
    log.info(json.dumps({"event": "run", "request_id": rid, "language": req.language, "status": status,
                         "limit": result.get("limit"), "capture_ms": capture_ms, "encode_ms": encode_ms,
                         "bytes": len(body), "cache": "stored" if stored else "miss",
                         "user": user["id"] if user else None, "runner": result.get("runner")}))
    timing = f"capture;dur={capture_ms:.1f}, encode;dur={encode_ms:.1f}"
    return Response(body, media_type="application/json",
                    headers={"Server-Timing": timing, "Cache-Control": "no-store", "X-Codeviz-Cache": "miss"})
