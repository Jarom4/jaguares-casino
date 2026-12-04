# 18 · Resultados de H2 (economía virtual, billetera y sistema contable completo)

Versión 1 · 2026-11-24 · Cubre H2-C y H2-D sobre el ledger de H2-B (`17`). Proyecto exclusivamente local y privado. D-01 a D-20 no se modificaron. **No se construyó ningún juego, motor de juegos, multijugador ni bots.**

## 1. En palabras sencillas: qué quedó construido
- Cada jugador, al **verificar su correo**, recibe una **billetera** con **10,000 créditos virtuales**, una sola vez, aunque repita el clic del enlace o lo abra dos veces a la vez.
- Puede **reclamar 1,000 créditos cada 24 horas** y, si se queda sin nada, una **recarga de 5,000** (máximo una cada 12 horas y tres por semana). Si no hay espacio o no se cumple la regla, el servidor lo rechaza y **no gasta el enfriamiento**.
- Nunca puede tener más de **1,000,000** jugables (disponible + reservado). Si un premio no cabe, **entra completo**: lo que cabe va a disponible y el resto a **excedente**, que cuenta para el patrimonio pero no se apuesta. El jugador **libera** el excedente cuando quiere, hasta donde permita el límite.
- Hay una **pantalla de billetera** (saldos, límite, bono con cuenta atrás, recarga, liberar excedente, historial y números) y una **clasificación por patrimonio total**, en el estilo VOGEL CASINO y adaptada a teléfono.
- Todo se apoya en el **ledger de partida doble**: ningún saldo se modifica sin un asiento que cuadra, no se puede alterar el pasado, y si algo falla a medias no queda nada. Los futuros juegos podrán **reservar, liquidar y reembolsar** apuestas sin tocar el núcleo.
- Hay **respaldo y restauración** comprobados: se restaura en una base aparte y se verifica que no se perdieron ni duplicaron movimientos; si se altera la copia, la verificación lo detecta.

## 2. Veredicto
**H2 está construida y verificada: los 14 criterios de finalización de la autorización están APROBADOS (§3).** 393 pruebas del backend pasan (0 fallidas), 18 E2E pasan, 105 comprobaciones de infraestructura pasan, y `verify-ledger` está en OK. Ningún CRITICAL abierto; el único HIGH residual es el de Caddy aceptado por ti solo para uso local (§9).

**Constancia (sin ocultar nada):** el criterio **H2-10** del documento `07` («ajustes administrativos con doble aprobación») **no formaba parte de las operaciones que esta autorización pide construir** (§5 del prompt) y no se implementó; el ledger ya tiene el tipo `admin_adjust` y su estructura, pero **no existe ninguna ruta, ni de API ni de línea de comandos, para crear ajustes**. Se reasigna a **H8 (administración)**, donde también está el panel y la doble aprobación. Si lo consideras bloqueante para cerrar H2, dímelo y se construye antes de H3.

## 3. Criterios de finalización (§13 del prompt)
| # | Criterio | Estado | Evidencia |
|---|---|---|---|
| 1 | La economía virtual funciona de principio a fin | **APROBADO** | E2E: registro → verificación → billetera con 10,000 → bono → historial → clasificación (`evidencia/h2/playwright.txt`, `e2e/`); 107 pruebas de H2 |
| 2 | El ledger es la única fuente de verdad | **APROBADO** | Todo movimiento pasa por `ledger.execute`; `wallets` es derivada (trigger, B′); la aplicación no puede modificarla; `verify-ledger` reconstruye y compara |
| 3 | Reglas económicas implementadas | **APROBADO** | §6; 29 pruebas unitarias de reglas puras + 34 de operaciones + las mismas reglas exigidas por PostgreSQL (migración 0004) |
| 4 | Sin créditos duplicados | **APROBADO** | Idempotencia por clave y huella; reintentos, caídas y concurrencia (§7); restauración sin duplicados |
| 5 | Sin saldos negativos | **APROBADO** | `CHECK` en la base + validación previa; reversión rechazada si ya se gastó |
| 6 | Se respeta el límite jugable | **APROBADO** | `CHECK` + holgura calculada con el monedero bloqueado; pruebas de bordes (justo, +1, premio mayor) y liberaciones/bonos simultáneos |
| 7 | Premios íntegros | **APROBADO** | `a_A + a_S = premio` en todos los casos; la base exige que el disponible se llene primero |
| 8 | El excedente funciona | **APROBADO** | Desbordamiento, liberación parcial/total, liberaciones simultáneas, imposible apostarlo |
| 9 | Operaciones idempotentes | **APROBADO** | §7 |
| 10 | Concurrencia probada | **APROBADO** | §7: conexiones independientes, solapamientos reales, repeticiones, 500 operaciones en un monedero y 100 monederos en paralelo |
| 11 | Integración con H1 | **APROBADO** | Saldo inicial en la misma transacción que la verificación de correo; las 173 pruebas de H1 y los E2E de H1 siguen pasando; MFA/RBAC/sesiones/CSRF/CSP/rate limits intactos |
| 12 | Respaldo y restauración comprobados | **APROBADO** | §8 |
| 13 | Las pruebas anteriores siguen pasando | **APROBADO** | H1 (173) + H2-B (113) + H2 (107) = 393 |
| 14 | Resultados documentados | **APROBADO** | este documento, `evidencia/h2/` |

