# 17 · Resultados de H2-B (núcleo contable: ledger de doble entrada, saldos derivados y verificación)

Versión 1 · 2026-11-24 · Alcance: **solo H2-B**. No hay endpoints, bonos, recargas, apuestas funcionales, premios, juegos ni bots. El proyecto sigue siendo exclusivamente local. D-01 a D-20 no se modificaron.

## 1. Veredicto
**H2-B está construido y verificado con pruebas reales contra PostgreSQL: 10 de 10 criterios APROBADOS** (§7), 0 fallidos, ningún CRITICAL abierto. **B′ (ADR-0001) funciona**: lo demuestran 113 pruebas nuevas, entre ellas pruebas «con dientes» que quitan una protección y comprueban que la prueba falla. Hay hallazgos de implementación (§9) y decisiones pendientes tuyas (§11); ninguna impide cerrar H2-B, y **ninguna exigió sustituir B′**.

Lo que **no** se afirma: que el sistema económico esté completo (faltan las reglas de H2-C), ni que una aplicación comprometida no pueda registrar asientos válidos dentro de la «gramática» (limitación reconocida desde H2-A, `15` §11.3).

## 2. Arquitectura implementada
```
Servicio interno del ledger (app/modules/wallet, sin endpoints)
   post(): bloquea wallets FOR NO KEY UPDATE → busca la clave de idempotencia → declara saldos →
           INSERT cabecera + UNA sentencia de entradas → audit.append (misma transacción)
   execute(): abre transacción, confirma, reintenta (misma clave) interbloqueos/esperas; traduce rechazos
                         │ COMMIT
PostgreSQL 18 (última barrera)
   disparador POR SENTENCIA sobre ledger_entries ──► deriva wallets (una actualización por transacción)
   restricción DIFERIDA sobre ledger_transactions ──► suma cero · saldos declarados = derivados ·
                                                       cuentas del mismo jugador · 1 evento de auditoría · gramática por tipo
   inmutabilidad (ledger_*) · guardia de wallets (pg_trigger_depth) · permisos mínimos por rol
Herramientas: verify_ledger (cadena, reconstrucción, identidad global, auditoría 1:1) · CLI verify-ledger
```
- La **aplicación controla el negocio**; **PostgreSQL deriva y verifica** los saldos. La aplicación **no puede modificar `wallets`** (sin privilegio y con guardia que también frena al dueño del esquema).
- Una transacción de ledger = una transacción de PostgreSQL = un único monedero = un evento de auditoría (`wallet:<user_id>`).
- **Cadena de hashes por monedero** (SHA-256 de `prev_hash` + cabecera + entradas, forma canónica) además de la auditoría: dos testigos independientes.
- **Economías separadas:** monederos de jugadores humanos (`player`) y de bots de simulación (`sim_bot`), con cuentas de sistema propias (`house`/`issuance` y `bot_house`/`bot_issuance`); la base impide cruzarlas. Los bots adversarios no pueden tener monedero. **No se implementaron los bots.**
- **Administradores:** no reciben billetera automáticamente (`grant_signup` los rechaza); sin monedero no pueden operar créditos.

## 3. Decisiones tuyas aplicadas
| Decisión | Aplicación |
|---|---|
| C-3 = B′ | Implementada y probada (ver §6–§8). Condiciones cumplidas: la aplicación controla el negocio, PostgreSQL deriva/verifica, la aplicación no modifica `wallets`, funciones con permisos mínimos y protegidas, estrategia de consistencia ledger↔saldos (`verify-ledger` + restricción diferida) |
| Saldo inicial una sola vez al verificar el correo | `grant_signup(user)` exige correo verificado y cuenta activa, y es único por cuenta (índice único + clave `signup:<id>`). **Todavía no está conectado al flujo de verificación de correo de H1** (ver §11, D-1) |
| Administradores sin billetera automática | `grant_signup` rechaza a quien tenga el rol `admin`; probado |
| Solo bots de simulación con billetera | `wallet_open` y la base lo imponen; probado (`sim` sí, `adversary` no) |
| Índice parcial de auditoría | **Aplicado**: mejora demostrable (coste del plan 8.14 con índice frente a 1,134.03 sin él, 40,000 filas; 139×) y no altera ninguna fila existente. Además hace cumplir «un evento por transacción» |
| Flujo de auditoría separado | `wallet:<user_id>`, distinto de `user:<id>` |
| Reversiones | Mecanismo de asiento compensatorio exacto; **no crea deuda ni saldos negativos**; no se inventó ninguna regla económica (ver §10) |

