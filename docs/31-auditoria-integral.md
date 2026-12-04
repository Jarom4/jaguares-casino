# VOGEL CASINO — Auditoría integral inicial

Fecha: 2026-11-30. Base auditada: commit `76c4b4a`. Tipo: **diagnóstico; no se corrigió nada.**

Anexos: [matriz de cumplimiento](31-matriz-cumplimiento.md) (L) · [registro de riesgos](31-registro-riesgos.md) (M) ·
evidencia en `docs/evidencia/auditoria-2026-11-30/`.

> Este informe no declara el proyecto seguro, ni completamente validado, ni listo para producción.

## Método y entorno

| Qué | Cómo |
|---|---|
| Base de desarrollo | Solo se arrancó su PostgreSQL. Consultas en transacción `READ ONLY` y un `pg_dump`. Huella de las 33 tablas antes y después |
| Pruebas | Proyecto Docker aislado `vcaudit`, con volúmenes propios. No se tocó el volumen de desarrollo |
| Pruebas de concepto | Solo sobre una copia restaurada, idéntica en las 33 tablas |
| Fuentes de las conclusiones | «Probado» = ejecutado hoy. «Código» = leído hoy, sin ejecución dedicada. «Evidencia previa» = informes anteriores sobre el mismo código |

---

## A. Resumen ejecutivo

### Veredicto

**La base es reutilizable, pero el proyecto no cumple todavía el alcance nuevo y no está listo para la nube.**

La identidad, la contabilidad de doble entrada, el motor de rondas y cinco de los seis juegos conservados tienen buena
evidencia. Hay tres problemas que cambian el plan:

1. **La base de datos no impide crear créditos si el backend se compromete.** Se demostró en una copia: premio de
   50 000 000 sin ninguna partida, y doble aprobación fabricada por el propio rol de la aplicación. Los verificadores
   siguieron en «OK» (R-01, R-02, R-03).
2. **El Póker que queda no puede sobrevivir a las retiradas.** Hoy solo se juega contra bots. Sin bots ni multijugador no
   tiene rivales: hay que reconstruirlo como juego contra la casa y tú debes elegir la variante (R-04).
3. **Borrar el código de un juego retirado haría que sus rondas dejaran de comprobarse sin aviso** (R-05).

No encontré una vía para explotar lo anterior desde el navegador o la API actuales: requiere ejecutar código en el
backend o tener las credenciales de su rol de base de datos. **No hay hallazgos clasificados como CRÍTICOS**; R-01 y R-02
pasarían a serlo en un despliegue expuesto a Internet.

### Estado por área

| Área | Estado |
|---|---|
| Funcional | Dados, Blackjack, Ruleta, Baccarat y Crash funcionan en las pruebas. Póker funciona solo contra bots. Apuestas deportivas: no existe |
| Seguridad de acceso | Sólida en código y pruebas. Sin prueba de penetración dinámica |
| Economía | Las reglas se cumplen en el uso normal. La defensa ante un backend comprometido es insuficiente |
| Integridad | Datos de desarrollo íntegros (4 024 monederos, 8 257 transacciones, 2 006 rondas, 6 340 cadenas de auditoría). La detección de manipulación es débil |
| Pruebas | Backend 1 949/1 951 (2 intermitentes); navegador 133/136 (2 intermitentes y 1 defecto de prueba con falso positivo) |
| Nube | No preparado: no existe perfil de producción |
| Apuestas deportivas | Viable en un alcance reducido, con dependencias y huecos sin resolver |

### Prioridades

1. Cerrar R-01, R-02 y R-03. 2. Decidir la variante de Póker. 3. Estabilizar las pruebas. 4. Preparar el verificador
histórico antes de retirar nada.

---

## B. Arquitectura actual

| Componente | Estado real | Observación |
|---|---|---|
| Frontend | Next.js 16, React 19, Tailwind 4; CSP con nonce | 9 páginas de juego; sin pruebas unitarias propias |
| Backend | FastAPI, un solo proceso | 11 enrutadores; arranca el reloj y el emisor de mesas en el mismo proceso |
| APIs | `/api/v1`: auth, me, admin, adjustments, wallet, games, poker, arcade (Mines **y** Crash), mesas | Sin documentación interactiva expuesta |
| WebSocket | `/ws`, usado **solo** por multijugador | Desaparece con la retirada. Crash usa consultas periódicas |
| PostgreSQL 18 | 33 tablas, 11 migraciones, 53 MB | `max_connections=50`, sin TLS, sin archivado WAL; sumas de verificación activas |
| Redis 8 | Solo límites de intentos | Sin persistencia, `allkeys-lru` |
| Docker Compose | 6 servicios y 3 de herramientas | Raíz de solo lectura, sin capacidades, usuarios no root, límites de recursos |
| Caddy | HTTPS con CA interna, solo `127.0.0.1:8443/8080` | Recompilado a medida para corregir dependencias |
| Mailpit | Correo de pruebas | No hay proveedor de correo real |
| Dependencias | Python con hashes, `npm ci`, imágenes por digest | `apk upgrade` hace que las imágenes no sean reproducibles byte a byte |

Existen además: `.github/workflows/ci.yml` (no se usa, no hay remoto y no podría pasar: ejecuta `pytest` sin servicios),
`backend;C` (carpeta vacía creada por error de rutas) y `lab/`, `tests/security`, `tests/concurrency`,
`tests/property` (carpetas vacías que no prueban nada).

---

## C. Juegos que se conservan

Cifras exactas y estadísticas: evidencia previa de H12 sobre el mismo código (`docs/evidencia/h12/`, 2026-11-29). **No se
repitieron las simulaciones hoy.** Las pruebas del backend sí se ejecutaron hoy.

Común a todos (código y pruebas): resultado del CSPRNG del servidor (`os.urandom`) con muestreo por rechazo, compromiso
de semilla D-06, idempotencia por clave, bloqueo del monedero, reserva y liquidación por el ledger, auditoría y
`verify-rounds`. Limitación común: la base comprueba que el pago del ledger sea el de la ronda, pero **no recalcula si
ese pago es correcto**; eso lo hace `verify-rounds` con el código del juego.

### C.1 Dados

