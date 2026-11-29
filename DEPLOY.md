# Deploying Code Visualizer (invite-only beta)

One Linux server runs the stack: **web** (Caddy: HTTPS, the built frontend, a reverse proxy for `/api`), **api** (FastAPI: sign-in, limits, cache; it never runs user code), **redis** (the job queue, shared cache and rate limits, in memory), one or more **runners** (they take jobs from the queue and record each program in a bubblewrap sandbox) and **backup**. More runners, on the same machine or others, add capacity. Everything is configured with environment variables in `.env`.

```
browser ──HTTPS──▶ web (Caddy :443) ──/api──▶ api (FastAPI :8000) ──jobs──▶ redis ◀──── runner × N (this machine)
                     └─ static frontend          └─ SQLite (data volume)          ◀──── runner × M (other machines)
                                                                    each runner: bwrap sandbox per run (python / g++ / gdb / ASan)
```

## 1. Server

- Any Linux VM with Docker Engine 25+ and the compose plugin. 4 vCPU / 8 GB RAM handles a class (see "Capacity" below for measured numbers).
- A DNS `A`/`AAAA` record for your domain pointing at it, and ports 80 and 443 open (Caddy needs both to get the certificate).
- **Unprivileged user namespaces must be allowed on the host** (bubblewrap needs them):
  - Ubuntu 23.10+ blocks them through AppArmor:
    `echo 'kernel.apparmor_restrict_unprivileged_userns=0' | sudo tee /etc/sysctl.d/60-codeviz-userns.conf && sudo sysctl --system`
  - Debian 11 and older: `kernel.unprivileged_userns_clone=1`.
  - Check: `docker compose exec api bwrap --unshare-user --ro-bind / / true && echo ok`.
- Managed container platforms that forbid user namespaces or `ptrace` (many serverless ones) cannot run C++ mode or the sandbox; use a VM.

## 2. First start

```sh
git clone https://github.com/<you>/code-visualizer.git /opt/code-visualizer
cd /opt/code-visualizer
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # paste as CODEVIZ_SECRET_KEY in .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # paste as CODEVIZ_REDIS_PASSWORD
nano .env                                                        # set CODEVIZ_DOMAIN and the limits
docker compose up -d --build
docker compose ps                                                # api should become "healthy"
```

The api container refuses to start, with a message in `docker compose logs api`, if the secret key is missing or weak or no domain is set; a runner refuses to start (`docker compose logs runner`) if it cannot create the sandbox. `/api/ready` stays "not ready" until at least one sandboxed runner is connected.

## 3. Invite people

```sh
docker compose exec api python -m backend.admin invite create --uses 30 --label "CS101 group A" --days 14
docker compose exec api python -m backend.admin invite list
docker compose exec api python -m backend.admin user list
docker compose exec api python -m backend.admin user disable 12       # signs them out at once
docker compose exec api python -m backend.admin invite revoke 3
```

The code is printed once. People open the site, enter it once, and stay signed in for 30 days.

## 4. Check it

```sh
deploy/smoke.sh "https://$CODEVIZ_DOMAIN" "$(docker compose exec -T api python -m backend.admin invite create --label smoke | tail -1)"
```

It checks health, that the sandbox is active, the security headers, that signed-out visitors cannot run code, invite sign-in, a Python run, that programs have no network, and a C++ run with its memory check. Revoke the smoke invite afterwards if you like (`invite list`, `invite revoke`).

## 5. Operate

| Task | Command |
|---|---|
| Logs (one JSON line per run, with request id, user, status, timings) | `docker compose logs -f api` |
| Update to the latest code | `git pull && docker compose up -d --build` then the smoke test |
| Who ran how much (spot abuse: many runs, many timeouts) | `docker compose exec api python -m backend.admin activity --days 1` |
| What admins changed | `docker compose exec api python -m backend.admin audit` |
| Delete an account and its run log (a deletion request) | `docker compose exec api python -m backend.admin user delete 12` |
| Readiness (disk, queue, sandbox) | `docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/ready').read().decode())"` |
| Metrics, by hand | `docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/metrics').read().decode())"` |

Admin commands record who ran them in the audit log; pass `--as yourname` (or set `CODEVIZ_ADMIN`) when several people administer the server.

### Capacity and more runners

Each runner records up to `CODEVIZ_RUNNER_CONCURRENCY` programs at once (default: its CPU cores). Requests beyond that wait in the queue (up to `CODEVIZ_MAX_QUEUE` in total, each for up to `CODEVIZ_QUEUE_WAIT` seconds for a runner to start it) and are refused as busy (429, with Retry-After) after that. Recording is CPU-bound, so capacity follows CPU cores:

```sh
docker compose up -d --scale runner=2      # two runner containers on this machine
```

**Runners on other machines.** Put the machines on a private network with the main server (a cloud VPC, or WireGuard/Tailscale), then publish Redis on the main server's private address only, for example by adding `ports: ["10.0.0.1:6379:6379"]` to the redis service. Never publish Redis on a public address; it is password-protected but not encrypted. On each extra machine (Docker, a copy of this repository, user namespaces allowed as in section 1):

