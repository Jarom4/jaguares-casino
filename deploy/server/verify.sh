#!/bin/bash
# VOGEL CASINO · Verificaciones de integridad en producción (las mismas que en local). Sale con 1 si alguna falla.
# Lo ejecuta install.sh y, cada día, el temporizador vogel-verify (journalctl -u vogel-verify).
set -uo pipefail
cd /opt/vogel-casino
set -a; . ./.env; set +a
export COMPOSE_PROJECT_NAME=vogel-casino
db="${1:-vogel_casino}"
fail=0
# Punto de control diario de la auditoría (solo en la base real): fija la cabeza de cada cadena de hashes para que un
# cambio posterior de eventos ya registrados se detecte. verify-audit exige al menos uno.
if [ "$db" = vogel_casino ]; then
  docker compose --profile tools run --rm --no-deps admin-cli audit-checkpoint > /tmp/vc-cp.log 2>&1     && echo "[PASA ] audit-checkpoint" || { echo "[FALLA] audit-checkpoint"; tail -n 5 /tmp/vc-cp.log; fail=1; }
  rm -f /tmp/vc-cp.log
fi
# ledger, rondas y auditoría se verifican con la configuración del backend (rol vc_app y la clave que descifra las
# semillas de equidad, igual que en local); las guardas de la base con admin-cli (dueño del esquema).
for c in verify-ledger verify-rounds verify-audit verify-guards; do
  svc=backend; [ "$c" = verify-guards ] && svc=admin-cli
  if docker compose --profile tools run --rm --no-deps -e DB_NAME="$db" --entrypoint python "$svc" -m app.cli "$c" > "/tmp/vc-$c.log" 2>&1; then
    echo "[PASA ] $c ($db)"
  else
    echo "[FALLA] $c ($db)"; tail -n 20 "/tmp/vc-$c.log"; fail=1
  fi
  rm -f "/tmp/vc-$c.log"
done
exit $fail
