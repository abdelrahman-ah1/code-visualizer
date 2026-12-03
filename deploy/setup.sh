#!/usr/bin/env bash
# Sets up a fresh Ubuntu 24.04 server for Code Visualizer, once (deploy/README.md walks through it). It is safe to run
# again: each step looks at what is there first.
#
#   sudo deploy/setup.sh                the whole server: automatic security updates (kernel included, rebooting at
#                                       03:00 UTC when one needs it), the kernel setting the sandbox needs, swap,
#                                       Docker, a firewall that lets in SSH only, SSH with keys only, and the
#                                       settings files in /etc/codeviz
#   sudo deploy/setup.sh --config-only  only the settings files and folders (CI, or a server you manage yourself)
set -euo pipefail

DEPLOY=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a   # no questions from apt or needrestart

step() { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die() { printf 'setup.sh: %s\n' "$*" >&2; exit 1; }

CONFIG_ONLY=0
case "${1:-}" in
  "") ;;
  --config-only) CONFIG_ONLY=1 ;;
  *) die "unknown option $1 (the options are at the top of this file)" ;;
esac
[ "$(id -u)" = 0 ] || die "Run it with sudo: sudo $0 $*"

settings() {
  step "Settings in /etc/codeviz (readable by root only) and folders in /var/lib/codeviz"
  install -d -m 700 /etc/codeviz
  if [ -e /etc/codeviz/app.env ]; then
    note "/etc/codeviz/app.env is there already; left as it is."
  else
    # The visitor cookies' signing key: random, made here, never in the repository.
    secret=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
    (umask 077; sed "s/^CODEVIZ_SECRET=\$/CODEVIZ_SECRET=$secret/" "$DEPLOY/app.env.example" > /etc/codeviz/app.env)
    note "Made /etc/codeviz/app.env with a new random CODEVIZ_SECRET."
  fi
  if [ -e /etc/codeviz/tunnel.env ]; then
    note "/etc/codeviz/tunnel.env is there already; left as it is."
  else
    (umask 077; cp "$DEPLOY/tunnel.env.example" /etc/codeviz/tunnel.env)
    note "Made /etc/codeviz/tunnel.env (empty token for now)."
  fi
  install -d -m 755 /var/lib/codeviz /var/lib/codeviz/control /var/lib/codeviz/caddy
  install -d -m 700 /var/lib/codeviz/state
  if [ ! -e /var/lib/codeviz/caddy/active.caddy ]; then
    printf '%s\n' '# Written by deploy/setup.sh: no copy of the app deployed yet (sudo deploy/update.sh).' \
      'respond "Code Visualizer is starting. Try again in a few minutes." 503' > /var/lib/codeviz/caddy/active.caddy
    chmod 644 /var/lib/codeviz/caddy/active.caddy
  fi
}

if [ "$CONFIG_ONLY" = 1 ]; then
  settings
  exit 0
fi

. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = 24.04 ] ||
  note "This script was written for Ubuntu 24.04; this is ${PRETTY_NAME:-unknown}. Continuing, but check each step."

step "Packages"
apt-get update -q
apt-get install -y -q ca-certificates curl git python3 ufw unattended-upgrades

step "Automatic security updates, kernel included"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
cat > /etc/apt/apt.conf.d/52codeviz-unattended-upgrades <<'EOF'
// Code Visualizer (deploy/setup.sh): besides Ubuntu's security updates (kernel included), install Docker's updates,
// and reboot at 03:00 UTC when an update needs it, so a new kernel takes effect. The containers start again by
// themselves after a reboot, and Docker updates do not stop them (live-restore in /etc/docker/daemon.json).
Unattended-Upgrade::Origins-Pattern { "origin=Docker"; };
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "03:00";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
EOF
systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true
note "Daily, from Ubuntu's security archive and Docker's; reboots at 03:00 UTC when needed."

