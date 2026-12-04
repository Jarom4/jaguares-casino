#!/bin/bash
# VOGEL CASINO · Cierra las cuentas de prueba e2e.prod.* (estado closed + sesiones revocadas). No borra historial,
# ledger ni auditoría. Borra la contraseña temporal del administrador de prueba y comprueba la integridad.
set -uo pipefail
cd /opt/vogel-casino
export COMPOSE_PROJECT_NAME=vogel-casino
rm -f /root/e2e_admin_pw
docker compose exec -T postgres psql -U postgres -d vogel_casino -v ON_ERROR_STOP=1 -q -At <<'SQL'
UPDATE sessions SET revoked_at = now(), revoke_reason = 'e2e' WHERE revoked_at IS NULL
  AND user_id IN (SELECT id FROM users WHERE email LIKE 'e2e.prod.%');
UPDATE users SET status = 'closed' WHERE email LIKE 'e2e.prod.%' AND status <> 'closed';
SELECT 'cuentas de prueba cerradas: ' || count(*) FROM users WHERE email LIKE 'e2e.prod.%' AND status = 'closed';
SQL
bash server/verify.sh
