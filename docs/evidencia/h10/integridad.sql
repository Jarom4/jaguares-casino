-- H10 · comprobaciones directas sobre la base de desarrollo. Todas las columnas "debe ser 0" deben dar 0.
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
UNION ALL SELECT 'administradores e2e todavia activos (debe ser 0)', count(*) FROM users WHERE email LIKE 'e2e.%' AND status = 'active'
UNION ALL SELECT 'slots: pago distinto de (apuesta/20) x unidades (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'slots' AND state = 'SETTLED' AND payout <> (bet / 20) * (evaluation->'details'->>'total_units')::bigint
UNION ALL SELECT 'slots: apuesta no multiplo de 20 o fuera de limites (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'slots' AND (bet % 20 <> 0 OR bet < 100 OR bet > 5000)
UNION ALL SELECT 'slots: giros gratis guardados distintos de los que dan los bonos (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'slots' AND state = 'SETTLED' AND jsonb_array_length(result->'free_stops') <> CASE (evaluation->'details'->'bonus'->>'count')::int WHEN 3 THEN 6 WHEN 4 THEN 10 WHEN 5 THEN 15 ELSE 0 END
UNION ALL SELECT 'slots: ronda liquidada sin exactamente una reserva y una liquidacion (debe ser 0)', count(*) FROM game_rounds r WHERE r.game_id = 'slots' AND r.state = 'SETTLED' AND ((SELECT count(*) FROM ledger_transactions t WHERE t.reservation_id = r.id AND t.type = 'bet_place') <> 1 OR (SELECT count(*) FROM ledger_transactions t WHERE t.reservation_id = r.id AND t.type = 'bet_settle') <> 1)
UNION ALL SELECT 'slots: rondas liquidadas sin traza del generador (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'slots' AND state = 'SETTLED' AND (rng_trace IS NULL OR jsonb_array_length(rng_trace) <> 5 + 5 * jsonb_array_length(result->'free_stops'))
UNION ALL SELECT 'slots: rondas liquidadas en la base de desarrollo', count(*) FROM game_rounds WHERE game_id = 'slots' AND state = 'SETTLED'
UNION ALL SELECT 'plinko: pago distinto de apuesta x tabla o casilla distinta del recorrido (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'plinko' AND state = 'SETTLED' AND (payout <> bet * (evaluation->'details'->>'multiplier_x10')::bigint / 10 OR (evaluation->'details'->>'bucket')::int <> (SELECT sum(x::int) FROM jsonb_array_elements_text(result->'path') x))
UNION ALL SELECT 'mines: pago cobrado distinto de la formula recalculada en SQL (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'mines' AND state = 'SETTLED' AND result->>'status' = 'cashed' AND payout <> floor((bet::numeric * 99 * (factorial(25) / (factorial((result->>'safe')::int) * factorial((25) - ((result->>'safe')::int))))) / (100 * (factorial(25 - (result->>'mine_count')::int) / (factorial((result->>'safe')::int) * factorial((25 - (result->>'mine_count')::int) - ((result->>'safe')::int))))))
UNION ALL SELECT 'mines: mina pagada o abandono sin devolver (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'mines' AND state = 'SETTLED' AND ((result->>'status' = 'lost' AND payout <> 0) OR (result->>'status' = 'abandoned' AND payout <> bet))
UNION ALL SELECT 'crash: cobro por encima de la caida o pago distinto de apuesta x cobro (debe ser 0)', count(*) FROM game_rounds WHERE game_id = 'crash' AND state = 'SETTLED' AND (COALESCE((result->>'cashed_x100')::bigint, 0) > (result->>'crash_x100')::bigint OR payout <> bet * COALESCE((result->>'cashed_x100')::bigint, 0) / 100)
UNION ALL SELECT 'crash: ronda liquidada sin exactamente un cierre (debe ser 0)', count(*) FROM game_rounds r WHERE game_id = 'crash' AND state = 'SETTLED' AND (SELECT count(*) FROM game_round_actions a WHERE a.round_id = r.id) <> 1
UNION ALL SELECT 'H10: ronda liquidada sin exactamente una reserva y una liquidacion (debe ser 0)', count(*) FROM game_rounds r WHERE r.game_id IN ('plinko','mines','crash') AND r.state = 'SETTLED' AND ((SELECT count(*) FROM ledger_transactions t WHERE t.reservation_id = r.id AND t.type = 'bet_place') <> 1 OR (SELECT count(*) FROM ledger_transactions t WHERE t.reservation_id = r.id AND t.type = 'bet_settle') <> 1)
UNION ALL SELECT 'H10: ronda liquidada sin traza del generador (debe ser 0)', count(*) FROM game_rounds WHERE game_id IN ('plinko','mines','crash') AND state = 'SETTLED' AND rng_trace IS NULL
UNION ALL SELECT 'plinko liquidadas en desarrollo', count(*) FROM game_rounds WHERE game_id = 'plinko' AND state = 'SETTLED'
UNION ALL SELECT 'mines liquidadas en desarrollo', count(*) FROM game_rounds WHERE game_id = 'mines' AND state = 'SETTLED'
UNION ALL SELECT 'crash liquidadas en desarrollo', count(*) FROM game_rounds WHERE game_id = 'crash' AND state = 'SETTLED';
