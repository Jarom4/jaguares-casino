# 19 · Resultados de H3: motor central de juegos

> Fecha de cierre: 2026-11-24 · Proyecto **exclusivamente local y privado** · Base: commit `c852290` (H2). **No se implementó ningún juego real y no se inició H4.**
> Decisiones económicas D-01 a D-20: **sin modificar**.

## Veredicto
**H3 queda APROBADA: 20 de 20 criterios APROBADOS** (0 parciales, 0 fallidos). El cierre definitivo (prompt «Cierre definitivo de H3») añadió dos cosas: (1) el **simulacro real de caída de PostgreSQL** con un jugador autenticado, que convierte el criterio 15 de PARCIAL a APROBADO, y (2) **D-06**, el compromiso criptográfico (commit-reveal) con semilla del servidor, con sus garantías **y sus límites** (§25 y ADR-0004). Resultado final: **633 pruebas pasan, 0 fallan**.
Sigue abierto, y **no está resuelto**, el HIGH de Caddy (go-jose): aceptado solo para uso local bajo las condiciones ya documentadas (§20). Eso no impide aprobar H3 (no es un riesgo nuevo y está justificado), pero hay que seguir vigilándolo.

## 1. Objetivo
Construir el motor independiente que ejecuta rondas de juego sobre la economía de H2: registro de juegos y variantes, reglas y tablas de pagos **versionadas e inmutables**, CSPRNG de servidor con muestreo sin sesgo, validación de apuestas en servidor, cálculo de resultado y pago con **aritmética entera**, liquidación atómica e idempotente, reembolsos, auditoría, historial, recuperación ante fallos, análisis matemático exacto y pruebas. El frontend nunca decide resultados, probabilidades, pagos ni saldos.

## 2. Arquitectura final
```
API (api/v1/games.py)          intenciones y consultas; sesión, CSRF, límites, errores genéricos
   │
Engine (game_engine/engine.py) orquesta: validar → reservar → resolver → liquidar / reembolsar
   ├─ Registry / Contract      juegos, especificación inmutable (spec_hash), contrato abstracto
   ├─ SecureRng (rng.py)       única fuente de azar: os.urandom + rechazo con máscara
   ├─ Analysis (analysis.py)   RTP, varianza, volatilidad con fracciones exactas
   ├─ Verify (verify.py)       reconstrucción y comparación (solo lectura)
   └─ wallet.service.build_* → wallet.ledger.post   (misma transacción; ÚNICA vía al dinero)
PostgreSQL (migración 0005)    tablas, máquina de estados, enlace ledger↔ronda, eventos, permisos
```
Reglas de dependencia (import-linter, 6 contratos): el motor no importa `wallet.models` ni `wallet.hashing` ni la API; el núcleo matemático (`rng`, `contract`, `analysis`, `registry`) no importa base de datos, billetera ni API; la billetera, la auditoría y la identidad no dependen del motor.

## 3. Módulos creados
`backend/app/modules/game_engine/`: `rng.py` (104 líneas), `contract.py` (135), `analysis.py` (90), `registry.py` (55), `models.py` (90), `errors.py` (38), `engine.py` (554), `verify.py` (193). `backend/app/api/v1/games.py` (186). `backend/migrations/versions/0005_motor_de_juegos.py` (336). Comandos CLI `verify-rounds` y `recover-rounds`.

## 4. Archivos modificados
`backend/app/modules/wallet/service.py` (constructores `build_reserve/build_settle/build_refund`; `reserve/settle/refund` ahora los usan, comportamiento idéntico), `wallet/ledger.py` (los asientos de **cierre** `bet_settle`/`refund` se permiten aunque la cuenta ya no esté activa, para no atrapar créditos; alias públicos `lock_wallet`, `sqlstate`, etc.), `app/main.py` (router), `app/cli.py`, `app/core/config.py` (`game_round_timeout_seconds`), `app/db/models_registry.py`, `backend/pyproject.toml` (3 contratos de import-linter y exenciones de longitud de línea **solo** E501/S608 en archivos del motor; ninguna regla de seguridad desactivada), `tests/conftest.py` (limpieza de tablas de rondas y liberación del grupo de conexiones global tras cada prueba), `tests/integration/test_ledger_roles.py` (la lista exacta de disparadores esperados incluye ahora `ledger_game_link`: cambio **legítimo y declarado**, no se quitó ninguna aserción).

