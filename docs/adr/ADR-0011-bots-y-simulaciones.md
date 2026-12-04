# ADR-0011 · Bots de póker y simulaciones (H12)

Fecha: 2026-11-29. Estado: aceptado dentro de la autorización de H12.

## 1. Los bots se quedan en «Contra bots»; las mesas entre personas siguen sin bots

H12 pedía permitir bots en las mesas de H11 **si era viable y seguro** sin crear una arquitectura paralela, y sin
cambiar reglas económicas (D-01…D-20) ni crear billeteras.

En una mesa de H11 cada asiento es una ronda con la compra reservada en la billetera de su dueño, y la base exige que la
suma de las fichas de la mesa sea igual a la suma de las compras. Para sentar un bot ahí solo había dos caminos:

| Camino | Por qué se descartó |
|---|---|
| Dar billetera y saldo a las cuentas de bots | Obliga a emitir créditos para cuentas que no son personas: una operación económica nueva, prohibida sin aprobación |
| Meter fichas «de la casa» en la mesa sin compra | Rompe la conservación de fichas que la base exige y mezcla dinero de la casa con el de personas |

**Decisión:** no se integran en las mesas entre personas. Se aplica la instrucción de detenerse en ese punto,
documentarlo y no hacer el cambio. Los bots mejorados se usan en la modalidad **«Contra bots»** (H8), que ya tiene una
economía aprobada: una ronda por sesión de la persona (reserva al sentarse, una liquidación al levantarse) y fichas de
la casa para los bots, sin billetera. Las dos modalidades son pestañas de la misma pantalla de Póker.

Además, las mesas entre personas ahora **rechazan en el servidor** cualquier cuenta `users.is_bot` (403), y un contrato
de importaciones impide que el módulo multijugador importe los bots.

## 2. Cómo se garantiza que un bot no hace trampa

* La única entrada es `BotView`: sus dos cartas, las comunitarias abiertas y datos públicos.
* `bots`, `bot_equity` y `tendencies` son módulos puros: no importan el motor de reglas, la base, la billetera ni el
  generador de las cartas (contrato de import-linter y prueba estática).
* Prueba de invariancia: se intercambian las cartas ocultas y futuras y la decisión no cambia.
* El azar del bot (variar estilo, sortear escenarios) es una fuente aparte de la que reparte las cartas.
* El bot solo propone; `legalize` y las reglas validan, y el servidor aplica la jugada como cualquier otra.
* Las tendencias salen de los registros de las últimas 30 manos **terminadas** de esa sesión.

## 3. Versionado del juego

Las especificaciones publicadas son inmutables. El comportamiento de los bots forma parte de la especificación, así que
Póker contra bots pasa a **game_version 1.1.0**. Las reglas y la tabla de pagos siguen en 1.0.0. La 1.0.0 queda
registrada y **deshabilitada**, con su huella idéntica a la publicada, para verificar el historial. Una sesión abierta
en 1.0.0 se puede recuperar y terminar.

## 4. Simulaciones fuera del casino

`backend/tools/sim` no entra en la imagen de ejecución, no tiene rutas HTTP, no importa base de datos, billetera, red ni
autenticación, y se niega a correr con `APP_ENV=production`. Se ejecuta en un contenedor sin red, sin secretos, con el
código en solo lectura y con límites de CPU, memoria y procesos.

Usa su propio generador sembrado (`SecureRng` sobre una fuente derivada con SHA-256 de la semilla de prueba). El
generador de las partidas reales no se toca ni se puede sembrar desde fuera.

Cada comprobación declara su tipo:

| Tipo | Qué demuestra |
|---|---|
| exacta | Enumeración o cálculo con fracciones; no depende de la muestra |
| integridad | Cada ronda coincide con una implementación independiente |
| estadística | La muestra es compatible con la teoría (\|z\| ≤ 4.5, χ² con p ≥ 0.0001) |
| perfiles | Comportamiento de los bots; **no** valida ninguna ventaja de la casa |

Pasar una prueba estadística no demuestra que algo sea correcto: solo que la muestra no lo contradice.

## Consecuencias

* No hay mesas mixtas de personas y bots. Habilitarlas requiere que tú apruebes antes una regla económica nueva.
* El póker contra bots no tiene RTP: el resultado depende de cómo juega cada quien.
* Cambiar la lógica de un bot en el futuro exige otra versión del juego.
