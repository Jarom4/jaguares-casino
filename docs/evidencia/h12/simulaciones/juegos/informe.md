# H12 · Resultados de las simulaciones

Semilla de PRUEBA: `vogel-h12-2026` · umbrales: |z| ≤ 4.5, p ≥ 0.0001.

| Juego | Rondas | Comprobaciones | Fallan | Segundos | Truncada | Huella reproducible |
|---|---:|---:|---:|---:|---|---|
| dice | 300,000 | 4 | 0 | 7.57 | no | `8394bb594fde19f9` |
| roulette | 300,000 | 5 | 0 | 10.6 | no | `5c41d1c4ecb67a1a` |
| baccarat | 60,000 | 9 | 0 | 56.55 | no | `102eb92fc22b1e95` |
| blackjack | 120,000 | 7 | 0 | 68.44 | no | `753bd9274d9fb142` |
| slots | 300,000 | 6 | 0 | 49.08 | no | `ee6388a33ed81601` |
| plinko | 540,000 | 36 | 0 | 11.12 | no | `6dc31672084d9d5b` |
| mines | 100,000 | 6 | 0 | 13.51 | no | `b6d4b63d52fad62a` |
| crash | 500,000 | 10 | 0 | 6.31 | no | `17370b3ead54fd59` |

## dice

**Exactas**

- ✔ las 36 combinaciones reproducen probabilidad y RTP de TODAS las selecciones — 74 selecciones, 0 diferencias

**Integridad (contra implementación independiente)**

- ✔ pago de cada ronda = regla independiente — 300000 comparaciones, 0 discrepancias

**Estadísticas**

- ✔ distribución compatible: suma de los dos dados — chi²=16.83, gl=10, p=0.0783, n=300000
- ✔ RTP observado compatible: selecciones y apuestas al azar — z=-0.24 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| selecciones y apuestas al azar | 300,000 | 96.733 % | 95.956 – 97.511 % | 96.829 % | -0.096 | -0.24 |

Rendimiento: {"seconds": 7.57, "rounds_per_second": 39649}

## roulette

**Exactas**

- ✔ las selecciones y sus números coinciden con la mesa independiente — 157 selecciones
- ✔ cada selección: RTP = 36/37 y pago correcto en los 37 números — 5809 pares selección×número

**Integridad (contra implementación independiente)**

- ✔ pago de cada giro (apuestas múltiples) = verificador independiente — 300000 comparaciones, 0 discrepancias

**Estadísticas**

- ✔ distribución compatible: número ganador — chi²=51.66, gl=36, p=0.0440, n=300000
- ✔ RTP observado compatible: carteras de apuestas al azar — z=0.69 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| carteras de apuestas al azar | 300,000 | 97.652 % | 96.648 – 98.656 % | 97.297 % | +0.355 | +0.69 |

Rendimiento: {"seconds": 10.6, "rounds_per_second": 28294}

## baccarat

**Exactas**

- ✔ probabilidades del juego = árbol independiente (8 barajas, fracciones) — player=44.62466 % · banker=45.85974 % · tie=9.51560 %
- ✔ RTP exacto de player = árbol independiente — 98.76492 %
- ✔ RTP exacto de banker = árbol independiente — 98.94209 %
- ✔ RTP exacto de tie = árbol independiente — 85.64037 %

**Integridad (contra implementación independiente)**

- ✔ tercera carta, ganador y pago = verificador independiente — 60000 comparaciones, 0 discrepancias

**Estadísticas**

- ✔ distribución compatible: ganador — chi²=2.32, gl=2, p=0.3130, n=60000
- ✔ RTP observado compatible: player — z=-0.60 (límite 4.5)
- ✔ RTP observado compatible: banker — z=0.61 (límite 4.5)
- ✔ RTP observado compatible: tie — z=1.39 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| player | 60,000 | 98.533 % | 97.773 – 99.294 % | 98.765 % | -0.232 | -0.60 |
| banker | 60,000 | 99.172 % | 98.431 – 99.913 % | 98.942 % | +0.230 | +0.61 |
| tie | 60,000 | 87.150 % | 85.020 – 89.280 % | 85.640 % | +1.510 | +1.39 |

Rendimiento: {"seconds": 56.55, "rounds_per_second": 1061}

## blackjack

**Exactas**

- ✔ distribución final del crupier (6 barajas, S17) suma 1 para cada carta visible

**Integridad (contra implementación independiente)**

