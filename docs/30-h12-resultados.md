# H12 — Bots de póker y simulaciones

Fecha: 2026-11-29. Decisión de arquitectura: `docs/adr/ADR-0011-bots-y-simulaciones.md`. Evidencia: `docs/evidencia/h12/`. **H13 no se ha iniciado.**

## 1. Veredicto

**H12 completa en local: los 25 criterios de cierre se cumplen.** Dos aclaraciones antes de darla por aprobada:

| Aclaración | Detalle |
|---|---|
| Bots en mesas entre personas | **No se integraron.** Exigía cambiar reglas económicas, así que se aplicó la instrucción de detenerse (sección 4). Los bots viven en «Contra bots». |
| Corridas completas | Ni el backend ni el navegador quedaron en verde a la primera. En cada uno falló 1 prueba anterior a H12 por una causa de la propia prueba o del entorno (sección 9). |

La revisión visual tuya está pendiente.

## 2. Arquitectura de los bots

| Pieza | Qué hace |
|---|---|
| `games/poker/bots.py` | `BotView` (lo único que ve un bot), perfiles, decisiones y `legalize` |
| `games/poker/bot_equity.py` | Evaluador rápido solo para bots, fuerza inicial (fórmula de Chen llevada a 0–100) y Monte Carlo con coste acotado |
| `games/poker/tendencies.py` | Cuánto juega, agrede y se retira cada asiento, según registros públicos |
| `modules/poker/service.py` | Entrega al bot su vista y las tendencias de las últimas 30 manos terminadas de la sesión |

Un bot recibe sus dos cartas, las comunitarias abiertas, calle, bote, lo que cuesta igualar, límites de subida, fichas y
apuestas visibles, rivales activos, posición, historial de la mano y tendencias. No recibe baraja, cartas ajenas, cartas
futuras, semillas ni resultados. No usa ningún modelo de IA externo.

## 3. Los cinco perfiles

| Perfil | Cómo decide | Antes del flop | Después del flop |
|---|---|---|---|
| Principiante | Lógica propia: mira solo lo que tiene. No calcula probabilidades ni el precio. Falla a propósito en el 14 % | Entra con fuerza ≥ 20 | Paga casi todo; solo le asusta una apuesta enorme; apuestas de 25–40 % del bote |
| Conservador | Probabilidad contra precio con margen amplio (+110/1000) | Entra con 39 (34 en posición) | Apuesta por valor desde 800; farol 2 %; 40–60 % del bote |
| Equilibrado | Margen corto (+30); atiende algo a las tendencias | 34 / 30 | Valor desde 700; semifarol con proyectos 30 %; 50–75 % |
| Agresivo | Toma la iniciativa el 82 % de las veces | 30 / 23 | Apuesta de continuación 74 %, semifarol 62 %, farol 19 %; 66–100 % |
| Estratégico | Supone un rango a cada rival según lo que apostó; 240 muestras | 34 / 28; con 12 ciegas o menos juega «todo o nada» | Posición, odds implícitas, tamaño según la mesa y adaptación completa a las tendencias |

La variación sale de una fuente aleatoria propia del bot, separada de la que reparte las cartas. Con la misma fuente
sembrada, las decisiones se repiten en las pruebas.

Niveles de mesa: principiante, intermedia y avanzada (ya existían) y la nueva **experta** (tres estratégicos, un
agresivo y un equilibrado). Antes de sentarte la pantalla muestra quiénes son tus rivales.

## 4. Integración

* Los bots viven en la modalidad «Contra bots». Las **mesas entre personas siguen sin bots** y ahora rechazan en el
  servidor las cuentas marcadas como bot. El motivo está en el ADR-0011: sentar un bot ahí exigía emitir créditos o
  romper la conservación de fichas, y H12 prohíbe ambas cosas.
* Póker contra bots pasa a **game_version 1.1.0**. La 1.0.0 queda deshabilitada y verificable; su huella no cambió. Una
  sesión abierta en 1.0.0 se recupera.
* Billetera, ledger, liquidación, reglas, evaluador oficial, autenticación y auditoría: sin cambios.

## 5. Seguridad y privacidad

