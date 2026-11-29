# Backend (Milestone 4)

A small FastAPI server that runs the existing tracer once and returns the trace JSON. It does no layout and keeps no state. The browser replays the result.

**Local use only, trusted programs only.** The server binds to `127.0.0.1` and refuses any request whose Host or Origin is not local. On Linux with bubblewrap it sandboxes the programs it runs (see **Sandbox** below); without it, traced code runs as your user and can read files and use the network. Never expose it publicly, never bind it to `0.0.0.0`, never run other people's code: accounts and rate limits do not exist yet.

## Public mode (invite only)

`CODEVIZ_PUBLIC=1` turns the local backend into one other people can use, behind HTTPS and a reverse proxy. Local use is unchanged when it is not set.

| Variable | Meaning |
|---|---|
| `CODEVIZ_PUBLIC=1` | Public mode. The server refuses to start without the sandbox, an origin or a secret key |
| `CODEVIZ_PUBLIC_ORIGIN` | The one address people use, e.g. `https://codeviz.example.org`. Only its Host is answered (plus `GET /api/health` and `/api/ready` on localhost, for container health checks), and every POST must carry it as `Origin` |
| `CODEVIZ_SECRET_KEY` | At least 32 characters; signs session cookies. Changing it signs everyone out. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `CODEVIZ_DB` | SQLite file for invites, users and the run log (default `data/codeviz.db`, ignored by git) |
| `CODEVIZ_TRUST_PROXY=1` | Take the client address from the last `X-Forwarded-For` entry; set only when the proxy is the sole way in |
| `CODEVIZ_RUNS_PER_MINUTE` / `CODEVIZ_IP_RUNS_PER_MINUTE` / `CODEVIZ_RUNS_PER_DAY` | Limits per user (20/min), per client address (60/min) and per user per rolling day (500) |
| `CODEVIZ_INVITE_TRIES_PER_MINUTE` | Wrong invite codes per address per minute (10), so codes cannot be guessed. Successful sign-ups do not count, so a class behind one network can join at once |

**Signing in.** `POST /api/auth/invite {"code"}` uses one seat of an invite, creates a user and sets `codeviz_session`: a signed, HttpOnly, SameSite=Lax cookie (Secure on https) valid for 30 days. `GET /api/auth/me` answers `{"mode": "invite", "user"}` or 401 `signed_out` (`{"mode": "local"}` in local mode); `POST /api/auth/logout` clears the cookie. `POST /api/trace` needs a signed-in, enabled user; disabling a user signs them out at once. CSRF protection comes from SameSite cookies, JSON-only POSTs and the required Origin, with no CORS. New error codes: 401 `signed_out`, 403 `bad_invite`, 429 `rate_limited` and `quota` (all with `Retry-After`).

**Run log.** Each run is logged with user, time, language, status and duration. Program source is never stored.

**Admin.** Run these on the server with the same `CODEVIZ_DB`:

```sh
python -m backend.admin invite create --uses 30 --label "CS101 group A" --days 14   # prints the code once
python -m backend.admin invite list
python -m backend.admin invite revoke 3
python -m backend.admin user list
python -m backend.admin user disable 12
```

The page asks for the invite code when `/api/health` says `"public": true` and the visitor is not signed in; saved recordings still open without one. Rate limits are kept in memory, per server process (the multi-server setup in the deployment plan moves them to Redis).

## Scaled-out mode

With `CODEVIZ_REDIS_URL` set, the API stops recording programs itself. It puts each run on a Redis list and waits for the result; runners (`python -m backend.runner`, any number, on any machine that reaches Redis) take jobs, record them in the sandbox and push the result back (`backend/shared.py` describes the hand-off). The result cache and the rate limits move to Redis too, so several API processes behave as one. `POST /api/trace` answers exactly as before, plus 504 `runner_lost` when the runner recording a job vanishes (noticed within about 15 seconds through its heartbeat). `/api/ready` then checks Redis, live runners, their disk and sandbox; `/api/health` reports `sandbox: {mode: "runners", runners, active}`; metrics add `codeviz_runners` and count slots and busy runs across runners. Without the variable everything stays in one process, as described above.

