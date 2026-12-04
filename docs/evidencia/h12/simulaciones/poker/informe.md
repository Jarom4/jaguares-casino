# H12 · Resultados de las simulaciones

Semilla de PRUEBA: `vogel-h12-2026` · umbrales: |z| ≤ 4.5, p ≥ 0.0001.

| Juego | Rondas | Comprobaciones | Fallan | Segundos | Truncada | Huella reproducible |
|---|---:|---:|---:|---:|---|---|
| poker | 60,000 | 7 | 0 | 378.49 | no | `6e89aa2a101a6482` |

## poker

**Exactas**

- ✔ las 2 598 960 manos de 5 cartas con el evaluador oficial (decide las manos reales) — frecuencias combinatorias exactas
- ✔ las 2 598 960 manos de 5 cartas con el evaluador rápido (solo lo usan los bots) — frecuencias combinatorias exactas

**Integridad (contra implementación independiente)**

- ✔ comparación de manos de 7 cartas (comunitarias compartidas, kickers y empates): oficial = rápido = independiente — 30000 comparaciones, 0 discrepancias
- ✔ botes principal y secundarios = reparto independiente — 15000 comparaciones, 0 discrepancias
- ✔ las fichas se conservan y nadie queda en negativo — 15000 comparaciones, 0 discrepancias
- ✔ reconstruir la mano desde sus decisiones da el mismo resultado — 15000 comparaciones, 0 discrepancias

**Partidas de bots**

- ✔ ninguna partida de bots falló ni intentó una jugada ilegal — 0 fallos


**Duelos con repartos duplicados** (dependen de los perfiles; no son una ventaja de la casa)

| Duelo | Repartos | bb/100 del primero | IC 95 % | ¿Concluyente? |
|---|---:|---:|---|---|
| agresivo vs conservador | 1,500 | -18.9 | -47.1 a +9.4 | no |
| agresivo vs equilibrado | 1,500 | +23.6 | -20.5 a +67.6 | no |
| agresivo vs estrategico | 1,500 | -40.8 | -79.3 a -2.4 | sí |
| agresivo vs principiante | 1,500 | +131.2 | +92.9 a +169.5 | sí |
| conservador vs equilibrado | 1,500 | +23.4 | +1.1 a +45.6 | sí |
| conservador vs estrategico | 1,500 | -14.0 | -31.6 a +3.5 | no |
| conservador vs principiante | 1,500 | +20.9 | +10.8 a +31.0 | sí |
| equilibrado vs estrategico | 1,500 | -30.7 | -60.1 a -1.3 | sí |
| equilibrado vs principiante | 1,500 | +58.9 | +38.3 a +79.5 | sí |
| estrategico vs principiante | 1,500 | +100.5 | +71.8 a +129.1 | sí |

**Mesa mixta de 2 jugadores**

| Perfil | Manos | bb/100 (IC 95 %) | Juega % | Sube preflop % | Agresividad % | Showdown % | Gana en showdown % |
|---|---:|---|---:|---:|---:|---:|---:|
| agresivo | 1,200 | +11.2 (-63 a +85) | 41.33 | 9.33 | 63.58 | 40.67 | 39.96 |
| conservador | 1,200 | +75.9 (+7 a +145) | 24.08 | 3.0 | 29.82 | 33.5 | 69.65 |
| equilibrado | 1,200 | -25.2 (-81 a +30) | 28.67 | 4.67 | 50.53 | 29.17 | 46.86 |
| estrategico | 1,200 | +0.6 (-54 a +55) | 31.58 | 7.42 | 55.61 | 32.17 | 47.15 |
| principiante | 1,200 | -62.4 (-119 a -6) | 35.92 | 0.67 | 18.74 | 40.17 | 54.77 |

**Mesa mixta de 3 jugadores**

