## A. Exacto con baraja de 6 mazos (312 cartas)

- Probabilidad de **Blackjack natural** del jugador = 2·24·96 / (312·311) = **192/4043** = 4.7489 %.
- Probabilidad de Blackjack del crupier dada su carta visible: As visible → 96/311 = **30.868 %**; carta de valor 10 visible → 24/311 = **7.717 %**; otras → 0 (no hay comprobación).
- Probabilidad incondicional de que el crupier tenga Blackjack = **192/4043** (por simetría).

Distribución final del crupier según su carta visible (S17, 6 mazos, exacta):

| Visible | 17 | 18 | 19 | 20 | 21 (sin BJ) | Blackjack | Se pasa | Suma |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 13.97 % | 13.44 % | 13.00 % | 12.40 % | 11.84 % | 0.00 % | 35.35 % | 1 |
| 3 | 13.43 % | 13.05 % | 12.52 % | 12.08 % | 11.49 % | 0.00 % | 37.42 % | 1 |
| 4 | 13.06 % | 12.41 % | 12.13 % | 11.64 % | 11.19 % | 0.00 % | 39.58 % | 1 |
| 5 | 12.18 % | 12.24 % | 11.76 % | 11.18 % | 10.79 % | 0.00 % | 41.84 % | 1 |
| 6 | 16.57 % | 10.62 % | 10.64 % | 10.16 % | 9.73 % | 0.00 % | 42.28 % | 1 |
| 7 | 36.92 % | 13.79 % | 7.84 % | 7.87 % | 7.38 % | 0.00 % | 26.19 % | 1 |
| 8 | 12.89 % | 36.00 % | 12.87 % | 6.92 % | 6.95 % | 0.00 % | 24.37 % | 1 |
| 9 | 12.03 % | 11.73 % | 35.19 % | 12.04 % | 6.09 % | 0.00 % | 22.92 % | 1 |
| 10 | 11.19 % | 11.17 % | 11.19 % | 34.00 % | 3.48 % | 7.72 % | 21.25 % | 1 |
| A | 13.00 % | 13.08 % | 13.06 % | 13.09 % | 5.35 % | 30.87 % | 11.55 % | 1 |

## B. Valor esperado de las decisiones (baraja infinita, exacto; por crédito apostado, el crupier NO tiene Blackjack)

Total duro del jugador (dos cartas, sin pareja especial) contra cada carta visible. Acción óptima y su valor esperado:

