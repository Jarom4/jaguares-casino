#!/bin/bash
# VOGEL CASINO · Fase 3 · Preparación ÚNICA de un servidor Ubuntu 24.04 (Lightsail). Se ejecuta como root
# (deploy/local/deploy.ps1 lo hace por SSH; también sirve como "launch script" de Lightsail). Idempotente.
#   - Actualizaciones automáticas de seguridad, Docker oficial (repositorio de Docker), 2 GB de swap.
#   - SSH solo con llave, sin root ni contraseñas. El cortafuegos real es el de Lightsail (22/80/443).
#   - Carpeta /opt/vogel-casino (root:root 0750) con secretos en 0700.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

echo "== paquetes y actualizaciones de seguridad automáticas"
apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confold upgrade
apt-get -y -q install ca-certificates curl gnupg unattended-upgrades jq
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

echo "== Docker Engine (repositorio oficial de Docker)"
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get -y -q install docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
# Registros de Docker acotados y sin proxy en espacio de usuario (conserva la IP real del cliente).
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "5" },
  "userland-proxy": false,
  "live-restore": true,
  "no-new-privileges": true
}
EOF
systemctl enable docker >/dev/null
systemctl restart docker

echo "== swap de 2 GB (la compilación no ocurre aquí, pero da margen a PostgreSQL y Next.js)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
sysctl -q -w vm.swappiness=10
echo 'vm.swappiness=10' > /etc/sysctl.d/90-vogel.conf

echo "== SSH: solo llave, sin root ni contraseñas"
cat > /etc/ssh/sshd_config.d/90-vogel.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
X11Forwarding no
MaxAuthTries 3
EOF
systemctl reload ssh || systemctl reload sshd || true

echo "== carpeta del casino"
install -d -m 0750 -o root -g root /opt/vogel-casino
echo "LISTO: servidor preparado."
