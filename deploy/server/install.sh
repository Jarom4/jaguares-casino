#!/bin/bash
# VOGEL CASINO · Fase 3 · Instala o ACTUALIZA el casino en el servidor (como root, en /opt/vogel-casino).
# Requiere: imágenes ya cargadas (deploy.ps1 las sube) y .env con DOMAIN. Idempotente:
#   1ª vez : secretos nuevos -> PostgreSQL -> roles mínimos -> migraciones -> resto de servicios -> verificaciones.
#   después: respaldo verificado ANTES de tocar nada -> migraciones -> servicios -> verificaciones.
set -euo pipefail
cd /opt/vogel-casino
[ -s .env ] || { echo "falta /opt/vogel-casino/.env (DOMAIN=...)"; exit 1; }
set -a; . ./.env; set +a
: "${DOMAIN:?falta DOMAIN en .env}"

# Con proveedor SMTP real el backend necesita salida a Internet: se añade el archivo correspondiente.
files="docker-compose.yml"
if [ "${SMTP_HOST:-mailpit}" != "mailpit" ]; then files="$files:docker-compose.smtp.yml"; fi
sed -i '/^COMPOSE_FILE=/d' .env && echo "COMPOSE_FILE=$files" >> .env
export COMPOSE_FILE="$files" COMPOSE_PROJECT_NAME=vogel-casino
dc() { docker compose "$@"; }

echo "== carpetas con su dueño (los contenedores no corren como root)"
install -d -m 0700 -o 1000 -g 1000 caddy-data caddy-config
install -d -m 0750 -o root -g root backups
install -d -m 0700 -o 70 -g 70 backups/db
install -d -m 0700 -o root -g root backups/anchors backups/logs
chmod 0755 postgres postgres/init caddy && chmod 0644 postgres/pg_hba.conf caddy/Caddyfile caddy/tls.caddy && chmod 0755 postgres/init/*.sh

bash server/gen-secrets.sh

first=0
docker volume inspect vogel-casino_pgdata >/dev/null 2>&1 || first=1

echo "== base de datos y Redis"
dc up -d postgres redis
for i in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' vogel-casino-postgres-1 2>/dev/null)" = healthy ] && break; sleep 2
done

if [ "$first" = 0 ]; then
  echo "== actualización: respaldo verificado antes de migrar"
  bash server/backup.sh
fi

echo "== roles de privilegio mínimo (idempotente)"
dc exec -T postgres psql -U postgres -d postgres -q -v ON_ERROR_STOP=1 < server/sql/provision-roles.sql

echo "== migraciones"
dc --profile tools run --rm migrate

echo "== servicios"
dc up -d --remove-orphans
for i in $(seq 1 90); do
  ok=1
  for s in backend frontend caddy; do
    [ "$(docker inspect -f '{{.State.Health.Status}}' vogel-casino-$s-1 2>/dev/null)" = healthy ] || ok=0
  done
  [ $ok = 1 ] && break; sleep 2
done
dc ps --format 'table {{.Service}}\t{{.Status}}'

echo "== tareas programadas: respaldo diario, verificación diaria, ensayo de restauración semanal y purga"
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  install -m 0644 server/systemd/*.service server/systemd/*.timer /etc/systemd/system/
  systemctl daemon-reload
  for t in vogel-backup vogel-verify vogel-restore-verify vogel-maintenance; do systemctl enable --now "$t.timer" >/dev/null; done
  systemctl list-timers 'vogel-*' --no-pager | head -n 6
else
  echo "(sin systemd: entorno de ensayo; las tareas programadas se instalan solo en el servidor real)"
fi

echo "== verificaciones de integridad"
bash server/verify.sh
echo "LISTO: Jaguares Casino en https://$DOMAIN"
