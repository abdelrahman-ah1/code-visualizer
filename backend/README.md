# Backend (Milestone 4)

A small FastAPI server that runs the existing tracer once and returns the trace JSON. It does no layout and keeps no state. The browser replays the result.

**Two modes.** *Local* (the default) is for one person on their own computer: the server binds to `127.0.0.1`, refuses any request whose Host or Origin is not local, and needs this session's token. *Public* (`CODEVIZ_PUBLIC=1`, see [Deploying](#deploying)) is a server for anyone: every run is sandboxed, visitors are limited, and the server will not start without a working sandbox. Runs are sandboxed in local mode too whenever bubblewrap is installed ([Sandbox](#sandbox)); without it, local runs can read your files and use the network, so run only trusted programs.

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
| `GET /api/health` | `{status, python, max_concurrent_runs, cpp: {available, gpp, gdb, gcov}, public, sandbox, cache: {on, entries, bytes, max_bytes, hits, misses, waits}, warm_workers}` |
| `GET /api/examples` | `{examples: [{id, title, source, stdin}]}`, from `fixtures/`, `frontend/programs/`, `backend/examples/` |
| `POST /api/trace` with JSON `{source, stdin?, language?, timeout?, max_events?, start_line?}` | the trace, exactly as `trace_capture.capture()` returns it (`codeviz.trace/1.0`) |
| `POST /api/count` with JSON `{source, stdin?, language?, timeout?, max_lines?}` | one counting run, no recording: `{status, lines, calls, per_line, functions, ms}` (`trace_capture.count()` for Python, `cpp_trace.count_cpp()` for C++ with gcov). Used by the growth estimate, once per input size |

