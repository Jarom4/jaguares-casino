# ADR-0008 · VOGEL SLOTS: una ronda atómica sobre H3 (giros gratis incluidos)

Fecha: 25-nov-2026 · Estado: aceptada (H9)

## Contexto
La tragamonedas necesita giros gratis. Guardarlos como «créditos de giro» pendientes exigiría estado nuevo (cuántos quedan, con qué apuesta), reglas de caducidad y más puntos donde algo puede duplicarse o perderse.

## Decisión
VOGEL SLOTS es un juego **instantáneo** del motor H3. Una apuesta es una ronda: `draw` sortea las cinco paradas y, si hay 3 o más bonos, **todas** las paradas de los giros gratis, con el mismo flujo comprometido de D-06 (`semilla`, `nonce`) y la misma traza. `evaluate` y `payout` son puras. Hay una reserva y una liquidación.

- Sin migraciones, sin rutas nuevas, sin cambios en el motor, la billetera ni el ledger.
- Los giros gratis no pueden repetirse, perderse ni gastarse aparte: no existen fuera de la ronda.
- `verify-rounds` los recalcula como cualquier juego instantáneo.
- Los premios se expresan en unidades (apuesta ÷ 20), así que el pago es entero sin redondeos.

## Consecuencias
- El jugador ve los giros gratis como una secuencia, pero ya están decididos y cobrados. La interfaz lo dice en las reglas y ofrece «Ver resultado» para saltarla.
- No hay decisiones ni elección de apuesta durante el bono.
- La distribución es demasiado grande para `outcomes()` (40^5 y más con giros gratis): la matemática vive en `slots/math.py` (analítica exacta) y se contrasta con `tools/slots_enumerate.mjs` (exhaustiva). La especificación publicada incluye tiras, premios y cifras, y su huella queda ligada a cada ronda. Cambiar una tira o un premio obliga a publicar una versión nueva.
- Recuperación: igual que los demás juegos instantáneos. La interfaz guarda en el navegador la clave de idempotencia y la apuesta del giro no confirmado y permite repetirlo con la misma clave. Si el servidor cayó entre la reserva y el resultado, la ronda queda reservada **sin resultado** hasta ese reintento o hasta `recover-rounds`, que la reembolsa.
