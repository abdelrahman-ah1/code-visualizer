"""Time each row of the launch plan's Targets table (docs/LAUNCH_PLAN.md), the same way every time, so a gate is judged on
numbers anyone can reproduce. Run from the repository root, on the kind of machine the table is about (4 cores):

    python -m backend.targets_bench            # about 2 minutes
    python -m backend.targets_bench --quick    # fewer repeats, about 40 s

It starts a real server in public mode (uvicorn, sandbox on, warm workers and the repeat-run cache as deployed) on a free
port and times requests the way the page sends them, from the client side, over localhost. The per-visitor limits are
raised for the bench only, and every timed run gets input no other run had, so the repeat-run cache cannot answer it
(except in the cache row) while the C++ build cache still can. Times are medians. The browser row needs the built page (cd frontend && npx vite build) and Node with Playwright;
it runs frontend/perf/first-picture.mjs against the same server. --json prints one JSON object instead of the table.
"""
import argparse
import concurrent.futures as cf
import gzip
import itertools
import json
import os
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SMALL = (ROOT / "frontend/programs/11_linked_list_build.py").read_text(encoding="utf-8")        # 35 steps
LOOP = (ROOT / "backend/examples/19_long_loop.py").read_text(encoding="utf-8")                   # 1,806 steps
CPP_TREE = (ROOT / "backend/cpp_examples/04_binary_tree_insert.cpp").read_text(encoding="utf-8")  # 22 steps
CPP_LOOP = """#include <cstdio>
int main() {
    int total = 0;
    for (int i = 0; i < 400; i++) {
        total += i;
    }
    printf("%d\\n", total);
    return 0;
}
"""                                                                                                 # 805 steps
CPP_LIST = """#include <cstdio>
struct Node { int value; Node* next; };
int main() {
    Node* head = nullptr;
    for (int i = 0; i < 20; i++) {
        head = new Node{i, head};
    }
    long total = 0;
    for (int round = 0; round < 100; round++) {
        for (Node* p = head; p; p = p->next) {
            total += p->value;
        }
    }
    printf("%ld\\n", total);
}
"""                                                                                                 # 20 nodes on the heap; stops at the 2,000-step limit
CPP_NEW = """#include <bits/stdc++.h>
using namespace std;
int main() {
    vector<int> v = {%d, 2, 3};
    sort(v.begin(), v.end());
    cout << v[0] << endl;
}
"""
_unique = itertools.count(int(time.time() * 1000) % 10_000_000)


def fresh():
    """Input no other run had. The programs here never read it, so the steps stay the same, but the repeat-run cache
    (keyed on the input too) cannot answer the run, while the C++ build cache (keyed on the source) still can."""
    return f"bench {next(_unique)}\n"