### Criterios de `07` (H2-1 a H2-16)
H2-1 a H2-3 (doble entrada, restricciones, permisos): H2-B. **H2-4** idempotencia, **H2-5/H2-11** concurrencia, **H2-6** propiedades (modelo aleatorio con semilla fija contra la base, `test_ledger_verify`; Hypothesis no se añadió para no ampliar dependencias), **H2-7** reglas, **H2-8** conciliación (`verify-ledger`), **H2-9** respaldo/restauración, **H2-12** límites, **H2-13** premios, **H2-14** liberaciones, **H2-15** recargas y bonos, **H2-16** clasificaciones: **APROBADOS**. **H2-10**: ver constancia en §2 (H8).

## 4. Arquitectura final
```
Navegador (Next.js) ── /billetera · /clasificacion  (solo presentación; nada se calcula en el cliente)
        │ HTTPS local, cookie de sesión, CSRF, Idempotency-Key
FastAPI  /api/v1/wallet/*  (sesión completa; el jugador sale de la SESIÓN)
        │
wallet.service  (decide con el monedero BLOQUEADO)  ──►  wallet.ledger.execute  (única puerta al ledger)
   bono · recarga · liberación · reserva · liquidación · reembolso · reversión        │ una transacción
   historial · estadísticas · clasificación                                          ▼
                                                   PostgreSQL: ledger inmutable + trigger por sentencia deriva wallets
                                                   + restricción diferida (cuadre, saldos declarados, cuentas, auditoría,
                                                     gramática por tipo, reglas de tiempo) + permisos mínimos
Auditoría encadenada por monedero (misma transacción) · verify-ledger · backup-db / restore-verify
```
Los juegos de H3+ usarán **solo** `reserve / settle / refund` a través del motor de juego; el contrato está probado y no exige tocar el núcleo.

## 5. Funcionalidades y migraciones
| Funcionalidad | Dónde |
|---|---|
| Apertura de billetera y saldo inicial (al verificar el correo, una vez; administradores y bots no) | `ledger.grant_signup` llamado desde `auth.service.verify_email` (misma transacción) |
| Consulta de saldos y patrimonio | `GET /wallet`, `GET /wallet/net-worth` |
| Bono diario, recarga, liberación | `POST /wallet/bonus`, `/recharge`, `/release` (+ `service.claim_*`, `release_surplus`) |
| Reserva, liquidación ganada/perdida, reembolso | `service.reserve / settle / refund` (interfaz interna para los juegos) |
| Historial, estadísticas | `GET /wallet/transactions`, `GET /wallet/stats` |
| Clasificación por patrimonio | `GET /wallet/leaderboard` |
| Reversión rechazada si ya se gastó (auditada) | `service.reverse_transaction` (uso interno; sin endpoint) |
| Respaldo y restauración verificada | `ops/scripts/backup-db.ps1`, `restore-verify.ps1` |