## 4. Modelo de datos real
Migración `0003_ledger_base` (aplicada en la base de **pruebas** en cada corrida de la suite —`downgrade base` + `upgrade head`— y en la de **desarrollo**). Descripción exacta en `docs/evidencia/h2/esquema-real.txt` (volcado de `\d`, `\dp`, funciones y disparadores de la base real).

| Tabla | Contenido y restricciones principales |
|---|---|
| `ledger_accounts` | Cuentas contables: `player_available/reserved/surplus` (3 por jugador, creadas por `wallet_open`) y 4 de sistema sembradas (`house`, `issuance`, `bot_house`, `bot_issuance`). Únicas por (`user_id`,`kind`) y por tipo de sistema |
| `wallets` | Saldos **derivados**: `available`, `reserved`, `surplus` (≥ 0), `version`, `net_worth` generado, `kind` (`player`/`sim_bot`). `CHECK available + reserved ≤ 1000000`. `fillfactor 70` |
| `ledger_transactions` | Cabecera inmutable: `stream_id`, `stream_seq`, `type` (9 tipos), `idempotency_key`, `request_fingerprint`, `reservation_id`, `reverses_tx_id`, actor, **saldos declarados** `after_*`, `result`, `created_at`, `prev_hash`, `hash`, y `txid xid8` (la base lo fija al identificador de la transacción de PostgreSQL). Únicos: `(stream_id, stream_seq)`, `(stream_id, idempotency_key)`, `txid`, saldo inicial por jugador, apertura y cierre de cada reserva, una reversión por transacción |
| `ledger_entries` | Entradas con signo (`amount ≠ 0`), únicas por (`tx_id`,`seq`) |

**Diferencias respecto al diseño de H2-A (documentadas):**
1. Se añadió `txid xid8` para que las entradas solo puedan insertarse **junto a su cabecera en la misma transacción** (impide añadir entradas a una transacción histórica) y para garantizar una transacción de ledger por transacción de PostgreSQL.
2. Se añadió `wallets.kind` y las cuentas `bot_house`/`bot_issuance` (separación de economías, decisión sobre bots).
3. El saldo inicial único se impone con un índice parcial, sin esperar a `credit_grants` (H2-C).
4. La «gramática de asientos» se implementó **para los nueve tipos** (no solo los que usa H2-B): es estructura contable (qué cuentas puede mover cada tipo), no reglas de juego. Incluye `bet_settle` (el premio llena primero el disponible hasta la holgura, el resto al excedente) y `surplus_release = min(excedente, holgura)`; los servicios de H2-C los usarán, H2-B no los expone.

## 5. Migraciones y operación
| Elemento | Detalle |
|---|---|
| `ops/scripts/provision-ledger-role.ps1` | Crea `vc_ledger_definer` (NOLOGIN, sin atributos especiales) y concede al migrador `SET ROLE` **sin heredar privilegios**. Idempotente; se ejecuta **antes** de migrar |
| `0003_ledger_base` | Comprueba el rol; crea tablas, índices, el índice parcial de `audit_log`, funciones, disparadores y permisos |
| `downgrade` | **Se niega** a revertir si el ledger tiene transacciones y la base no termina en `_test` (probado con un doble de prueba); borra solo lo propio |
| Respaldo previo | `backups/pre-h2b-<fecha>.dump` (`pg_dump -Fc`, ignorado por Git). Antes de migrar: 0 usuarios y 304 eventos de auditoría; **después: los mismos 304 eventos y las cadenas de H1 íntegras** |
| `test-backend.ps1` | Aprovisiona el rol del ledger y guarda la evidencia en `docs/evidencia/h2/` (la de H1 queda intacta) |

