# H11 — Multijugador real: Texas Hold'em entre personas

Fecha: 2026-11-25. Decisión de arquitectura: `docs/adr/ADR-0010-mesas-multijugador.md`. Evidencia: `docs/evidencia/h11/`. **H12 no se ha iniciado.**

## 1. Veredicto

**H11 construida y probada en local; APROBADA en las pruebas automáticas, con dos puntos que necesitan tu confirmación y tu revisión visual pendiente.**

| Por confirmar | Qué se hizo |
|---|---|
| Momento de la reserva | Se reserva la **compra completa al sentarse** y se liquida **una vez al levantarse**. No hay una reserva por mano: el ledger admite un asiento contable por transacción y no se podía modificar. |
| D-06 | La baraja de cada mano queda comprometida y registrada, y se revela **al cerrar la mesa**, no tras cada mano (para no enseñar cartas retiradas con la partida en curso). D-06 dice «revelado al cerrar la mano». El texto de D-06 no se modificó; es la interpretación aplicada. |

## 2. Qué hay

- **Vestíbulo** (`/juegos/poker/mesas`, pestaña «Multijugador» en Póker): mesas por nivel (10/20, 25/50, 50/100), asientos con alias, ocupados y libres, ciegas, compra mínima y máxima, estado y motivo si no se puede entrar. Se actualiza en tiempo real. Muestra el estado de la conexión.
- **Sentarse:** eligiendo mesa y asiento, o «Asignarme una mesa» (el servidor elige la que tenga más gente y sitio). Un solo asiento por jugador.
- **Mesas:** las abre y cierra el servidor. En cada nivel hay siempre una con sitio, hasta 4. Una mesa jugada que se vacía se cierra. De 2 a 6 personas, sin bots.
- **Sin** salas privadas, creación manual, códigos ni invitaciones.

### Estados

| En la base | Lo que se ve |
|---|---|
| `open`, menos de 2 listos | Esperando jugadores |
| `open`, cuenta atrás | Por empezar / Entre manos |
| `open`, mano abierta | Mano en curso |
| Cierre de mano | «Resolviendo» ocurre dentro de una sola transacción: no es un estado visible |
| Mano cerrada | Resultado visible al menos 8 s antes de la siguiente |
| `recovery` | En recuperación |
| `closed` | No se lista; no admite cambios |

### Turnos y partida

- La mano empieza sola: cuenta atrás de 5 s con al menos dos jugadores conectados y con fichas. El botón avanza al siguiente asiento participante. Quien llega con la mano en curso entra en la siguiente.
- Reglas, botes laterales, empates y fichas sueltas: **los de `rules.Hand` y su evaluador, sin cambios**.
- 30 s por decisión. Cada jugada lleva número de mano y de paso: repetirla no la aplica dos veces y una jugada vieja se rechaza. La mesa se bloquea en PostgreSQL mientras se decide.
- Sin recompras. Para volver a la misma mesa hay que esperar 60 s.

## 3. Desconexiones, reconexión y salida

| Situación | Política (la decide el servidor) |
|---|---|
| Turno vencido | Pasar si es legal; si no, retirarse |
| Dos turnos vencidos seguidos | Se levanta al jugador |
| 20 s sin señales, o se cierra la última conexión | «Desconectado»: no recibe manos nuevas; la mano en curso sigue con el mismo reloj |
| 120 s sin señales | Se le levanta y se le abona su pila |
| Reconexión | Con su sesión: mismo asiento, cartas y fichas. No se crea otra partida |
| Levantarse con mano en curso | Se retira cuando le toque (si está all-in, juega hasta el final) y cobra al terminar. Lo apostado no vuelve |
| Sesión cerrada o cuenta suspendida | La API responde 401 y el canal se corta |
| Reinicio del servidor | Se renuevan los plazos y la presencia |
| Mano irreconstruible | Se anula (las pilas solo cambian al cerrar una mano), la mesa se cierra y cada asiento cobra la pila que tenía |
| Mesa abandonada con el reloj parado | `recover-rounds` levanta y liquida; nunca reembolsa |

## 4. Economía

- Sin billetera, ledger ni liquidación paralelos; no se escribe ningún saldo directamente. Se usan `build_reserve` y `build_settle`.
- La base exige: suma de fichas de la mesa = suma de compras; un asiento solo se cierra con su ronda liquidada por sus fichas; una ronda de mesa no se reembolsa; una mano solo se cierra si conserva las fichas. No hay comisión.
- La billetera muestra como **reservada la compra**, no las fichas actuales.
- Billetera, ledger, autenticación, auditoría, reglas, evaluador y póker contra bots: **sin cambios en su código**.

## 5. Tiempo real, autenticación y privacidad

