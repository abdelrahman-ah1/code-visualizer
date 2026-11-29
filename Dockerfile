# Code Visualizer: two images from one Dockerfile.
#   docker build --target api -t codeviz-api .   FastAPI backend + tracers (Python 3.12, g++, gdb, bubblewrap)
#   docker build --target web -t codeviz-web .   Caddy serving the built frontend and proxying /api to the backend
# docker-compose.yml builds and runs both; see DEPLOY.md.

# ---- frontend build ----
FROM node:22-bookworm-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- web: TLS, static files, reverse proxy ----
FROM caddy:2 AS web
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend /src/frontend/dist /srv

# ---- api: backend and tracers ----
# Ubuntu 24.04: its system Python is 3.12 (the project baseline, so recordings match the committed examples), gdb's
# embedded Python is the same 3.12, and g++ 13 / gdb 15 are the versions the tests and CI run.
FROM ubuntu:24.04 AS api
# g++ and gdb record C++, bubblewrap sandboxes every user program. No compilers or debuggers beyond these.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3 python3-venv g++ gdb bubblewrap ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r backend/requirements.txt
ENV PATH=/opt/venv/bin:$PATH
# Only what the server runs: the tracers, the backend and the example programs it lists.
COPY worker.py trace_capture.py cpp_trace.py cpp_gdb_worker.py sandbox.py ./
COPY backend/*.py backend/
COPY backend/examples backend/examples
COPY backend/cpp_examples backend/cpp_examples
COPY fixtures fixtures
COPY frontend/programs frontend/programs
# An unprivileged user owns nothing but the database folder. The code is read-only to it.
RUN userdel --remove ubuntu 2>/dev/null; useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin codeviz \
 && mkdir -p /data && chown codeviz:codeviz /data
ENV CODEVIZ_PUBLIC=1 \
    CODEVIZ_SANDBOX=on \
    CODEVIZ_TRUST_PROXY=1 \
    CODEVIZ_DB=/data/codeviz.db \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER codeviz
EXPOSE 8000
# Probes may use 127.0.0.1 even in public mode (see backend/app.py guard()).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/ready', timeout=4).status == 200 else 1)"
# One process: run slots, the result cache and rate limits live in its memory (several runs still go in parallel
# through FastAPI's thread pool, up to CODEVIZ_MAX_RUNS). Scaling out is phase 4 of the deployment plan.
# No access log: client addresses are not written anywhere (the privacy notice promises this).
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log", "--log-level", "warning"]
