# Baccarat Punto Banco (8 barajas): matemática exacta y simulación independiente

Supuestos: 416 cartas, baraja completa nueva en cada ronda, sin reposición dentro de la ronda; Banker 0,95:1, Tie 8:1, empate devuelve Player y Banker.

## Resultado de la ronda (exacto)

| Resultado | Probabilidad | Fracción exacta |
|---|---:|---|
| Banker | 45.8597 % | 8954111587648/19524993263685 |
| Player | 44.6247 % | 8712962041376/19524993263685 |
| Tie | 9.5156 % | 619306544887/6508331087895 |

- Natural en alguna mano: **34.3049 %**; en Player 18.9435 %; en Banker 18.9435 %.
- Player pide tercera carta: 50.3414 %; Banker pide: 43.5405 %.
- Cartas usadas: 4 → 37.8868 %, 5 → 30.3444 %, 6 → 31.7687 %.

## Distribución de la puntuación final

| Puntos | Player | Banker |
|---:|---:|---:|
| 0 | 9.399 % | 8.878 % |
| 1 | 7.453 % | 6.928 % |
| 2 | 7.432 % | 6.905 % |
| 3 | 7.453 % | 7.278 % |
| 4 | 7.431 % | 9.343 % |
| 5 | 7.451 % | 10.070 % |
| 6 | 13.323 % | 12.108 % |
| 7 | 13.367 % | 12.843 % |
| 8 | 13.324 % | 12.803 % |
| 9 | 13.369 % | 12.844 % |

## Apuestas

| Apuesta | Pago neto | Valor esperado por crédito | RTP | Ventaja de la casa |
|---|---:|---:|---:|---:|
| Banker | 0,95:1 | -0.010579 | 98.9421 % | 1.0579 % |
| Player | 1:1 | -0.012351 | 98.7649 % | 1.2351 % |
| Tie | 8:1 | -0.143596 | 85.6404 % | 14.3596 % |

**Efecto de la comisión:** sin comisión, Banker tendría valor esperado +0.012351 (ventaja del jugador 1.2351 %). La comisión del 5 % sobre la ganancia resta 0,05 · P(Banker) = 0.022930 y lo deja en -0.010579.

## Simulación independiente (3.000.000 rondas)

| Suceso | Simulado | Exacto | Desviación (σ) |
|---|---:|---:|---:|
| Banker | 45.8295 % | 45.8597 % | -1.05 |
| Player | 44.6526 % | 44.6247 % | +0.97 |
| Tie | 9.5179 % | 9.5156 % | +0.14 |
| Natural | 34.3193 % | 34.3049 % | +0.52 |