## 5. Interfaces internas
- `Game` (contrato): `parse_params`, `draw(params, rng)`, `evaluate(params, raw)`, `payout(bet, params, evaluation)`, `outcomes(params)`, `public_view`. `draw` **solo** recibe los parámetros de la apuesta y el RNG (comprobado por firma).
- `Engine`: `publish`, `set_enabled`, `place_bet`, `resolve`, `play`, `refund`, `recover_stuck`, `get_round`, `history`.
- Billetera usada: únicamente `build_*` + `ledger.post` dentro de la transacción del motor. **No** hay escrituras directas a tablas del ledger ni a `wallets` (import-linter + disparadores).

## 6. Modelo de datos (migración `0005_motor_juegos`)
| Tabla | Contenido y protección |
|---|---|
| `game_versions` | especificación exacta publicada (`spec` JSON canónico + `spec_hash`), única por (juego, variante, versión de juego, reglas, pagos). Inmutable (disparador; sin UPDATE/DELETE/TRUNCATE ni para el dueño). |
| `game_catalog` | por variante: `enabled` y `test_only`. Solo `enabled` y `updated_at` son modificables por la aplicación. |
| `game_rounds` | una fila por ronda: estado, apuesta, parámetros, resultado, evaluación, pago, neto, `result_digest`, clave de idempotencia y huella de solicitud. Únicas `(user_id, idempotency_key)`. CHECKs de coherencia (neto = pago − apuesta, estados, importes). Guardia de transiciones. |
| `game_round_events` | historia de estados, escrita por un disparador `SECURITY DEFINER`; la aplicación solo la lee. |
Disparadores diferidos: `game_rounds_ledger_check` (cada ronda exige su asiento con importes exactos) y `ledger_game_link` (cada asiento de juego exige su ronda). **No se guardan semillas, bytes de entropía ni estados del generador** (prueba sobre esquema y datos).

## 7. Flujo de apuestas
1. Validar clave de idempotencia → 2. bloquear monedero → 3. buscar ronda previa (repetición o conflicto) → 4. validar juego publicado/habilitado/no «solo prueba», parámetros y límites → 5. crear ronda `CREATED→VALIDATED` → 6. **reservar** en el ledger (`bet_place`) → `RESERVED` + auditoría → **COMMIT** → 7. (juego instantáneo) **en otra transacción**: bloquear monedero y ronda, generar resultado con `SecureRng`, evaluar, calcular pago entero, escribir `RUNNING` con huella → 8. **liquidar** (`bet_settle`: el premio va al disponible hasta el tope y el resto al excedente) → `SETTLED` + auditoría → **COMMIT** → 9. respuesta con el resultado autorizado. Un fallo antes del COMMIT deshace todo, incluido el resultado.

## 8. Máquina de estados
`CREATED→VALIDATED→RESERVED→RUNNING→SETTLED`; `RESERVED/RUNNING→REFUNDED`; `CREATED/VALIDATED/RESERVED/RUNNING→FAILED`. Los estados finales (`SETTLED`, `REFUNDED`, `FAILED`) no avanzan. Guardada en PostgreSQL (10 transiciones válidas; el resto rechazadas, incluidas `RESERVED→SETTLED` y `CREATED→RESERVED`). Ver ADR-0003.

## 9. Integración con H2
Una sola fuente de verdad (el ledger de doble entrada). Sin tabla de saldos del juego. La reserva y la liquidación usan los mismos tipos `bet_place/bet_settle/refund`, el mismo bloqueo del monedero y las mismas reglas del tope de 1.000.000 y el excedente. `verify-ledger` y `verify-audit` siguen en OK tras las pruebas y sobre la base de desarrollo migrada. Una reserva de juego **solo se abre y se cierra por el motor** (pruebas contra PostgreSQL).

## 10. Diseño del CSPRNG
`os.urandom` sin búfer ni estado, detrás de `EntropySource`; construido solo por `production_rng()`; sin semillas, sin `random`, sin hora ni id de usuario (prueba estática sobre `game_engine` y `games`). Las fuentes guionizadas solo existen en `tests/`. Ver ADR-0002.

