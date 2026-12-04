# H10 · Plinko, Crash y Mines — especificación y resultados (25-nov-2026)

Tres juegos nuevos con créditos virtuales, sobre el motor de H3 y la billetera de H2. Decisiones técnicas: [ADR-0009](adr/ADR-0009-plinko-mines-crash.md). Tablas exactas completas: [`evidencia/h10/matematica.md`](evidencia/h10/matematica.md).

**RTP objetivo: 99 %** en los tres (el diseño aprobado dejó para este hito un objetivo de 96–99 %; se usa el mismo 99 % de Dados). Ningún resultado depende del jugador, su saldo, su apuesta, su historial ni sus ganancias: el sorteo no recibe esos datos.

## 1. Plinko (`/juegos/plinko`, variante `tablero_v1`)
**Reglas.** 8, 12 o 16 filas. En cada fila la bola va a la izquierda o a la derecha con probabilidad 1/2. Casilla = número de «derechas»: `P(k) = C(n,k)/2^n`. El riesgo (bajo, medio, alto) **solo elige otra tabla**. Apuesta 100–5 000 en múltiplos de 10; `pago = apuesta × m10 / 10`, entero exacto. El servidor decide y liquida el recorrido; después la bola lo sigue.

| Filas | Riesgo | RTP exacto | RTP | Ventaja | Desv. (× apuesta) | Paga > apuesta | Máximo |
|---:|---|---|---:|---:|---:|---:|---:|
| 8 | bajo | 1267/1280 | 98.9844 % | 1.0156 % | 0.688 | 28.91 % | 5.6× |
| 8 | medio | 1267/1280 | 98.9844 % | 1.0156 % | 1.362 | 28.91 % | 13× |
| 8 | alto | 1267/1280 | 98.9844 % | 1.0156 % | 2.697 | 28.91 % | 28.9× |
| 12 | bajo | 4055/4096 | 98.9990 % | 1.0010 % | 0.691 | 38.77 % | 10.2× |
| 12 | medio | 4055/4096 | 98.9990 % | 1.0010 % | 1.474 | 14.60 % | 35.9× |
| 12 | alto | 4055/4096 | 98.9990 % | 1.0010 % | 4.233 | 14.60 % | 159.6× |
| 16 | bajo | 324403/327680 | 98.9999 % | 1.0001 % | 0.670 | 21.01 % | 16.8× |
| 16 | medio | 324403/327680 | 98.9999 % | 1.0001 % | 1.757 | 21.01 % | 111.8× |
| 16 | alto | 324403/327680 | 98.9999 % | 1.0001 % | 6.721 | 21.01 % | 894.9× |

Valor esperado = −ventaja × apuesta. Las 9 tablas (multiplicador de cada casilla y su probabilidad) están en la evidencia y en la pantalla. En 8 filas, 98.984 % es lo más cercano a 99 % con premios en décimas.

**Contraste independiente:** el RTP y la varianza de cada tabla se vuelven a obtener recorriendo uno por uno los 2^n caminos (hasta 65 536) y con el análisis común de H3.

## 2. Mines (`/juegos/mines`, variante `campo_25`)
**Reglas.** 25 casillas y 1–24 minas. El campo es una permutación uniforme (minas = primeras *m* posiciones) fijada antes de la primera elección. Apuesta 100–5 000. Tras cada segura puedes cobrar; una mina pierde la apuesta. La partida se cobra sola al destapar todas las seguras o al llegar a 1 000×.

**Matemática.** `P(sobrevivir k) = C(25−m,k)/C(25,k)`; `P(mina en la elección k) = m/(26−k)`; `pago = ⌊apuesta·99·C(25,k) / (100·C(25−m,k))⌋`. Antes del redondeo, `pago × P = 0.99 × apuesta` en **cada** casilla, así que **cualquier estrategia** tiene RTP 99 % (ventaja 1 %, valor esperado −1 %). El redondeo hacia abajo cuesta menos de 1 crédito por cobro (con la apuesta mínima, menos de 1 punto de RTP).