- `/ws` es de solo lectura para el juego. Acepta tres mensajes: mirar el vestíbulo, mirar mi mesa y «sigo aquí». Cualquier otro cierra la conexión.
- Antes de aceptar: Origin exacto y sesión completa. La sesión se revalida cada 5 s. Límites: 512 bytes por mensaje (4 KB en el servidor), 30 mensajes cada 10 s, 40 conexiones nuevas por minuto, 3 por cuenta (la más antigua cede) y 200 en total.
- Las jugadas van por HTTP con sesión, CSRF, Origin y límite de frecuencia.
- Cada vista se construye para un jugador; su asiento en la mano se identifica por esa estancia, no por la posición. Quien ocupa un asiento libre no recibe la mano anterior.
- Lo guardado de una mano y la auditoría no contienen cartas. Las semillas se guardan cifradas y el rol de solo lectura no puede leer esa tabla.
- Una mesa ajena responde igual que una inexistente.

## 6. Auditoría

Flujo `mp:{mesa}`, además de los de la ronda y la billetera: mesa abierta y cerrada, asiento, petición de salida, inicio de mano con compromiso y participantes, cada jugada (fichas, calle, si fue automática y por qué), cierre de mano, desconexión, reconexión, liquidación y recuperación. Los fallos del reloj y de liquidación van al registro del servidor, sin cartas.

## 7. Pruebas y resultados

| Prueba | Resultado |
|---|---|
| Backend completo | **1908 pasan** (1873 anteriores y 35 nuevas) |
| De ellas, multijugador | 25 de API, base, concurrencia y recuperación; 10 del canal con un servidor uvicorn y clientes WebSocket reales |
| Navegador, corrida completa | **131 de 132**; falló una prueba antigua de H1 (abajo) |
| Navegador, repetición de H1 y H11 sobre la versión final | **23 de 23** |
| ruff, formato, mypy, import-linter, bandit, pip-audit | pasan |
| Trivy, auditoría de dependencias, Semgrep (0 avisos), Gitleaks | sin hallazgos HIGH/CRITICAL, vulnerabilidades ni secretos |
| Infraestructura | 105 comprobaciones pasan |
| Ledger, rondas, auditoría (5,570 cadenas) | correctos (ver nota) |
| Integridad SQL anterior y 14 comprobaciones de mesas | correctas; 41 manos en 33 mesas cerradas en desarrollo |
| Respaldo y restauración | verificados |

La suite completa de 132 no se repitió de una sola vez después de los dos últimos cambios (la forma de escribir una consulta SQL y la espera de la prueba de H1); sobre la versión final se repitieron las 35 multijugador, la calidad, los escaneos y las 23 de H1 y H11.

**Nota sobre las rondas:** tras las pruebas quedaron 12 partidas por pasos de otros juegos abiertas más allá del plazo; `recover-rounds` las completó (0 reembolsos, 0 fallos) y la verificación quedó correcta.

En el navegador (cuentas distintas en contextos separados, servidor real, sin respuestas simuladas): vestíbulo en tiempo real, 2, 3 y 6 jugadores, subir, igualar, retirarse, all-in, showdown, triple clic (una solicitud), jugada fuera de turno rechazada, cartas ajenas ausentes de la página y de todo lo recibido por la red, liquidación con suma neta cero, desconexión, reconexión, corte de red, sesión revocada y los anchos 320, 360, 375, 390, 414, 430, 768, 1024, 1280 y 1440.

### Rendimiento local

18 conexiones, 3 mesas llenas, 72 jugadas por corrida; medido dentro de las pruebas contra uvicorn directo (**sin Caddy**), en la misma máquina:

| Medida | Tres corridas |
|---|---|
| Todos sincronizados, mediana | 99–128 ms (dos corridas conservadas) |
| Todos sincronizados, percentil 95 | 130, 190 y 193 ms |
| Máximo | 225 ms o menos |
| Mensaje medio / mayor | 3.9 KB / 5.1 KB |
| Limpieza | no quedan conexiones registradas al cerrar |

En reposo, con el reloj activo: backend 7 % de un núcleo y 164 de 384 MB; PostgreSQL 3 % y 211 de 512 MB; 8 conexiones de la aplicación. **No** se midió consumo bajo carga ni número de redibujados en el navegador. El servidor solo envía una mesa cuando cambia su versión y el cliente descarta versiones viejas.

## 8. Problemas encontrados y correcciones

| Problema | Corrección |
|---|---|
| Un parámetro de ruta compartido hacía fallar el historial y la prueba de manos | Un parámetro por nombre |
| Al pasar de 3 conexiones por cuenta no se cerraba la más antigua | El registro conserva el orden |
| Un salto al inicio anulaba el encuadre de la mesa al sentarse | Eliminado |
| La barra tapaba tus cartas o fichas en teléfono, tablet y escritorio bajo | Mesa compacta por tamaño |
| El resultado quedaba bajo la barra | Se muestra en el centro de la mesa |
| A 320 px la barra desbordaba y un texto se cortaba | Corregidos |
| El vestíbulo dejaba dos tercios vacíos en escritorio | Un nivel por columna |
| Calidad: formato, tipos y consultas armadas por partes | Corregidos |
| Listas fijas del catálogo en 5 archivos de pruebas | Se añadió `poker_mesas` |
| Dos expectativas erróneas en pruebas nuevas de navegador (bote en curso; lo reservado es la compra) | Corregidas las pruebas |
| H1 (panel de administración): con 3,459 usuarios de prueba acumulados, 200 pulsaciones de «Cargar más» ya no llegaban al más nuevo, y la verificación de auditoría (11 s) superaba la espera de 10 s | Tope y espera ampliados; las comprobaciones son las mismas. La auditoría se comprobó aparte: íntegra |