| Variable | Meaning |
|---|---|
| `CODEVIZ_REDIS_URL` | `redis://:password@host:6379/0`. Turns on scaled-out mode (API and runners) |
| `CODEVIZ_RUNNER_CONCURRENCY` | Runs one runner records at once (default: CPU cores) |
| `CODEVIZ_MAX_QUEUE`, `CODEVIZ_QUEUE_WAIT` | Jobs waiting in total, and seconds each may wait for a runner to start it, before 429 `busy` |

Load test a deployment with `backend/loadtest.py` (see `DEPLOY.md`, "Capacity and more runners").

## Operations endpoints

| Request | Answer |
|---|---|
| `GET /api/metrics` | Prometheus text format: runs (by language, status, cache), run durations, refusals (by reason), errors, queue, disk, sandbox, cache, users. Only with `Authorization: Bearer $CODEVIZ_METRICS_TOKEN`, or from localhost without an `Origin` header; everyone else gets 404 |
| `GET /api/about` | Facts for the privacy notice: `{operator, contact, run_log_days, cache_minutes, error_reporting, sandbox, limits}` |

`CODEVIZ_SENTRY_DSN` turns on error reports to Sentry or GlitchTip (`backend/errors.py`): only the exception, stack trace, request id, path and language; never programs, bodies, cookies, headers or local variables. The admin CLI also has `activity`, `audit`, `user delete` and `backup` (see `DEPLOY.md`).

## Sandbox