## 6. Triggers, funciones y permisos de PostgreSQL
**Funciones (todas con `search_path` vacío y nombres calificados donde son `SECURITY DEFINER`):**
| Función | Tipo | Quién |
|---|---|---|
| `ledger_entries_apply()` | `SECURITY DEFINER`, dueño `vc_ledger_definer`; deriva `wallets` desde la tabla de transición; exige una sola transacción y un solo monedero | disparador (nadie la ejecuta a mano; sin `EXECUTE` para PUBLIC ni roles) |
| `wallet_open(uuid)` | `SECURITY DEFINER`, dueño `vc_ledger_definer`; crea cuentas y monedero vacío; decide `player`/`sim_bot` | `EXECUTE` solo para `vc_app` |
| `ledger_check_tx()` | restricción **diferida**: suma cero, ≥ 2 entradas, saldos declarados = derivados, versión = secuencia, cuentas del mismo jugador, cuentas de sistema de su economía, exactamente 1 evento de auditoría, gramática | invoker |
| `ledger_grammar(uuid)` | validación por tipo (importes fijos, reservas, `min(S, holgura)`, reversión exacta) | invoker; `EXECUTE` solo `vc_app` |
| `ledger_inmutable()`, `wallets_guard()`, `ledger_tx_before_insert()`, `ledger_entry_guard()` | inmutabilidad; guardia de `wallets` (`pg_trigger_depth()`); fija `txid`; exige misma transacción | invoker |

**Disparadores:** `ledger_entries_apply` (AFTER INSERT, **por sentencia**, tabla de transición), `ledger_transactions_check` (CONSTRAINT TRIGGER diferible, diferido), inmutabilidad `BEFORE UPDATE OR DELETE` y `BEFORE TRUNCATE` en las tres tablas del ledger, `wallets_guard` (INSERT/UPDATE/DELETE/TRUNCATE), `ledger_transactions_txid`, `ledger_entries_guard`.

**Permisos (ACL real comparada con la esperada por una prueba):**
| Rol | `ledger_accounts` | `wallets` | `ledger_transactions` / `ledger_entries` |
|---|---|---|---|
| `vc_app` | SELECT | SELECT + `UPDATE(updated_at)` solo para poder bloquear la fila | SELECT, INSERT |
| `vc_readonly` | SELECT | SELECT | SELECT |
| `vc_maintenance` | nada | nada | nada |
| `vc_ledger_definer` (NOLOGIN) | SELECT, INSERT | SELECT, INSERT, UPDATE de las 5 columnas de saldo | nada |
| `vc_migrator` (dueño) | dueño; los disparadores le impiden `UPDATE/DELETE/TRUNCATE` del ledger y modificar `wallets` fuera de un asiento | | |

El superusuario de PostgreSQL no se puede limitar: sus manipulaciones **se detectan** (§8) y no entra por red (H0).

## 7. Criterios de H2-B (`16` §4.1)
| # | Criterio | Estado | Evidencia |
|---|---|---|---|
| B-1 | Doble entrada: asientos descuadrados rechazados | **APROBADO** | `test_un_asiento_descuadrado…`, `…una_sola_entrada…`, `…importe_cero…`; prueba con dientes sin la restricción diferida |
| B-2 | Restricciones de saldo y tope | **APROBADO** | `test_el_tope_de_fondos_jugables…`, `test_saldos_negativos…` (por la cabecera y por `wallets` con saldos declarados engañosos) |
| B-3 | Inmutabilidad y permisos | **APROBADO** | 6 pruebas de inmutabilidad (aplicación y dueño), 3 de `wallets` directo, 12 de ACL/roles/funciones/triggers/migración |
| B-4 | B′ implementada y probada | **APROBADO** | Derivación y verificación (D-6…D-9), guardia `pg_trigger_depth` validada, dientes: sin disparador de derivación el `COMMIT` falla; sin bloqueo la base rechaza la carrera |
| B-5 | Saldo inicial idempotente | **APROBADO** | `test_saldo_inicial_una_sola_vez…`, concurrente (3 solicitudes a la vez, 15 repeticiones) |
| B-6 | Auditoría atómica | **APROBADO** | rechazo sin evento, evento duplicado imposible, rollback por fallo de auditoría, cadena de auditoría de H1 intacta |
| B-7 | Cadena de hashes por monedero | **APROBADO** | 8 manipulaciones del dueño del esquema, todas detectadas por `verify_ledger` |
| B-8 | Sin regresiones de H1 | **APROBADO** | 173 pruebas de H1 + 15 E2E + 105 comprobaciones de infraestructura + todos los análisis |
| B-9 | Migración segura | **APROBADO** | `upgrade`/`downgrade` en cada corrida de la suite; el `downgrade` se niega a borrar un ledger con datos (probado); sin cambios al esquema de H1 salvo el índice autorizado |
| B-10 | Documentación | **APROBADO** | este informe, `15`, `16`, ADR-0001, `10`, README |

