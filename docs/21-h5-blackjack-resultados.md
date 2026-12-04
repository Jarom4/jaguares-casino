# H5 · Blackjack — resultados (2026-11-24)

Segundo juego real de VOGEL CASINO (créditos virtuales, solo local). Reutiliza el motor H3, la billetera/ledger H2, la autenticación H1 y el diseño de Dados. Ruta: `/juegos/blackjack`.

## 1. Reglas definitivas (variante inmutable `bj6_s17`, versión 1.0.0)

- 6 barajas estándar (312 cartas), sin comodines. 2–10 = su número; J/Q/K = 10; As = 1 u 11.
- El crupier se planta en todo 17 (S17, también 17 suave). Sin rendición, sin seguro.
- Acciones: PEDIR, PLANTARSE, DOBLAR (dos primeras cartas de la mano, también tras dividir salvo ases), DIVIDIR (hasta 4 manos, re-división permitida; ases: una carta cada uno, sin re-dividir ni doblar).
- Blackjack natural (2 cartas iniciales sin dividir) paga 3:2; victoria 1:1; empate devuelve la apuesta; BJ jugador + BJ crupier = empate. Un 21 tras dividir o con 3+ cartas NO es natural.
- El crupier comprueba Blackjack si su carta visible es As o de valor 10.
- **Decisiones de diseño para ambigüedades (documentadas antes de implementar):** (a) solo se divide por MISMO RANGO (K–Q no es pareja); (b) al dividir se reparte una carta a la mano izquierda y luego a la derecha; (c) si todas las manos se pasan, el crupier no roba; (d) apuestas pares (100–5.000) para que 3:2 sea exacto en enteros; (e) 21 se planta automáticamente.
- Pagos (A = apuesta de la mano, doblada = 2A): natural 5A/2 bruto (+1,5A), victoria 2A, empate A, derrota/pasarse 0.

## 2. Arquitectura

- Ronda interactiva = función pura de (semilla, nonce) → baraja de 312 cartas por Fisher–Yates con el CSPRNG de H3 (311 extracciones en `rng_trace`) + decisiones append-only (`game_round_actions`). No se guardan cartas; el servidor reconstruye el estado en cada petición. El cliente nunca recibe la carta oculta ni cartas futuras (comprobado en API y E2E).
- Máquina de estados H3 reutilizada (RESERVED mientras se juega → RUNNING con resultado almacenado → SETTLED). Un `step` por decisión da idempotencia (repetir = misma vista; otra acción = `action_conflict`; paso erróneo = `step_mismatch`).
- Economía: cada apuesta adicional (doblar/dividir) tiene su reserva propia (`game_round_wagers`, `uuid5(round, "wager:n")`) vía el servicio de billetera H2; el ledger exige una transacción contable por transacción PostgreSQL, por lo que la liquidación es por etapas reanudables (reservas adicionales con pago 0, la principal al final con el pago total). Una ronda con decisiones no se reembolsa (`interactive_round`).
- Recuperación: una ronda por usuario (`open_round_exists`); `GET /games/blackjack/hands/active` retoma la partida tras cerrar el navegador/perder conexión; inactividad > 900 s ⇒ el sistema se planta por el jugador y liquida (un abandono nunca se reembolsa). `recover-rounds` completa liquidaciones RUNNING.
- Migración `0007_rondas_interactivas`: columna `wagered`, tablas de apuestas/acciones, triggers/guardas, funciones `game_round_check` y `ledger_game_link` ampliadas, inmutabilidad.
- Verificación D-06: `backend/tools/verify_blackjack.py` (solo biblioteca estándar) reproduce barajado, cartas, decisiones y pagos a partir de la prueba con semilla revelada.

## 3. Matemática (`docs/evidencia/h5/matematica-blackjack.md`)

Supuestos: 6 barajas, S17, 3:2, sin rendición/seguro, re-división hasta 4, DAS, estrategia de referencia = acción de máximo valor esperado (baraja infinita para EV) + tabla estándar de divisiones. **No existe RTP universal: depende de la estrategia.**