## 11. Métodos de conversión sin sesgo
Rechazo con máscara de `ceil(log2 n)` bits (probabilidad de rechazo < 1/2, tope de 1000 intentos → error visible). `shuffle` Fisher–Yates; `weighted_index` con pesos enteros. **Demostración exhaustiva** (16 rangos): cada valor se acepta exactamente una vez. El `%` ingenuo queda demostrado como sesgado y detectado.

## 12. Contrato de juegos
`GameSpec` (inmutable, estricta): `game_id`, nombre, versiones de juego/reglas/pagos, límites de apuesta, `instant`, `status` (`AVAILABLE`/`DISABLED`/`TEST_ONLY`), descripción y configuración matemática. El registro nunca lista en el catálogo público lo que no sea `AVAILABLE`; el registro de producción está **vacío**.

## 13. Versionado de reglas y pagos
Cada versión se publica con su `spec_hash` (sha256 del JSON canónico, sin `status`). Publicar es idempotente; una versión ya publicada con otro contenido se rechaza y la base impide editarla. Las rondas conservan su versión exacta y se resuelven con ella; la última versión se elige por orden **numérico** (1.10.0 > 1.9.0). Plantilla de especificación para H4: `20-plantilla-especificacion-matematica.md`.

## 14. Modelo matemático
`analyze(juego, params, apuesta)` calcula con `Fraction`: P(ganar/empatar/perder) por neto, RTP, ventaja de la casa, varianza, desviación estándar, volatilidad, pago mínimo y máximo; verifica que las probabilidades sumen 1 y que los pagos sean enteros no negativos. Pagos siempre en enteros con **redondeo hacia abajo (favor de la casa)** documentado. Ejemplo de juego sintético: RTP nominal 99 %; con apuesta 10 el RTP real es 95 % por el redondeo (calculado, no supuesto). Ningún juego real se calculó.

## 15. Pruebas deterministas (110)
`test_rng.py`, `test_game_math.py`, `test_game_contract.py`: uniformidad exacta, modulo ingenuo, enmascarado de bits, argumentos inválidos, fuente rota, Fisher–Yates con guion, pesos, producción sin búfer, ausencia de `random`/semillas/fuentes de prueba en `app/`, fórmulas exactas de RTP/varianza/volatilidad, redondeo, apuestas enormes, validación de distribuciones, especificación inmutable, hash, registro, firma de `draw` sin datos del jugador, transiciones.

## 16. Pruebas estadísticas (12)
`test_game_statistics.py`. **Método:** chi-cuadrado de ajuste/independencia y prueba z, **alfa = 1e-9**, muestras de 2·10⁵ a 4·10⁵, sin semillas (no flaky: probabilidad de falso positivo ≈ 10⁻⁹ por prueba). Cubren: uniformidad en 7 rangos, independencia serial 6×6, 24 permutaciones, bits, pesos, RTP empírico del juego sintético (z contra la σ exacta), frecuencia de victoria, **no dependencia de la racha previa**, homogeneidad entre apuestas de 10/100/1000. **Potencia demostrada con 3 mutaciones que SÍ se detectan:** «pity timer» (ajuste dinámico), sesgo de módulo y correlación serial. Una prueba estadística no demuestra corrección; solo no encuentra desviaciones detectables.

## 17. Pruebas adversariales y de concurrencia (integración + API: 67)
Contra PostgreSQL y Redis reales: idempotencia (misma clave, otra apuesta, otro jugador, 10 reintentos simultáneos → 1 ronda); apuestas fuera de límites, parámetros hostiles, juegos inexistentes, de prueba y desactivados, cuenta suspendida; fondos insuficientes sin efectos; 16 apuestas simultáneas con fondos para 10 (nunca sobregira); resolver 8 veces en paralelo (una liquidación); resolver y reembolsar a la vez (exactamente un final); juego defectuoso y pago inválido (reembolso, `FAILED`); premio enorme (desbordamiento al excedente sin perder créditos); recuperación de rondas vencidas; **fallo antes del COMMIT** (todo se deshace) y **fallo tras el COMMIT** (el resultado queda fijo); PostgreSQL rechaza saltos de estado, reescritura, borrado, reapertura, reservas de juego fuera del motor y filas incoherentes; `verify-rounds` detecta manipulaciones hechas con privilegios de dueño y rondas vencidas; BOLA; CSRF y origen; inyección de campos; límite de 60 apuestas/min; **Redis caído → 503 sin efectos**; error interno sin filtración.
**Simulacro de caída de PostgreSQL con apuestas autenticadas: ver §25.2 (30/30 comprobaciones).**