| Aspecto | Resultado |
|---|---|
| Reglas | Suma de 2d6: exacta, rango, mayor, menor. Se admiten hasta 30/36 combinaciones. Apuesta 100–5 000 |
| Matemática | **Exacta:** 36 combinaciones, 74 selecciones. Pago `floor(apuesta × floor(3492/n) / 100)`. RTP según la selección, 95.899–97 % |
| Estadística | 300 000 rondas: 96.733 % frente a 96.829 % (z = −0.24) |
| Pruebas | 22 unitarias matemáticas, 3 estadísticas, 28 de integración; E2E en `h4` y `h6` |
| Riesgos | Solo los comunes |
| Recomendación | Conservar sin cambios |

### C.2 Blackjack

| Aspecto | Resultado |
|---|---|
| Reglas | 6 barajas, S17, 3:2, comprobación del crupier, doblar (también tras dividir), dividir por **valor** hasta 4 manos, ases con una carta, sin rendición ni seguro. Apuesta par 100–5 000 |
| Variantes | `bj6_s17_value_split` activa; `bj6_s17` deshabilitada para historial |
| Estado y recuperación | Se reconstruye desde semilla y acciones; liquidación reanudable; el abandono se juega como «plantarse», nunca se reembolsa |
| Matemática | **Parcial.** Distribución final del crupier exacta e integridad contra una implementación independiente (60 000 rondas por variante, 0 diferencias). **No se calculó el RTP óptimo ni la ventaja de la casa** |
| Estadística | Estrategia de referencia, 30 000 rondas: 99.951 % de lo apostado; el IC del neto (−1.36 % a +1.25 %) no permite ni fijar el signo de la ventaja |
| Pruebas | 51 unitarias de reglas, 58 de integración; E2E en `h5`, `h7` |
| Recomendación | Cálculo combinatorio exacto de la ventaja con estas reglas antes de darlo por validado (R-19) |

### C.3 Ruleta

| Aspecto | Resultado |
|---|---|
| Reglas | Europea, 37 números, 157 selecciones, apuestas múltiples; el 0 pierde las externas. 100–5 000 por selección |
| Matemática | **Exacta:** todas las selecciones con RTP 36/37; 5 809 pares selección × número |
| Estadística | 300 000 giros, χ² de números p = 0.044 y RTP z = +0.69; dentro de los umbrales fijados (p ≥ 0.0001) |
| Pruebas | 17 unitarias, 12 de API; E2E en `h6` |
| Recomendación | Conservar sin cambios |

### C.4 Baccarat

| Aspecto | Resultado |
|---|---|
| Reglas | Punto Banco, 8 barajas barajadas completas cada ronda, tabla completa de tercera carta, banca paga 19:20, empate 8:1. Múltiplos de 20 para no redondear |
| Matemática | **Exacta:** jugador 98.76492 %, banca 98.94209 %, empate 85.64037 %, contra un árbol independiente |
| Estadística | 60 000 rondas, \|z\| ≤ 1.39 |
| Pruebas | 18 unitarias, 10 de API; E2E en `h7` |
| Recomendación | Conservar sin cambios |

### C.5 Póker

| Aspecto | Resultado |
|---|---|
| Lo que hay | Texas Hold'em No-Limit **contra bots**, sesión con una reserva y una liquidación, sin comisión |
| Reglas y evaluador | Evaluador exacto sobre las 2 598 960 manos de 5 cartas; 30 000 comparaciones de 7 cartas y 15 000 botes laterales sin diferencias. El evaluador y `rules.Hand` no dependen de bots |
| Dependencia de bots | **Total en la práctica:** `modules/poker/service.py` importa `bots` y `tendencies`; la configuración elige dificultad, que es una lista de perfiles; sin bots no hay quién juegue los demás asientos |
| Dependencia de multijugador | El juego individual no la necesita. La pantalla comparte `PokerModes`, `PlayingCard` y `lib/poker.ts` con las mesas |
| Ventaja y RTP | **No existen:** dependen de cómo jueguen la persona y los bots |
| Riesgo económico | Quien juegue mejor que los bots gana créditos de forma sostenida; las fichas de los bots no salen de ninguna billetera |
| Fiabilidad | La prueba de 6 personas simultáneas falló una vez con «servidor ocupado»; pasa 5/5 sola. El cálculo de los bots ocurre en el proceso asíncrono y dentro de la transacción (código) |
| Recomendación | **Reconstruir** como póker contra la casa (R-04). Decisión tuya |

Opciones (en todas el crupier sigue reglas fijas, como en Blackjack: no es un bot):

| Variante | Reutiliza | Matemática |
|---|---|---|
| Casino Hold'em | Evaluador, cartas, mesa | Ventaja calculable; depende de la estrategia |
| Three Card Poker | Cartas; evaluador nuevo | Cálculo exacto sencillo |
| Video póker (Jacks or Better) | Evaluador de 5 cartas | Cálculo exacto con juego óptimo; se parece menos a una mesa |
| Ultimate Texas Hold'em | Evaluador, cartas, mesa | La más compleja de verificar |

### C.6 Crash

| Aspecto | Resultado |
|---|---|
| Resultado | `X = min(floor(99·N/(N−u)), 100000)`, N = 2⁵²; decidido antes del despegue; curva entera `100·1.003ⁿ` cada 50 ms |
| Matemática | **Exacta:** RTP 99 % para cualquier objetivo; 99 901 multiplicadores, 2 308 pasos y 648 casos límite. Volatilidad por objetivo publicada |
| Tiempo y cobro | Manda el reloj de PostgreSQL. El instante válido se lee antes de esperar bloqueos. El navegador no envía multiplicador ni hora |
| Doble cobro | Una sola acción de cierre: repetir devuelve el mismo resultado |
| Fuga del punto de caída | La vista no lo entrega en vuelo (código y pruebas) |
| Recuperación | Todo sale de la base; perder la conexión no cancela |
| Riesgos potenciales (**no probados bajo carga**) | Si el grupo de conexiones se satura, la hora de recepción se lee tarde; si un cobro a tiempo espera más que el margen de 2 s, otra consulta podría registrar antes la caída (R-20). La latencia de red hace que el cobro valga al multiplicador de la llegada, no al visto |
| Pruebas | 16 de API más las unitarias de `test_arcade_math`; E2E en `h10` y `h10b` (esta última tuvo una carrera en la propia prueba, corregida en H12) |
| Acoplamiento | Comparte `api/v1/arcade.py` con Mines y `arcade/shared.tsx` con Mines y Plinko |
| Recomendación | Conservar; separar su código antes de retirar y hacer pruebas de carga y de tiempos |