```sh
CODEVIZ_REDIS_URL=redis://:<CODEVIZ_REDIS_PASSWORD>@10.0.0.1:6379/0 docker compose -f docker-compose.runner.yml up -d --build --scale runner=2
```

New runners appear in `/api/ready` (`runners`, `slots`) and in the `codeviz_runners` and `codeviz_run_slots` metrics within seconds. Stopping a runner (`docker compose stop runner`, or a deploy) lets its running recordings finish first. If a runner crashes, the runs it was recording fail with 504 `runner_lost` within about 15 seconds (users try again); queued runs go to the other runners. Lost runs are not retried automatically, because a program may have side effects.

**Measuring.** `backend/loadtest.py` drives a deployment through its public address with many users at once and fails on any server error, tracer failure or wrong output. Raise the per-user and per-address limits for the test (each limit counts every run, and all test traffic comes from one address), and allow enough queue:

```sh
# in .env for the test: CODEVIZ_RUNS_PER_MINUTE=100000 CODEVIZ_IP_RUNS_PER_MINUTE=100000 CODEVIZ_RUNS_PER_DAY=100000
#                       CODEVIZ_MAX_QUEUE=300 CODEVIZ_QUEUE_WAIT=60    then: docker compose up -d
python3 backend/loadtest.py "https://$CODEVIZ_DOMAIN" "$(docker compose exec -T api python -m backend.admin invite create --uses 20 --label load | tail -1)" \
  --concurrency 100 --requests 300 --users 10 --cpp 0.2
```

Measured on one 4-core, 15 GB machine with the whole stack on it, 100 requests in flight, 300 runs, one in five C++ (each program unique, so no cache hits):

| Setup | Result | Throughput | Latency p50 / p95 (Python, C++) |
|---|---|---|---|
| 2 runners × 2 slots | 300/300 correct, no errors | 27 runs/s | 3.4 / 3.6 s, 3.8 / 3.9 s |
| 1 runner × 2 slots | 300/300 correct, no errors | 23 runs/s | 2.4 / 6.5 s, 5.9 / 6.9 s |
| 2 runners, one stopped mid-test | 300/300 correct (its 2 running jobs finished) | 27 runs/s | p95 8.4 / 8.7 s |
| 2 runners, one killed mid-test | 298 correct, 2 × 504 `runner_lost`, test done in 15 s | 20 runs/s | p95 5.4 / 5.7 s |

Latency under that load is mostly time in the queue (100 waiting for 4 slots); a single run takes about 50 ms (Python) or 0.5 to 1 s (C++). Extra runners on the same 4 cores add little because the CPU is the limit; extra machines add their cores.

### Backups

The `backup` service copies the database every 24 hours into `/data/backups` (in the `data` volume), checks each copy with SQLite's integrity check, keeps the newest 14, and deletes run log entries older than `CODEVIZ_RUN_LOG_DAYS`. Backups on the same disk do not survive losing the server, so copy them off it regularly:

```sh
docker compose cp backup:/data/backups ./codeviz-backups      # then move them somewhere safe
docker compose exec backup python -m backend.admin backup /data/backups --keep 14   # one extra backup now
```

To restore one (it is checked first, and written through SQLite so nothing is copied over the live file by hand):

```sh
docker compose stop api
docker compose run --rm --no-deps backup python -m backend.admin restore /data/backups/codeviz-YYYYMMDD-HHMMSS.db --yes
docker compose up -d
```

For a backup kept off the server, add `-v ./codeviz-YYYYMMDD-HHMMSS.db:/restore.db:ro` after `--no-deps` and restore `/restore.db`.