| Riesgo | Control y prueba |
|---|---|
| El bot ve cartas ocultas | Campos de `BotView` fijados por prueba; intercambiar cartas ocultas no cambia la decisión; espía sobre el servidor real |
| El navegador recibe cartas antes de tiempo | Prueba de API y prueba E2E que revisa cada respuesta de `/api/v1/poker/` |
| El bot toca la economía o el azar | Módulos puros (contrato de import-linter); solo proponen jugadas |
| Jugada ilegal | `legalize` más las reglas del servidor; 282 531 decisiones simuladas sin ninguna ilegal |
| Doble liquidación o acciones a la vez | 6 personas simultáneas y 5 salidas repetidas: una sola liquidación |
| Perfiles o semillas inyectados por la API | La petición solo admite el nivel de mesa; no existen rutas de simulación |
| Simulaciones afectando al casino | Sin red, secretos, base ni billetera; fuera de la imagen de ejecución; rechazan producción |
| Abuso de recursos | Máximo 5 000 000 rondas y 3 600 s; contenedor con 2 CPU, 1 GB y 100 procesos |

## 6. Herramientas de simulación

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/simulate.ps1 -Game all -Seed vogel-h12-2026 -Out docs/evidencia/h12/simulaciones
```

| Parámetro | Qué es |
|---|---|
| `-Game` | `all` o una lista: dice, roulette, baccarat, blackjack, slots, plinko, mines, crash, poker |
| `-Rounds` | Rondas (0 = las de cada juego). En póker, manos por tamaño de mesa |
| `-Seed` | Semilla **de prueba**. No existe forma de sembrar el generador del casino |
| `-MaxSeconds` | Tope por juego; si se alcanza, el informe dice «truncada» |
| `-Extra` | `--profiles`, `--table-sizes`, `--no-exhaustive` |

Salida local: `informe.json`, `informe.md` y `frecuencias-<juego>.csv`. Una corrida truncada por tiempo no es
reproducible entre máquinas; las de esta evidencia no se truncaron. La herramienta devuelve error si una comprobación
falla. Para comprobar que detecta fallos, las pruebas le introducen errores a propósito (pagos de ruleta, tablas de
Plinko y slots, multiplicador de Mines, Blackjack, tercera carta de Baccarat, ventaja de Crash, botes laterales y un
dado cargado) y todos se detectan.

## 7. Resultados matemáticos y estadísticos

Semilla `vogel-h12-2026`. **0 comprobaciones fallidas** en los 9 juegos. Una segunda corrida completa dio **9 de 9
huellas idénticas** (`reproducibilidad.txt`). Detalle: `simulaciones/juegos/informe.md` y
`simulaciones/poker/informe.md`.

### 7.1 Exacto (no depende de la muestra)

| Juego | Qué se demostró |
|---|---|
| Dados | Las 36 combinaciones reproducen probabilidad y RTP de las 74 selecciones |
| Ruleta | 157 selecciones y 5 809 pares selección×número: RTP 36/37 |
| Baccarat | Probabilidades y RTP iguales al árbol independiente: jugador 98.76492 %, banca 98.94209 %, empate 85.64037 % |
| Blackjack | La distribución final del crupier suma 1 para cada carta visible |
| Slots | RTP analítico 96.000386 % = publicado. Además, enumeración aparte de las 40⁵ = 102 400 000 paradas: RTP 629148128477/655360000000, varianza y bonos iguales (`slots-enumeracion-comparacion.txt`) |
| Plinko | Las 9 tablas son simétricas, iguales a las independientes y con su RTP exacto (98.98–99.00 %) |
| Mines | 247 combinaciones de minas y cobro; 2 625 colocaciones enumeradas |
| Crash | 99 901 multiplicadores, 2 308 pasos de la curva y 648 casos límite de cierre |
| Póker | Los dos evaluadores dan las frecuencias exactas de las 2 598 960 manos de 5 cartas |

### 7.2 Integridad contra implementaciones independientes (0 discrepancias)

Dados 300 000, ruleta 300 000, baccarat 60 000, blackjack 60 000 por variante, slots 300 000, Plinko 60 000 por tabla,
Mines 100 000, Crash 2 064 sorteos límite. Póker: 30 000 comparaciones de 7 cartas y 15 000 manos con botes laterales,
con conservación de fichas y reconstrucción desde las decisiones. En Mines, ninguna vista de una partida abierta reveló
minas.

Cobertura de Blackjack `bj6_s17_value_split`: 6 131 divisiones, 295 de ases, 3 820 de cartas de valor 10, 568 veces
cuatro manos y 5 456 parejas de distinto rango y mismo valor (0 en `bj6_s17`, como debe ser).

### 7.3 Estadístico (observado frente a teórico)

| Juego | Rondas | RTP observado | RTP teórico | z |
|---|---:|---:|---:|---:|
| Dados | 300 000 | 96.733 % | 96.829 % | −0.24 |
| Ruleta | 300 000 | 97.652 % | 97.297 % | +0.69 |
| Baccarat jugador / banca / empate | 60 000 | 98.533 / 99.172 / 87.150 % | 98.765 / 98.942 / 85.640 % | −0.60 / +0.61 / +1.39 |
| Slots | 300 000 | 95.943 % | 96.000 % | −0.11 |
| Plinko (9 tablas) | 60 000 c/u | 96.920–99.300 % | 98.984–99.000 % | de −1.89 a +0.57 |
| Mines | 100 000 | 92.266 % (IC 95 %: 85.206–99.327 %) | 98.992 % | −1.01 |
| Crash (1.01× a 100×) | 500 000 | frecuencias compatibles | exactas | \|z\| ≤ 1.31 |

Mines y las tablas de riesgo alto tienen varianza grande: su intervalo es ancho y una desviación de varios puntos es
normal. Su matemática se sostiene en la parte exacta.

**Blackjack no tiene un RTP único:** depende de lo que decida el jugador. Con la estrategia de referencia de la
herramienta, en 30 000 rondas por variante: `bj6_s17` 99.507 % de lo apostado (IC 95 % del neto por apuesta inicial:
−1.85 % a +0.74 %) y `bj6_s17_value_split` 99.951 % (−1.36 % a +1.25 %). Con esos intervalos no se puede distinguir una
variante de la otra ni afirmar cuál es la ventaja de la casa.

### 7.4 Póker: depende de los perfiles

Nada de esto es una ventaja de la casa. `bb/100` = ciegas grandes ganadas cada 100 manos.

Duelos con repartos duplicados (1 500 repartos, las mismas cartas con los asientos cambiados):

| Duelo | bb/100 del primero (IC 95 %) | ¿Concluyente? |
|---|---|---|
| Estratégico contra Principiante | +100.5 (+71.8 a +129.1) | sí |
| Agresivo contra Principiante | +131.2 (+92.9 a +169.5) | sí |
| Equilibrado contra Principiante | +58.9 (+38.3 a +79.5) | sí |
| Conservador contra Principiante | +20.9 (+10.8 a +31.0) | sí |
| Agresivo contra Estratégico | −40.8 (−79.3 a −2.4) | sí, por poco |
| Equilibrado contra Estratégico | −30.7 (−60.1 a −1.3) | sí, por poco |
| Conservador contra Estratégico | −14.0 (−31.6 a +3.5) | no |
| Conservador contra Equilibrado | +23.4 (+1.1 a +45.6) | sí, por poco |
| Agresivo contra Conservador / Equilibrado | −18.9 / +23.6 | no |

Mesa mixta de 6 (3 600 manos por perfil):

| Perfil | bb/100 (IC 95 %) | Juega | Sube antes del flop |
|---|---|---:|---:|
| Equilibrado | +175.8 (+93 a +259) | 25.1 % | 5.5 % |
| Estratégico | +142.6 (+62 a +223) | 28.2 % | 9.9 % |
| Conservador | +65.8 (+4 a +128) | 16.8 % | 3.6 % |
| Agresivo | −72.7 (−171 a +25) | 38.8 % | 11.2 % |
| Principiante | −311.5 (−402 a −221) | 55.9 % | 1.4 % |

Los estilos se distinguen con claridad y el Principiante pierde en todos los tamaños de mesa. **El Estratégico no es el
primero en todo:** en la mesa de 6 queda por detrás del Equilibrado con intervalos que se cruzan, y mano a mano en la
mesa mixta de 2 lo supera el Conservador, también con intervalos que se cruzan.

Rendimiento: 282 531 decisiones; p50 0.05 ms, p95 4.15 ms, p99 6.35 ms, máximo 38.11 ms. 0 partidas fallidas y 0 jugadas
ilegales.

## 8. Recuperación, liquidación e idempotencia

Las simulaciones ejecutan las reglas, no la base de datos. La liquidación, la idempotencia y la recuperación de cada
juego se comprueban con las pruebas de integración sobre PostgreSQL real (sección 9) y con `verify-rounds` y
`recover-rounds`.

## 9. Pruebas, infraestructura e integridad

| Conjunto | Resultado | Evidencia |
|---|---|---|
| Backend sobre PostgreSQL real, corrida 1 | 1 950 pasan, **1 falla** | `pytest-corrida1-fallo-conexiones.txt` |
| Backend, corrida 2 completa | **1 951 pasan, 0 fallan** (16 min) | `pytest-backend.txt` |
| Navegador (E2E), corrida completa de 136 | 135 pasan, **1 falla** | `e2e-completo.txt` |
| Archivo `h10b.spec.ts` repetido tras corregir la prueba | **38 de 38** (incluye la que falló) | `e2e-h10b-repeticion.txt` |
| ruff, formato, mypy, import-linter, bandit, pip-audit | pasan | `calidad-backend.txt` |
| Semgrep | 265 reglas, 223 archivos, 0 hallazgos | `semgrep.txt` |
| Trivy, pip-audit, npm audit, gitleaks | 0 HIGH/CRITICAL, 0 vulnerabilidades, sin secretos | `scan-resumen.txt` |
| Infraestructura (`verify-h0`) | **105 de 105** | `verify-h0.txt` |
| Ledger | OK: 4 024 monederos, 8 242 transacciones, 18 702 entradas | `integridad.txt` |
| Rondas | 8 vencidas que dejaron las pruebas E2E; `recover-rounds` completó 15 partidas por pasos sin reembolsos ni fallos; después, 2 006 rondas OK | `integridad.txt` |
| Auditoría | Todas las cadenas y puntos de control OK | `integridad.txt` |
| SQL de integridad (juegos y mesas) | Todas las comprobaciones «debe ser 0» en 0 | `integridad.txt` |
| Respaldo y restauración en base aparte | **Verificada**: conteos y huellas iguales, la original no cambió | `respaldo.txt`, `restauracion.txt` |
| Puertos | Solo `127.0.0.1:8443` y `127.0.0.1:8080` | `puertos.txt` |

Pruebas nuevas de H12: bots (27, incluida la enumeración de 2 598 960 manos), API e integración, simulaciones (18,
incluida la detección de errores introducidos) y 4 de navegador.

**Fallo del backend.** `test_muchos_monederos_en_paralelo_sin_esperas_cruzadas` agotó las conexiones: la prueba abre un
grupo de hasta 60 y PostgreSQL local admite 50, que además comparte con el backend del casino encendido. Con ese
servicio detenido pasaron el archivo (14 de 14) y la batería completa. No se cambió la prueba, el límite ni el código.
**Sigue pendiente:** puede volver a fallar si la batería se corre con el casino encendido.

**Fallo del navegador.** En el cobro real de Crash, el avión cayó justo antes del clic. La prueba esperaba sin límite
una petición que ya no iba a salir y agotó sus 200 s. Se le puso un tope de 10 s a esa espera para pasar a la siguiente
ronda. Sigue exigiendo un cobro manual real en 12 rondas y las mismas comprobaciones. El código de Crash no cambió.
Después de ese cambio no se repitió la corrida completa de 136, solo ese archivo.

## 10. Problemas encontrados y cómo se resolvieron

| Problema | Solución |
|---|---|
| Primera calibración: casi nadie subía antes del flop y el Conservador jugaba el 3 % | Los umbrales no correspondían a la escala de fuerza; se recalibraron y ahora hay pruebas del orden entre estilos |
| El «todo o nada» del Estratégico era demasiado estrecho (A9 con 9 ciegas casi no entraba) | Umbral ajustado a 27 en posición y 34 fuera |
| En muestras cortas el Estratégico parecía peor mano a mano | Se midió con repartos duplicados; quitar los rangos lo empeoraba y se conservaron |
| En la mesa se cortaba el nombre del perfil («Es…») | Pasó a la línea de las fichas; hay una comprobación E2E de recorte |
| La prueba E2E de la mesa experta fallaba | Dos errores de la prueba: esperaba que desapareciera un botón que puede volver al instante, y al pagar siempre se quedaba sin fichas |
| Una prueba de Crash de H10 podía quedarse colgada | Espera acotada (sección 9) |
| Trivy marcó 6 HIGH en la imagen de PostgreSQL (libxml2, con corrección disponible; en H11 eran 0) | La capa con `apk upgrade` estaba en caché. Se reconstruyó sin caché: 0 HIGH/CRITICAL |

## 11. Limitaciones y riesgos pendientes

* No hay mesas mixtas de personas y bots (requiere aprobar antes una regla económica nueva).
* Los bots no son jugadores expertos ni óptimos; una persona que juegue bien puede ganarles de forma constante. Como
  las fichas de los bots son de la casa, eso emite créditos virtuales dentro de la economía ya aprobada de H8, con sus
  mismos límites; no se modificó ninguno. Conviene vigilar las ganancias contra bots en el uso real.
* Las tendencias solo miran las últimas 30 manos de la sesión.
* Las pruebas estadísticas muestran compatibilidad, no demuestran corrección.
* El Blackjack se simuló con una estrategia de referencia, no óptima.
* La reconstrucción de la imagen de PostgreSQL depende de los paquetes publicados ese día: `apk upgrade` no fija
  versiones.
* La prueba de 40 monederos en paralelo depende de las conexiones libres de PostgreSQL (sección 9).
* LAN y pruebas desde un teléfono: no realizadas, quedan para la fase final.

## 12. Confirmaciones y criterios de cierre

* D-01 a D-20: sin cambios. La billetera, el ledger, la liquidación, las reglas y tablas de pagos, el evaluador oficial, la
  autenticación y la auditoría no aparecen en los cambios.
* Sin billetera alternativa ni escrituras directas al ledger o a los saldos.
* LAN sin activar, nada publicado, sin remoto. No se modificaron otros proyectos.
* Rebranding ASTRION y H13: **sin iniciar**.

| # | Criterio | Estado |
|---:|---|---|
| 1 | Bots implementados y funcionales | Cumple |
| 2 | Perfiles diferenciados | Cumple |
| 3 | Integración segura (en «Contra bots»; ver sección 4) | Cumple |
| 4 | Sin acceso a información privada | Cumple |
| 5 | Las partidas con bots funcionan | Cumple |
| 6 | Se respetan las reglas del póker | Cumple |
| 7 | Liquidaciones correctas | Cumple |
| 8 | Sin liquidación duplicada | Cumple |
| 9 | Simulaciones implementadas y documentadas | Cumple |
| 10 | Simulaciones de los juegos existentes funcionales | Cumple |
| 11 | Verificaciones matemáticas documentadas | Cumple |
| 12 | Herramientas reproducibles (9 de 9 huellas) | Cumple |
| 13 | D-01 a D-20 sin alterar | Cumple |
| 14 | Sin economía paralela | Cumple |
| 15 | Pruebas de seguridad satisfactorias | Cumple |
| 16 | Integración correcta | Cumple |
| 17 | Regresión correcta (con las dos repeticiones de la sección 9) | Cumple |
| 18 | Infraestructura correcta (105 de 105) | Cumple |
| 19 | Ledger, auditoría e integridad correctos | Cumple |
| 20 | Restauración del respaldo verificada | Cumple |
| 21 | Sin vulnerabilidades críticas o altas nuevas sin resolver | Cumple |
| 22 | Sin errores críticos pendientes | Cumple |
| 23 | LAN sin activar | Cumple |
| 24 | Rebranding sin iniciar | Cumple |
| 25 | H13 sin iniciar | Cumple |
