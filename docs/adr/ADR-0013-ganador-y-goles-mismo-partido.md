# ADR-0013 · Ganador y goles del mismo partido en el boleto

Estado: aceptada (2026-12-02)

## Contexto

El boleto de fútbol (`futbol_boleto`) solo aceptaba una selección por partido. El jugador no podía apostar a la vez
quién gana y cuántos goles hay en el mismo encuentro.

Multiplicar las dos cuotas sueltas no sirve, porque los dos resultados están correlacionados: si el favorito gana, es
más probable que haya goles. Pagar el producto le daría al jugador una ventaja sobre la casa.

## Decisión

* Nuevo mercado `combo`, con las selecciones `home_over`, `home_under`, `draw_over`, `draw_under`, `away_over` y
  `away_under`. En el boleto cuenta como UNA selección del partido y sigue la regla de una selección por partido.
* El servidor calcula el precio en `sports.odds.combo_prices` así:
  * cada equipo marca goles con una distribución de Poisson independiente;
  * la λ total sale de la línea de goles (sin margen);
  * el reparto local/visitante se ajusta para reproducir el 1X2 sin margen;
  * la probabilidad conjunta se suma sobre una malla de marcadores de 0 a 20.
* El margen es el mayor entre el del 1X2, el de la línea de goles y 4 %, más 3 % por el riesgo del modelo, con un tope
  de 20 %.
* El precio nunca supera el producto de las dos cuotas sueltas ni 50,00. No se ofrecen las combinaciones imposibles
  (por ejemplo, "gana el local y menos de 0,5 goles") ni las que pagarían menos de 1,01.
* Es la versión 1.1.0 del juego. La 1.0.0 sigue publicada e inmutable y rechaza los combos.
* Lo que hace la base (migración `0018_ganador_y_goles`):
  * exige que la ronda sea 1.1.0 o posterior;
  * exige que la cuota 1X2 y la línea de goles sean las vigentes;
  * pone el techo del precio: nunca más que el producto de las dos cuotas, aunque el servidor esté comprometido;
  * al liquidar, da por ganado el combo solo si aciertan el resultado y los goles.
* El verificador de rondas (`game_engine.verify`) compara también la línea de goles de cada combo.

## Consecuencias

* En la interfaz, al tocar el ganador y luego "Más/Menos de X", los dos se juntan en una sola selección con su propia
  cuota. Si la combinación no se ofrece, se avisa y no se agrega.
* La base solo comprueba el techo, no el precio exacto. Si el servidor estuviera comprometido podría cobrar de menos
  (contra el jugador), pero nunca pagar de más.
* Pruebas:
  * `tests/unit/test_sports_slip_game.py`: precio, combos imposibles, resultado y versiones;
  * `tests/integration/test_sports_combo.py`: compra, liquidación, rechazos y el techo en la base.