**Migraciones:** `0003_ledger_base` (H2-B) y **`0004_reglas_econ`** (nueva): reemplaza solo la función `ledger_grammar` para que PostgreSQL exija también la hora del servidor, las 24 h del bono, y para la recarga `A+R+S = 0`, 12 h y tres por 7 días móviles. No cambia tablas ni datos. Se aplicó a la base de desarrollo; `upgrade`/`downgrade` se ejercitan en cada corrida de la suite.

## 6. Endpoints (`/api/v1/wallet`, todos con sesión completa)
| Método y ruta | Notas |
|---|---|
| `GET /wallet` | `available`, `reserved`, `surplus`, `net_worth`, `headroom`, `max_release`, `funds_cap`, estado de bono y recarga con hora del servidor |
| `GET /wallet/net-worth` | patrimonio y posición |
| `GET /wallet/transactions?limit&before` | solo los movimientos propios; paginación por secuencia |
| `GET /wallet/stats` | apostado, premios, resultado, bonos, recargas, liberaciones |
| `GET /wallet/leaderboard?limit&offset` | alias, avatar y patrimonio; sin bots, sin cuentas cerradas/suspendidas, solo perfiles públicos |
| `POST /wallet/bonus`, `/recharge`, `/release` | exigen CSRF, `Idempotency-Key` (8–64 caracteres), límites de uso; **sin cuerpo útil**: el importe lo calcula el servidor |

Errores: `400 idempotency_key_required/invalid`, `401`, `403` (CSRF/origen), `404 wallet_not_found`, `409 bonus_cooldown | bonus_no_headroom | recharge_not_eligible | nothing_to_release | operation_rejected` (con `reason` y, si aplica, `available_at`), `422 idempotency_conflict`, `429`, `503 wallet_busy` (reintentable). Las respuestas no contienen identificadores internos ni detalles de la base de datos.

## 7. Reglas económicas: dónde se hace cumplir cada una
| Regla | Servidor (con monedero bloqueado) | PostgreSQL (al confirmar) |
|---|---|---|
| Saldo inicial 10,000, una vez, al verificar | `grant_signup`; clave `signup:<id>` | índice único; gramática (importe fijo) |
| Bono 1,000 / 24 h; sin holgura no se concede ni consume | `economy.bonus_status` | gramática: 24 h; `CHECK` del tope |
| Recarga 5,000; A+R+S=0; 12 h; 3 por 7 días móviles | `economy.recharge_status` | gramática: saldo cero, 12 h, 3 en 7 días |
| Tope A+R ≤ 1,000,000 | holgura calculada bajo bloqueo | `CHECK` en `wallets` y en la cabecera |
| Premios íntegros; lo que no cabe → excedente | `split_prize` | gramática: `a_A = min(premio, holgura)` |
| Liberación `min(S, holgura)`, manual, atómica, idempotente | `release_surplus` (sin importe del cliente) | gramática: exactamente `min` |
| Excedente no apostable | `reserve` solo debita disponible | gramática: `bet_place` solo `A → R` |
| Reversión: rechazar si ya se gastó | `InsufficientFunds`, auditada | `CHECK` (nunca negativo) |
| Clasificación por A+R+S | `leaderboard` | columna `net_worth` generada |

## 8. Pruebas y resultados reales
| Prueba | Resultado |
|---|---|
| Backend (pytest) contra PostgreSQL, Redis y Mailpit reales | **393 aprobadas, 0 fallidas** (`evidencia/h2/pytest-backend.txt`): H1 173 + ledger 113 + **H2 107** |
| Nuevas de H2 | `test_economy` 29 (reglas puras) · `test_wallet_operations` 34 · `test_wallet_api` 26 · `test_wallet_concurrency` 18 |
| E2E (Playwright + Chromium, vía Caddy) | **18 aprobadas** (15 de H1 + 3 de billetera; móvil sin desbordamiento) |
| `verify-h0.ps1` | **105 PASA** |
| ruff, ruff format, mypy estricto (71 archivos), import-linter (3 contratos), bandit, pip-audit | OK |
| Semgrep (265 reglas) | **0 hallazgos** (ver §10: una primera pasada dio 6 y se corrigieron) |
| npm audit (frontend y E2E), gitleaks | 0 / sin hallazgos |
| Trivy | todas las imágenes 0 HIGH/CRITICAL salvo Caddy (1 HIGH residual aceptado) |
| `verify-ledger` sobre la base de desarrollo | **OK** (10 monederos, 12 transacciones, 24 entradas, suma 0) |
| Estabilidad | las suites de billetera repetidas 3 veces adicionales: sin intermitencias |