---

## D. Seguridad

| Control | Estado | Evidencia y límites |
|---|---|---|
| Autenticación | Argon2id, política por longitud, respuestas uniformes, tokens de un solo uso | Código y pruebas. Sin corpus de contraseñas filtradas (R-17) |
| Sesiones | Token opaco (solo su hash), cookie `__Host-`, HttpOnly, SameSite=Lax, caducidad doble, rotación y revocación | Código y pruebas |
| MFA | TOTP cifrado, contra reutilización; WebAuthn; códigos de recuperación; obligatorio para administración; reconfirmación | Pruebas con autenticador virtual; **nunca con una llave física** |
| RBAC | Denegar por defecto, leído de la base | Sólido en la API. En la base, el rol de la app puede escribir roles y permisos (R-02) |
| CSRF / CORS | `Origin` estricto más token ligado a la sesión; sin CORS | Código y pruebas |
| CSP | Nonce y `strict-dynamic`, sin `unsafe-inline`; la API usa `default-src 'none'` | Código |
| HTTPS | CA interna local; HSTS | Las pruebas de navegador ignoran errores de certificado |
| WebSocket | Comprueba origen, sesión, límite de conexiones y tamaño | Solo multijugador |
| Límite de intentos | Redis, falla cerrado; claves sin datos en claro | `allkeys-lru` podría expulsar contadores (potencial, R-15) |
| Inyección SQL / XSS / SSRF | Consultas parametrizadas; sin `dangerouslySetInnerHTML`; el backend no hace peticiones HTTP salientes | Semgrep y bandit sin hallazgos; no sustituye una revisión dinámica |
| Docker | No root, solo lectura, sin capacidades, redes internas | Inspeccionado en el entorno aislado. `verify-h0` **no se ejecutó** en esta auditoría |
| Dependencias | pip-audit, npm audit y Trivy: 0 HIGH/CRITICAL hoy | Depende de la base de datos de CVE del día |
| Secretos | Archivos en `secrets/`, ignorados por Git; gitleaks sin hallazgos | Sin rotación ni versionado de claves (R-11). Redis recibe la clave como argumento del proceso (R-15) |
| Logs | JSON con redacción en el backend | Caddy registra `X-CSRF-Token`, `Idempotency-Key`, `Referer` y la URL completa; hubo 2 búsquedas administrativas con correo en la URL (R-14) |
| Privacidad | Correos solo para administración | Sin borrado ni exportación de cuenta (R-16) |
| Auditoría | Cadenas por flujo, tablas inmutables para el rol de la app | Sin puntos de control creados (R-03) |

Clasificación: **confirmadas** R-01, R-02, R-05, R-14 · **potenciales** R-15, R-20 · **arquitectónicas** R-03, R-10,
R-11, R-12 · **no comprobadas:** penetración dinámica, fuzzing, carga, denegación de servicio.
**Falsos positivos:** ninguno que filtrar; los escáneres no devolvieron hallazgos. **Límite de herramientas:** ningún
escáner detectó R-01 ni R-02.

---

## E. Seguridad económica

No existe depósito, retiro, pago ni conversión a dinero real: no encontré rutas, tablas ni dependencias de pago. Tampoco
hay transferencias entre cuentas, y la base exige que cada asiento afecte a **un solo** monedero.

| Mecanismo | Uso normal | Con el backend comprometido |
|---|---|---|
| Doble entrada, suma cero, saldos derivados | La base lo exige | Se mantiene |
| Inmutabilidad | Disparadores y privilegios | Se mantiene frente a `vc_app` (no frente al superusuario o dueño del esquema) |
| Saldos desde el cliente | Ninguna ruta acepta saldos | `wallets` solo cambia mediante asientos |
| Saldo inicial | Uno por cuenta (índice único) | Se pueden crear cuentas nuevas |
| Bono y recarga | 24 h; 12 h y 3 por 7 días, también en la base | Se mantiene por cuenta |
| Tope y excedente | 1 000 000 jugable; el resto a excedente, en la base | El excedente no tiene tope |
| Reserva y liquidación | Una vez (índices únicos) | **Se evade el vínculo con el juego: premio libre (R-01)** |
| Reembolso | Exactamente lo reservado; en rondas, solo por el motor | Se mantiene |
| Idempotencia y concurrencia | Clave única y bloqueo del monedero | Se mantiene |
| Reversiones | Asiento inverso exacto, una vez; se rechaza si ya se gastó | Se mantiene la forma |
| Doble aprobación | Dos personas con MFA reciente; la base exige solicitud coincidente | **Se fabrica con dos cuentas creadas por el mismo rol (R-02)** |
| Detección | `verify-ledger`, `verify-rounds`, `verify-audit` | **No detectan PoC-1 ni PoC-2 (R-03)** |
| Clasificación | Excluye bots, cuentas inactivas y perfiles privados | Mostraría saldos creados indebidamente |

### Pruebas de concepto (`poc-economia.txt`, `poc2-repeticion.txt`)

| PoC | Resultado |
|---|---|
| 1. Reserva de 1 crédito sin ronda y liquidación de 50 000 000 | **Aceptada.** Patrimonio 10 000 → 50 009 999; los dos verificadores ejecutados en OK |
| 2. Dos administradores creados por `vc_app` y ajuste autoaprobado | **Aceptada.** Sin sesión ni MFA; verificadores en OK. El primer intento falló solo por el tope de fondos (`poc2-motivo-primer-rechazo.txt`) |

Se usaron las funciones internas del backend conectadas como `vc_app`. Las huellas del ledger son SHA-256 sin clave, así
que quien tenga ese rol puede calcularlas. `verify-audit` no se volvió a ejecutar después de las PoC.

La causa de la PoC 1 está en la función `ledger_game_link`: si la reserva no pertenece a una ronda ni a una apuesta
adicional, termina sin comprobar nada. Ese camino existe para las pruebas de billetera. En los datos de desarrollo, las
52 liquidaciones sin ronda propia son apuestas adicionales legítimas de Blackjack.

### Pruebas pendientes
Límite de pago por juego en la base; intento de escalada de roles desde `vc_app`; anclaje externo y manipulación por el
dueño del esquema; carga con cientos de monederos; recuperación con caída de PostgreSQL repetida sobre el código actual;
revisión de la tarea `maintenance`.

