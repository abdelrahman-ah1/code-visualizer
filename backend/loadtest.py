"""Load test a running deployment through its public address.

    python backend/loadtest.py https://codeviz.example.org INVITE_CODE --concurrency 100 --requests 300 --cpp 0.2 [-k]

Signs up --users users with the invite (it needs that many seats), then sends --requests runs, --concurrency at a
time, spread over the users. Every program is unique (so the result cache does not hide the work); --cpp is the
share of C++ runs. Prints latency percentiles, HTTP codes and trace statuses, and exits non-zero on any 5xx answer,
any tracer failure (worker_error) or any wrong output. A 429 "busy" is a correct answer under overload, reported
separately. Per-user and per-address limits apply: raise them on the server for a test (see DEPLOY.md, "Capacity").
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import http.cookiejar
import json
import ssl
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

PY = "def f(n):\n    return n * {k}\ntotal = 0\nfor i in range(30):\n    total += f(i)\nprint(total)\n"
CPP = ("#include <cstdio>\nint f(int n) {{ return n * {k}; }}\nint main() {{\n  int total = 0;\n"
       "  for (int i = 0; i < 30; i++) total += f(i);\n  printf(\"%d\\n\", total);\n  return 0;\n}}\n")


def expected(k):
    return f"{sum(i * k for i in range(30))}\n"


class Session:
    def __init__(self, base, insecure):
        self.base = base.rstrip("/")
        handlers = [urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())]
        if insecure:
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        self.opener = urllib.request.build_opener(*handlers)

    def post(self, path, body, timeout=120):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json", "origin": self.base})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("base")
    p.add_argument("invite")
    p.add_argument("--concurrency", type=int, default=50)
    p.add_argument("--requests", type=int, default=200)
    p.add_argument("--users", type=int, default=10)
    p.add_argument("--cpp", type=float, default=0.2, help="share of C++ runs (0 to 1)")
    p.add_argument("-k", "--insecure", action="store_true", help="accept a self-signed certificate")
    args = p.parse_args(argv)

    sessions = []
    for _ in range(args.users):
        s = Session(args.base, args.insecure)
        code, body = s.post("/api/auth/invite", {"code": args.invite})
        if code != 200:
            sys.exit(f"sign-up failed ({code}): {body[:200]!r}. The invite needs --users seats.")
        sessions.append(s)

    every = max(1, round(1 / args.cpp)) if args.cpp > 0 else 0
    results, lock = [], threading.Lock()
    unique = int(time.time())

    def one(i):
        lang = "cpp" if every and i % every == 0 else "python"
        k = unique % 1000 + i + 2
        source = (CPP if lang == "cpp" else PY).format(k=k)
        started = time.perf_counter()
        code, body = sessions[i % len(sessions)].post("/api/trace", {"language": lang, "source": source})
        took = time.perf_counter() - started
        status, ok = None, False
        if code == 200:
            data = json.loads(body)
            status, ok = data.get("status"), data.get("status") == "ok" and data.get("stdout") == expected(k)
        else:
            try:
                status = json.loads(body)["error"]["code"]
            except (ValueError, KeyError, TypeError):
                status = "?"
        with lock:
            results.append({"lang": lang, "code": code, "status": status, "ok": ok, "seconds": took})

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        list(pool.map(one, range(args.requests)))
    wall = time.perf_counter() - t0

    done = [r for r in results if r["code"] == 200]
    print(f"{args.requests} requests, {args.concurrency} at a time, {args.users} users, "
          f"{sum(r['lang'] == 'cpp' for r in results)} C++: {wall:.1f} s, {len(done) / wall:.1f} recordings/s")
    print("HTTP:", dict(sorted(Counter(r["code"] for r in results).items())),
          " trace/error status:", dict(Counter(r["status"] for r in results)))
    for lang in ("python", "cpp"):
        t = sorted(r["seconds"] for r in done if r["lang"] == lang)
        if t:
            q = statistics.quantiles(t, n=100) if len(t) > 1 else [t[0]] * 99
            print(f"{lang:7} latency (answered runs): p50 {q[49]:.2f} s   p95 {q[94]:.2f} s   max {t[-1]:.2f} s   n={len(t)}")
    bad = [r for r in results if r["code"] >= 500 or r["status"] == "worker_error" or (r["code"] == 200 and not r["ok"])]
    if bad:
        print(f"FAILED: {len(bad)} bad answers, e.g. {bad[:3]}")
        return 1
    print("no server errors, no tracer failures, every output correct")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
