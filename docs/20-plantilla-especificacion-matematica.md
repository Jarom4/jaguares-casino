# Plantilla de especificación matemática de un juego (obligatoria desde H4)

> Cada juego real futuro debe entregar este documento **antes** de publicarse en el motor. No sustituye a las pruebas: las pruebas deben demostrar que el código coincide con él. Los juegos sintéticos de H3 (`tests/synthetic_games.py`) sirven de ejemplo vivo. **H3 no implementa ninguno de los juegos mencionados en `06-juegos-y-economia.md`.**

## 1. Identificación (inmutable una vez publicada)
| Campo | Valor |
|---|---|
| `game_id` / `variant_id` | `^[a-z][a-z0-9_]{2,31}$` |
| `game_version` · `rules_version` · `paytable_version` | `MAJOR.MINOR.PATCH` cada una |
| Apuesta mínima / máxima (enteros, créditos) | |
| ¿Instantáneo? | sí / no (si no, qué estados intermedios y por qué no revelan el resultado) |
| Estado inicial en el catálogo | `DISABLED` (se habilita solo con orden explícita del propietario) |

Cualquier cambio de reglas, de tabla de pagos o de límites **es una versión nueva**: la publicada no se edita (disparador de PostgreSQL + huella `spec_hash`).

## 2. Reglas del juego
Descripción completa y sin ambigüedades: parámetros que elige el jugador (con rangos), acciones, condiciones de victoria, empate y derrota, y casos límite.

## 3. Espacio de resultados y aleatoriedad
- Qué se sortea (`draw(params, rng)`): lista exacta de llamadas a `randbelow/randint/choice/shuffle/weighted_index` y el tamaño del espacio de cada una.
- Confirmar que **no** intervienen jugador, saldo, historial ni apuesta en el sorteo (la firma de `draw` solo recibe `params` y `rng`).
- Distribución exacta: `outcomes(params)` devuelve cada resultado con su probabilidad como **fracción exacta**; suma 1 (lo comprueba `analysis.analyze`).

## 4. Pagos
- Tabla de pagos como **enteros o fracciones** sobre la apuesta; fórmula del pago bruto.
- **Redondeo documentado**: siempre hacia abajo (a favor de la casa) salvo decisión expresa; indicar el efecto sobre el RTP **por tamaño de apuesta** (p. ej. con apuesta pequeña el RTP efectivo baja).
- Distinguir: pago **bruto** (lo que se abona), **neto** (bruto − apuesta), empate (bruto = apuesta).

## 5. Medidas (calculadas por `analyze`, no a mano)
| Medida | Definición | Valor |
|---|---|---|
| P(ganar) / P(empatar) / P(perder) | por neto > 0, = 0, < 0 | |
| RTP | E[bruto] / apuesta (fracción exacta) | |
| Ventaja de la casa | 1 − RTP | |
| Varianza y desviación estándar | del pago bruto | |
| Volatilidad | desviación estándar / apuesta | |
| Pago mínimo / máximo | | |

Contrastar con la decisión del propietario sobre RTP objetivo (`06-juegos-y-economia.md`).

## 6. Pruebas exigidas
1. **Deterministas** con fuente guionizada: un caso por resultado distinto y por cada rama de pago/redondeo.
2. **Exactas** de `outcomes`/`analyze` (probabilidades suman 1; RTP, varianza y volatilidad con fracciones).
3. **Estadísticas** (chi-cuadrado de ajuste a `outcomes`, prueba z del RTP empírico; alfa = 1e-9; tamaño de muestra y tolerancia escritos en la prueba) y una **mutación** que la prueba debe detectar.
4. **Imparcialidad**: independencia del tamaño de apuesta, del saldo y de la racha previa.
5. **Integración con PostgreSQL**: apuesta, liquidación, reembolso, idempotencia, concurrencia, recuperación.
6. **Adversariales**: parámetros hostiles, reintentos, caída de Redis/PostgreSQL, rondas ajenas (BOLA).

## 7. Riesgos y límites
Riesgos de abuso (patrones de apuesta, apuestas mínimas con redondeo), límites de pago frente al tope de 1.000.000, y dependencias de entropía.

## 8. Aprobación
| Revisión | Resultado | Fecha |
|---|---|---|
| Matemática (RTP/varianza reproducibles) | | |
| Seguridad (superficie de ataque del juego) | | |
| Propietario (habilitar en el catálogo) | | |