- P(natural jugador) = 192/4043 = 4,749 %. BJ del crupier con As visible 30,868 %, con 10 visible 7,717 %.
- Distribuciones exactas del crupier por carta visible y EV de decisiones (tablas en el documento de evidencia).
- Simulación independiente de 3.000.000 rondas con estrategia de referencia: RTP 99,703 %, ventaja de la casa **0,297 % ± 0,115 %** (IC 95 %); naturales 4,750 % (exacto 4,749 %); manos: victoria 39,16 %, BJ 4,41 %, empate 8,59 %, derrota 32,17 %, pasarse 15,68 %.
- Un jugador que no use la estrategia tiene ventaja de la casa mayor. Nada depende del saldo, historial o identidad.

## 4. Pruebas

| Batería | Resultado |
|---|---|
| Pytest backend completo (PostgreSQL y Redis reales) | **937 pasan** (783 previas + 154 nuevas de H5), 0 fallos |
| Unitarias de reglas | 54 (incl. 30.000 partidas diferenciales contra la reimplementación independiente) |
| Integración de motor / API | 35 / 65 (30 partidas aleatorias verificadas con la herramienta independiente tras revelar la semilla; BOLA, cuerpos inválidos, doble clic concurrente, recuperación, abandono, fallos a mitad de liquidación) |
| E2E Playwright | **33 pasan** (25 previas + 8 de H5: partida completa, pedir/doblar, dividir, recuperación tras recargar, pérdida de conexión, verificación, reglas/navegación, móvil + movimiento reducido) |
| `check-backend` (ruff, format, mypy, import-linter, bandit, pip-audit) | OK |
| `scan-security` | Trivy HIGH+CRITICAL = 0 salvo Caddy (1 HIGH residual); npm audit 0; Semgrep 0; Gitleaks sin fugas |
| `verify-h0` | 105 comprobaciones pasan |
| `verify-ledger` / `verify-rounds` / `verify-audit` | OK (144 rondas, sin abiertas ni pagos duplicados tras `recover-rounds`) |
| Respaldo + `restore-verify` | Restauración verificada |

Evidencia: `docs/evidencia/h5/` (pytest, playwright, check-backend, scan-security, verify-h0, matemática, capturas `bj-*.png`).

## 5. Problemas encontrados y corregidos

- Varias transacciones de ledger en una sola transacción PG violaban `uq_ledger_transactions_txid` → rediseño con liquidación por etapas.
- `recover_stuck` trataba como interactiva cualquier ronda no instantánea (juego de prueba diferido) → ahora decide por el registro (`InteractiveGame`); el test existente solo se amplió con la clave nueva `resolved`.
- Carreras de lectura de saldo en el E2E (la interfaz refresca el saldo tras la respuesta) → pruebas con saldo esperado acumulado.
- Downgrade de 0007 con `ck_game_rounds_neto` → CHECK antiguo re-añadido NOT VALID.

## 6. Limitaciones y riesgos

- **Caddy HIGH (go-jose CVE-2026-116587) sigue como residual aceptado SOLO para uso local** (Caddy solo en localhost, admin API apagada, sin root, límites de recursos, escaneo continuo). No está resuelto; se detiene y corrige ante exploit real o cambio de contexto.
- EV de decisiones calculado con baraja infinita (aproximación); la simulación usa baraja finita real.
- Si se pierde la clave que sella las semillas, las rondas abiertas no pueden reconstruirse.
- Un compromiso demuestra que la semilla no cambió, no que se eligiera al azar.
- Intervalo de confianza de la simulación (±0,115 %) no distingue ventajas muy pequeñas; el valor exacto exigiría enumeración.
- Las pruebas de interfaz no cubren tablet física; se probó escritorio y 390 px.

## 7. Veredicto H5

**APROBADO.** Criterios críticos cumplidos: reglas y pagos exactos, servidor autoritativo, CSPRNG de H3 sin generador nuevo, dinero solo por la billetera H2, historial coherente, recuperación sin duplicados, verificación independiente, interfaz completa y E2E. No se inició ningún otro juego; H6 espera autorización expresa.