---

## F. Multijugador y bots

### Componentes

| Capa | Multijugador | Bots |
|---|---|---|
| Backend | `modules/multiplayer/` (service 1 449 líneas, hub, errors), `api/v1/mesas.py`, `api/ws.py`, `games/poker/multi.py`, arranque en `main.py`, ajustes `mp_*` | `games/poker/bots.py`, `bot_equity.py`, `tendencies.py`, partes de `modules/poker/service.py` y `game.py` |
| Verificación | `game_engine/verify.py` usa `check_seat` y consulta `mp_seats`/`mp_tables` | `check_session` reconstruye las manos |
| Frontend | `juegos/poker/mesas`, `components/mesas/*`, `lib/mesas.ts`, `PokerModes`, enlaces en inicio, CSS H11 | Lista de rivales, perfiles y textos en `PokerGame`, `lib/poker.ts`, CSS H12 |
| Proxy | `handle /ws` (local) y bloqueo en `lan.caddy` | — |
| Base | `mp_tables`, `mp_seats`, `mp_hands`, `mp_actions`, disparadores, `mp_rounds_check` sobre **`game_rounds`** | `users.is_bot`, `bot_kind`, cuentas `bot_house`/`bot_issuance`, monederos `sim_bot` en la gramática del ledger |
| Pruebas y herramientas | `test_multiplayer_api/ws`, `mesas_helpers`, `verify_mesas`, `h11.spec` | `test_poker_bots`, `test_h12_bots_api`, `tools/sim/poker.py`, `h12.spec`, partes de `h8.spec` |
| Otros | Contratos de import-linter; `conftest` limpia tablas `mp_*` | `wallet` excluye `is_bot` en la clasificación |

No hay salas privadas, códigos ni invitaciones. Datos de desarrollo: 135 asientos liquidados, 46 manos, 37 mesas cerradas
y **3 abiertas**; 83 sesiones contra bots; 0 reservas abiertas; 0 usuarios marcados como bot.

### Plan de retirada de Multijugador
1. Requisito: R-05 resuelto.
2. Impedir sentarse (juego deshabilitado en registro y catálogo) y dejar que el servidor levante y liquide a quien esté.
3. Comprobar 0 asientos ocupados y 0 reservas; cerrar las mesas vacías **por el servicio**, nunca con SQL a mano.
4. Apagar reloj y emisor; quitar `/ws`, `mesas.py`, hub y rutas del proxy.
5. Quitar pantallas y enlaces.
6. Conservar tablas, disparadores, migraciones, versiones publicadas, auditoría y un módulo **de solo verificación** con
   `check_seat`.
7. Verificar: rutas en 404, ningún proceso de mesas, `verify-rounds` recalculando los 135 asientos.

### Plan de retirada de Bots
1. Requisito: el Póker contra la casa ya funciona, o el Póker se apaga temporalmente.
2. Comprobar que no queden sesiones abiertas; deshabilitar `holdem_nl_bots` (1.0.0 y 1.1.0).
3. Quitar bots, tendencias, perfiles, interfaz, simulación de perfiles y sus rutas.
4. Conservar `check_session` y lo necesario para verificar sesiones, las tablas `poker_*`, y las columnas y cuentas de
   bots: **no se borran** porque la gramática del ledger y la clasificación las usan.
5. Verificar que ninguna ruta crea ni mueve un bot y que las 83 sesiones siguen verificándose.

---

## G. Juegos que se retiran

Datos de desarrollo: Slots 113 rondas, Plinko 232, Mines 255 (600 en total), todas liquidadas.

| | Slots | Plinko | Mines |
|---|---|---|---|
| Backend | `games/slots/` | `games/plinko/` | `games/mines/` y rutas en `arcade.py` |
| Frontend | `juegos/slots`, `components/slots/*`, `lib/slots.ts`, CSS H9 | `juegos/plinko`, `components/plinko/*`, `lib/sprites.ts` (solo lo usa Plinko), CSS | `juegos/mines`, `components/mines/*`, CSS |
| Compartido que **no** se toca | Motor genérico `/games` | Motor genérico; `arcade/shared.tsx` lo usa Crash | `arcade.py` y `arcade/shared.tsx` los usa Crash; las rondas interactivas las usa Blackjack |
| Herramientas | `slots_*`, `verify_slots`, `slots_enumerate.mjs` | `verify_plinko`, parte de `arcade_report` | `verify_mines`, parte de `arcade_report` |
| Pruebas | `test_slots`, `test_slots_api`, `h9.spec` y fixtures | `test_plinko_api`, parte de `test_arcade_math`, `h10`, `h10b` | `test_mines_api`, parte de `test_arcade_math`, `h10`, `h10b` |
| Base | Sin tablas propias | Sin tablas propias | Sin tablas propias; acciones `PICK:`, `ABANDON` en la restricción de la migración 0010 (se conserva) |

Referencias cruzadas que hay que editar: navegación en `SiteHeader.tsx` (dos menús), portada, `builtin.py`, `tools/sim`,
y las pruebas generales que listan el catálogo (`test_games_api`, `test_game_contract`, `test_dice_game`,
`test_dice_api`, `test_blackjack_api`).

### Plan de eliminación (el mismo para los tres, de uno en uno)

| Paso | Acción | Reversible |
|---|---|---|
| 0 | Respaldo y restauración verificada; huella contable | — |
| 1 | Hacer que `verify-rounds` **falle o avise** cuando no pueda recalcular una ronda (R-05) | Sí |
| 2 | Deshabilitar: estado `DISABLED` en el registro (patrón ya usado con `bj6_s17`) **y** `enabled=false` en el catálogo; probar que no admite apuestas | Sí |
| 3 | Terminar partidas abiertas de Mines con su regla de abandono; exigir 0 reservas | — |
| 4 | Quitar páginas, enlaces, componentes, CSS y rutas propias | Sí (Git) |
| 5 | Mover reglas y tablas de pago a un paquete **histórico** que solo verifica | Sí |
| 6 | Reorganizar pruebas: las de juego se sustituyen por pruebas de «no se puede apostar» y de verificación histórica | Sí |
| 7 | Regresión de los seis juegos, ledger, rondas, auditoría y comparación de huellas | — |