## 18. Resultados reales
| Control | Resultado |
|---|---|
| Pytest (batería completa, contenedor con PostgreSQL/Redis/Mailpit reales) | **633 pasaron, 0 fallaron** (393 de H0–H2 + 189 de H3 + 51 del cierre D-06), 1 advertencia ajena (Starlette/httpx). Las 582 de la primera entrega siguen pasando. |
| Ruff / format / mypy estricto (82 archivos) / import-linter (6 contratos) / bandit / pip-audit | todo limpio |
| Semgrep (265 reglas, 130 archivos) | 0 hallazgos |
| Gitleaks (historial) | sin fugas |
| npm audit | 0 vulnerabilidades |
| Trivy | HIGH+CRITICAL = 0 en backend, frontend, postgres, redis y mailpit; **1 HIGH en Caddy** (go-jose, sin corrección: el residual aceptado) |
| `verify-h0` (infraestructura) | 105/105 comprobaciones |
| E2E Playwright | 18/18 (ver nota sobre la prueba del panel de administración en §25.5) |
| `verify-ledger` / `verify-audit` / `verify-rounds` (desarrollo, tras migrar a 0006) | OK / OK / OK (0 rondas; el entorno de desarrollo no tiene juegos) |
| Respaldo y restauración (copia posterior a la migración 0006, con prueba negativa) | RESTAURACIÓN VERIFICADA |
Evidencia en `docs/evidencia/h3/` y en `docs/evidencia/h0/` (estáticos).
Hubo **tres** corridas completas: la 1.ª dio 2 fallos (lista de disparadores sin `ledger_game_link`; agotamiento de conexiones en la prueba de 40 monederos), la 2.ª 1 fallo (el de conexiones) y la 3.ª 0. Causa del segundo: `max_connections=50` y el grupo global ocupado; se corrigió liberándolo tras cada prueba (infraestructura de pruebas, sin debilitar ninguna).

## 19. Riesgos encontrados (y resolución)
1. Resultado conocido antes de liquidar permitiría «cancelar si pierdo» → resultado y liquidación en la **misma** transacción.
2. Asientos de cierre bloqueados por cuenta suspendida atraparían créditos → relajado solo para `bet_settle`/`refund`.
3. Deslizamiento de tipos al aceptar `"5"` o booleanos como apuesta/parámetros → validación estricta (`strict`) en API y juego.
4. Un fallo del código de un juego podía dejar la ronda abierta → reembolso automático y `FAILED`.
5. Presión de conexiones en las pruebas de concurrencia (ver §18).

## 20. Riesgos pendientes
- **HIGH de Caddy (go-jose, CVE-2026-116587): sin resolver.** Aceptado solo en uso local con: Caddy en localhost, API de administración desactivada, sin root, límites de recursos y escaneo continuo; si aparece un exploit real o cambia el contexto, detener y corregir.
- **D-06 resuelta con límites declarados** (§25.1): el compromiso no prueba que el operador no eligiera la semilla de antemano; la clave `app_encryption_key` protege las semillas activas.
- Mapeo ASVS (`14`) **no regenerado** en H3; se evalúa junto con H4.
- La aleatoriedad depende del SO del contenedor (`os.urandom`).
- El código de un juego se ejecuta con el monedero bloqueado: los juegos de H4 deben ser rápidos y sin E/S (revisión obligatoria).

## 21. Decisiones técnicas
ADR-0002 (CSPRNG y muestreo sin sesgo) y ADR-0003 (máquina de estados y liquidación en una transacción). Además: identificador de ronda derivado de `(usuario, clave)` para convergencia de reintentos; reglas de transición y enlace con el ledger en PostgreSQL y no solo en Python; análisis con fracciones y estadística con alfa muy bajo.

## 22. Limitaciones
Solo hay juegos sintéticos (en `tests/`, estado `TEST_ONLY`, bloqueados en el motor de producción). No hay interfaz de juego. Un juego con pasos (no instantáneo) queda `RESERVED` hasta resolverse: el diseño de pasos visibles (cartas) es trabajo de H4. Los límites de RTP objetivo de cada juego se definirán en su especificación.

