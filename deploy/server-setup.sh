#!/usr/bin/env bash
# Sets up the BuildSocial server (Debian 13 on Google Compute Engine): data disk, Docker, swap, automatic
# security updates and Google's Ops Agent. Safe to run again: each step checks first and changes only what's
# missing. It never formats a disk that already has data on it.
#
#   sudo bash deploy/server-setup.sh
#
# Expects the VM from the GCP setup: a second disk named "buildsocial-data" attached
# (it appears as /dev/disk/by-id/google-buildsocial-data).
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "Run it with sudo: sudo bash $0" >&2; exit 1; }
APP_USER="${SUDO_USER:-}" # the person who ran sudo: gets Docker access and owns /opt/buildsocial

DISK=/dev/disk/by-id/google-buildsocial-data
DATA=/mnt/data            # the data disk: Docker keeps the database, certificates and images here
DOCKER_ROOT=$DATA/docker
APP_DIR=/opt/buildsocial  # the code (a git clone) and .env.production
export DEBIAN_FRONTEND=noninteractive

step() { echo; echo "==> $*"; }

# ---------------------------------------------------------------- 1. the data disk
step "Data disk"
[[ -e $DISK ]] || { echo "No data disk at $DISK: attach buildsocial-data to this VM first." >&2; exit 1; }
if blkid "$DISK" >/dev/null 2>&1; then
  echo "already formatted: keeping its data"
else
  echo "blank: formatting it (ext4)"
  mkfs.ext4 -q -m 0 -E lazy_itable_init=0,lazy_journal_init=0,discard -L buildsocial-data "$DISK"
fi
mkdir -p "$DATA"
uuid="$(blkid -s UUID -o value "$DISK")"
# nofail: the server still boots if the disk is missing (so you can get in and fix it)...
grep -q "UUID=$uuid" /etc/fstab || echo "UUID=$uuid $DATA ext4 discard,defaults,nofail 0 2" >> /etc/fstab
mountpoint -q "$DATA" || mount "$DATA"
mkdir -p "$DOCKER_ROOT"
# ...but Docker refuses to start without it. Otherwise it would quietly start on the system disk with an
# EMPTY database, and the site would look like it had lost everything.
mkdir -p /etc/systemd/system/docker.service.d
cat > /etc/systemd/system/docker.service.d/10-needs-data-disk.conf <<EOF
[Unit]
RequiresMountsFor=$DOCKER_ROOT
EOF
df -h "$DATA" | tail -1

# ---------------------------------------------------------------- 2. Docker's settings (before installing it)
step "Docker settings"
mkdir -p /etc/docker
cat > /etc/docker/daemon.json.new <<EOF
{
  "data-root": "$DOCKER_ROOT",
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "live-restore": true
}
EOF
# data-root: everything Docker stores lives on the data disk. log-opts: no container's logs can fill the disk.
# live-restore: the site keeps running while Docker itself is being updated.
if cmp -s /etc/docker/daemon.json.new /etc/docker/daemon.json 2>/dev/null; then
  rm /etc/docker/daemon.json.new; echo "unchanged"
else
  mv /etc/docker/daemon.json.new /etc/docker/daemon.json; echo "written"
  changed_docker_config=1
fi

# ---------------------------------------------------------------- 3. swap
step "Swap (2 GB safety net for memory spikes)"
if [[ ! -f /swapfile ]]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap -q /swapfile
fi
swapon --show=NAME --noheadings | grep -qx /swapfile || swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
# Use swap only when memory is really short (default 60 swaps too eagerly for a server).
echo 'vm.swappiness=10' > /etc/sysctl.d/90-buildsocial.conf && sysctl -q -p /etc/sysctl.d/90-buildsocial.conf
free -h | sed -n '1,3p'

# ---------------------------------------------------------------- 4. packages and Docker
step "Packages and Docker"
apt-get update -q
apt-get install -y -q ca-certificates curl git unattended-upgrades
if [[ ! -f /etc/apt/sources.list.d/docker.list ]]; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  codename="$(. /etc/os-release && echo "$VERSION_CODENAME")"
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $codename stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
fi
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl daemon-reload
systemctl enable -q docker
if [[ -n "${changed_docker_config:-}" ]]; then systemctl restart docker; else systemctl start docker; fi
echo "data folder: $(docker info --format '{{.DockerRootDir}}')"
docker --version && docker compose version

# ---------------------------------------------------------------- 5. automatic security updates
step "Automatic security updates"
# Debian's own security fixes, installed every night. Docker's packages are left alone (updated deliberately),
# and the server never reboots by itself: kernel updates wait for a planned restart.
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
systemctl enable -q --now unattended-upgrades
echo "on"

# ---------------------------------------------------------------- 6. Google Ops Agent (logs and metrics)
step "Google Ops Agent"
if ! systemctl is-active -q google-cloud-ops-agent 2>/dev/null; then
  tmp="$(mktemp -d)"
  if curl -fsSL https://dl.google.com/cloudagents/add-google-cloud-ops-agent-repo.sh -o "$tmp/add-repo.sh" \
     && bash "$tmp/add-repo.sh" --also-install; then
    echo "installed"
  else
    # Not fatal: the site works without it, we just lose the memory/disk graphs in Cloud Monitoring.
    echo "WARNING: the Ops Agent didn't install (Google may not support this Debian version yet); skipping" >&2
  fi
  rm -rf "$tmp"
fi
if [[ -d /etc/google-cloud-ops-agent ]]; then
  # Besides the system logs, send the containers' logs (api, worker, caddy, ...) to Cloud Logging.
  cat > /etc/google-cloud-ops-agent/config.yaml <<EOF
logging:
  receivers:
    containers:
      type: files
      include_paths: [$DOCKER_ROOT/containers/*/*-json.log]
  service:
    pipelines:
      containers:
        receivers: [containers]
EOF
  systemctl restart google-cloud-ops-agent || true
  systemctl is-active google-cloud-ops-agent || true
fi

# ---------------------------------------------------------------- 7. the app folder
step "App folder $APP_DIR"
mkdir -p "$APP_DIR"
if [[ -n "$APP_USER" && "$APP_USER" != root ]]; then
  chown "$APP_USER": "$APP_DIR"
  # Lets you run docker without sudo (sign out and back in for it to apply). Note: Docker access is as
  # powerful as root, which is fine on a server only you can log in to.
  usermod -aG docker "$APP_USER"
fi
ls -ld "$APP_DIR"

step "Done"
