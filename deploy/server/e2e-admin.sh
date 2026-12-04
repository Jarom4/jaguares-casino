#!/bin/bash
# VOGEL CASINO · Crea un administrador de PRUEBA para las pruebas en Internet (prod-test.ps1).
# Uso: e2e-admin.sh <correo e2e.prod.admin.*@example.com>. La contraseña aleatoria queda en /root/e2e_admin_pw (0600).
set -euo pipefail
email="$1"
case "$email" in e2e.prod.admin.*@example.com) ;; *) echo "solo se permiten correos e2e.prod.admin.*@example.com"; exit 2;; esac
cd /opt/vogel-casino
export COMPOSE_PROJECT_NAME=vogel-casino
umask 077
openssl rand -hex 16 > /root/e2e_admin_pw
pw="$(cat /root/e2e_admin_pw)"
alias="prueba_$(echo "$email" | cut -d. -f4 | cut -d@ -f1 | cut -c1-10)"
printf '%s\n%s\n' "$pw" "$pw" | docker compose --profile tools run --rm -T admin-cli create-admin --email "$email" --alias "$alias" 2>&1 | tail -n 1