Resumen: **10 APROBADO · 0 PARCIAL · 0 FALLIDO · 0 NO VERIFICADO.**

## 8. Pruebas realizadas y resultados reales
| Prueba | Resultado |
|---|---|
| Backend completo (pytest) contra PostgreSQL, Redis y Mailpit reales | **286 aprobadas, 0 fallidas** (`evidencia/h2/pytest-backend.txt`): 173 de H1 + **113 del ledger** |
| Del ledger | `test_ledger_db_guards` 42 · `test_ledger_roles` 12 · `test_ledger_service` 31 · `test_ledger_concurrency` 14 · `test_ledger_verify` 14 |
| E2E de H1 (Playwright + Chromium) | **15 aprobadas** (sin regresión; `evidencia/h2/playwright.txt`) |
| `verify-h0.ps1` | **105 PASA** (la comprobación de roles se actualizó de 4 a 5) |
| ruff, ruff format, mypy estricto (68 archivos), import-linter (3 contratos), bandit, pip-audit | **OK** |
| Semgrep (265 reglas), npm audit, gitleaks | **0 hallazgos** |
| Trivy | todas las imágenes 0 HIGH/CRITICAL **salvo Caddy: 1 HIGH residual** (go-jose, aceptado por ti solo para local; sin cambios) |
| Estabilidad | suites de concurrencia y servicio repetidas **3 veces** adicionales: sin intermitencias |

**Qué cubren:** asientos balanceados y desbalanceados; intentos de modificar el ledger (aplicación y dueño); intentos de modificar `wallets` directamente; operaciones duplicadas; idempotencia; rollback; fallos durante la operación; caídas reales del proceso; operaciones simultáneas; reconstrucción de saldos desde el ledger; verificación de auditoría; permisos de cada rol; disparadores; reversiones; separación de economías.

### Evidencia de concurrencia (todas contra PostgreSQL real, con conexiones distintas y arranque simultáneo por barrera)
| Escenario | Repeticiones | Resultado exigido |
|---|---|---|
| Dos apuestas a la vez con el mismo saldo (700 + 700 sobre 1,000) | 25 | exactamente una cubierta; saldo `(300, 700, 0)`; cadena válida |
| 8 solicitudes con la misma clave | 15 | una sola transacción; todas ven la misma; una ejecución real |
| Saldo inicial pedido 3 veces a la vez | 15 | un solo saldo de 10,000 y un solo `wallet.opened` |
| Dos operaciones que superan el tope | 20 | exactamente una; `A+R` nunca > 1,000,000 |
| Liberaciones simultáneas (4 a la vez, holgura 1,000) | 8 | solo una; excedente `199,000`; sin superar el tope |
| Premio y apuesta concurrentes | 30 | solo los dos resultados serializados posibles; el premio **siempre** se acredita |
| **200 operaciones** sobre un monedero (20 tareas × 10) | 1 | saldo exacto, 201 transacciones, secuencia sin huecos |
| 40 monederos en paralelo | 1 | 0 errores, 0 interbloqueos |
| Coreografía determinista | 2 | se comprueba en `pg_stat_activity` que la segunda operación **está esperando** el bloqueo (no corre en paralelo) y, al soltarlo, la clave repetida se ejecuta una sola vez |
| **Con dientes** | 3 | (1) sin `FOR NO KEY UPDATE`, forzando lecturas del mismo estado, la **base** rechaza la carrera (una de dos falla; el saldo no se corrompe) mientras con bloqueo ambas triunfan; (2) sin el disparador de derivación el `COMMIT` falla; (3) sin la restricción diferida un asiento descuadrado entra pero `verify_ledger` lo delata |