- ✔ bj6_s17: manos, crupier, apuestas y pago = implementación independiente — 60000 comparaciones, 0 discrepancias
- ✔ bj6_s17: las jugadas permitidas coinciden en cada decisión — 0 diferencias
- ✔ bj6_s17_value_split: manos, crupier, apuestas y pago = implementación independiente — 60000 comparaciones, 0 discrepancias
- ✔ bj6_s17_value_split: las jugadas permitidas coinciden en cada decisión — 0 diferencias

**Estadísticas**

- ✔ frecuencia compatible: bj6_s17: blackjack natural — observada 0.046050, exacta 0.047489, z=-1.66
- ✔ frecuencia compatible: bj6_s17_value_split: blackjack natural — observada 0.047100, exacta 0.047489, z=-0.45


Rendimiento: {"seconds": 68.44, "rounds_per_second": 1753}

## slots

**Exactas**

- ✔ RTP analítico por dos caminos = el publicado por el juego — 96.000386 %
- ✔ la distribución de bonos suma 1

**Integridad (contra implementación independiente)**

- ✔ líneas, comodines, bono, giros gratis y pago = verificador independiente — 300000 comparaciones, 0 discrepancias

**Estadísticas**

- ✔ distribución compatible: bonos en pantalla — chi²=12.11, gl=5, p=0.0334, n=300000
- ✔ frecuencia compatible: rondas con giros gratis — observada 0.026710, exacta 0.026612, z=0.33
- ✔ RTP observado compatible: giro completo con giros gratis (distribución de cola larga) — z=-0.11 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| giro completo con giros gratis (distribución de cola larga) | 300,000 | 95.943 % | 94.959 – 96.928 % | 96.000 % | -0.057 | -0.11 |

Rendimiento: {"seconds": 49.08, "rounds_per_second": 6113}

## plinko

**Exactas**

- ✔ tabla 8:bajo: igual a la independiente, simétrica y RTP exacto — RTP 98.9844 %
- ✔ tabla 8:medio: igual a la independiente, simétrica y RTP exacto — RTP 98.9844 %
- ✔ tabla 8:alto: igual a la independiente, simétrica y RTP exacto — RTP 98.9844 %
- ✔ tabla 12:bajo: igual a la independiente, simétrica y RTP exacto — RTP 98.9990 %
- ✔ tabla 12:medio: igual a la independiente, simétrica y RTP exacto — RTP 98.9990 %
- ✔ tabla 12:alto: igual a la independiente, simétrica y RTP exacto — RTP 98.9990 %
- ✔ tabla 16:bajo: igual a la independiente, simétrica y RTP exacto — RTP 98.9999 %
- ✔ tabla 16:medio: igual a la independiente, simétrica y RTP exacto — RTP 98.9999 %
- ✔ tabla 16:alto: igual a la independiente, simétrica y RTP exacto — RTP 98.9999 %

**Integridad (contra implementación independiente)**

- ✔ 8:bajo: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 8:medio: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 8:alto: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 12:bajo: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 12:medio: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 12:alto: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 16:bajo: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 16:medio: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias
- ✔ 16:alto: recorrido mostrado → casilla → pago — 60000 comparaciones, 0 discrepancias

**Estadísticas**