On Linux, every process that runs user code (the Python worker, g++, gdb with the traced program, the sanitizer run, even `gdb --version`) is started inside [bubblewrap](https://github.com/containers/bubblewrap) by `sandbox.py`. Inside, a program sees the system's `/usr` read-only, its own work folder read-write, the one tracer script it runs read-only, and a private `/proc`, `/dev` and 16 MiB `/tmp`. It has no network, cannot see other processes, has no capabilities and runs as uid 65534. It cannot see `/home`, `/root`, the repository or the session token, and the sandbox's own root is read-only. The launchers' CPU, memory and file-size limits still apply, and on timeout everything inside is killed. Cost: about 15 ms per Python run.

| `CODEVIZ_SANDBOX` | Behaviour |
|---|---|
| `auto` (default) | Sandbox when bwrap is installed and works; otherwise run unsandboxed and log a warning |
| `on` | Always sandbox; a run gets 503 `sandbox_unavailable` if bwrap cannot be used |
| `off` | Never sandbox (trusted local use only) |

`CODEVIZ_PUBLIC=1` marks a deployment other people can reach: the server refuses to start unless the sandbox is active. `GET /api/health` and the startup log report `sandbox: {mode, available, active}`, and `/api/ready` has a `sandbox` check. bwrap needs unprivileged user namespaces; on Ubuntu 23.10+ AppArmor blocks them by default (`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, or an AppArmor profile for bwrap).

## Run it

From the repository root (Python 3.10 or newer; the project baseline is 3.12):

```sh
python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

In a second terminal: `cd frontend`, `npm ci`, `npm run dev`, and open http://127.0.0.1:5173. The page shows "Backend online" when it can reach the server. The Vite dev server forwards `/api` to port 8000. To use another port, start Vite with `CODEVIZ_BACKEND_PORT=9000 npm run dev`.

## API

| Request | Answer |
|---|---|
| `GET /api/health` | Liveness: `{status, python, max_concurrent_runs, cpp: {available, gpp, gdb}}` |
| `GET /api/ready` | Readiness: `{ready, checks: {disk, temp_writable, queue}, free_disk_mb, waiting, cpp}`; HTTP 503 when a check fails (C++ missing alone does not) |
| `GET /api/examples` | `{examples: [{id, title, source, stdin, language}]}`, from `fixtures/`, `frontend/programs/`, `backend/examples/`, `backend/cpp_examples/` |
| `POST /api/trace` with JSON `{source, stdin?, language?, timeout?, max_events?, pooled?}` | the trace (`codeviz.trace/1.0`); `language` is `python` (default) or `cpp`; `pooled: true` (Python) answers in the node-pool encoding |

Limits: source up to 64 KiB, stdin up to 8 KiB, `timeout` 0.05 to 10 seconds (default 2 for Python, 5 for C++), `max_events` 1 to 2000 (default 500). Code the parser rejects, and uncaught exceptions, come back with `error.message`, `error.line` (and `column` for syntax errors) and a matching `diagnostics` entry; see `TRACE_FORMAT.md`. A run that fails inside the tracer (`error`, `timeout`, `trace_limit`, `output_limit`, `unsupported`, `worker_error`) still returns HTTP 200: the status is inside the trace and the UI replays whatever was recorded. HTTP errors mean the request never reached the tracer:

| Status | `error.code` | When |
|---|---|---|
| 401 | `bad_token` | Missing or wrong session token (see below) |
| 403 | `bad_host`, `bad_origin` | Host is not localhost / 127.0.0.1 / ::1, or the Origin is not an allowed page |
| 413 | `too_large` | body over 300 kB, or source/stdin over their byte limits |
| 415 | `bad_content_type` | POST that is not `application/json` |
| 422 | `invalid_request` | missing or out-of-range field |
| 429 | `busy` | every run slot (`CODEVIZ_MAX_RUNS`, default 2) stayed busy for `CODEVIZ_QUEUE_WAIT` seconds (default 3), or `CODEVIZ_MAX_QUEUE` requests (default 8) were already waiting. Has `Retry-After`. |
| 500 | `tracer_failed`, `internal_error` | a bug in the launcher or server; details are in the server log only |
| 503 | `low_disk` | less than `CODEVIZ_MIN_FREE_MB` (default 512) free in the temp folder. Has `Retry-After`. |
| 503 | `sandbox_unavailable` | `CODEVIZ_SANDBOX=on` but bwrap cannot create a sandbox. Has `Retry-After`. |

Error bodies are `{"error": {"code", "message", "request_id"}}`. Every response carries `X-Request-Id` (a well-formed incoming `X-Request-Id` is kept), and the server logs one JSON line per run with the same id, the status, timings and size, so a user can quote the id in a report.

**Result cache.** Running the same program again with the same input and limits returns the stored recording at once (`X-Codeviz-Cache: hit`). Only results the same input reproduces are kept: never timeouts, tracer failures or memory/CPU limits, and never programs that mention randomness, the clock or the environment (`random`, `time`, `datetime`, `uuid`, `rand`, `chrono`, `getenv`...). Size `CODEVIZ_CACHE_MB` (default 64, 0 turns it off), age `CODEVIZ_CACHE_TTL` seconds (default 1800).

At startup the server logs the Python, g++ and gdb versions it will use, and warns when Python is not 3.12 (recordings differ between versions) or the disk is low.

Allowed Origins are the Vite dev and preview servers on `127.0.0.1` and `localhost` (ports 5173, 4173). Add more with `CODEVIZ_ORIGINS=http://127.0.0.1:3000,...`.

**Session token.** At startup the server makes a random token and writes it to `.codeviz-token` in the repository root (readable only by your user; `CODEVIZ_TOKEN_FILE` changes the path). The backend holds an exclusive lock on that file while it runs (the system releases it if the backend crashes), so only one backend can use a token file: a second one stops at startup with a message telling you to give it its own `CODEVIZ_TOKEN_FILE` (and to start its Vite server with the same variable). The file stays after exit and the next backend replaces its token. A request without the token gets 401, so a web page that reaches port 8000 directly, or another local app on an allowed port, cannot run code. It does not stop programs already running as your user, which can read the file.

Every trace response carries `Server-Timing: capture;dur=..., encode;dur=...`, and is gzip-compressed when the browser accepts it.

## Tests and measurements

```sh
python -m unittest                                    # all Python tests (M1 + backend)
python -m unittest discover -s backend/tests -t .     # backend only
python backend/bench.py                               # backend timings (see frontend/PERF_REPORT.md)
```