### Evidencia de concurrencia (conexiones independientes, arranque simultáneo por barrera, repeticiones)
| Escenario | Repet. | Resultado |
|---|---|---|
| Dos bonos simultáneos | 25 | exactamente uno concedido; el otro, `bonus_cooldown` |
| Ocho bonos con la misma clave | 12 | una sola concesión; todas ven la misma transacción |
| 30 jugadores reclamando a la vez | 1 | 30 concesiones, 0 errores |
| Recargas simultáneas (5) | 20 | exactamente una; rechazos que no consumen límites |
| Reservas simultáneas (700 + 700 sobre 1,000) | 25 | una sola cubierta |
| Liquidación duplicada (6 en paralelo, misma clave) | 15 | el premio entra una vez |
| Liquidaciones con claves distintas / liquidar y reembolsar a la vez | 15 / 25 | un solo cierre; el resto `reservation_closed` |
| Premio y apuesta concurrentes | 25 | solo los dos órdenes serializados posibles; el premio siempre se acredita |
| Liberaciones simultáneas (5) con holgura 1,000 | 8 | una sola; nunca se supera el límite |
| Bono + liberación a la vez con holgura para una | 10 | una sola; `A+R ≤ 1,000,000` |
| **Campaña:** 25 trabajadores × 20 operaciones = **500 operaciones** sobre un monedero | 5 | saldo exacto, 501 transacciones, sin huecos, cadena válida |
| **Campaña:** **100 monederos** en paralelo (bono + fondos + reserva + liquidación) | 1 | 0 errores; todos con el saldo exacto; `verify-ledger` global OK |
Notas honestas: PostgreSQL local admite **50 conexiones** (decisión de H0), por lo que la campaña usa un pool de 24 y el resto de las tareas espera turno; los solapamientos sobre un mismo monedero son reales (todas compiten por el mismo bloqueo). Las pruebas con dientes de H2-B (sin bloqueo, sin disparador, sin restricción) siguen vigentes.

### Evidencia de idempotencia
Misma clave y misma solicitud → un solo efecto y respuesta `replayed`; misma clave con otra solicitud → `422 idempotency_conflict`; un rechazo no ocupa la clave; **caída real del proceso** antes y después del `COMMIT` en el saldo inicial y en el bono (`os._exit`): sin efectos / resultado original al reintentar; verificaciones de correo repetidas (3) y simultáneas (3 a la vez): una sola concesión; si el saldo inicial falla, **la verificación de correo se deshace** y el mismo enlace sigue sirviendo.

## 9. Respaldo y restauración (`ops/scripts/backup-db.ps1`, `restore-verify.ps1`)
- **Respaldo:** `pg_dump` en formato custom a `backups/` (ignorada por Git), con **permisos solo para el usuario de Windows** y un manifiesto con SHA-256, conteos y huellas (md5) del ledger, los monederos y la auditoría. Se comprueba que el archivo se puede leer (`pg_restore --list`) y que el SHA-256 coincide tras copiarlo. **Los secretos no se incluyen** (se respaldan aparte; `secrets/` está fuera de Git).
- **Restauración aislada:** crea la base desechable `vogel_casino_restore` (el único nombre que el script puede crear o borrar), restaura, y comprueba: SHA-256, lectura, `pg_restore` sin errores, **conteos y huellas iguales al manifiesto** (no se pierden ni duplican movimientos), suma de entradas = 0, `verify-ledger` y `verify-audit` sobre la copia, y que **la base original no cambió**. Nunca escribe en `vogel_casino`.
- **Pruebas con dientes:** (1) `-NegativeTest` altera el saldo de un monedero en la copia y `verify-ledger` **lo detecta**; (2) un respaldo con **un solo byte alterado** se rechaza por SHA-256 antes de restaurar.
- **Resultado real** (`evidencia/h2/respaldo-restauracion-final.txt`): origen con 10 monederos, 12 transacciones, 24 entradas y 496 eventos de auditoría → restauración idéntica, `RESTAURACION VERIFICADA: sin movimientos perdidos ni duplicados`.
- **Procedimiento ante fallos:** `10-operacion-local.md` (sección «Respaldo y restauración»): detener el servicio, restaurar primero en la base aislada y verificar, y solo entonces decidir (con tu autorización) reemplazar; nunca borrar volúmenes.
- Se cambió `pg_hba.conf` para permitir la base desechable (el contenedor de PostgreSQL se recreó conservando su volumen).