### Evidencia de idempotencia
Misma clave y misma solicitud → un solo efecto y respuesta repetida (`replayed`); misma clave con otra solicitud → conflicto sin efectos; alcance por monedero; un rechazo no consume la clave; **caída del proceso (`os._exit`, terminación real) justo después de confirmar → el reintento devuelve el resultado original; caída antes de confirmar → sin efectos y el reintento funciona**; concurrencia con la misma clave (arriba).

### Auditoría
Un evento por transacción (`entity_type='ledger_tx'`, `entity_id`, `data.ledger_tx_id`, antes/después) en la **misma transacción**; la base rechaza la confirmación sin evento y un segundo evento (índice único); los datos no contienen contraseñas, tokens ni cookies; la cadena de auditoría de H1 y los puntos de control siguen válidos tras operar el ledger; `verify_ledger` detecta eventos huérfanos y transacciones sin evento.

### Reconstrucción
Modelo puro de Python contra la base: 3 jugadores × hasta 60 operaciones aleatorias válidas (semilla fija: ingresos, retiros de ajuste, reservas, liquidaciones con desbordamiento, reembolsos y liberaciones). **En cada paso** el saldo de `wallets` = modelo; al final, la suma de entradas por cuenta = saldos; `verify_ledger` sin hallazgos y las cadenas de auditoría válidas.

## 9. Hallazgos de implementación (resueltos; el diseño de H2-A no los preveía)
| # | Hallazgo | Resolución |
|---|---|---|
| F-1 | `SELECT … FOR NO KEY UPDATE` exige privilegio `UPDATE`; sin él la aplicación no puede bloquear su monedero | `GRANT UPDATE (updated_at) ON wallets TO vc_app` (una sola columna inocua). Cualquier `UPDATE` real lo rechaza `wallets_guard`; probado (`UPDATE … SET updated_at` falla con «solo cambia mediante asientos»). **Es la desviación de seguridad más relevante de B′** |
| F-2 | La restricción diferida (que se ejecuta como quien confirma) llama a `ledger_grammar` y necesitó `EXECUTE` | Concedido solo a `vc_app` (función de solo lectura) |
| F-3 | `TRUNCATE` sobre tablas referenciadas por claves foráneas se detiene antes de los disparadores | Sigue sin ejecutarse; la prueba acepta cualquiera de las dos barreras |
| F-4 | `TRUNCATE users CASCADE` (limpieza de pruebas H1) y `DELETE FROM users` (limpieza de E2E) chocan con un ledger inmutable | La limpieza de la base de **pruebas** (conftest) suspende los disparadores de usuario solo allí, como ya se hacía con la auditoría. El E2E de H1 no cambia (no crea monederos, porque `grant_signup` aún no está conectado) |
| F-5 | `uuid.uuid7` no figura en los tipos de mypy | Envoltorio `new_tx_id()` con `type: ignore` documentado |
| F-6 | En la mayoría de rechazos hostiles actúa **antes** la restricción `CHECK` de la cabecera (saldos declarados fuera de rango) que la base derivada | Es otra barrera válida; las pruebas verifican ambas (cabecera y `wallets` con un declarado engañoso) |

## 10. Reversiones: mecanismo y escenarios (sin inventar reglas)
- **Mecanismo:** `reversal` = asiento **exactamente inverso** del original, ligado por `reverses_tx_id`; el original nunca se toca. La base impone: mismo monedero, tipo reversible (`signup_grant`, `daily_bonus`, `recovery_topup`, `surplus_release`, `admin_adjust`), inverso exacto y **una sola reversión por transacción**.
- **Escenarios documentados y probados:**
  1. *El jugador conserva los créditos* → la reversión se aplica (saldo vuelve al estado previo, dos transacciones en el historial, evento de auditoría con `reverses_tx_id`).
  2. *El jugador ya gastó los créditos* → **se rechaza** (`InsufficientFunds`); no hay deuda, no hay saldo negativo, no cambia nada.
  3. *Intento de revertir dos veces* → rechazado por el índice único.
  4. *Apuestas y su cierre (`bet_place`, `bet_settle`, `refund`) y reversiones* → no se revierten (`NotEligible` / la base).
  5. *Transacción inexistente o de otro monedero* → `WalletNotFound`.