## 9. Cambios en fases cerradas

| Archivo | Cambio y motivo |
|---|---|
| `game_engine/engine.py` | No reembolsar asientos de mesa; actividad de la mesa al decidir si una ronda está abandonada; recuperación por liquidación |
| `game_engine/verify.py` | Verificación de asientos y manos; misma regla de actividad |
| `games/builtin.py`, `core/config.py`, `main.py` | Registro de la modalidad, tiempos y tareas del servidor |
| `backend/Dockerfile` | Límite de tamaño y latidos del WebSocket |
| `juegos/poker/page.tsx`, `app/page.tsx`, `globals.css` | Pestañas, botón de acceso y estilos nuevos |
| Pruebas | Limpieza de tablas nuevas, listas del catálogo, H1 y número de jugadores de prueba |

## 10. Riesgos y limitaciones

1. **Colusión y varias cuentas (el más importante).** Entre personas se pueden pasar créditos perdiendo a propósito (*chip dumping*). Alguien con varias cuentas podría reunir en una el saldo inicial y los bonos diarios y alterar la clasificación. **No hay detección.** Solo hay límite de registros por IP.
2. **Ciegas:** sin regla de «ciega pendiente»; levantarse o desconectarse permite evitarlas, atenuado por la espera de 60 s para volver.
3. Quien tenga el servidor y sus claves puede reconstruir las barajas. El compromiso prueba que la baraja no cambió, no que se eligiera al azar.
4. Al cerrarse la mesa, quien jugó una mano puede conocer también las cartas retiradas.
5. Los alias de quienes están sentados son visibles para cualquier jugador con sesión, aunque su perfil sea privado en la clasificación.
6. Una sola réplica del backend.
7. La verificación completa de auditoría crece con los datos (11 s con 5,570 cadenas).
8. Sin chat, sin recompras, sin espectadores; 30 s fijos por turno.
9. El reinicio del servidor se probó llamando al procedimiento de arranque, no reiniciando el contenedor a mitad de una mano.
10. Solo Chromium con tamaños emulados. Sin Safari, teléfonos físicos ni LAN. El modo LAN no se actualizó ni probó para `/ws`.

Estas pruebas no demuestran que el casino sea completamente seguro.

## 11. Operación local y recuperación

- Aplicar la migración: respaldo, `docker compose build backend`, `docker compose --profile tools run --rm migrate`, `docker compose up -d --build backend frontend`.
- El reloj de mesas arranca con el backend (`MP_RUNNER_ENABLED`, activo por defecto).
- Comprobar: `python -m app.cli verify-ledger`, `verify-rounds`, `verify-audit` y `docs/evidencia/h11/integridad-mesas.sql`.
- Recuperar asientos atascados: `python -m app.cli recover-rounds`.
- Verificar manos: descargar «prueba» de una mesa cerrada y ejecutar `python backend/tools/verify_mesas.py prueba.json`.

## 12. Criterios de aprobación

| # | Criterio | Estado |
|---|---|---|
| 1–9 | Mesas, asignación, incorporación, asientos, juego simultáneo, sincronización, autoridad del servidor, cartas privadas, reglas | APROBADO |
| 10 | Apuestas integradas con H2/H3 | APROBADO (reserva al sentarse; ver punto 1) |
| 11–16 | Ledger intacto, liquidaciones atómicas, idempotencia, sin turnos, apuestas ni liquidaciones duplicados | APROBADO |
| 17–18 | Desconexiones y reconexión | APROBADO |
| 19 | Recuperación | APROBADO (reinicio: ver riesgo 9) |
| 20–22 | Auditoría, seguridad, concurrencia | APROBADO |
| 23 | Experiencia visual consistente | APROBADO en el navegador de pruebas; **falta tu revisión** |
| 24 | Responsive | APROBADO con tamaños emulados |
| 25 | Las pruebas pasan | APROBADO (ver la aclaración del apartado 7) |
| 26–32 | Sin cambios en reglas económicas ni juegos cerrados, sin LAN, sin publicar, sin H12, sin salas privadas ni códigos | APROBADO |

## 13. Confirmaciones

- No se modificó el texto ni los valores de D-01 a D-20 (ver la interpretación de D-06).
- No se modificó el código de la billetera, el ledger, la autenticación ni las reglas, probabilidades o pagos de los juegos.
- LAN apagada: el casino solo escucha en `127.0.0.1`. El puerto 3000 abierto en esta PC es de otro proyecto y no se tocó.
- Sin publicación ni repositorio remoto. H12 no iniciada.