| Jugador | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | A |
|---|---|---|---|---|---|---|---|---|---|---|
| duro 5 | H -0.128 | H -0.095 | H -0.061 | H -0.024 | H -0.001 | H -0.119 | H -0.188 | H -0.267 | H -0.313 | H -0.279 |
| duro 6 | H -0.141 | H -0.107 | H -0.073 | H -0.035 | H -0.013 | H -0.152 | H -0.217 | H -0.293 | H -0.338 | H -0.304 |
| duro 7 | H -0.109 | H -0.077 | H -0.043 | H -0.007 | H +0.029 | H -0.069 | H -0.211 | H -0.285 | H -0.319 | H -0.310 |
| duro 8 | H -0.022 | H +0.008 | H +0.039 | H +0.071 | H +0.115 | H +0.082 | H -0.060 | H -0.210 | H -0.249 | H -0.197 |
| duro 9 | H +0.074 | D +0.121 | D +0.182 | D +0.243 | D +0.317 | H +0.172 | H +0.098 | H -0.052 | H -0.153 | H -0.066 |
| duro 10 | D +0.359 | D +0.409 | D +0.461 | D +0.513 | D +0.576 | D +0.392 | D +0.287 | D +0.144 | H +0.025 | H +0.081 |
| duro 11 | D +0.471 | D +0.518 | D +0.566 | D +0.615 | D +0.667 | D +0.463 | D +0.351 | D +0.228 | D +0.180 | H +0.143 |
| duro 12 | H -0.253 | H -0.234 | S -0.211 | S -0.167 | S -0.154 | H -0.213 | H -0.272 | H -0.340 | H -0.381 | H -0.351 |
| duro 13 | S -0.293 | S -0.252 | S -0.211 | S -0.167 | S -0.154 | H -0.269 | H -0.324 | H -0.387 | H -0.425 | H -0.397 |
| duro 14 | S -0.293 | S -0.252 | S -0.211 | S -0.167 | S -0.154 | H -0.321 | H -0.372 | H -0.431 | H -0.466 | H -0.440 |
| duro 15 | S -0.293 | S -0.252 | S -0.211 | S -0.167 | S -0.154 | H -0.370 | H -0.417 | H -0.472 | H -0.504 | H -0.480 |
| duro 16 | S -0.293 | S -0.252 | S -0.211 | S -0.167 | S -0.154 | H -0.415 | H -0.458 | H -0.509 | H -0.540 | H -0.517 |
| duro 17 | S -0.153 | S -0.117 | S -0.081 | S -0.045 | S +0.012 | S -0.107 | S -0.382 | S -0.423 | S -0.420 | S -0.478 |
| duro 18 | S +0.122 | S +0.148 | S +0.176 | S +0.200 | S +0.283 | S +0.400 | S +0.106 | S -0.183 | S -0.178 | S -0.100 |
| duro 19 | S +0.386 | S +0.404 | S +0.423 | S +0.440 | S +0.496 | S +0.616 | S +0.594 | S +0.288 | S +0.063 | S +0.278 |
| suave 13 | H +0.047 | H +0.074 | H +0.102 | H +0.133 | D +0.180 | H +0.122 | H +0.054 | H -0.038 | H -0.105 | H -0.057 |
| suave 14 | H +0.022 | H +0.051 | H +0.080 | D +0.126 | D +0.180 | H +0.080 | H +0.013 | H -0.075 | H -0.139 | H -0.094 |
| suave 15 | H -0.000 | H +0.029 | H +0.059 | D +0.126 | D +0.180 | H +0.037 | H -0.027 | H -0.112 | H -0.174 | H -0.130 |
| suave 16 | H -0.021 | H +0.009 | D +0.058 | D +0.126 | D +0.180 | H -0.005 | H -0.067 | H -0.149 | H -0.207 | H -0.166 |
| suave 17 | H -0.000 | D +0.055 | D +0.119 | D +0.182 | D +0.256 | H +0.054 | H -0.073 | H -0.150 | H -0.197 | H -0.180 |
| suave 18 | S +0.122 | D +0.178 | D +0.237 | D +0.295 | D +0.382 | S +0.400 | S +0.106 | H -0.101 | H -0.144 | H -0.093 |
| suave 19 | S +0.386 | S +0.404 | S +0.423 | S +0.440 | S +0.496 | S +0.616 | S +0.594 | S +0.288 | S +0.063 | S +0.278 |
| suave 20 | S +0.640 | S +0.650 | S +0.661 | S +0.670 | S +0.704 | S +0.773 | S +0.792 | S +0.758 | S +0.555 | S +0.655 |

S = plantarse, H = pedir, D = doblar (cuando se puede; si no, la mejor de las otras). El valor esperado se refiere a UNA unidad apostada inicialmente (doblar ya incluye la apuesta doble).

Ejemplo: contra un 10, un 16 duro: plantarse -0.5404 frente a pedir -0.5398 (se pierde menos pidiendo, aunque ambas son negativas).

## C. Simulación independiente con la estrategia de referencia (3.000.000 rondas; baraja de 6 mazos nueva en cada ronda)

- RTP medido (sobre lo apostado, incluyendo dobles y divisiones) = **99.703 %**; ventaja de la casa = **0.297 %** ± 0.115 % (IC 95 %).
- Blackjack natural del jugador: 4.750 % de las rondas (exacto 4.749 %); Blackjack del crupier: 4.747 %; ambos: 0.214 %.
- Resultado por mano (3.083.367 manos): victoria (1:1) 39.16 % · Blackjack (3:2) 4.41 % · empate 8.59 % · derrota 32.17 % · se pasa 15.68 %.
- Divisiones por ronda: 0.0278; manos dobladas por ronda: 0.1018.

Rendimiento neto medio por ronda (en unidades de apuesta) según la carta visible del crupier:

| Visible | Rondas | Neto medio |
|---|---:|---:|
| 2 | 230.173 | +0.0966 |
| 3 | 231.126 | +0.1266 |
| 4 | 230.235 | +0.1640 |
| 5 | 230.724 | +0.2076 |
| 6 | 230.613 | +0.2358 |
| 7 | 231.021 | +0.1460 |
| 8 | 231.066 | +0.0601 |
| 9 | 230.205 | -0.0440 |
| 10 | 923.874 | -0.1736 |
| A | 230.963 | -0.3407 |
