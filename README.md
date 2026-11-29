# Code Visualizer

An interactive web app that records the execution of unmodified **Python** or **C++** source and replays it step by step: stack frames, variables, heap objects, references, and data structures (linked lists, arrays, trees, graphs).

Status: Milestones 1 to 6 are done. See `plan.md` for the roadmap.

> **Local use only, trusted programs only.** On Linux with `bubblewrap` installed, traced programs run in a sandbox (no network, no access to your files, see `backend/README.md`); without it they run as your OS user and can read files and use the network. An invite-only public mode with accounts and rate limits exists (`CODEVIZ_PUBLIC=1`, see `backend/README.md`), packaged for one Linux server with Docker and HTTPS in `DEPLOY.md`. Do not expose the development backend directly or run other people's code on your own computer. C++ programs are run twice (once under gdb, once natively with sanitizers), so do not run programs that are unsafe to run twice.

## How it works

```text
React + TypeScript UI  ->  FastAPI backend (127.0.0.1)  ->  Python tracer (sys.settrace)
                                                         ->  C++ tracer (g++ -g, then gdb)
                              |
                    versioned trace JSON (codeviz.trace/1.0)
                              |
                  browser replay engine and visualization
```

Replay happens entirely in the browser from saved snapshots. Stepping back never re-runs your program and cannot undo file or network effects.

## What you see while stepping

- **Source** with two markers: ▶ on the line that runs next (a `line` step is recorded *before* its line runs) and a faint → on the line that just ran.
- **What this step did**: a short plain-words list of what changed since the previous step (a variable set, an object created, a field or cell changed, output printed).
- **Structure diagram** with a **frames column** on the left: one box per call, each variable a row. Plain values are written in the row; a reference is a dot with an arrow to the object, so two names sharing one object show two arrows into one box. Hide it with the **Variables** button.
- **Index markers** under array cells for integer variables used as indexes (`i`, `lo`, `hi` ...), including "past the end".
- **Fading ghosts**: an object that dropped out at this step fades out where it was instead of vanishing.
- **Crossed-out old values**: a variable or cell whose value just changed shows its previous value crossed out, for that step only.
- **Hover linking**: pointing at a variable row or an object highlights the object, the rows that refer to it, and the matching source lines.
- **Stepping**: next/previous, **Step over** / **Back over** a call, **Step out** of the current function, breakpoints (click a line number), play with a speed choice, and a timeline with marks for calls, returns and exceptions.
- **Keyboard shortcuts**: arrows to step, Shift + arrows to step over/out, Home/End, Space to play; press **?** for the list.
- **Simple view** hides run-local IDs and side notes and names objects by their variables ("head.next" rather than "o3"). **Full detail** brings them back; the choice is remembered.
- **Details tabs**: Heap, Call stack, Watch, **Predict** (guess the next step before you see it, with a running score kept for the whole recording) and Findings (crashes, sanitizer reports, limits).
- **ⓘ notes** keep longer explanations out of the way until asked for; on the first screen, **example cards** open a recording instantly without the backend.

**Deploying for other people:** see `DEPLOY.md` (Docker Compose: Caddy for HTTPS + the sandboxed backend, invite-only sign-in, smoke test, daily backups, optional Prometheus alerts and error reports, a privacy notice).

## Quick start

Requirements: Python 3.12, Node 22.12 or newer. For C++ also `g++` and `gdb` (Linux verified; on Windows use WSL, see `WSL_SETUP.md`). Recommended on Linux: `bubblewrap` (`sudo apt install bubblewrap`), which sandboxes the programs you run.

```sh
# Backend, from the repository root
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

```sh
# Frontend, in a second terminal
cd frontend
npm ci
npm run dev        # open http://127.0.0.1:5173
```

You can also trace a Python file from the command line without any server:

```sh
python3.12 trace_capture.py fixtures/05_alias.py -o alias.trace.json
```

## Tests

```sh
pip install pytest
python -m pytest -q test_trace.py backend/tests     # tracers, API, C++ (needs g++ and gdb)
cd frontend && npx tsc --noEmit && npx vitest run   # types and unit tests
cd frontend && npx playwright test                  # browser tests
```

CI (`.github/workflows/ci.yml`) runs all of these on every push and pull request.

## Repository map

| Path | Contents |
|---|---|
| `trace_capture.py`, `worker.py` | Python tracer: launcher/CLI and the `sys.settrace` worker |
| `cpp_trace.py`, `cpp_gdb_worker.py` | C++ tracer: compile, sanitizer run, and gdb stepping worker |
| `backend/` | FastAPI app, example programs, backend tests and C++ test programs |
| `frontend/` | Vite + React 19 + TypeScript replay UI, with unit and browser tests |
| `fixtures/`, `examples/` | Baseline Python programs with hand-written expected traces, and generated traces (regenerate with `CODEVIZ_WRITE_EXAMPLES=1 python -m pytest -q test_trace.py`; a normal test run leaves them alone) |
| `test_trace.py` | Tests for the baseline fixtures and edge scenarios |

## Documentation

- `TRACE_FORMAT.md`: trace event semantics and schema rules (the contract between tracer and UI)
- `CPP_LIMITS.md`: what C++ support covers and what it does not
- `backend/README.md`: API, limits and error codes
- `frontend/README.md`: frontend setup and design
- `HAND_CHECKS.md`: the baseline programs and the states to predict by hand
- `WSL_SETUP.md`: running C++ on Windows
- `TEST_REPORT*.md`, `WALKTHROUGH*.md`, `frontend/PERF_REPORT.md`: per-milestone evidence and walkthroughs
- `plan.md`: roadmap. `agent.md`: guide for coding agents.