- ✔ distribución compatible: casillas 8:bajo — chi²=4.27, gl=8, p=0.8322, n=60000
- ✔ RTP observado compatible: 8:bajo — z=-0.50 (límite 4.5)
- ✔ distribución compatible: casillas 8:medio — chi²=4.17, gl=8, p=0.8418, n=60000
- ✔ RTP observado compatible: 8:medio — z=0.57 (límite 4.5)
- ✔ distribución compatible: casillas 8:alto — chi²=6.79, gl=8, p=0.5594, n=60000
- ✔ RTP observado compatible: 8:alto — z=-0.68 (límite 4.5)
- ✔ distribución compatible: casillas 12:bajo — chi²=4.87, gl=12, p=0.9621, n=60000
- ✔ RTP observado compatible: 12:bajo — z=-0.25 (límite 4.5)
- ✔ distribución compatible: casillas 12:medio — chi²=13.52, gl=12, p=0.3325, n=60000
- ✔ RTP observado compatible: 12:medio — z=0.47 (límite 4.5)
- ✔ distribución compatible: casillas 12:alto — chi²=10.62, gl=12, p=0.5617, n=60000
- ✔ RTP observado compatible: 12:alto — z=-0.86 (límite 4.5)
- ✔ distribución compatible: casillas 16:bajo — chi²=18.93, gl=14, p=0.1675, n=60000
- ✔ RTP observado compatible: 16:bajo — z=-1.13 (límite 4.5)
- ✔ distribución compatible: casillas 16:medio — chi²=10.18, gl=14, p=0.7485, n=60000
- ✔ RTP observado compatible: 16:medio — z=-1.89 (límite 4.5)
- ✔ distribución compatible: casillas 16:alto — chi²=10.40, gl=14, p=0.7326, n=60000
- ✔ RTP observado compatible: 16:alto — z=-0.76 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| 8:bajo | 60,000 | 98.844 % | 98.296 – 99.392 % | 98.984 % | -0.140 | -0.50 |
| 8:medio | 60,000 | 99.300 % | 98.210 – 100.389 % | 98.984 % | +0.315 | +0.57 |
| 8:alto | 60,000 | 98.239 % | 96.090 – 100.387 % | 98.984 % | -0.746 | -0.68 |
| 12:bajo | 60,000 | 98.928 % | 98.380 – 99.475 % | 98.999 % | -0.071 | -0.25 |
| 12:medio | 60,000 | 99.280 % | 98.096 – 100.463 % | 98.999 % | +0.281 | +0.47 |
| 12:alto | 60,000 | 97.519 % | 94.355 – 100.683 % | 98.999 % | -1.480 | -0.86 |
| 16:bajo | 60,000 | 98.692 % | 98.168 – 99.217 % | 99.000 % | -0.308 | -1.12 |
| 16:medio | 60,000 | 97.643 % | 96.306 – 98.980 % | 99.000 % | -1.357 | -1.89 |
| 16:alto | 60,000 | 96.920 % | 93.229 – 100.611 % | 99.000 % | -2.080 | -0.76 |

Rendimiento: {"seconds": 11.12, "rounds_per_second": 48545}

## mines

**Exactas**

- ✔ para 1–24 minas y cada cobro posible: probabilidad, multiplicador, pago y parada — 247 combinaciones, 0 diferencias
- ✔ enumeración de todas las colocaciones (1–3 minas) = probabilidad de sobrevivir — 2625 colocaciones

**Integridad (contra implementación independiente)**

- ✔ desenlace y pago de cada partida = verificador independiente — 100000 comparaciones, 0 discrepancias
- ✔ ninguna vista de una partida abierta revela minas — 0 filtraciones

**Estadísticas**

- ✔ distribución compatible: posición de las minas — chi²=5.37, gl=24, p=1.0000, n=1249631
- ✔ RTP observado compatible: cobro tras una meta al azar (1–8 seguras) — z=-1.01 (límite 4.5)

| RTP | Rondas | Observado | IC 95 % | Teórico | Desviación | z |
|---|---:|---:|---|---:|---:|---:|
| cobro tras una meta al azar (1–8 seguras) | 100,000 | 92.266 % | 85.206 – 99.327 % | 98.992 % | -6.725 | -1.01 |

Rendimiento: {"seconds": 13.51, "rounds_per_second": 7405}

## crash

**Exactas**

- ✔ para CADA multiplicador de 1.00× a 1 000×: número exacto de sorteos que lo alcanzan — 99901 multiplicadores, 0 diferencias
- ✔ la curva es creciente, coincide con la independiente y la caída llega en el primer paso que supera X — 2308 pasos
- ✔ casos límite de cierre (manual, auto, tope, caída): aceptación y pago iguales a la independiente — 648 casos

**Integridad (contra implementación independiente)**

- ✔ punto de caída = verificador independiente en los bordes — 2064 sorteos límite

**Estadísticas**

- ✔ frecuencia compatible: P(llegar a 1.01×) — observada 0.979952, exacta 0.980198, z=-1.25
- ✔ frecuencia compatible: P(llegar a 1.50×) — observada 0.659124, exacta 0.660000, z=-1.31
- ✔ frecuencia compatible: P(llegar a 2.00×) — observada 0.494270, exacta 0.495000, z=-1.03
- ✔ frecuencia compatible: P(llegar a 5.00×) — observada 0.197518, exacta 0.198000, z=-0.86
- ✔ frecuencia compatible: P(llegar a 10.00×) — observada 0.098510, exacta 0.099000, z=-1.16
- ✔ frecuencia compatible: P(llegar a 100.00×) — observada 0.010066, exacta 0.009900, z=1.19


Rendimiento: {"seconds": 6.31, "rounds_per_second": 79291}