## 23. Criterios de aprobación (§14 del prompt)
| # | Criterio | Estado | Evidencia |
|---|---|---|---|
| 1 | Motor central implementado y funcionando | **APROBADO** | §2, §18 |
| 2 | Contrato común de juegos definido | **APROBADO** | `contract.py`, `test_game_contract.py` |
| 3 | CSPRNG implementado y aislado | **APROBADO** | `rng.py`, import-linter, pruebas estáticas |
| 4 | Conversión sin sesgo de implementación | **APROBADO** | demostración exhaustiva + estadística |
| 5 | Versionado inmutable de reglas y pagos | **APROBADO** | disparadores + `spec_hash` + pruebas |
| 6 | Apuestas validadas en servidor | **APROBADO** | pruebas de motor y API |
| 7 | Integración con H2 sin duplicar economía | **APROBADO** | §9, import-linter, ledger OK |
| 8 | Liquidaciones atómicas e idempotentes | **APROBADO** | pruebas de idempotencia/concurrencia |
| 9 | Máquina de estados impide transiciones inválidas | **APROBADO** | PostgreSQL rechaza (prueba) |
| 10 | Auditoría conserva la integridad | **APROBADO** | `verify-audit`, eventos, cadena |
| 11 | Resultados independientes del jugador e historial | **APROBADO** | firma de `draw` + estadística con mutación detectada |
| 12 | Pruebas matemáticas aprobadas | **APROBADO** | 110 deterministas |
| 13 | Pruebas estadísticas documentadas y aprobadas | **APROBADO** | §16 (12) |
| 14 | Pruebas de concurrencia aprobadas | **APROBADO** | §17 |
| 15 | Pruebas de fallos y recuperación aprobadas | **APROBADO** | §25.2: simulacro real con PostgreSQL detenido y reiniciado, jugador autenticado, 30/30 |
| 16 | Controles de seguridad ejecutados | **APROBADO** (ejecutados todos) con HIGH Caddy **residual** | §18, §20 |
| 17 | Documentación completa | **APROBADO** | este informe + ADR-0002/0003/0004 + plantilla; el mapeo ASVS no se regeneró (§20) |
| 18 | Sigue siendo exclusivamente local | **APROBADO** | `verify-h0` 105/105; puertos solo 127.0.0.1 |
| 19 | H0, H1 y H2 siguen funcionando | **APROBADO** | 393 pruebas previas pasan; E2E 18/18 |
| 20 | No se comenzó ningún juego real | **APROBADO** | registro de producción vacío; prueba que lo exige |

**Resumen:** 20 APROBADO · 0 PARCIAL · 0 FALLIDO · 0 NO APLICA. Notas: el criterio 16 se aprueba con el HIGH residual de Caddy declarado (aceptado solo en local, no resuelto); el criterio 11 ahora se apoya también en que el resultado sale de una semilla comprometida que el jugador no controla.

## 24. Recomendaciones para H4
1. Decidir si D-06 necesita reforzarse con una aportación del jugador o de un tercero (hoy es solo semilla del servidor: demuestra que no se cambió, no que se eligió al azar).
2. Cada juego real entrega su especificación con `20-plantilla-especificacion-matematica.md` y su RTP aprobado por el propietario **antes** de codificar.
3. Empezar por un único juego instantáneo, publicado `DISABLED`, con pruebas deterministas, estadísticas con mutación y de integración idénticas a las de H3.
4. Regenerar el mapeo ASVS con los controles de H3 y repetir el simulacro de caída (`ops/scripts/drill-postgres.ps1`) con cada juego real antes de habilitarlo.
5. Mantener el HIGH de Caddy bajo vigilancia.

## Operación
```powershell
docker compose exec backend python -m app.cli verify-rounds     # coherencia de rondas
docker compose exec backend python -m app.cli recover-rounds     # reembolsa rondas abiertas vencidas
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1
```

## 25. Cierre definitivo de H3 (criterio 15 y D-06)