Las pruebas no se borran sin una que cubra lo que quede vivo. No se tocan rondas, asientos, auditoría, semillas,
migraciones ni especificaciones publicadas.

---

## H. Administración

| Función | Estado |
|---|---|
| Listar y buscar usuarios, con paginación | Existe |
| Revocar sesiones de un usuario | Existe, con MFA reciente |
| Ajustes y reversiones con doble aprobación | Existe y probado (ver R-02) |
| Ver billetera y últimos 25 movimientos de un usuario | Existe |
| Verificar auditoría | Existe; recorre las 6 340 cadenas en una sola petición |
| Panel general e indicadores | **No existe** |
| Suspender o bloquear cuentas | **No existe** (el estado está en la base, ninguna ruta lo cambia) |
| Roles y permisos | **No existe**; los administradores se crean por línea de comandos |
| Activar o desactivar juegos | **No existe** en la API |
| Reportes, estadísticas globales, exportaciones | **No existe** |
| Incidencias, monitoreo, rondas atascadas | **No existe**; se usa `recover-rounds` a mano |
| Explorar la auditoría | **No existe** |
| Apuestas deportivas | **No existe** |

Reconstruir sobre la base actual: panel de solo lectura (usuarios, emisión, saldo de la casa, rondas, reservas abiertas,
salud); suspensión con motivo y auditoría; apagado de juegos; explorador y exportación de auditoría con control de datos
personales; administradores creados fuera del rol de la aplicación; resultados deportivos manuales con doble aprobación.

---

## I. Preparación para la nube

### Observabilidad actual
Hay `health` y `ready`, logs JSON con identificador de petición y comandos de verificación y recuperación. **No hay**
métricas, trazas, alertas, retención central de logs (3 archivos de 10 MB por contenedor), panel de errores ni tareas
programadas: purga, puntos de control, respaldos y recuperación son manuales.

### Brechas

| Tema | Hoy | Falta |
|---|---|---|
| Perfil de producción | No existe | Compose o plantilla propios, sin Mailpit ni herramientas |
| Dominio, DNS, TLS | `localhost` fijo en Caddyfile y redirección; CA interna | Certificados públicos y configuración por entorno. **Cambiar de dominio invalida las llaves WebAuthn** |
| Proxy de confianza | Cualquier red privada | Rango exacto del balanceador (R-10) |
| Canal «LAN» | Sin cabecera se asume local | Denegar por defecto (R-10) |
| Secretos | Archivos locales | Gestor de secretos, rotación y versiones de clave (R-11) |
| PostgreSQL | Contenedor único, sin TLS ni PITR | TLS, respaldos continuos y cifrados fuera del equipo, restauración ensayada, plan de conexiones y roles en un servicio gestionado (los scripts actuales usan superusuario local) |
| Migraciones | Manuales | Paso de despliegue con respaldo previo y plan de reversa (varias no se revierten con datos) |
| Redis | Sin persistencia | Decidir TLS, política de memoria y qué ocurre al reiniciar (se pierden los límites) |
| Correo | SMTP sin TLS ni autenticación | Proveedor real y su código |
| Escalado | Un proceso | Con multijugador retirado desaparece el estado en memoria de las mesas; antes de usar varias réplicas hay que revisar el grupo de conexiones (16 por réplica de 50) |
| Imágenes | Se construyen en el equipo, etiqueta `h0` | Registro, versionado por commit, SBOM y reversa |
| CI | Archivo inservible y sin remoto | Decisión tuya; no se crea remoto sin permiso |
| Operación | — | Monitoreo, alertas, guía de incidentes, actualizaciones |
| Datos personales | Correos y direcciones IP | Aviso, retención, borrado |

### Opciones (sin contratar ni elegir)

| Opción | A favor | En contra |
|---|---|---|
| A. Una máquina virtual con Docker Compose | Reutiliza casi todo; la más sencilla y barata de entender | Punto único de falla; tú parchas el sistema y operas PostgreSQL |
| B. Máquina virtual y PostgreSQL gestionado | Respaldos y PITR resueltos | Más costo; adaptar roles y migraciones |
| C. Contenedores y base gestionados | Menos servidores que cuidar | Más piezas, redes y costo; mayor adaptación |

Los límites de memoria configurados suman unos 1.6 GB, así que habría que prever al menos 2–4 GB (**estimación, sin
prueba de carga**). **No verifiqué precios de nube en esta auditoría** y no doy cifras. No se debe suponer que habrá un
plan gratuito suficiente. Costos a cotizar: cómputo, base de datos, almacenamiento de respaldos, tráfico, dominio,
correo, monitoreo y datos deportivos. Recomendación provisional: B, o A si la demostración académica es temporal.

---

## J. Apuestas deportivas

No se implementó nada ni se creó ninguna cuenta.

### Proveedores

| Proveedor | Lo comprobado | Límite o riesgo | Fuente |
|---|---|---|---|
| **The Odds API** | Gratis 500 créditos/mes; 30 USD 20 000; 59 USD 100 000. Costo de cuotas = regiones × mercados. Eventos sin costo. Marcadores de ligas seleccionadas, hasta 3 días atrás. Términos (31-ago-2026): permiten almacenar, mostrar y derivar valores; prohíben revender; sin garantía de exactitud | La guía **no documenta** aplazados, cancelados ni abandonados; solo `completed`. La cobertura de marcadores es parcial. El histórico no está en el plan gratis | Leído hoy en sus páginas oficiales. Liga MX con marcadores aparece en un resumen de búsqueda de su página de cobertura: **confirmar** |
| API-Football | Terceros y resúmenes indican plan gratis de 100 peticiones/día con cuotas previas | Solo fútbol. **Sus páginas rechazaron la lectura (403):** planes, temporadas del plan gratis, términos y estados sin verificar | Resumen de búsqueda |
| football-data.org | Terceros: gratis con 12 competiciones y marcadores con retraso; cuotas de pago | Precios y términos sin verificar | Resumen de búsqueda |
| TheSportsDB | API gratuita; marcadores en vivo de pago | Datos colaborativos sin garantía; sin cuotas confirmadas | Resumen de búsqueda |
| Sportradar | Prueba: 30 días, 1 000 peticiones, 1 por segundo, solo evaluación no comercial | La prueba no sostiene una demostración prolongada; producción por cotización | Resumen de búsqueda de su documentación |
| SportsDataIO | La prueba gratuita entrega datos **alterados** | La prueba **no cumple** tu requisito de eventos reales | Resumen de búsqueda |

