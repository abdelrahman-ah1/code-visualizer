# Deploying Code Visualizer (invite-only beta)

One Linux server runs two containers: **web** (Caddy: HTTPS, the built frontend, a reverse proxy for `/api`) and **api** (the FastAPI backend and the tracers). Every user program runs inside a bubblewrap sandbox inside the api container. Everything is configured with environment variables in `.env`.

```
browser ──HTTPS──▶ web (Caddy, :443) ──/api──▶ api (FastAPI :8000, not published)
                     └─ static frontend          └─ bwrap sandbox per run: python worker / g++ / gdb / ASan run
```

## 1. Server

- Any Linux VM with Docker Engine 24+ and the compose plugin. 2 vCPU / 4 GB RAM handles a class; `CODEVIZ_MAX_RUNS` ≈ number of cores.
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
nano .env                                                        # set CODEVIZ_DOMAIN and the limits
docker compose up -d --build
docker compose ps                                                # api should become "healthy"
```

The api container refuses to start, with a message in `docker compose logs api`, if the sandbox cannot be created, the secret key is missing or weak, or no domain is set.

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
| `CODEVIZ_MAX_RUNS` | 2 | Runs recorded at once (about one per core) |
| `CODEVIZ_MAX_QUEUE`, `CODEVIZ_QUEUE_WAIT` | 8, 3 s | Waiting room before 429 |
| `CODEVIZ_RUNS_PER_MINUTE`, `CODEVIZ_IP_RUNS_PER_MINUTE`, `CODEVIZ_RUNS_PER_DAY` | 20, 60, 500 | Per user, per address, per user per day |
| `CODEVIZ_CACHE_MB` | 64 | Result cache for repeated identical runs |
| `CODEVIZ_OPERATOR`, `CODEVIZ_CONTACT` | empty | Shown in the privacy and terms notice |
| `CODEVIZ_RUN_LOG_DAYS` | 90 | Run log entries older than this are deleted (at start-up and by the backup service) |
| `CODEVIZ_METRICS_TOKEN` | empty | Lets Prometheus read `/api/metrics` |
| `CODEVIZ_SENTRY_DSN` | empty | Error reports to Sentry or GlitchTip |

## 7. Hardening: what is relaxed and why

The api container runs as uid 10001 with a read-only filesystem, no capabilities, `no-new-privileges`, a 512-process cap and a 4 GB memory cap, and is reachable only from Caddy. Inside it, every user program additionally runs in bubblewrap: its own user, PID, network, IPC and mount namespaces, no network at all, uid 65534, no capabilities, only `/usr`, its work folder and its tracer script visible, a read-only root and a 16 MiB `/tmp`, plus CPU, memory and file-size limits and a hard time limit.

To let bubblewrap work, `docker-compose.yml` relaxes three of Docker's own defaults for the api container:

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

- One api process: run slots, the result cache and rate limits live in its memory. Scaling to several runner machines is phase 4 of the deployment plan (Redis queue, shared limits).
- Accounts are invite codes only; sign-in with GitHub or Google comes later.
- Monitoring covers the service itself, not the host (CPU, memory, host disk). Add node_exporter to Prometheus if you need those.
