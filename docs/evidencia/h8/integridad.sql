-- H8 · comprobaciones directas sobre la base de desarrollo. Todas las columnas "debe ser 0" deben dar 0.
SELECT 'reservas cerradas dos veces (debe ser 0)' AS comprobacion, count(*) AS valor FROM (
  SELECT reservation_id FROM ledger_transactions WHERE reservation_id IS NOT NULL GROUP BY reservation_id, (type = 'bet_place') HAVING count(*) > 1) x
UNION ALL SELECT 'billeteras de jugador con saldo negativo (debe ser 0)', count(*) FROM wallets WHERE kind = 'player' AND (available < 0 OR reserved < 0 OR surplus < 0)
UNION ALL SELECT 'asientos usados por mas de una solicitud (debe ser 0)', count(*) FROM (
  SELECT executed_tx_id FROM admin_requests WHERE executed_tx_id IS NOT NULL GROUP BY executed_tx_id HAVING count(*) > 1) y
UNION ALL SELECT 'solicitudes decididas por quien las creo, salvo cancelar (debe ser 0)', count(*) FROM admin_requests WHERE decided_by = requested_by AND status <> 'cancelled'
UNION ALL SELECT 'ejecutadas sin asiento o sin ejecutar con asiento (debe ser 0)', count(*) FROM admin_requests WHERE (status = 'executed') <> (executed_tx_id IS NOT NULL)
UNION ALL SELECT 'ajustes o reversiones desde la 0009 sin solicitud ejecutada (debe ser 0)', count(*) FROM ledger_transactions t
  WHERE t.type IN ('admin_adjust', 'reversal') AND t.created_at >= (SELECT min(created_at) FROM admin_requests)
    AND NOT EXISTS (SELECT 1 FROM admin_requests q WHERE q.executed_tx_id = t.id AND q.status = 'executed')
UNION ALL SELECT 'disparador de pruebas en la base de desarrollo (debe ser 0)', count(*) FROM pg_trigger WHERE tgname = 'aaa_test_autoapprove'
UNION ALL SELECT 'disparador de doble aprobacion habilitado (debe ser 1)', count(*) FROM pg_trigger WHERE tgname = 'zz_ledger_admin_requires_approval' AND tgenabled = 'O'
UNION ALL SELECT 'mesas de poker liquidadas', count(*) FROM game_rounds WHERE game_id = 'poker' AND state = 'SETTLED'
UNION ALL SELECT 'solicitudes de ajuste ejecutadas', count(*) FROM admin_requests WHERE status = 'executed'
UNION ALL SELECT 'administradores e2e todavia activos (debe ser 0)', count(*) FROM users WHERE email LIKE 'e2e.%' AND status = 'active';
