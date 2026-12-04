#!/bin/bash
# VOGEL CASINO · Ensayo de restauración en una base AISLADA (vogel_casino_restore; nunca toca la original).
# Uso: restore-verify.sh [backups/db/<archivo>.dump]   (sin argumento: el respaldo más reciente)
# Verifica SHA-256, que el archivo se restaura sin errores, conteos y huellas contra el manifiesto, la suma cero del
# ledger, verify-ledger / verify-audit / verify-rounds sobre la copia y que la base original no cambió.
# Un respaldo solo cuenta como válido después de pasar este ensayo. Lo ejecuta cada semana el temporizador vogel-restore-verify.
set -uo pipefail
cd /opt/vogel-casino
export COMPOSE_PROJECT_NAME=vogel-casino
set -a; . ./.env; set +a
TARGET=vogel_casino_restore
file="${1:-$(ls -1t backups/db/vogel-casino-*.dump | head -n1)}"
manifest="${file%.dump}.manifest.json"
fails=()
check() { if [ "$2" = 1 ]; then echo "[PASA ] $1 ${3:-}"; else echo "[FALLA] $1 ${3:-}"; fails+=("$1"); fi; }
dc() { docker compose "$@"; }
psqlq() { dc exec -T postgres psql -U postgres -d "$1" -v ON_ERROR_STOP=1 -q -At -c "$2"; }

digest_sql="$(sed -n '/^digest_sql="/,/^COMMIT;"/p' server/backup.sh | sed '1s/^digest_sql="//; $s/"$//')"
digest() { echo "$digest_sql" | dc exec -T postgres psql -U postgres -d "$1" -v ON_ERROR_STOP=1 -q -At | grep '|' | head -n1; }

echo "== ensayo de restauración: $file"
orig_before="$(digest vogel_casino)"
want="$(jq -r .sha256 "$manifest")"
got="$(sha256sum "$file" | cut -d' ' -f1)"
[ "$want" = "$got" ] && check "sha256 = manifiesto" 1 "${got:0:16}" || { check "sha256 = manifiesto" 0; echo "ABORTADO: el archivo no es el original"; exit 1; }

psqlq postgres "DROP DATABASE IF EXISTS $TARGET;" >/dev/null
psqlq postgres "CREATE DATABASE $TARGET OWNER vc_migrator ENCODING 'UTF8' TEMPLATE template0;" >/dev/null
psqlq postgres "REVOKE ALL ON DATABASE $TARGET FROM PUBLIC; GRANT CONNECT ON DATABASE $TARGET TO vc_app, vc_readonly, vc_migrator;" >/dev/null
if dc exec -T postgres pg_restore -U postgres -d $TARGET --exit-on-error "/backups/$(basename "$file")"; then r=1; else r=0; fi
check "pg_restore sin errores" $r

IFS='|' read -r -a got_d <<< "$(digest $TARGET)"
keys=(users wallets ledger_transactions ledger_entries audit_log audit_checkpoints ledger_sum ledger_digest wallets_digest audit_digest)
for i in "${!keys[@]}"; do
  k="${keys[$i]}"; exp="$(jq -r ".source.$k" "$manifest")"
  [ "${got_d[$i]}" = "$exp" ] && check "restaurado.$k = manifiesto" 1 "${got_d[$i]}" || check "restaurado.$k = manifiesto" 0 "${got_d[$i]} != $exp"
done
[ "${got_d[6]}" = 0 ] && check "la suma de todas las entradas del ledger es 0" 1 || check "la suma de todas las entradas del ledger es 0" 0

for c in verify-ledger verify-audit verify-rounds; do
  if dc run --rm --no-deps -e DB_NAME=$TARGET --entrypoint python backend -m app.cli $c >/dev/null 2>&1; then check "$c sobre la copia" 1; else check "$c sobre la copia" 0; fi
done

orig_after="$(digest vogel_casino)"
# La base original sigue en uso (puede haber jugadas nuevas): se comprueba que el ensayo no la alteró comparando
# solo si nadie jugó entre medias; si cambió, se informa sin fallar.
[ "$orig_before" = "$orig_after" ] && echo "[PASA ] la base original no cambió durante el ensayo" || echo "[AVISO] la base original tuvo actividad durante el ensayo (normal en producción)"

psqlq postgres "DROP DATABASE IF EXISTS $TARGET;" >/dev/null
if [ ${#fails[@]} = 0 ]; then echo "RESTAURACION VERIFICADA: sin movimientos perdidos ni duplicados."; exit 0; fi
echo "RESTAURACION CON FALLOS: ${fails[*]}"; exit 1
