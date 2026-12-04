#!/bin/bash
# VOGEL CASINO · Respaldo de PostgreSQL en el servidor (formato custom de pg_dump, lectura consistente).
#   - Archivo en /opt/vogel-casino/backups/db (solo root y el usuario de PostgreSQL), con SHA-256 y un manifiesto con
#     conteos y huellas del ledger, monederos y auditoría (las mismas que ops/scripts/backup-db.ps1).
#   - Comprueba que el archivo se puede leer (pg_restore --list). Conserva 14 días.
#   - Fuera del servidor: instantáneas automáticas diarias de Lightsail y deploy/local/pull-backups.ps1 (copia al PC).
set -euo pipefail
cd /opt/vogel-casino
export COMPOSE_PROJECT_NAME=vogel-casino
set -a; . ./.env; set +a
ts="$(date -u +%Y%m%d-%H%M%S)"
name="vogel-casino-$ts"
dc() { docker compose "$@"; }

digest_sql="BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT (SELECT count(*) FROM users) || '|' || (SELECT count(*) FROM wallets) || '|' || (SELECT count(*) FROM ledger_transactions) || '|' ||
       (SELECT count(*) FROM ledger_entries) || '|' || (SELECT count(*) FROM audit_log) || '|' || (SELECT count(*) FROM audit_checkpoints) || '|' ||
       (SELECT COALESCE(sum(amount), 0) FROM ledger_entries) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id::text || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM ledger_transactions) || '|' ||
       (SELECT md5(COALESCE(string_agg(user_id::text || ':' || available || ':' || reserved || ':' || surplus || ':' || version, ',' ORDER BY user_id), '')) FROM wallets) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM audit_log);
COMMIT;"

digest() { echo "$digest_sql" | dc exec -T postgres psql -U postgres -d "$1" -v ON_ERROR_STOP=1 -q -At | grep '|' | head -n1; }

before="$(digest vogel_casino)"
dc exec -T postgres pg_dump -U postgres -d vogel_casino -Fc -Z 6 -f "/backups/$name.dump"
dc exec -T postgres pg_restore --list "/backups/$name.dump" > /dev/null
sum="$(sha256sum "backups/db/$name.dump" | cut -d' ' -f1)"
IFS='|' read -r users wallets ltx lent audit ckpt lsum ldig wdig adig <<< "$before"
rev="$(dc exec -T postgres psql -U postgres -d vogel_casino -At -c 'SELECT version_num FROM alembic_version' | tr -d '\r')"
cat > "backups/db/$name.manifest.json" <<EOF
{"file":"$name.dump","sha256":"$sum","created_utc":"$ts","alembic_revision":"$rev",
 "source":{"users":$users,"wallets":$wallets,"ledger_transactions":$ltx,"ledger_entries":$lent,"audit_log":$audit,
 "audit_checkpoints":$ckpt,"ledger_sum":$lsum,"ledger_digest":"$ldig","wallets_digest":"$wdig","audit_digest":"$adig"}}
EOF
chmod 0400 "backups/db/$name.dump" "backups/db/$name.manifest.json"
chown 70:70 "backups/db/$name.dump" "backups/db/$name.manifest.json"
find backups/db -name 'vogel-casino-*' -mtime +14 -delete
echo "RESPALDO OK: backups/db/$name.dump sha256 ${sum:0:16}… ($users usuarios, $ltx transacciones, revisión $rev)"
