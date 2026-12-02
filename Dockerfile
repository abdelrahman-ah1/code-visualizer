# The whole app in one image for a public server: the built frontend, the backend, and the tools a run needs (g++, gdb,
# gcov, objdump) plus bubblewrap, which sandboxes every run. See backend/README.md, "Deploying".
#
#   docker build -t code-visualizer .
#   docker run -p 8000:8000 --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
#              --security-opt systempaths=unconfined \
#              --memory 4g --pids-limit 512 --read-only --tmpfs /tmp:size=2g,exec code-visualizer
#
# The security options let bubblewrap make its namespaces and mount a fresh /proc for each run inside the container
# (Docker's default profiles and masked /proc paths block that); each run is then shut in its own sandbox, and the
# server refuses to start if the sandbox does not work.

FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY fixtures/ /app/fixtures/
RUN npx vite build

# Ubuntu 24.04: the same g++ 13, gdb and Python 3.12 the tests run on in CI. gdb embeds the system Python, so the
# workers use the system Python too (a separately installed Python confuses gdb's own; see .github/workflows/ci.yml).
FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ gdb binutils bubblewrap python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*
RUN (userdel -r ubuntu 2>/dev/null || true) && useradd --create-home --uid 10001 codeviz
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r backend/requirements.txt
ENV PATH=/venv/bin:$PATH
COPY *.py ./
COPY backend/ backend/
COPY fixtures/ fixtures/
COPY frontend/programs/ frontend/programs/
COPY --from=frontend /app/frontend/dist frontend/dist
USER codeviz
ENV CODEVIZ_PUBLIC=1 CODEVIZ_SANDBOX=on PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
# --proxy-headers: behind a load balancer the visitor's address (used for the per-visitor limits) comes from
# X-Forwarded-For; set FORWARDED_ALLOW_IPS to the proxy's address.
CMD ["sh", "-c", "exec uvicorn backend.app:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
