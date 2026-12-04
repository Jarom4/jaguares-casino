-- H11 · integridad de las mesas multijugador en la base de desarrollo (solo lectura)
SELECT 'mesas: fichas distintas de lo comprado (debe ser 0)' AS comprobacion,
       (SELECT count(*) FROM (SELECT table_id FROM mp_seats GROUP BY table_id HAVING sum(stack) <> sum(buy_in)) x) AS valor
UNION ALL SELECT 'mesas cerradas con resultado neto distinto de cero (debe ser 0)',
       (SELECT count(*) FROM (SELECT s.table_id FROM mp_seats s JOIN game_rounds r ON r.id = s.round_id JOIN mp_tables t ON t.id = s.table_id
         WHERE t.state = 'closed' GROUP BY s.table_id HAVING sum(r.net) <> 0) x)
UNION ALL SELECT 'asientos cerrados sin liquidacion por sus fichas (debe ser 0)',
       (SELECT count(*) FROM mp_seats s JOIN game_rounds r ON r.id = s.round_id WHERE s.left_at IS NOT NULL AND (r.state <> 'SETTLED' OR r.payout <> s.stack))
UNION ALL SELECT 'asientos sin exactamente una reserva (debe ser 0)',
       (SELECT count(*) FROM mp_seats s WHERE (SELECT count(*) FROM ledger_transactions l WHERE l.reservation_id = s.round_id AND l.type = 'bet_place') <> 1)
UNION ALL SELECT 'asientos cerrados sin exactamente una liquidacion (debe ser 0)',
       (SELECT count(*) FROM mp_seats s WHERE s.left_at IS NOT NULL AND (SELECT count(*) FROM ledger_transactions l WHERE l.reservation_id = s.round_id AND l.type = 'bet_settle') <> 1)
UNION ALL SELECT 'reembolsos de mesas (debe ser 0)',
       (SELECT count(*) FROM ledger_transactions l JOIN mp_seats s ON s.round_id = l.reservation_id WHERE l.type = 'refund')
UNION ALL SELECT 'jugadores en dos asientos a la vez (debe ser 0)',
       (SELECT count(*) FROM (SELECT user_id FROM mp_seats WHERE left_at IS NULL GROUP BY user_id HAVING count(*) > 1) x)
UNION ALL SELECT 'asientos ocupados dos veces (debe ser 0)',
       (SELECT count(*) FROM (SELECT table_id, seat_no FROM mp_seats WHERE left_at IS NULL GROUP BY 1, 2 HAVING count(*) > 1) x)
UNION ALL SELECT 'manos terminadas con cartas privadas guardadas (debe ser 0)',
       (SELECT count(*) FROM mp_hands WHERE result::text ~ '"(cards|hole|deck)"')
UNION ALL SELECT 'eventos de auditoria de mesas con cartas o semillas (debe ser 0)',
       (SELECT count(*) FROM audit_log WHERE stream_id LIKE 'mp:%' AND data::text ~ '"(cards|hole|deck|seed)"')
UNION ALL SELECT 'asientos ocupados al terminar las pruebas', (SELECT count(*) FROM mp_seats WHERE left_at IS NULL)
UNION ALL SELECT 'mesas jugadas y cerradas', (SELECT count(*) FROM mp_tables WHERE state = 'closed' AND hand_no > 0)
UNION ALL SELECT 'manos jugadas en desarrollo', (SELECT count(*) FROM mp_hands WHERE completed_at IS NOT NULL)
UNION ALL SELECT 'mesas en recuperacion (debe ser 0)', (SELECT count(*) FROM mp_tables WHERE state = 'recovery');