## 10. Análisis de seguridad
- **Autorización en servidor:** el jugador siempre sale de la sesión; ninguna ruta acepta identificadores, saldos, importes ni fechas del cliente (probado: se ignoran `user_id`, `amount`, `wallet_id` en cuerpo y consulta; no existe ninguna ruta por identificador). **IDOR/BOLA** probado entre jugadores.
- **CSRF/Origin, 401, rate limits:** probados en cada mutación (CSRF falso o ausente, sin `Origin`, origen cruzado, límite de uso con 429).
- **Cuentas:** el administrador sin billetera recibe 404 uniforme; los bots no aparecen en la clasificación; privacidad de perfil respetada.
- **Base de datos:** permisos mínimos de H2-B intactos; las reglas de tiempo y de recarga también las exige PostgreSQL (un asiento crudo que se salte el servicio es rechazado); ACL y funciones `SECURITY DEFINER` comprobadas.
- **Hallazgos de esta fase (resueltos):** (a) Semgrep marcó 6 usos de `text()` con SQL interpolado (fragmentos constantes, no datos del usuario) → se reescribieron como cadenas literales: **0 hallazgos**; (b) el script de respaldo dejó **sin acceso** a mis propios archivos por usar `$env:USERNAME` en `icacls` (el nombre real de la cuenta es otro): corregido con la identidad efectiva de Windows y reparados los archivos; (c) **mi «respaldo previo a H2-B» del informe anterior era inválido**: se creó con una redirección de PowerShell que corrompe archivos binarios (empieza con una marca de orden de bytes). No había datos de usuarios en riesgo en ese momento (0 usuarios) y la migración funcionó, pero el archivo no servía; se renombró `…INVALIDO-corrupto` y el procedimiento correcto (copia binaria + SHA-256 + `pg_restore --list`) quedó en los scripts; (d) PostgreSQL local permite 50 conexiones: se ajustó la campaña de carga.
- **Caddy HIGH residual:** `go-jose` v3 (CVE-2026-116587) sin corrección disponible; **se mantiene aceptado exclusivamente para uso local** con las condiciones de H0/H1: Caddy solo en `127.0.0.1`, API de administración desactivada, sin root, límites de recursos, escaneo continuo (este informe lo incluye) y detener y corregir si apareciera un exploit real o cambiara el contexto. **No es permiso para publicar** y el proyecto no se publica.

## 11. Cambios a H1 y a la infraestructura de pruebas (transparencia)
- `auth.service.verify_email`: añade el saldo inicial en la **misma transacción** (único cambio funcional en H1). Se mantienen intactos MFA, RBAC, sesiones, CSRF, CSP y rate limits.
- **Limpieza de E2E (`e2e.ps1`)**: ya no borra a los usuarios con billetera (el ledger es inmutable): los **cierra** (no pueden iniciar sesión ni aparecen en clasificaciones) y revoca sus sesiones. Los movimientos de esas cuentas de prueba **se conservan** en la base de desarrollo.
- **Base de PRUEBAS (`vogel_casino_test`):** entre prueba y prueba se reinicia por completo (como ya se hacía con la auditoría) desactivando los disparadores de inmutabilidad **solo allí**, para poder aislar las pruebas. Es una base desechable y separada; **la base de desarrollo y su ledger nunca se editan ni se borran**.
- `ledger.post` admite *planificadores* (decisión bajo bloqueo); la huella de idempotencia incluye parámetros. H2-B no cambió su contrato.