### Monitoring and alerts (optional)

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(32))"    # paste as CODEVIZ_METRICS_TOKEN in .env
docker compose --profile monitoring up -d
ssh -L 9090:127.0.0.1:9090 -L 9093:127.0.0.1:9093 you@server     # Prometheus and Alertmanager UIs, on your machine
```

Prometheus scrapes `/api/metrics` with the token (the endpoint is never reachable from the internet: Caddy answers 404 and the backend requires the token or localhost). Rules in `deploy/monitoring/alerts.yml`:

| Alert | Fires when |
|---|---|
| `CodevizApiDown` | the backend has not answered for 2 minutes |
| `CodevizSandboxInactive` | user programs are not sandboxed (public mode then refuses every run) |
| `CodevizRefusingRunsLowDisk`, `CodevizRunDiskLow`, `CodevizDataDiskLow` | runs refused for disk space, the run folder close to the threshold, under 1 GiB left for the database and backups |
| `CodevizQueueSaturated` | the waiting room is 80% full, or more than 10 busy refusals in 10 minutes |
| `CodevizServerErrors` | more than 3 server-side failures in 10 minutes |
| `CodevizTracerFailing` | more than 20% of recent runs ended with a tracer failure |
| `CodevizRestarting` | the backend restarted more than twice in 30 minutes |

Alerts appear in the Alertmanager UI. To be notified, uncomment an email or chat receiver in `deploy/monitoring/alertmanager.yml` and `docker compose --profile monitoring restart alertmanager`. Useful metrics: `codeviz_runs_total` (by language, status, cache), `codeviz_run_duration_seconds`, `codeviz_refused_total` (by reason), `codeviz_errors_total`, `codeviz_queue_waiting`, `codeviz_free_disk_bytes`, `codeviz_users`.

### Error reports (optional)

Set `CODEVIZ_SENTRY_DSN` to a Sentry or self-hosted GlitchTip project and restart api. Only server failures are reported: the exception, stack trace, request id, path and language. Programs, request bodies, cookies, headers, addresses and local variables are never sent (`backend/errors.py`).

### Privacy notice

The page shows a "Privacy and terms" notice built from this server's settings: set `CODEVIZ_OPERATOR` and `CODEVIZ_CONTACT` in `.env`. It states what is kept (an account number, the sign-in cookie, the run log for `CODEVIZ_RUN_LOG_DAYS` days), what is not (programs, addresses), and the rules of use. Have someone responsible for your institution's data protection review it before you open the service.

## 6. Settings

All in `.env` (see `.env.example`); full list and meanings in `backend/README.md` (API, Public mode, Sandbox).

| Variable | Default | Notes |
|---|---|---|
| `CODEVIZ_DOMAIN` | required | Host name; Caddy gets the certificate |
| `CODEVIZ_SECRET_KEY` | required | 32+ characters; changing it signs everyone out |
| `CODEVIZ_REDIS_PASSWORD` | required | Password of the internal Redis (URL-safe characters) |
| `CODEVIZ_RUNNER_CONCURRENCY` | CPU cores | Runs each runner records at once |
| `CODEVIZ_MAX_QUEUE`, `CODEVIZ_QUEUE_WAIT` | 8, 3 s (`.env.example`: 100, 10 s) | Requests waiting for a runner in total, and how long each waits to be started before 429 |
| `CODEVIZ_RUNS_PER_MINUTE`, `CODEVIZ_IP_RUNS_PER_MINUTE`, `CODEVIZ_RUNS_PER_DAY` | 20, 60, 500 | Per user, per address, per user per day |
| `CODEVIZ_CACHE_MB` | 64 | Result cache for repeated identical runs |
| `CODEVIZ_OPERATOR`, `CODEVIZ_CONTACT` | empty | Shown in the privacy and terms notice |
| `CODEVIZ_RUN_LOG_DAYS` | 90 | Run log entries older than this are deleted (at start-up and by the backup service) |
| `CODEVIZ_METRICS_TOKEN` | empty | Lets Prometheus read `/api/metrics` |
| `CODEVIZ_SENTRY_DSN` | empty | Error reports to Sentry or GlitchTip |

## 7. Hardening: what is relaxed and why

Every container runs with a read-only filesystem, no capabilities and `no-new-privileges`; api and runners run as uid 10001, Redis as its own user, and only Caddy is published. The api keeps Docker's default seccomp and AppArmor profiles: it never runs user code (it cannot even create a namespace). Runners have a 512-process and 4 GB memory cap each, and inside them every user program additionally runs in bubblewrap: its own user, PID, network, IPC and mount namespaces, no network at all, uid 65534, no capabilities, only `/usr`, its work folder and its tracer script visible, a read-only root and a 16 MiB `/tmp`, plus CPU, memory and file-size limits and a hard time limit.

To let bubblewrap work, `docker-compose.yml` relaxes three of Docker's own defaults for the **runner containers only**:

| Setting | Why it is needed | What it costs |
|---|---|---|
| `seccomp=unconfined` | Docker's default syscall filter blocks creating user namespaces | The container's syscall filter is off. User programs are still confined by namespaces, and have no capabilities |
| `apparmor=unconfined` | Docker's default AppArmor profile blocks the mounts bubblewrap makes | No AppArmor profile on the container |
| `systempaths=unconfined` | Docker masks parts of `/proc`, and the kernel then refuses the fresh `/proc` each sandbox mounts | A few kernel-wide `/proc` files Docker normally hides (for example scheduler debug info, which can show host process names) become readable; the sensitive ones still need privileges nobody inside has |

Follow-ups, in order of value:

1. **Dedicated VM**: run nothing else on the server, so the residual exposure above concerns only this service.
2. **Tailored seccomp profile**: Docker's default profile plus exactly the namespace and mount syscalls bubblewrap needs, instead of `unconfined`.
3. **gVisor (`runsc`)** as the container runtime for api, which puts a user-space kernel under everything.

## 8. Limits of this setup

- One api process and one Redis on the main server. Runners scale out across machines; the api and Redis are rarely the bottleneck (they move JSON), but they are single points of failure. Users and invites live in SQLite on the main server.
- Accounts are invite codes only; sign-in with GitHub or Google comes later.
- Monitoring covers the service itself, not the host (CPU, memory, host disk). Add node_exporter to Prometheus if you need those.