step "Kernel setting for the sandbox"
cat > /etc/sysctl.d/60-codeviz.conf <<'EOF'
# Code Visualizer (deploy/setup.sh). bubblewrap, which shuts every run in its own sandbox, needs user namespaces.
# Ubuntu 24.04 allows them only for programs with an AppArmor profile that permits it, and the app's containers run
# without AppArmor (Docker's default profile blocks the mounts bubblewrap makes). The container's seccomp profile and
# bubblewrap's --disable-userns still keep runs from making namespaces of their own.
kernel.apparmor_restrict_unprivileged_userns = 0
# Use swap only when memory is nearly full.
vm.swappiness = 10
EOF
sysctl -q -p /etc/sysctl.d/60-codeviz.conf || note "Some settings did not apply; see above."
note "kernel.apparmor_restrict_unprivileged_userns = $(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo 'not present (fine)')"

step "Swap"
if swapon --show --noheadings | grep -q .; then
  note "Swap is on already."
elif [ "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -ge 7500000 ]; then
  note "8 GB of memory or more: no swap file needed."
else
  fallocate -l 4G /swapfile
  chmod 600 /swapfile
  mkswap -q /swapfile
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  note "Made a 4 GB swap file, so a burst of C++ builds slows down instead of running out of memory."
fi

step "Docker"
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  note "Docker $(docker version -f '{{.Server.Version}}' 2>/dev/null || echo '?') with Compose is installed already."
else
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
if [ -e /etc/docker/daemon.json ]; then
  note "/etc/docker/daemon.json is there already; left as it is (add \"live-restore\": true to it if it is not there)."
else
  mkdir -p /etc/docker
  cat > /etc/docker/daemon.json <<'EOF'
{
  "live-restore": true,
  "log-driver": "json-file",
  "log-opts": { "max-size": "5m", "max-file": "2" }
}
EOF
  systemctl restart docker
  note "Containers keep running while Docker itself updates (live-restore); logs are capped at 10 MB a container."
fi
systemctl enable --now docker >/dev/null 2>&1

step "Firewall: SSH only"
ssh_ports=$(sshd -T 2>/dev/null | awk '$1 == "port" {print $2}' | sort -u || true)
for port in ${ssh_ports:-22}; do ufw allow "$port/tcp" >/dev/null; done
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw --force enable >/dev/null
note "Open: SSH (port ${ssh_ports:-22}). Visitors arrive through the Cloudflare tunnel, which connects outwards."
note "Docker's ports for the app and Caddy listen on 127.0.0.1 only (deploy/compose.yaml)."

step "SSH: keys only"
user=${SUDO_USER:-}
home=$( [ -n "$user" ] && getent passwd "$user" | cut -d: -f6 || true)
if [ -z "$user" ] || [ "$user" = root ] || [ ! -s "$home/.ssh/authorized_keys" ]; then
  note "Skipped: ${user:-this user} has no key in ~/.ssh/authorized_keys, and turning passwords off would lock you out."
  note "Sign in with a key, then run this script again with sudo."
else
  # sshd keeps the first value it reads, and reads these files in name order: 10- comes before cloud-init's 50-.
  cat > /etc/ssh/sshd_config.d/10-codeviz.conf <<'EOF'
# Code Visualizer (deploy/setup.sh): sign in with an SSH key only, and never as root.
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
EOF
  if sshd -t; then
    systemctl try-reload-or-restart ssh.service >/dev/null 2>&1 || true
    note "Passwords are off; $user signs in with a key."
  else
    rm -f /etc/ssh/sshd_config.d/10-codeviz.conf
    note "sshd rejected the change, so it was undone; SSH is as it was."
  fi
fi

settings

step "Security updates now"
note "Installing the updates that are out already (a few minutes)..."
unattended-upgrade || note "unattended-upgrade reported a problem; it tries again daily (/var/log/unattended-upgrades)."

step "Next"
cat <<EOF
   1. Fill in /etc/codeviz/app.env (sudo nano /etc/codeviz/app.env): CODEVIZ_CONTACT and the Turnstile keys.
   2. Put the tunnel token in /etc/codeviz/tunnel.env.
   3. Deploy: sudo $DEPLOY/update.sh
   deploy/README.md has each step.
EOF
if [ -e /var/run/reboot-required ]; then
  echo "   An update needs a reboot: sudo reboot now, then sign in again and carry on (it would happen at 03:00 UTC anyway)."
fi