Limits: source up to 64 KiB, stdin up to 8 KiB, `timeout` 0.05 to 10 seconds (default for Python 2 up to 2,000 steps and 5 above; for C++ 5 up to 500 steps and 10 above, so a long run stops at its step limit, not its time limit), `max_events` 1 to 10,000 for Python and 1 to 2,000 for C++ (default 500; C++ steps cost about 1 ms each under gdb), `pooled` (answer in the compact form when it is smaller, see [Speed and cancelling](#speed-and-cancelling)), `start_line` 1 to 100000 (default: record from the beginning; with it, recording starts the first time that line is about to run, see `TRACE_FORMAT.md`). A run that fails inside the tracer (`error`, `timeout`, `trace_limit`, `output_limit`, `unsupported`, `worker_error`) still returns HTTP 200: the status is inside the trace and the UI replays whatever was recorded. HTTP errors mean the request never reached the tracer:

| Status | `error.code` | When |
|---|---|---|
| 401 | `bad_token` | Missing or wrong session token (see below) |
| 403 | `bad_host`, `bad_origin` | Host is not localhost / 127.0.0.1 / ::1, or the Origin is not an allowed page |
| 413 | `too_large` | body over 300 kB, or source/stdin over their byte limits |
| 415 | `bad_content_type` | POST that is not `application/json` |
| 422 | `invalid_request` | missing or out-of-range field |
| 429 | `busy`, `rate_limited` | more than `CODEVIZ_MAX_RUNS` (default 2) runs at once; in public mode also a visitor's or a network address's limits ([Deploying](#deploying)) |

Allowed Origins are the Vite dev and preview servers on `127.0.0.1` and `localhost` (ports 5173, 4173). Add more with `CODEVIZ_ORIGINS=http://127.0.0.1:3000,...`.

**Session token.** At startup the server makes a random token and writes it to `.codeviz-token` in the repository root (readable only by your user; `CODEVIZ_TOKEN_FILE` changes the path). The backend holds an exclusive lock on that file while it runs (the system releases it if the backend crashes), so only one backend can use a token file: a second one stops at startup with a message telling you to give it its own `CODEVIZ_TOKEN_FILE` (and to start its Vite server with the same variable). The file stays after exit and the next backend replaces its token. A request without the token gets 401, so a web page that reaches port 8000 directly, or another local app on an allowed port, cannot run code. It does not stop programs already running as your user, which can read the file.

**Counting runs** (`/api/count`) use the same checks and the same limit on runs at once. Status is `ok`, `error` (the program raised, crashed or did not compile), `limit` (more than `max_lines` line runs; Python, default 20 million, at most 50 million), `timeout`, `unsupported` or `worker_error`, again in an HTTP 200. A Python line counts each time it starts; a C++ line count is how often its code ran, from the compiler's own counters (a `--coverage` build run natively, read by the gcov matching the g++). A C++ program's own exit code is reported as `exit_code` and does not make the run fail. Output is discarded.

Every trace response carries `Server-Timing: capture;dur=..., encode;dur=...` (`cache;desc=hit` for an answer from the repeat-run cache), and is gzip-compressed when the browser accepts it. With the cache on, answers also carry `X-Codeviz-Cache: hit` or `miss`.

## Speed and cancelling

- **Repeat-run cache** (`backend/run_cache.py`). The same program with the same input and limits gives the same
  recording, so a repeat of a `/api/trace` or `/api/count` request is answered from memory: a class example opened by
  100 students costs one run. Identical requests that arrive while the first is still running wait for it instead of
  starting their own. Only finished answers are kept (`ok`, `error`, `trace_limit`, `output_limit`, `unsupported`, and
  `/api/count`'s `limit`), never a `timeout` or `worker_error`. Programs that read the clock or random numbers are
  always run: in Python an import of `random`, `time`, `datetime`, `secrets`, `uuid` or `os`, a dynamic import, `exec`
  or `eval`; in C++ a call such as `rand(` or `time(`, or `<random>`, `<chrono>` or `<ctime>`. Answers are kept
  gzip-compressed and sent as they are to browsers (all accept gzip), least recently used dropped first, within
  `CODEVIZ_CACHE_MB` (default 64 in public mode, 0 = off in local mode, where a program may read your own files). The
  cache is in the server's memory, so a restart empties it. A cached answer still counts against a visitor's limits,
  but needs no run slot. Measured on a public server: a 35-step Python run 59 ms the first time, 1.0 ms after; a
  1,806-step run 204 ms, then 1.0 ms; a C++ linked list 431 ms, then 1.3 ms.
- **Warm workers** (`trace_capture.WarmPool`). A Python run used to start a new interpreter in a new sandbox and load
  the worker's imports, about 30 ms of a 46 ms small run. Now `CODEVIZ_WARM_WORKERS` workers (default 2 in public
  mode, 0 locally) for recording and as many for counting are started ahead of time, exactly as a run would start them:
  the same sandbox, their own new temporary folder and session. Each loads its imports and waits on a pipe; a run
  writes its request into that worker's folder and sends "go", then the worker applies its limits and runs as before,
  with `/dev/null` put in place of the pipe so the program reads only the request's input. Every worker serves one run
  and ends, so runs share nothing, and a replacement starts in the background. A worker started under other settings
  (sandbox mode, environment) is thrown away instead of used. Measured on a public server with the cache off: a 35-step
  run went from 48 ms to 14 ms, a 1,806-step run from 202 ms to 164 ms, and a counting run from 33 ms to 8 ms. One
  long-lived thread per pool starts the workers: bwrap's `--die-with-parent` ends a worker when the *thread* that
  started it ends, so workers started from short-lived threads were killed, some in the middle of a run.
- **Lean worker start.** A warm worker saves waiting, not processor time: every run still starts an interpreter, so
  what that costs bounds how many runs a server can take. Two costs are gone. The workers ran as scripts, so Python
  compiled `worker.py` (700 lines) on every run, about 12 ms; the launcher now compiles each worker once per server
  process and a two-line stub runs that compiled form (`trace_capture._compiled`), with the script's own name in
  tracebacks and `sys.argv`. And the workers imported `json`, `ast`, `pathlib` and `collections`, which load `re`,
  `enum`, `functools` and more, about 10 ms; they now use only modules built into the interpreter (`_json`, `_ast`,
  `_collections`, `marshal`) and read their request as `request.marshal`. A program that imports one of those
  modules still can, and pays for it itself. A small run fell from about 56 ms to about 25 ms of processor time, and
  4 cores went from 77 to 140 small runs a second through the server.
- **C++ build cache.** A C++ run compiles the program twice (the traced build and the memory-check build), and the growth
  estimate compiles once per input size. Identical builds are reused: the same source, compiler and flags give the same
  folder (a hash) under the system temporary folder, or `CODEVIZ_BUILD_CACHE`; `CODEVIZ_BUILD_CACHE=off` compiles every
  time. The 64 most recently used builds are kept. Measured: a 5-step program went from 750 ms to about 340 ms on its
  second run, and a growth count from 109 ms to 44 ms. Each run still has its own folder for input, output and the
  recording; a coverage build's counters go there too (`GCOV_PREFIX`), so runs of one build never share counters.
- **Precompiled `<bits/stdc++.h>`.** Contest-style programs include the whole standard library, which took about a
  second to compile for every new program. It is compiled once per compiler and kind of build (traced, memory check,
  counting) into the build cache folder (`pch-*`, about 110 MB each) and used only by programs that include it
  themselves, so what compiles does not change (a test checks the recording is identical). A new program with it went
  from about 2.7 s to about 1.0 s. Public mode makes them in the background at start (`CODEVIZ_WARM=1/0` overrides;
  about 10 s of one processor); otherwise the first program that needs one makes it.
- **Smaller costs per C++ run.** Tool versions are read once per tool instead of every run, the line table read with
  objdump is kept beside a cached build, and finished tools are noticed at once instead of on a 20 ms tick: a repeat run
  of a small program went from about 500 ms to about 375 ms.
- **Statically linked traced build.** gdb spent about 115 ms of every traced run loading and following the shared
  libraries while the program started (the dynamic loader, libc, libstdc++, libm). The traced build is now linked with
  `-static`, so there are none: a 4-step program went from 268 ms to 99 ms (120 ms through a sandboxed public
  server), and the linked-list example from 431 ms to 184 ms through that server. The program's own debug information
  is unchanged, and the libraries' code inside it has none, as before. gdb used to load
  libstdc++'s own printers (which draw strings, vectors, maps...) along with the shared libstdc++; the worker now
  registers them itself, from the folder libstdc++'s auto-load script names. The memory-check build stays dynamic (the
  sanitizers need it). A program that reads memory after freeing it, or an uninitialised array, may show different
  garbage than before: that value was never defined. What remains is mostly gdb itself (about 50 ms to start, the rest
  running the program step by step).
- **Memory check beside the traced build.** The memory-check build used to start only after the traced build had
  finished, so a new program waited for two compiles one after the other. It now starts at once, in parallel (both
  builds write the program's files into the shared build folder by replacing them whole, so neither compiler can read
  a half-written file; a program that does not compile stops the check). The traced build is linked with gold when it
  is installed (about 70 ms faster than the default linker). A new program with `<bits/stdc++.h>` went from about
  960 ms to about 560 ms.
- **The C++ recorder compiled once.** gdb compiled `cpp_gdb_worker.py` (1,700 lines) on every run, about 20 ms. It is
  now compiled once per recorder version and gdb, by gdb's own Python (which may not be the server's), and kept beside
  the builds (`gdb-worker-*.marshal`); gdb runs that, or reads the file as before if compiling failed. The recorder
  also keeps the program's output files open instead of opening them at every step.
- **Compact answers.** With `pooled: true` (the page always asks), a recording is sent in the compact form
  (`node-pool/2` or `/3`, `TRACE_FORMAT.md`) when that is smaller, for both languages; otherwise in the plain form. The
  Python recorder writes the compact form as it runs; a C++ recording is converted after the run (`trace_pool.py`). Over
  51 C++ test programs, 5.9 MB plain became 0.94 MB. A run whose visible state is a few numbers has nothing to share and
  is sent plain. Finding out means rebuilding the plain form (about 10 ms per MB of it), so for Python it is done only
  when the answer is in doubt: a compact text under 64 kB, or a run without heap objects. A larger run with heap objects
  shares them between steps and is sent compact (2 to 6 times smaller in every example); this took 35-50 ms off the
  1,806-step loop. With it, Python runs may record up to 10,000 steps: a 10,000-step run over a 250-node list is 7 MB
  compact (36 MB plain) and opens in the viewer in about 0.7 s.
- **C++ time limit.** Without a `timeout`, C++ gets 5 s up to 500 steps and 10 s above, so a long run stops at its step
  limit, not its time limit (2,000 steps take about 3.5 to 4.5 s under gdb).
- **Cancelling.** When the browser drops a `/api/trace` or `/api/count` request (Cancel, a closed tab, a reload), the
  server notices within about 0.2 s and kills the program's process group: the compiler, gdb, the memory-check run or the
  Python worker. The run slot is free at once instead of at the time limit. (The guard is a plain ASGI middleware for
  this: Starlette's `@app.middleware` wrapper hid the disconnect from the endpoint.)
- **Measuring.** `python -m backend.targets_bench` times each row of the launch plan's Targets table
  (`docs/LAUNCH_PLAN.md`) against a real public-mode server it starts (sandbox on, warm workers and cache as deployed,
  per-visitor limits raised for the bench), from the client side, with input no other run had so the repeat-run cache
  cannot answer. With the page built and Node installed it also times "click Run to first picture" in Chromium
  (`frontend/perf/first-picture.mjs`). `--quick` repeats less; `--json` prints one object.

## Sandbox

Every program a run starts goes through [bubblewrap](https://github.com/containers/bubblewrap) (`sandbox.py`): the
user's program, and the tools that read it (the compiler, gdb, objdump, gcov, the Python worker). Inside:

- **no network** (an empty network namespace)
- **no files but its own run**: read-only system folders (`/usr`, the Python install) and a few `/etc` files the linker
  and compiler read; no home folders, no repository, no token file. Only the run's own folders (and, for a compile, its
  build folder) are writable, plus an empty private `/tmp`
- **its own processes only** (pid namespace, new session, all capabilities dropped); everything dies with the run
- the existing limits stay: CPU time, memory and file size (rlimits), the time limit, and a kill of the whole run

`CODEVIZ_SANDBOX`: `auto` (default: sandbox when bubblewrap works here), `on` (always; runs are refused with
503 `sandbox_unavailable` if it stops working), `off`. `/api/health` reports `sandbox: {mode, active}`. Install with
`sudo apt install bubblewrap`. On Ubuntu 24.04 and later, unprivileged user namespaces are restricted by AppArmor; allow
them with `sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0` (or run as root, as in a container).
`backend/tests/test_sandbox.py` checks that a Python and a C++ program cannot connect out, read a file outside the run,
write outside it, or see other processes, and that the compiler cannot `#include` a secret file.

## Deploying

For a public server, use the `Dockerfile` at the repository root. It builds the frontend and serves it from the backend
(one address for the page and `/api`), with g++, gdb and bubblewrap installed, as a non-root user, in public mode.

```sh
docker build -t code-visualizer .
docker run -p 8000:8000 --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
           --security-opt systempaths=unconfined \
           --memory 4g --pids-limit 512 --read-only --tmpfs /tmp:size=2g,exec code-visualizer
```

The `--security-opt` let bubblewrap make its namespaces and mount a fresh `/proc` for each run inside the container
(Docker's default seccomp and AppArmor profiles block namespaces, and its masked `/proc` paths block the mount); each
run is then in its own sandbox, and the server will not start if it is not. `--memory` and `--pids-limit` cap the whole server (runs have their own
limits, but many at once add up). Put it behind an HTTPS proxy or load balancer, and set `FORWARDED_ALLOW_IPS` to the
proxy's address so the per-visitor limits see the visitor's address, not the proxy's. One container serves a few runs
at once per processor; for more traffic run more containers.

**Visitors on a shared address.** A whole campus, a lab or a mobile carrier's customers often reach the internet through
one address, so public mode does not treat an address as one person. Each browser gets an anonymous visitor cookie
(`codeviz_visitor`: a random id and its HMAC signature; `Path=/api`, `HttpOnly`, `SameSite=Lax`, and `Secure` over
HTTPS) on its first `/api` request, which the page makes when it opens (`/api/health`). The small limits are per visitor;
the address has larger ones, so a class of 30 can press Run together while one address still cannot take the whole
server. A request without a valid cookie (a first visit, a forged one, a client that drops cookies) gets a new id each
time, so the address limits are what bound it. The cookie is signed with `CODEVIZ_SECRET`, random at each start unless
set; give every server behind one address the same value. A page on another site (`CODEVIZ_ORIGINS`) does not send
the cookie, so its visitors are limited by address only.

What public mode (`CODEVIZ_PUBLIC=1`) changes:

| | Local | Public |
|---|---|---|
| Who may call it | localhost pages with the session token | anyone; pages on other sites (another `Origin`) are refused, except those in `CODEVIZ_ORIGINS` |
| Sandbox | when available | required: the server does not start without it |
| Runs at once (`CODEVIZ_MAX_RUNS`) | 2 | the number of processors (at least 2) |
| When all are busy | 429 at once | waits up to `CODEVIZ_QUEUE_SECONDS` (20) for a slot, then 429 |
| Per visitor (one browser) | no limit | `CODEVIZ_RUNS_PER_CLIENT` (2) at once, `CODEVIZ_RUNS_PER_MINUTE` (60); then 429 `busy` / `rate_limited` |
| Per network address | no limit | `CODEVIZ_RUNS_PER_ADDRESS` (32) at once, `CODEVIZ_RUNS_PER_ADDRESS_MINUTE` (600); then 429 `busy` / `rate_limited` |
| Repeat-run cache (`CODEVIZ_CACHE_MB`) | off | 64 MB ([Speed and cancelling](#speed-and-cancelling)) |
| Warm Python workers (`CODEVIZ_WARM_WORKERS`) | 0 | 2 for recording, 2 for counting |
| Frontend | the Vite dev or preview server | `frontend/dist` (or `CODEVIZ_STATIC`) from the same address |
| Headers | | `nosniff`, `no-referrer`, no framing |

## Tests and measurements

```sh
python -m unittest                                    # all Python tests (M1 + backend)
python -m unittest discover -s backend/tests -t .     # backend only
python backend/bench.py                               # backend timings (see docs/frontend/PERF_REPORT.md)
```