### 25.1 D-06: compromiso criptográfico con semilla del servidor
**Qué se implementó** (ADR-0004; migración `0006_compromiso_semillas`; `game_engine/fairness.py`, `fairness_service.py`):
1. El servidor genera la semilla `S` (32 bytes, `os.urandom`); el cliente no la elige ni la envía (los campos extra se rechazan con 422).
2. Publica el **compromiso** `C = SHA-256(S)` **antes** de cualquier ronda que la use (`POST /api/v1/games/fairness/commit`, idempotente; también viene en cada ronda: `fairness.commitment`). Queda en `fairness_seeds` y en la auditoría (`fairness.committed`).
3. Cada ronda recibe un número consecutivo (`nonce`) asignado por el servidor; los bytes aleatorios son `HMAC-SHA256(S, "vogel-rng-v1" ‖ nonce ‖ contador)` y se les aplica el **mismo** muestreo por rechazo de ADR-0002. `SecureRng` y `OsEntropy` **no se modificaron**.
4. Cada resultado guarda su **traza de extracciones** (`rng_trace`, una sola vez, con el resultado).
5. **Revelación** (`POST /fairness/rotate` o automática a las 1000 rondas): solo sin rondas abiertas con esa semilla (lo impone PostgreSQL); se publica `S` y se compromete una nueva. Una semilla revelada es inmutable y PostgreSQL exige `SHA-256(S) = C`.
6. **Verificación:** `GET /fairness/rounds/{id}` entrega el paquete (la semilla y la traza solo tras revelar); se comprueba con `backend/tools/verify_fairness.py` (solo biblioteca estándar, no importa nada del proyecto) y con `verify-rounds`, que además **vuelve a ejecutar el juego exacto** con la semilla y exige que el compromiso sea anterior al resultado.
7. **Secreto:** mientras está activa la semilla se guarda cifrada (AES-256-GCM, clave fuera de la base); no aparece en ninguna respuesta, en la auditoría ni en eventos; `vc_readonly` no puede leer `seed_sealed`. Si no se puede abrir, la ronda **falla cerrada** (queda reservada y se reembolsa).
8. El motor de producción (`get_engine()`) usa el compromiso **siempre** (`fairness=True`, comprobado por prueba).

**Garantías:** integridad (no se puede cambiar `S` ni los resultados ya comprometidos sin que se note), orden (compromiso anterior al resultado), independencia del jugador (semilla y `nonce` del servidor), sin predicción hacia delante (la semilla revelada solo sirve para rondas terminadas; la siguiente es independiente) y verificación independiente de la parte criptográfica.
**Límites (no afirmar más):** el compromiso **no demuestra** que la semilla se eligiera al azar: un operador malicioso podría haber probado muchas semillas y publicado la favorable; antes de revelar solo hay compromiso; quien obtenga a la vez la clave de cifrado y la base de datos podría predecir las rondas de las semillas activas; la traducción de la traza al resultado de cada juego depende de sus reglas publicadas.

### 25.2 Criterio 15: simulacro real de caída de PostgreSQL
`ops/scripts/drill-postgres.ps1` + `backend/drill/postgres_outage.py`. Usa el PostgreSQL y el Redis **reales** de desarrollo (contenedores del proyecto), la base de **pruebas** `vogel_casino_test` (limpia y migrada; `pg_hba.conf` solo admite esa y la de desarrollo, y la de desarrollo `vogel_casino` **no se tocó**), un jugador real autenticado (registro, correo en Mailpit, sesión) y la API real. El orquestador **detiene (parada ordenada) y reinicia** el contenedor de PostgreSQL cuando el programa lo pide. Evidencia: `docs/evidencia/h3/simulacro-postgres-caido.txt` (y el registro completo `simulacro-postgres-registro-completo.log`).

| Escenario | Qué ocurre | Resultado comprobado |
|---|---|---|
| S1 caída antes de apostar | apuesta y consulta de billetera con PostgreSQL detenido | 5xx genérico sin datos internos; nada se creó; el reintento tras recuperar crea 1 ronda, 1 reserva, 1 liquidación y saldo exacto |
| S2 caída a mitad de la reserva (antes del COMMIT) | PostgreSQL cae tras reservar | la reserva y la ronda se deshacen (ni créditos reservados ni ronda a medias), no se consume número de ronda; el reintento crea una sola ronda con el número siguiente |
| S3 caída a mitad de la liquidación | cae tras postear el premio, antes del COMMIT | la ronda sigue RESERVADA, sin resultado ni premio, sin créditos perdidos; el reintento liquida UNA vez y el premio se acredita UNA vez |
| S3b caída + recuperación | `recover_stuck` reembolsa | ronda REEMBOLSADA sin resultado (nadie puede «cancelar si pierde»); créditos restituidos íntegros; reintentar no la vuelve a ejecutar |
| S4 respuesta perdida tras el COMMIT | reintento con la misma clave | misma ronda y mismo premio (`replayed`), sin nueva reserva ni cambio de saldo |
| S5 reintentos simultáneos | 8 peticiones con la misma clave | una ronda, una reserva, una liquidación |
| S6 caída durante la rotación de la semilla | rotar con PostgreSQL detenido | falla segura; la semilla activa y su compromiso no cambian ni se revelan; la rotación posterior funciona |
| Final | verificación global | sin rondas abiertas ni créditos reservados; cada ronda con su reserva y exactamente una liquidación o un reembolso; `verify-ledger`, `verify-rounds` (con compromiso y reproducción de cada resultado) y auditoría OK |