| Minas | 1.ª casilla | Multiplicador tras 1 | Casillas como máximo | Multiplicador máximo |
|---:|---:|---:|---:|---:|
| 1 | 96 % segura | 1.03× | 24 | 24.75× |
| 3 | 88 % | 1.12× | 22 | 2 277.00× |
| 5 | 80 % | 1.23× | 18 | 2 504.70× |
| 10 | 60 % | 1.65× | 10 | 1 077.61× |
| 20 | 20 % | 4.95× | 4 | 2 504.70× |
| 24 | 4 % | 24.75× | 1 | 24.75× |

El máximo entre todas las configuraciones es 12 523.50×. La volatilidad depende de cuándo se cobra: la desviación al cobrar en cada casilla, para las 24 configuraciones, está en la evidencia y en la pantalla.

**Contraste independiente:** conteo de todos los campos posibles (1, 2, 3, 23 y 24 minas), producto de probabilidades en el verificador y programación dinámica sobre **todas** las estrategias de parada (la mejor y la peor dan 99 %).

**Seguridad propia.** Las minas no están guardadas en la base ni viajan con la partida abierta: se reconstruyen de la semilla en cada petición. La API, el historial, la prueba y las rutas genéricas no las entregan hasta que la partida termina.

## 3. Crash (`/juegos/crash`, variante `curva_v1`)
**Reglas.** Individual (sin otros jugadores). Apuesta 100–5 000 en múltiplos de 100, auto-cobro opcional (1.01×–1 000×). Cuenta atrás de 3 s y curva `M = ⌊100·1.003^(ms÷50)⌋/100` (2× a los 11.6 s, 10× a los 38.5 s). Cobras antes de la caída; a 1 000× se cobra solo. `pago = apuesta × c`, entero exacto.

**Matemática.** `X = min(⌊99·2^52/(2^52−u)⌋, 100 000)` centésimas, `u` uniforme. `P(X ≥ c) = ⌊99·2^52/c⌋/2^52`. Cobrar en `c` vale si `c ≤ X`, así que el RTP de cualquier objetivo es **99 % menos un error menor que 2⁻⁴⁰**; ventaja 1 %.

| Objetivo | Probabilidad | Desv. (× apuesta) |
|---:|---:|---:|
| 1.01× | 98.0198 % | 0.141 |
| 1.50× | 66.00 % | 0.711 |
| 2.00× | 49.50 % | 1.000 |
| 10.00× | 9.90 % | 2.987 |
| 100.00× | 0.99 % | 9.900 |
| 1 000.00× | 0.099 % | 31.45 |

El 1.98 % de las rondas cae sin que se pueda cobrar. **Precisión:** multiplicadores en centésimas; la curva es aritmética entera exacta; el dinero no usa coma flotante (el navegador la usa solo para dibujar).

**Contraste independiente:** conteo directo de todos los sorteos con un `N` pequeño, comprobación del sorteo frontera con el `N` real y reconstrucción del punto por búsqueda binaria entera en el verificador.

**Integridad temporal.** La decide el servidor con el reloj de PostgreSQL; el instante que cuenta es el de **recepción**. Protocolo completo y sus límites en ADR-0009.

## 4. Economía
Billetera y ledger de H2 sin cambios, sin billetera paralela ni escrituras directas; D-01 a D-20 intactas; enteros. Cada ronda: **una reserva y una liquidación**. Los premios que superan el tope van al excedente (D-15). Clave de idempotencia por apuesta; cada decisión de Mines lleva su número de paso; una ronda de Crash admite un solo cierre; una partida abierta por juego.

| Situación | Plinko | Mines | Crash |
|---|---|---|---|
| Se pierde la respuesta | Reintento con la misma clave | «Recuperar»: el servidor da el estado real | La ronda sigue; la pantalla vuelve a consultarla |
| Cierre del navegador | Queda en el historial | Se recupera al volver | Se cierra sola con sus reglas |
| Caída del servidor | Sin resultado: reintento o reembolso | Se reconstruye de la semilla y las acciones | Se reconstruye de la base |
| Abandono | — | Cobra lo ganado (o devuelve si no se destapó nada) | Auto-cobro o caída |

## 5. Seguridad, historial y D-06
Sesión, CSRF, origen, límites por minuto, parámetros estrictos, rondas ajenas inexistentes y tablas inmutables (H1/H3). CSPRNG del sistema; sin `random` ni `Math.random`. El navegador no envía resultados, multiplicadores, minas ni horas (el cobro de Crash no lleva cuerpo).