## 12. Riesgos pendientes
| ID | Riesgo | Detalle |
|---|---|---|
| R-1 | H2-10 (doble aprobación de ajustes) | Reasignado a H8; hoy no hay ruta para crear ajustes |
| R-2 | Una aplicación comprometida con las credenciales de `vc_app` puede registrar asientos válidos dentro de la gramática | Mitigado (gramática, límites en la base, cadena de hashes, `verify-ledger`, auditoría); no eliminable |
| R-3 | Superusuario/dueño de PostgreSQL | Pueden manipular con disparadores desactivados; **se detecta** (probado), no se impide |
| R-4 | `settle`/`reserve` exigen cuenta activa | Si una cuenta se suspende con una apuesta abierta, la liquidación se rechaza hasta decidir una política (H3/H8) |
| R-5 | Sin vencimiento automático de reservas abiertas | Pertenece a H3 (rondas) |
| R-6 | `verify-ledger` y la clasificación recorren todos los monederos | Suficiente en local; H10 optimizará (`net_worth` sin índice a propósito) |
| R-7 | Cuentas e2e cerradas quedan en la base de desarrollo | Inevitable con un ledger inmutable; sin efecto en clasificaciones |
| R-8 | El respaldo vive en el mismo equipo | Copia fuera del equipo solo con tu decisión (el proyecto es privado y local) |
| R-9 | Solo aplicación de reglas con tiempo del servidor | Un salto de reloj hacia atrás solo puede **rechazar** un bono, nunca concederlo de más |
| R-10 | Caddy HIGH | §10 |

## 13. Instrucciones de operación y verificación
```powershell
# Aplicar migraciones (rol del ledger ya aprovisionado en H2-B) y arrancar
docker compose build backend frontend
docker compose --profile tools run --rm migrate
docker compose up -d
```
```powershell
# Verificar el ledger y la auditoría
docker compose exec backend python -m app.cli verify-ledger
docker compose exec backend python -m app.cli verify-audit
```
```powershell
# Respaldo y restauración verificada en una base aislada (nunca toca la original)
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/backup-db.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/restore-verify.ps1 -Backup backups\vogel-casino-AAAAMMDD-HHMMSS.dump -NegativeTest
```
```powershell
# Pruebas y escaneos
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/check-backend.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/scan-security.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/verify-h0.ps1
```
Aplicación: <https://localhost:8443> (acepta el aviso de certificado local) → «Billetera» y «Clasificación» en el menú.

## 14. Archivos principales
- **Backend:** `app/modules/wallet/{economy,service,ledger,errors,hashing,verify}.py`, `app/api/v1/wallet.py`, `app/api/schemas.py`, `app/modules/auth/service.py` (saldo inicial), `app/main.py`, `migrations/versions/0004_reglas_economicas.py`.
- **Frontend:** `src/app/{billetera,clasificacion}/page.tsx`, `src/components/wallet/{WalletDashboard,Leaderboard}.tsx`, `src/lib/{money,api,types}.ts`, `src/components/SiteHeader.tsx`.
- **Pruebas:** `tests/unit/test_economy.py`, `tests/integration/test_wallet_{operations,api,concurrency}.py`, `tests/wallet_helpers.py`, `frontend/e2e/tests/h1.spec.ts`.
- **Operación:** `ops/scripts/{backup-db,restore-verify}.ps1`, `ops/scripts/e2e.ps1`, `ops/postgres/pg_hba.conf`, `ops/scripts/gen-asvs.py`.
- **Documentación y evidencia:** este documento, `10`, `14` (ASVS regenerado: 150 CUMPLE · 55 PARCIAL · 14 PENDIENTE · 5 NO CUMPLE · 121 NO APLICA), README, `docs/evidencia/h2/`.

## 15. Qué no se hizo (según tus límites)
Sin juegos ni motor de juegos, sin multijugador ni bots, sin publicar, sin remotos ni servicios externos o de pago, sin exponer servicios a la red local, sin tocar OrbiAI/Supabase ni otros proyectos Docker, sin borrar volúmenes ni datos, sin cambiar D-01…D-20. **H3 no comenzó.**