| Perfil | Manos | bb/100 (IC 95 %) | Juega % | Sube preflop % | Agresividad % | Showdown % | Gana en showdown % |
|---|---:|---|---:|---:|---:|---:|---:|
| agresivo | 1,800 | +98.7 (+2 a +195) | 37.61 | 10.83 | 59.97 | 32.5 | 45.81 |
| conservador | 1,800 | +64.1 (-4 a +132) | 17.33 | 3.17 | 30.44 | 21.06 | 58.84 |
| equilibrado | 1,800 | -26.8 (-100 a +46) | 29.17 | 5.11 | 47.67 | 28.39 | 47.55 |
| estrategico | 1,800 | +92.8 (+21 a +165) | 30.11 | 9.11 | 54.75 | 29.0 | 51.92 |
| principiante | 1,800 | -228.7 (-304 a -154) | 44.11 | 1.06 | 19.73 | 42.83 | 50.97 |

**Mesa mixta de 4 jugadores**

| Perfil | Manos | bb/100 (IC 95 %) | Juega % | Sube preflop % | Agresividad % | Showdown % | Gana en showdown % |
|---|---:|---|---:|---:|---:|---:|---:|
| agresivo | 2,400 | +31.5 (-72 a +135) | 41.33 | 12.67 | 55.97 | 29.0 | 41.38 |
| conservador | 2,400 | +43.3 (-14 a +101) | 16.42 | 2.5 | 29.77 | 19.42 | 55.15 |
| equilibrado | 2,400 | +5.6 (-73 a +84) | 29.29 | 5.33 | 45.95 | 26.0 | 51.76 |
| estrategico | 2,400 | +130.8 (+49 a +213) | 32.12 | 9.67 | 53.63 | 26.58 | 54.08 |
| principiante | 2,400 | -211.2 (-290 a -132) | 50.38 | 1.0 | 18.56 | 44.79 | 47.44 |

**Mesa mixta de 5 jugadores**

| Perfil | Manos | bb/100 (IC 95 %) | Juega % | Sube preflop % | Agresividad % | Showdown % | Gana en showdown % |
|---|---:|---|---:|---:|---:|---:|---:|
| agresivo | 3,000 | -20.4 (-123 a +82) | 40.8 | 11.77 | 55.66 | 30.77 | 42.69 |
| conservador | 3,000 | +94.0 (+30 a +158) | 17.07 | 3.37 | 33.75 | 16.3 | 59.71 |
| equilibrado | 3,000 | +94.6 (+10 a +179) | 27.8 | 5.1 | 44.7 | 23.23 | 48.92 |
| estrategico | 3,000 | +97.9 (+17 a +179) | 30.13 | 9.37 | 50.17 | 22.07 | 53.63 |
| principiante | 3,000 | -266.1 (-349 a -183) | 54.1 | 1.4 | 17.83 | 42.67 | 45.86 |

**Mesa mixta de 6 jugadores**

| Perfil | Manos | bb/100 (IC 95 %) | Juega % | Sube preflop % | Agresividad % | Showdown % | Gana en showdown % |
|---|---:|---|---:|---:|---:|---:|---:|
| agresivo | 3,600 | -72.7 (-171 a +25) | 38.75 | 11.17 | 54.02 | 26.83 | 40.27 |
| conservador | 3,600 | +65.8 (+4 a +128) | 16.78 | 3.58 | 31.45 | 14.61 | 54.75 |
| equilibrado | 3,600 | +175.8 (+93 a +259) | 25.11 | 5.53 | 45.01 | 19.89 | 49.86 |
| estrategico | 3,600 | +142.6 (+62 a +223) | 28.19 | 9.89 | 53.07 | 20.14 | 51.72 |
| principiante | 3,600 | -311.5 (-402 a -221) | 55.92 | 1.36 | 16.48 | 41.64 | 45.5 |

Rendimiento: {"bot_decisions": 282531, "decision_ms_p50": 0.05, "decision_ms_p95": 4.15, "decision_ms_p99": 6.35, "decision_ms_max": 38.11, "seconds": 378.49, "rounds_per_second": 159}