**30/30 comprobaciones pasaron** (0 fallaron). Los servicios quedaron sanos al terminar. Limitaciones: el orquestador hace una parada **ordenada** (SIGINT, apagado rápido), no un corte de energía ni `kill -9`; el apagado abrupto se apoya en la recuperación por WAL de PostgreSQL, que no se probó aquí.

### 25.3 Pruebas nuevas del cierre (51 en la batería completa)
`tests/unit/test_fairness.py` (flujo contra la especificación calculada por separado, trozos, nonces, compromiso, repetición de la traza, verificador de la aplicación y verificador independiente —también por línea de comandos—, uniformidad e independencia entre rondas con alfa = 1e-9, aislamiento del CSPRNG); `tests/integration/test_fairness_engine.py` (compromiso previo al resultado, nonces consecutivos y sin consumo en reintentos, reproducción de cada ronda con la semilla, revelación y verificación, rotación manual y automática, bloqueo con rondas abiertas, secreto de la semilla en base y auditoría, protecciones de PostgreSQL, fallo cerrado con clave o semilla alteradas, `verify-rounds` detecta trazas alteradas, concurrencia de apuestas y rotaciones); `tests/integration/test_fairness_api.py` (flujo completo por la API, CSRF/origen, BOLA, cliente sin control de la semilla, 503 genérico si la semilla no se abre).

### 25.4 Archivos del cierre
Nuevos: `backend/migrations/versions/0006_compromiso_de_semillas.py`, `app/modules/game_engine/fairness.py`, `fairness_service.py`, `backend/tools/verify_fairness.py`, `backend/drill/postgres_outage.py`, `ops/scripts/drill-postgres.ps1`, `docs/adr/ADR-0004-compromiso-de-semilla-del-servidor-d06.md`, las tres pruebas anteriores y `docs/evidencia/h3/*`. Modificados: `engine.py` (semilla y nonce por ronda, trazas, comando de compromiso/rotación/prueba), `models.py`, `verify.py` (equidad), `errors.py`, `api/v1/games.py` (4 endpoints y `fairness` en cada ronda), `app/cli.py` (`verify-rounds` exige compromiso), `pyproject.toml` (importación y exenciones de longitud/impresión solo para `tools/` y `drill/`), `tests/conftest.py`, `tests/integration/test_game_engine.py`, `frontend/e2e/tests/h1.spec.ts`.

### 25.5 Cambios a pruebas existentes (transparencia)
- `test_game_engine.py::test_no_se_guardan_secretos_del_generador_en_la_ronda`: prohibía columnas con `seed` o `rng` en `game_rounds`; ahora admite **solo** `fairness_seed_id` y `rng_trace` (D-06; ninguna semilla ni byte de entropía en la ronda).
- `frontend/e2e/tests/h1.spec.ts` (panel de administración): la prueba suponía que el usuario recién creado cabía en la primera página de 15; al acumular la base de desarrollo usuarios de pruebas E2E dejó de ser cierto (falla observada: 17/18). Ahora pulsa «Cargar más» hasta encontrarlo. **Solo cambia la prueba; el producto no se modificó.**
- `test_ledger_roles.py` (de la primera entrega): la lista de disparadores incluye `ledger_game_link`.

### 25.6 Riesgos que quedan tras el cierre
HIGH de Caddy (go-jose) sin resolver y aceptado solo en local; límites de D-06 (§25.1); apagado abrupto de PostgreSQL no probado; mapeo ASVS sin regenerar; el simulacro usa la base de pruebas, no la de desarrollo.
