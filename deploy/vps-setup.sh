#!/bin/sh
# One-time (and repeatable) setup of the VPS the app runs on behind the Cloudflare tunnel (README, "VPS").
# Ubuntu 24.04. Run as root:  sudo sh vps-setup.sh [backup-pull.pub]
#
#   - user `deploy` (docker, sudo) with the same ssh key as the first user; /opt/cinder belongs to it
#   - ssh: keys only, no root, no passwords (checked with sshd -T at the end)
#   - ufw: incoming only 22/tcp, IPv4 and IPv6. NOTE: Docker bypasses ufw for published ports, so the stack
#     must publish nothing but web on 127.0.0.1 (never set BIND_ADDR on the VPS)
#   - unattended security upgrades, without automatic reboots; fail2ban on ssh
#   - Docker Engine + compose plugin from Docker's apt repository; 2 GB swap
#   - optional: user `backup-pull` whose only key (the file given as the argument) can do one thing: receive
#     a tar of recent dumps (deploy/backup-export.sh); used by the owner's PC for its daily copy
set -eu
[ "$(id -u)" = 0 ] || { echo "run as root: sudo sh $0" >&2; exit 1; }
PULL_KEY="${1:-}"
HERE=$(cd "$(dirname "$0")" && pwd)
export DEBIAN_FRONTEND=noninteractive

step() { echo "== $*"; }

step "packages"
apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confold upgrade
apt-get -y -q install ca-certificates curl gnupg ufw fail2ban unattended-upgrades

step "user deploy"
id deploy >/dev/null 2>&1 || adduser --disabled-password --gecos "" deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
first=$(getent passwd 1000 | cut -d: -f6)
if [ ! -s /home/deploy/.ssh/authorized_keys ] && [ -s "$first/.ssh/authorized_keys" ]; then
  install -m 600 -o deploy -g deploy "$first/.ssh/authorized_keys" /home/deploy/.ssh/authorized_keys
fi
echo "deploy ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/90-deploy
chmod 440 /etc/sudoers.d/90-deploy
visudo -cf /etc/sudoers.d/90-deploy >/dev/null
install -d -m 755 -o deploy -g deploy /opt/cinder

step "ssh: keys only"
cat > /etc/ssh/sshd_config.d/00-cinder.conf <<'EOF'
# deploy/vps-setup.sh. The first value of each option wins, so this file (00-) overrides the cloud image's.
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 4
EOF
sshd -t
systemctl reload ssh

step "firewall: only 22/tcp in (IPv4 + IPv6)"
sed -i 's/^IPV6=.*/IPV6=yes/' /etc/default/ufw
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw limit 22/tcp >/dev/null
ufw --force enable >/dev/null

step "unattended upgrades, no automatic reboot"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
cat > /etc/apt/apt.conf.d/52cinder-no-reboot <<'EOF'
// deploy/vps-setup.sh: reboots are done by hand, never in the middle of the bar's day
Unattended-Upgrade::Automatic-Reboot "false";
EOF
systemctl enable --now unattended-upgrades >/dev/null

step "fail2ban on ssh"
cat > /etc/fail2ban/jail.d/cinder.local <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable fail2ban >/dev/null
systemctl restart fail2ban

step "swap 2 GB"
if ! swapon --show=NAME --noheadings | grep -qx /swapfile; then
  [ -f /swapfile ] || { fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile >/dev/null; }
  swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/90-cinder-swap.conf
sysctl -q -p /etc/sysctl.d/90-cinder-swap.conf

step "docker"
if ! command -v docker >/dev/null 2>&1; then
  install -d -m 755 /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker >/dev/null
usermod -aG docker deploy

if [ -n "$PULL_KEY" ]; then
  step "user backup-pull: one key, one command"
  id backup-pull >/dev/null 2>&1 || adduser --disabled-password --gecos "" backup-pull
  install -m 755 "$HERE/backup-export.sh" /usr/local/bin/cinder-backup-export
  install -d -m 755 -o root -g root /home/backup-pull/.ssh
  # restrict: no shell, no forwarding, no pty; whatever the client asks, only the export runs
  printf 'restrict,command="/usr/local/bin/cinder-backup-export" %s\n' "$(cat "$PULL_KEY")" \
    > /home/backup-pull/.ssh/authorized_keys
  chmod 644 /home/backup-pull/.ssh/authorized_keys # owned by root: the user cannot change it
  # dumps hold the whole database (password hashes too): readable by root and backup-pull only, not by others
  install -d -o root -g backup-pull -m 750 /opt/cinder/backups
  chgrp backup-pull /opt/cinder/backups && chmod 750 /opt/cinder/backups
fi

step "check"
sshd -T | grep -Ei '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication) '
ufw status verbose | sed -n '1,20p'
swapon --show
docker --version
docker compose version
echo "done"