Enlaces: [The Odds API](https://the-odds-api.com/) · [guía v4](https://the-odds-api.com/liveapi/guides/v4/) ·
[términos](https://the-odds-api.com/terms-and-conditions.html) ·
[cobertura](https://the-odds-api.com/sports-odds-data/sports-apis.html) ·
[API-Football](https://www.api-football.com/pricing) ·
[football-data.org](https://docs.football-data.org/general/v4/policies.html) ·
[TheSportsDB](https://www.thesportsdb.com/documentation) ·
[Sportradar](https://developer.sportradar.com/getting-started/docs/your-account) ·
[SportsDataIO](https://sportsdata.io/free-trial?sport=nba)

**Viabilidad:** viable como alcance pequeño con The Odds API como primer candidato a evaluar, **no seleccionado**.
Queda bloqueado hasta que tú elijas proveedor, crees la cuenta, aceptes sus términos y entregues la clave, y hasta
resolver cómo se detectan los partidos aplazados o cancelados.

### Alcance inicial propuesto
* Solo prepartido, sin apuestas en vivo ni combinadas.
* Una a tres **ligas** de fútbol con marcadores confirmados. Se evitan copas con prórroga o penales hasta comprobar qué
  marcador entrega la fuente.
* Mercado 1X2 (local, empate, visitante). Totales de goles después. Hándicaps, jugadores y córneres: no.
* Sin eventos disponibles, la pantalla lo dice. Nada de datos de ejemplo en el producto.

Presupuesto orientativo con el plan gratis, por liga: cuotas cada 3 h (1 región, 1 mercado) ≈ 240 créditos/mes más 2
consultas diarias de marcadores (2 créditos cada una según el resumen de la guía) ≈ 120. Alcanza para **una** liga, con
cuotas de hasta 3 horas de antigüedad.

### Arquitectura propuesta
`Proveedor → adaptador (único con la clave) → validación → normalización → tablas propias → API de boletos → billetera`

| Pieza | Responsabilidad |
|---|---|
| Adaptador | Llamadas salientes desde un proceso separado, con presupuesto de créditos, reintentos y límites. **Sin acceso a billetera ni ledger** |
| Validación | Esquema estricto, fechas, identificadores únicos, respuesta cruda guardada con huella |
| Datos | `events`, `markets`, `odds_snapshots` inmutables, `results`, `bet_slips`, historial de estados |
| Estados | programado → cerrado → en curso → finalizado → liquidado; aplazado / cancelado → anulado; en disputa |
| Boleto | El servidor fija cuota (copia de una captura vigente), cierra antes del inicio con **su** reloj y rechaza cuotas viejas o cambiadas |
| Liquidación | Solo con resultado completo y estable; idempotente; auditada. Dudas → revisión manual con doble aprobación. Anular = reembolso |
| Seguridad | Clave solo en el servidor; salida de red limitada al proveedor; datos externos tratados como no confiables |

**No encaja directamente en el motor actual:** `recover-rounds` reembolsa rondas reservadas que pasan del plazo,
`verify-rounds` las marcaría como vencidas, y un boleto puede estar abierto días. Hace falta una entidad propia que use
la billetera (`build_reserve`/`build_settle`) con **su propio vínculo exigido por la base**, diseñado junto con R-01.
Además, un boleto abierto bloquea la recarga de recuperación, que exige no tener reservas: es una consecuencia que debes
aprobar. La red del backend hoy no tiene salida a Internet.

### Validación necesaria
Evento real contrastado con una segunda fuente; próximo; vencido; en curso; finalizado; suspendido; aplazado;
cancelado; cambio de horario; cuota vieja; mercado cerrado; resultado erróneo, incompleto o corregido; proveedor caído,
lento o con datos mal formados; evento y respuesta duplicados; actualizaciones concurrentes; boleto en el límite de
cierre; liquidación y anulación repetidas; caída a media liquidación; clave ausente en el navegador; agotamiento de
créditos. Las pruebas pueden usar respuestas grabadas **rotuladas como prueba** y aisladas del producto.

---

## K. Pruebas

### Inventario
| Suite | Cantidad | Naturaleza |
|---|---:|---|
| Unitarias backend | 314 funciones | Deterministas, algunas estadísticas con semilla fija |
| Integración backend | 573 funciones | **PostgreSQL, Redis y Mailpit reales**; API en proceso (sin Caddy ni red) |
| Casos totales con parámetros | 1 951 | |
| Navegador (Playwright) | 11 archivos, 136 casos | Chromium a través de Caddy |
| Infraestructura (`verify-h0`) | 105 comprobaciones | No ejecutada hoy |
| Simulaciones | 9 juegos | Evidencia previa |
| Frontend unitarias / cobertura de código / carga | **No existen** | |

### Ejecuciones de hoy

| Comando | Resultado | Evidencia |
|---|---|---|
| `test-backend.ps1` en volumen nuevo, intento 1 | **No llegó a las pruebas** (no espera a PostgreSQL) | `pytest-intento1-volumen-nuevo.txt` |
| `test-backend.ps1`, intento 2 (18:03–18:26 UTC) | **1 949 pasan, 2 fallan** | `pytest-completo-aislado.txt` |
| Cada prueba fallida, sola, 5 veces | **10 de 10 pasan** | `repeticiones-fallos.txt` |
| `check-backend.ps1` | ruff, formato, mypy, import-linter, bandit y pip-audit pasan | `check-backend-resumen.txt` |
| `scan-security.ps1` | Trivy 0 HIGH/CRITICAL; pip-audit y npm audit sin vulnerabilidades; Semgrep 265 reglas, 223 archivos, 0; gitleaks sin secretos | `scan-resumen.txt` |
| `verify-ledger`, `verify-rounds`, `verify-audit` sobre la copia sin modificar | OK | `verificaciones-sobre-copia.txt` |
| E2E completo en el entorno aislado | **133 pasan, 3 fallan** (19:21–20:02 UTC, base aislada recién creada) | `e2e-aislado.txt` |

### Las tres fallas de navegador
Una primera corrida se interrumpió a petición tuya y no cuenta. Resultados de la repetición sin cambiar nada: `e2e-repeticiones.txt`.

| Prueba | Corrida completa y 3 repeticiones | Causa |
|---|---|---|
| `h10.spec.ts` · ronda completa de Crash | falla, falla, pasa, pasa | **Carrera de la prueba:** usa la respuesta final capturada sin esperar a que llegue (la línea 386 tiene alternativa; la 404 no) |
| `h10b.spec.ts` · auto-cobro | falla, falla, falla, pasa | **Carrera de la prueba:** `landing` es la animación hacia `holding`; el número llega a 2.00 antes de que termine. La pantalla seguía en «CONFIRMANDO». Es el caso con respuestas interceptadas; no se observó un cobro adelantado |
| `h1.spec.ts` · panel de administración | falla en la corrida completa y en 1 repetición | **Defecto de la prueba que ocultaba un falso positivo** (R-24): tras recargar, el panel muestra solo la primera página y la prueba busca «Revocar sesiones de e2e_v…». En tu base pulsaba el botón de un usuario sobrante: hay 3 cuentas `e2e_v` del 24-nov en esa página. En una base limpia no existe. Los pasos posteriores de esa prueba no se ejecutaron |

La revocación de sesiones por un administrador sí está probada en el backend (`test_authorization.py`). Lo que **nunca
estuvo probado en navegador** es revocar a la persona elegida; y el resultado «E2E de H1 en verde» de fases anteriores
no lo demuestra.

### Las dos pruebas intermitentes
* `test_muchos_monederos_en_paralelo_sin_esperas_cruzadas`: pide hasta 60 conexiones y PostgreSQL admite 50.
  **Corrección al informe de H12:** allí atribuí el fallo a compartir conexiones con el casino encendido. Hoy falló sin
  ningún backend encendido, así que esa explicación estaba incompleta y detenerlo no lo evita.
* `test_varias_personas_contra_bots_a_la_vez_y_cobro_unico`: respuesta `service_busy` con 6 personas a la vez bajo la
  carga de la batería (contenedor de pruebas con 1 CPU). En H12 había pasado. Puede ser un límite real de capacidad.

### Qué pueden dar por bueno sin serlo, o al revés
| Caso | Efecto |
|---|---|
| `conftest` instala un aprobador automático en la base de pruebas | Muchas pruebas del ledger no ejercen la doble aprobación; hay pruebas específicas que lo desactivan |
| `verify-rounds` sin el código del juego | Falso positivo (R-05) |
| `verify-audit` sin puntos de control | «Puntos de control: OK» vacío (R-03) |
| 8 archivos E2E interceptan respuestas | Esos casos prueban la interfaz, no el servidor |
| E2E con `ignoreHTTPSErrors`, 1 trabajador, 0 reintentos | No prueban TLS ni concurrencia entre navegadores |
| Rondas vencidas que dejan los E2E | `verify-rounds` falla hasta ejecutar `recover-rounds` (visto en H12) |
| Límite de intentos desactivado en algunas pruebas | Esos casos no lo cubren; tiene pruebas propias |
| Pruebas con azar real (Crash en vivo) | Carreras ocasionales |

No encontré pruebas marcadas para saltarse ni fallos esperados. No se eliminó ni modificó ninguna prueba.

### Faltan
PoC económicas como pruebas permanentes; escalada de privilegios desde `vc_app`; ventaja exacta de Blackjack; Crash bajo
carga y con latencia; carga general; fuzzing de API; verificación histórica sin el código activo; arranque desde cero;
restauración automatizada; llave física, teléfono y otros navegadores (fuera de esta etapa); todo lo deportivo.

---

## L y M. Matriz y registro de riesgos

Son los anexos [31-matriz-cumplimiento.md](31-matriz-cumplimiento.md) y [31-registro-riesgos.md](31-registro-riesgos.md).

---

## N. Nuevo roadmap

Complejidad: S (pequeña), M, L, XL. **No se ha iniciado ninguna fase.** R0 es solo de decisiones tuyas.

| Fase | Objetivo y alcance | Módulos | Depende de | Reutiliza / reconstruye | Compl. | Prioridad |
|---|---|---|---|---|---|---|
| **R0 Decisiones** | Variante de póker; aprobar los cambios en la base que exige R-01/R-02 (tocan controles económicos, no reglas); modelo de despliegue y proveedor deportivo (pueden esperar) | Documentos | — | — | S | P0 |
| **R1 Integridad económica** | R-01, R-02, R-03: vínculo obligatorio reserva–juego, tope de pago por juego, sacar la gestión de administradores de `vc_app`, puntos de control firmados y anclados fuera de la base | Migraciones, motor, auditoría, CLI | R0 | Reutiliza; migraciones nuevas | L | P0 |
| **R2 Base de pruebas fiable** | R-06, R-07: arranque desde cero, pruebas estables sin bajar criterios, las PoC como pruebas, cobertura medida | Pruebas, scripts | — (puede ir con R1) | Reutiliza | M | P0 |
| **R3 Verificación histórica** | R-05: verificador que avisa; paquete histórico congelado | `game_engine`, juegos | R2 | Reutiliza | M | P1 |
| **R4 Póker contra la casa** | Nuevo juego con matemática exacta; bots siguen hasta que funcione | Juegos, frontend | R0, R1 | Evaluador, cartas, motor / **reconstruye** | L | P1 |
| **R5a Retirar Slots** | Plan G | Ver G | R3 | Retira | S | P1 |
| **R5b Retirar Plinko** | Plan G | Ver G | R3 | Retira | S | P1 |
| **R5c Retirar Mines** | Plan G, separando Crash | `arcade` | R3 | Retira y separa | M | P1 |
| **R5d Retirar Multijugador** | Plan F | Ver F | R3 | Retira | M | P1 |
| **R5e Retirar Bots** | Plan F | Ver F | R4, R3 | Retira | M | P1 |
| **R6 Validar los seis juegos** | Ventaja exacta de Blackjack, Crash bajo carga y latencia, matriz por juego | Juegos | R4, R5 | Reutiliza | M | P1 |
| **R7 Administración y observabilidad** | Panel, suspensión, apagado de juegos, auditoría explorable, métricas, alertas, tareas programadas | Admin, ops | R1 | Panel **reconstruido** sobre APIs nuevas | L | P2 |
| **R8 Deportes: validación del proveedor** | Cuenta (la creas tú), prueba de datos reales, aplazados y cancelados, términos, presupuesto | Documentos y prototipo aislado | R0 · **depende del proveedor** | Nuevo | M | P2 |
| **R9 Deportes: módulo** | Diseño de J, sin dinero real | Nuevo | R1, R7, R8 · **proveedor** | Billetera y auditoría / nuevo | XL | P2 |
| **R10 Preparación para la nube** | Brechas de I, perfil de producción, ensayo local de despliegue y reversa | Ops, configuración | R1, R5, R7 · **nube** (solo diseño) | Reutiliza / perfil nuevo | L | P2 |
| **R11 Integración y UX** | Navegación con seis juegos y deportes; tu revisión visual | Frontend | R5, R9 | Reutiliza | M | P3 |
| **R12 Auditoría final y demostración académica** | Repetir esta auditoría; guion y datos de demostración rotulados | Todo | R1–R11 | — | M | P3 |
| **R13 Despliegue** | Solo con tu autorización | Infraestructura | R12 · **nube** | — | L | Autorizar |
| **R14 Rebranding** | Final | Interfaz y textos | R12 | — | M | Autorizar |
| **R15 LAN y teléfonos** | Final | Red | R12 | — | S | Autorizar |

Si deportes se retrasa por el proveedor, R10–R12 pueden avanzar sin R9.

---

## O. Criterios de aceptación

Todas las fases exigen además: batería completa verde **dos veces seguidas** sin reintentar pruebas sueltas, E2E de lo
que quede activo, verificadores en OK, respaldo restaurado y regla económica sin cambios no aprobados.

| Fase | Criterios verificables |
|---|---|
| R0 | Decisiones escritas y fechadas por ti |
| R1 | PoC 1 y 2 **fallan** con error de la base; `vc_app` no puede crear roles de administrador ni permisos; cada liquidación está ligada a una entidad válida y respeta el tope de su juego; existe un punto de control firmado, programado y copiado fuera de la base; alterar una copia lo hace fallar |
| R2 | Desde un volumen vacío, un solo comando termina en verde; 10 corridas consecutivas sin fallos; ningún criterio rebajado |
| R3 | Sin el código de un juego, `verify-rounds` lo informa; con el paquete histórico recalcula las 600 rondas retiradas, los 135 asientos y las 83 sesiones |
| R4 | Reglas y tabla de pagos aprobadas; RTP exacto con verificador independiente; sin bots; reserva, liquidación, recuperación e idempotencia probadas |
| R5a–e | La ruta y la API responden 404; no se puede apostar por ningún camino; sin enlaces, procesos ni WebSocket sobrantes; huella del ledger igual a la anterior; historial visible y verificable; los seis juegos en verde |
| R6 | Cada juego con reglas, matemática exacta cuando sea posible, verificador independiente y fila VALIDADA en la matriz; Crash: ningún cobro a tiempo perdido en una prueba de carga definida |
| R7 | Cada función con permiso, MFA reciente si es sensible y auditoría; una alerta de prueba se dispara |
| R8 | Una semana de datos reales contrastados con otra fuente; casos aplazado y cancelado resueltos; consumo dentro del presupuesto; términos aceptados por ti |
| R9 | Lista de validación de J completa; ningún dato inventado; adaptador sin acceso a la billetera; clave nunca en el navegador |
| R10 | Despliegue y reversa ensayados en local; restauración desde respaldo cifrado externo; sin Mailpit ni secretos de desarrollo; R-10 a R-14 cerrados |
| R11 | Seis juegos y deportes usables en 10 anchos; aprobado por ti |
| R12 | Sin hallazgos altos o críticos abiertos; matriz actualizada |

---

## P. Limitaciones

* Sin prueba de penetración, fuzzing, carga ni denegación de servicio.
* No se revisó línea por línea: frontend, WebAuthn, `rules.py` y evaluador de póker, servicio multijugador, ni el
  código de Slots, Plinko y Mines. Para esos puntos me apoyo en pruebas y evidencia previa.
* Las simulaciones no se repitieron; `verify-h0` y la restauración con los scripts del proyecto no se ejecutaron (sí se
  restauró una copia). El mapeo ASVS de H1 no se actualizó ni se auditó.
* PoC mediante funciones del backend como `vc_app`; no demuestran cómo se obtendría ese acceso.
* Pruebas en el entorno aislado: base vacía, distinta en volumen de la de desarrollo.
* La corrida de navegador usó una base aislada y limpia; no se ejecutó contra la base de desarrollo.
* Revisión visual humana, llave física, teléfono, LAN y otros navegadores: fuera de alcance.
* Precios de nube sin verificar. Datos de proveedores: solo The Odds API se leyó en la fuente; API-Football rechazó la
  lectura; el resto viene de resúmenes de búsqueda y debe confirmarse.
* No se evaluó la legalidad de ofrecer apuestas simuladas sobre eventos reales ni las condiciones de tu institución.

## Confirmaciones

| Confirmación | Cómo se comprobó |
|---|---|
| No se modificó código funcional, pruebas ni scripts | `git status`: solo hay archivos nuevos en `docs/`; commit sin cambios (`76c4b4a`) |
| No se alteraron la base de desarrollo ni el ledger | Huella de las 33 tablas idéntica antes, en la pausa y al final (`huella-base-antes.txt`, `huella-base-despues.txt`) |
| No se alteraron reglas, pagos ni resultados | Sin cambios en el código ni en la base |
| No se eliminaron juegos, datos ni pruebas | Igual que arriba. Solo se borró el entorno temporal `vcaudit` que creó la auditoría |
| No se implementaron apuestas deportivas | Solo investigación documental |
| Sin nube, LAN ni publicación | Puertos solo en `127.0.0.1`; sin remoto; no se subió código ni se crearon cuentas. Salidas a Internet: búsquedas y lectura de páginas públicas sin datos del proyecto, y descarga de bases de vulnerabilidades por los escáneres |
| No se inició ninguna fase de remediación | Ni H13, H14, rebranding o pruebas físicas |

Cambios en el equipo propios de la auditoría: se arrancó Docker Desktop y, al hacerlo, se reiniciaron solos el backend y
el frontend del casino (se detuvieron antes de levantar su base); se reconstruyeron las imágenes locales del casino y de
pruebas al ejecutar los scripts. No se hizo commit.