Historial por juego con fecha, identificador, apuesta, resultado, multiplicador, premio, estado y «prueba»/«verificar». La semilla y la traza solo salen con la semilla revelada, y no se puede revelar con una ronda abierta. Verificadores independientes (solo biblioteca estándar): `backend/tools/verify_plinko.py`, `verify_mines.py`, `verify_crash.py`.

**Límites de la verificación:** la huella prueba que la semilla no cambió después de publicarse, no que el operador no la eligiera antes (no hay semilla del jugador). En Crash no se pueden verificar horas.

## 6. Interfaz
- **Plinko:** tablero en canvas con pivotes metálicos que se iluminan, bola de cobre con luz, reflejo y sombra, rebotes por el recorrido real, casillas coloreadas por valor, 9 tablas, controles de filas y riesgo. Antes del siguiente lanzamiento queda dibujado el camino del último.
- **Mines:** cuadrícula 5×5 con relieve y arte propio (sello, cristal y mina de cobre), volteo al destapar, multiplicador actual y siguiente, riesgo de mina y botón de cobro con su valor.
- **Crash:** curva con ejes que se ajustan, multiplicador grande, cuenta atrás, cierre en rojo o verde, marca del cobro, caídas recientes y auto-cobro. El dibujo va unos 0.2 s detrás del servidor para no adelantarse a la caída.

Con movimiento reducido, Plinko muestra el resultado de inmediato, Mines no voltea y Crash actualiza la curva cuatro veces por segundo. El menú muestra 13 enlaces en una fila desde 1280 px (el alias se muestra desde 1536 px).

## 7. Pruebas
| Batería (sobre el código final) | Resultado |
|---|---|
| Pytest completo (PostgreSQL y Redis reales) | **1873 pasan**, 0 fallos (1694 de H0–H9 + 179 de H10: 114 de reglas y matemática, 18 de Plinko, 22 de Mines, 25 de Crash) |
| E2E Playwright, corrida completa | **89 pasan**, 0 fallos (78 de H1–H9 + 11 de H10) |
| ruff, formato, mypy, import-linter, bandit, pip-audit | OK |
| Escaneos | 0 HIGH/CRITICAL en las 6 imágenes y en la configuración; 0 hallazgos en pip-audit, npm audit, Semgrep y Gitleaks |
| `verify-h0` | 105 comprobaciones pasan |
| Simulación de contraste con el generador de producción | 18 medidas (150 000 bolas por tabla de Plinko, 150 000 campos por caso de Mines, 2 000 000 de rondas de Crash): peor desviación 2.44 errores estándar |
| Ledger y auditoría (desarrollo) | OK: 2115 monederos, 4627 transacciones, 10 402 entradas |
| Rondas | 1173 correctas tras `recover-rounds`. Antes, 22 partidas por pasos que las pruebas dejaron abiertas; la recuperación completó 29 (esas y otras recientes) sin reembolsar ninguna |
| SQL directo (`evidencia/h10/integridad.sql`) | Todas las comprobaciones que deben dar 0 dan 0, incluidos los pagos de Plinko, Mines (fórmula recalculada en SQL) y Crash, el cierre único y una reserva y una liquidación por ronda. En desarrollo: 89 de Plinko, 44 de Mines y 32 de Crash |
| Respaldo y restauración | Verificada sin movimientos perdidos ni duplicados |
| LAN | Apagada: VOGEL CASINO solo escucha `127.0.0.1:8443` y `:8080` |

Antes de migrar la base de desarrollo a `0010` se hizo un respaldo. Evidencia y capturas en `docs/evidencia/h10/`.

**Crash con reloj controlado.** Para probar el protocolo sin esperar minutos, la mayoría de las pruebas fijan el punto de caída y el reloj del servidor. Además hay una prueba de backend con el reloj real de PostgreSQL, rondas con el sorteo real verificadas con D-06, y E2E con tiempo real y **el reloj del navegador alterado**.

**Cambios en pruebas anteriores:** las listas exactas de juegos ahora incluyen `plinko`, `mines` y `crash`; la prueba de H8 de solicitudes repetidas se endureció (exige que todas respondan bien, en tres rondas). Los E2E crean 56 jugadores de prueba.