- **No se resolvió (requiere tu decisión, no se inventó):** qué hacer en el escenario 2 (¿dejarlo así y corregir con un `admin_adjust` parcial aprobado?, ¿deuda?, ¿saldo negativo?). Hoy la respuesta segura es «no se puede». Esto no modifica ninguna regla aprobada.

## 11. Riesgos y decisiones pendientes
| ID | Tema | Detalle |
|---|---|---|
| D-1 | **Conectar `grant_signup` a la verificación de correo** | La regla está implementada y probada a nivel de servicio, pero **no se conectó** al flujo de H1 para no alterar H1 sin necesidad. Cambiaría: el E2E de H1 (los usuarios `e2e.*` tendrían monedero y no podrían borrarse) y las pruebas. Lo recomiendo para H2-C, con un cambio explícito de la limpieza de E2E |
| D-2 | Reversión con gasto previo | §10 |
| R-1 | Aplicación comprometida | Puede registrar asientos válidos dentro de la gramática (p. ej. un ajuste) con las credenciales de `vc_app`. Mitigaciones: gramática (nadie mueve fondos entre jugadores ni usa el excedente para apostar), cadena de hashes, conciliación, auditoría. Sin ajustes de administrador no aprobados no existe aún ninguna ruta pública |
| R-2 | Superusuario/dueño | Pueden manipular (con disparadores desactivados); **se detecta** (probado), no se impide |
| R-3 | Límites de tiempo de bonos/recargas | Son de H2-C (aplicación) |
| R-4 | `verify_ledger` recorre todos los monederos | Suficiente en local; H10 la optimizará (por lotes, sumas por día cerrado) |
| R-5 | Riesgo operativo de F-4 | La limpieza de pruebas deshabilita disparadores solo en la base `vogel_casino_test` |
| R-6 | `pg_trigger_depth()` como guardia | Validada por pruebas en PostgreSQL 18.7; si una versión futura cambiara su comportamiento, las pruebas D-9 lo detectarían |
| R-7 | Sin ejercicio de respaldo/restauración del ledger | H2-D (`H2-9`); el respaldo previo a la migración existe pero no se restauró en esta fase |
| R-8 | Caddy HIGH residual | Sin cambios (aceptado solo en local) |

## 12. Archivos
- **Migración:** `backend/migrations/versions/0003_ledger_base.py`.
- **Servicio:** `backend/app/modules/wallet/{ledger,verify,hashing,models,constants,errors}.py`; `backend/app/db/models_registry.py`; `backend/app/cli.py` (`verify-ledger`).
- **Pruebas:** `backend/tests/integration/test_ledger_{db_guards,roles,service,concurrency,verify}.py`; `backend/tests/wallet_helpers.py`; `backend/tests/conftest.py` (limpieza); `backend/pyproject.toml` (reglas de lint por archivo).
- **Operación:** `ops/scripts/provision-ledger-role.ps1`, `ops/scripts/test-backend.ps1`, `ops/scripts/verify-h0.ps1`.
- **Documentación:** este informe, `15`, `adr/ADR-0001`, `04`, `05`, `10`, README.
- **Evidencia:** `docs/evidencia/h2/{pytest-backend.txt,playwright.txt,verify-h0.txt,esquema-real.txt,cierre/*}`.

## 13. Cómo verificar y ejecutar
```powershell
# 1) Rol del ledger (una vez) y migración de la base de desarrollo
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-ledger-role.ps1
docker compose build backend
docker compose --profile tools run --rm migrate
# 2) Verificar el ledger (con datos reales o vacío) y la auditoría
docker compose exec backend python -m app.cli verify-ledger
docker compose exec backend python -m app.cli verify-audit
# 3) Pruebas
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/verify-h0.ps1
```
Recuperación: `backups/pre-h2b-*.dump` (`pg_restore` a una base nueva; no se tocó ningún volumen).

## 14. Qué no se hizo (según tus límites)
Sin H2-C; sin bonos diarios, recargas, apuestas funcionales, premios, juegos ni bots; sin endpoints; sin tocar D-01…D-20; sin publicar, remotos ni servicios externos; sin tocar proyectos ajenos de Docker; sin borrar volúmenes ni datos.