class Server:
    def __init__(self, **env):
        self.folder = tempfile.mkdtemp(prefix="codeviz-bench-")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        dist = ROOT / "frontend" / "dist"
        full = dict(os.environ, CODEVIZ_PUBLIC="1", CODEVIZ_SANDBOX=os.environ.get("CODEVIZ_SANDBOX", "on"),
                    CODEVIZ_TOKEN_FILE=str(Path(self.folder) / "token"),
                    CODEVIZ_RUNS_PER_CLIENT="1000", CODEVIZ_RUNS_PER_MINUTE="1000000",
                    CODEVIZ_RUNS_PER_ADDRESS="1000", CODEVIZ_RUNS_PER_ADDRESS_MINUTE="1000000", **env)
        if not dist.is_dir():
            empty = Path(self.folder) / "dist"
            empty.mkdir()
            (empty / "index.html").write_text("<!doctype html><title>Code Visualizer</title>")
            full["CODEVIZ_STATIC"] = str(empty)
        # The log (one line per run, as deployed) goes to a file: a pipe nobody reads would stop the server when full.
        self.log = Path(self.folder) / "server.log"
        with open(self.log, "wb") as log:
            self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1",
                                          "--port", str(self.port), "--no-access-log"],
                                         cwd=ROOT, env=full, stdout=subprocess.DEVNULL, stderr=log)
        for _ in range(200):
            if self.proc.poll() is not None:
                raise SystemExit("The server did not start:\n" + self.log.read_text(errors="replace"))
            try:
                self.health = json.loads(self.request("/api/health")[1])
                break
            except OSError:
                time.sleep(0.05)
        time.sleep(1.0)                       # let the warm workers start, as on a server that has been up a while

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=20)
        shutil.rmtree(self.folder, ignore_errors=True)

    def request(self, path, body=None, timed=False):
        """(headers, body unpacked[, seconds from sending to the answer's last byte]): gzip accepted, as every browser
        does. The time leaves out unpacking, which is the browser's work."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method="GET" if body is None else "POST",
                                     headers={"content-type": "application/json", "accept-encoding": "gzip"})
        started = time.perf_counter()
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            took = time.perf_counter() - started
            headers = {k.lower(): v for k, v in r.headers.items()}
        raw = gzip.decompress(raw) if headers.get("content-encoding") == "gzip" else raw
        return (headers, raw, took) if timed else (headers, raw)

    def run(self, source, language="python", stdin="", max_events=2000, path="/api/trace"):
        """(seconds from sending to the last byte, the answer, was it a cache hit)."""
        body = {"source": source, "language": language, "stdin": stdin}
        if path == "/api/trace":
            body.update(max_events=max_events, pooled=True)
        headers, raw, took = self.request(path, body, timed=True)
        return took, json.loads(raw), headers.get("x-codeviz-cache") == "hit"


def median_ms(server, source, repeats, expect, gap=0.05, **kw):
    """Median time of `repeats` runs that the repeat-run cache cannot answer. `source` may be a function, called for a
    new program each time."""
    times = []
    for _ in range(repeats):
        took, answer, hit = server.run(source() if callable(source) else source, stdin=fresh(), **kw)
        assert answer.get("status") in expect, (answer.get("status"), answer.get("error"))
        assert not hit
        times.append(took * 1000)
        time.sleep(gap)                       # light traffic: the warm worker taken is replaced before the next run
    return statistics.median(times), len(answer.get("events", [])) or answer.get("lines")


def capacity(server, seconds, clients):
    """Small Python runs a second with every core busy: `clients` browsers sending unique runs back to back."""
    done, stop = [], time.monotonic() + seconds

    def browser():
        n = 0
        while time.monotonic() < stop:
            _, answer, _ = server.run(SMALL, stdin=fresh())
            assert answer["status"] == "ok", answer.get("status")
            n += 1
        return n

    started = time.monotonic()
    with cf.ThreadPoolExecutor(clients) as pool:
        done = list(pool.map(lambda _: browser(), range(clients)))
    return sum(done) / (time.monotonic() - started)


def first_picture(server, quick):
    script = ROOT / "frontend" / "perf" / "first-picture.mjs"
    if not (ROOT / "frontend" / "dist" / "index.html").exists() or not shutil.which("node"):
        return None, "skipped: needs the built page (cd frontend && npx vite build) and node"
    out = subprocess.run(["node", str(script), server.base, "3" if quick else "7"], cwd=ROOT / "frontend",
                         capture_output=True, text=True, timeout=600)
    if out.returncode != 0:
        return None, "failed: " + (out.stderr.strip().splitlines() or ["?"])[-1]
    return json.loads(out.stdout.strip().splitlines()[-1]), None


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--quick", action="store_true", help="fewer repeats")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("--no-browser", action="store_true", help="skip the browser row")
    args = parser.parse_args()
    n = 5 if args.quick else 15
    server = Server()
    rows = {}
    try:
        sandbox = server.health.get("sandbox", {})
        if not sandbox.get("active"):
            raise SystemExit("The sandbox is not active on this machine; the table is about sandboxed runs.")
        rows["python_small_ms"], _ = median_ms(server, SMALL, n, {"ok"})
        rows["python_loop_1806_ms"], steps = median_ms(server, LOOP, n, {"ok"})
        assert steps == 1806, steps
        rows["python_runs_per_s"] = capacity(server, 4 if args.quick else 10, clients=8)
        server.run(CPP_TREE, "cpp")                                       # build once: the row is about a cached build
        rows["cpp_repeat_22_ms"], steps = median_ms(server, CPP_TREE, n, {"ok"}, language="cpp")
        assert steps == 22, steps
        rows["cpp_new_bits_ms"], _ = median_ms(server, lambda: CPP_NEW % next(_unique), max(3, n // 3), {"ok"}, language="cpp")
        server.run(CPP_LOOP, "cpp")
        rows["cpp_loop_805_ms"], steps = median_ms(server, CPP_LOOP, max(3, n // 3), {"ok"}, language="cpp")
        assert steps == 805, steps
        server.run(CPP_LIST, "cpp")
        rows["cpp_2000_steps_ms"], steps = median_ms(server, CPP_LIST, 3, {"trace_limit"}, language="cpp")
        assert steps == 2000, steps
        repeat = fresh()
        server.run(SMALL, stdin=repeat)
        hits = [server.run(SMALL, stdin=repeat) for _ in range(n * 2)]
        assert all(hit for _, _, hit in hits)
        rows["cache_hit_ms"] = statistics.median(took * 1000 for took, _, _ in hits)
        if not args.no_browser:
            picture, why = first_picture(server, args.quick)
            rows["first_picture_ms"] = picture and picture["medianMs"]
            rows["first_picture_cached_ms"] = picture and picture["cachedMedianMs"]
            if why:
                rows["first_picture_note"] = why
    finally:
        server.close()
    if rows.get("cpp_2000_steps_ms"):
        # The step limit is 2,000 today; the target is 5,000 within 5 s. At the same cost per step, 5,000 would take this.
        rows["cpp_5000_steps_ms"] = rows["cpp_2000_steps_ms"] * 2.5
    rows["machine"] = f"{os.cpu_count()} cores, Python {sys.version.split()[0]}"
    if args.json:
        print(json.dumps(rows))
        return
    table = [("Small Python run (35 steps)", "python_small_ms", "ms", 30),
             ("Python loop, 1,806 steps", "python_loop_1806_ms", "ms", 150),
             ("Python capacity (small runs, all cores)", "python_runs_per_s", "runs/s", -120),
             ("C++ repeat run (22 steps, cached build)", "cpp_repeat_22_ms", "ms", 250),
             ("New C++ program with bits/stdc++.h", "cpp_new_bits_ms", "ms", 800),
             ("C++ loop, 805 steps", "cpp_loop_805_ms", "ms", 600),
             ("C++ step limit: 5,000 steps in under 5 s", "cpp_5000_steps_ms", "ms", 5000),
             ("Same program, second visitor", "cache_hit_ms", "ms", 50),
             ("Click Run to first picture (small Python)", "first_picture_ms", "ms", 400),
             ("  ... the same program again (cache)", "first_picture_cached_ms", "ms", 400)]
    print(f"Targets bench on {rows['machine']}, sandbox on, median times from the client side\n")
    for name, key, unit, target in table:
        value = rows.get(key)
        if value is None:
            print(f"  {name:44} {'-':>9}          {rows.get('first_picture_note', '') if 'picture' in key else ''}")
            continue
        met = value >= -target if target < 0 else value <= target
        note = " (2,000 measured, times 2.5)" if key == "cpp_5000_steps_ms" else ""
        print(f"  {name:44} {value:9.1f} {unit:7} target {'at least ' if target < 0 else ''}{abs(target)} {unit}: "
              f"{'met' if met else 'NOT met'}{note}")


if __name__ == "__main__":
    main()