**Ajustes a las pruebas nuevas durante el desarrollo:** las lecturas de saldo y de la fase de caída de Plinko pasaron a no depender del instante exacto de lectura; la fase de caída se registra dentro del navegador, con las mismas exigencias (sin resultado a la vista y botón bloqueado) y, desde el segundo lanzamiento, que la animación se dibuje cuadro a cuadro. La lectura del saldo con la bola en el aire se quitó de la prueba de Plinko (el saldo final se sigue comprobando).

## 8. Fallos encontrados y corregidos
**En el juego nuevo, hallados por las pruebas antes del cierre:**
- Crash aceptaba cualquier acción en la validación previa: una orden de Blackjack («HIT») enviada por la ruta genérica habría dado un error interno. Ahora solo admite un cierre posible para esa ronda.
- Plinko: la bola **volvía a caer** al mostrarse el resultado.
- Plinko: en escritorio de poca altura el tablero quedaba muy angosto y los multiplicadores se encimaban; a 360 px la tabla de premios ensanchaba la página.
- Plinko: crear un degradado por pivote en cada cuadro congelaba el dibujo con GPU emulada. Ahora cada esfera se dibuja una vez y se reutiliza (también en Crash). La medición mostró además que la **primera** animación de un navegador sin aceleración sigue teniendo una pausa de arranque (ver limitaciones); la segunda bola de la misma página no tuvo pausas.
- Diseño: la primera búsqueda de tablas de Plinko daba en «16 filas, alto» un 45 % de bolas por encima de la apuesta; se rehicieron con una curva suave y la volatilidad crece con el riesgo.
- Saldo en una segunda línea en teléfonos y «Siguiente» visible al terminar Mines.

**De una fase anterior (H8):** si la misma solicitud de ajuste llegaba varias veces a la vez, una podía recibir un **error interno** (la base impedía el duplicado; no se creaba nada de más). La primera batería completa de H10 lo mostró (1872 de 1873). Ahora esas solicitudes se atienden en fila y todas reciben la misma solicitud.

**Herramientas:** un fallo momentáneo de red hizo fallar `pip-audit` una vez (pasó al repetir) y Semgrep marcó una consulta con texto constante en la reversión de la migración (se dejó como texto fijo).

## 9. Limitaciones
- El RTP es un promedio a muy largo plazo. Las configuraciones de alta volatilidad pueden quedar muy lejos de él durante miles de rondas.
- Crash es individual; las rondas compartidas quedan para el multijugador (H11), sin empezar.
- En Crash, el multiplicador pagado en un cobro manual puede diferir un poco del que se veía (red y dibujo retrasado); el auto-cobro paga exactamente el objetivo.
- Sin recuperación programada: una ronda sin consultas espera la siguiente visita o `recover-rounds`.
- Plinko lanza una bola a la vez; sin sonido, juego automático ni turbo.
- En teléfonos estrechos, los multiplicadores de tres cifras del tablero se muestran sin decimal (el valor exacto está en la tabla y en el resultado).
- En un navegador sin aceleración gráfica, el **primer** lanzamiento de una página puede congelar el dibujo unos segundos y mostrar la bola ya al final; el resultado no cambia. No se midió en el equipo ni en el teléfono del propietario.
- Probado en navegador de pruebas (1280, 820, 390 y 360 px). Sin teléfono físico; LAN apagada. No se hizo el rebranding de ASTRION.

## 10. Veredicto
| Parte | Veredicto |
|---|---|
| Plinko | **APROBADO** |
| Mines | **APROBADO** |
| Crash, con los límites temporales del ADR-0009 | **APROBADO** |
| Matemática y RTP | **APROBADO**: cálculo exacto y contrastes independientes |
| Economía, ledger y recuperación | **APROBADO** |
| Seguridad y D-06 | **APROBADO** |
| Interfaces | **APROBADO** en navegador de pruebas; falta la revisión visual del propietario en su equipo |
| Regresión H0–H9 | **APROBADO** |

**H10: APROBADA.** No quedan criterios críticos pendientes. No se inició H11 ni ningún otro juego.
