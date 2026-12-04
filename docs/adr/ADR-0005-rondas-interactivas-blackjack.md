# ADR-0005 · Rondas interactivas (Blackjack)

Estado: aceptada (H5, 2026-11-24).

Decisión: el estado de una ronda por pasos es una función pura de (semilla comprometida, nonce, decisiones append-only); no se persisten cartas. Cada apuesta adicional tiene su propia reserva en la billetera H2 y la liquidación es por etapas reanudables (una transacción de ledger por transacción PostgreSQL). Las rondas con decisiones nunca se reembolsan: el abandono se resuelve plantándose.

Motivos: preserva D-06 (verificación independiente), evita almacenar información oculta, respeta la restricción `uq_ledger_transactions_txid` y hace la recuperación idempotente.

Consecuencias: migración 0007; una ronda abierta por usuario; verificación por reproducción; dependencia de la clave que sella las semillas.
