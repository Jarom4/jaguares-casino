# ADR-0003 · Máquina de estados de la ronda y liquidación en una sola transacción

- **Estado:** **IMPLEMENTADA y PROBADA en H3** (migración `0005_motor_juegos`, `game_engine/engine.py`; pruebas en `tests/integration/test_game_engine.py`).
- **Relación con las decisiones del propietario:** no modifica D-01 a D-20. Usa la billetera y el ledger de H2 **sin duplicarlos**.
- **Documentos relacionados:** `19-h3-resultados.md` (§7–§9), `ADR-0001` (saldos derivados), `15-h2a-arquitectura-billetera.md`.

## 1. Contexto
Una ronda toca dos sistemas: el **ledger** (créditos) y los **datos de la ronda** (estado, resultado). Si se actualizan en transacciones separadas, un fallo entre ambas deja créditos reservados sin ronda, rondas liquidadas sin asiento o, peor, un **resultado conocido antes de que el dinero se mueva** (el jugador podría provocar la cancelación cuando va a perder).

## 2. Decisión
1. **Una transacción por fase y sin coordinación entre transacciones.** Reservar y crear la ronda ocurren en **una** transacción de PostgreSQL (`ledger.post` dentro de la transacción del llamador, sin `commit` intermedio). Generar el resultado, calcular el pago, liquidar en el ledger y cerrar la ronda ocurren en **otra** única transacción.
2. **El resultado nace y se liquida en el mismo `COMMIT`.** Una ronda `RESERVED` **nunca tiene resultado**. Si algo falla, todo se deshace (incluido el resultado) y la recuperación solo puede **reembolsar** la apuesta. Así «cancelar si voy perdiendo» es imposible por construcción; en cambio, tras el `COMMIT` el resultado queda fijo y los reintentos solo lo repiten.
3. **Máquina de estados guardada por PostgreSQL**, no solo por Python: `CREATED → VALIDATED → RESERVED → RUNNING → SETTLED`, y `REFUNDED` (desde RESERVED/RUNNING) y `FAILED` (desde cualquier estado no final). Un disparador `game_rounds_guard` valida la matriz de transiciones, hace **inmutables** las columnas de identidad (usuario, apuesta, parámetros, versiones, clave), permite **escribir el resultado una sola vez**, congela las rondas finales y prohíbe `DELETE`/`TRUNCATE`. El rol de la aplicación solo puede actualizar columnas concretas.
4. **Enlace ledger ↔ ronda en ambos sentidos con disparadores diferidos** (se evalúan al `COMMIT`): toda transacción `bet_place/bet_settle/refund` con reserva de juego exige una ronda en el estado y con los importes exactos (reserva = apuesta; liquidación = pago bruto de la ronda; reembolso = apuesta); y toda ronda `RESERVED/RUNNING/SETTLED/REFUNDED` exige su asiento. **Una reserva de juego solo puede abrirse y cerrarse a través del motor.**
5. **Idempotencia por `(usuario, clave)`** con huella de la solicitud (distinta apuesta con la misma clave → conflicto). El identificador de la ronda se deriva de forma determinista (`uuid5(usuario:clave)`) para que los reintentos concurrentes converjan; el bloqueo del monedero (`FOR UPDATE`) serializa al jugador.
6. **Fallos del código de un juego** (excepción, pago inválido) provocan `GameExecutionError`: se deshace la liquidación, se **reembolsa** y la ronda queda `FAILED` (o `REFUNDED` si estaba reservada), sin créditos atrapados. Los asientos de cierre (`bet_settle`, `refund`) se permiten aunque la cuenta se suspenda tras apostar (relajación en `wallet/ledger.py`).
7. **Recuperación:** `recover_stuck(n)` reembolsa las rondas abiertas con más de `n` segundos; es idempotente. `verify-rounds` informa de rondas abiertas vencidas y de cualquier incoherencia.
8. **Auditoría doble:** cadena de hashes de auditoría (`rounds:<usuario>`) y tabla de eventos `game_round_events`, escrita por un disparador `SECURITY DEFINER` (`vc_ledger_definer`); la aplicación solo puede leerla.

## 3. Alternativas descartadas
| Alternativa | Motivo |
|---|---|
| Reservar en una transacción, jugar en otra y liquidar en una tercera (saga) | Ventana en la que existe un resultado sin liquidar: permite cancelar selectivamente y exige compensaciones. |
| Estado solo en Python | Un error o una inyección con las credenciales de la aplicación podría saltarse estados; por eso las reglas viven también en PostgreSQL. |
| Saldo del juego en tabla propia | Segunda fuente de verdad: prohibido; la única fuente es el ledger de H2. |
| Cola asíncrona para liquidar | Añade infraestructura y latencia; no se necesita para juegos instantáneos. |

## 4. Consecuencias
- El camino rápido es de **dos transacciones cortas** por ronda instantánea; en la segunda se retiene el bloqueo del monedero solo el tiempo del cálculo (el código del juego debe ser rápido y sin E/S).
- Los juegos con pasos (no instantáneos) quedan `RESERVED` hasta que se resuelven; si el propio juego necesita estado intermedio visible (p. ej. cartas), eso será una ampliación de H4 que **no puede** generar el resultado final antes de la liquidación sin una decisión nueva.
- El importe máximo de un pago está limitado (`MAX_PAYOUT = 2^61`) y la billetera reparte el exceso del tope de 1.000.000 entre disponible y excedente según las reglas de H2 (`08-analisis-saldo-maximo.md`).
