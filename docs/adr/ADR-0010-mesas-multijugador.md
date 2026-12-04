# ADR-0010 · Mesas de póker entre personas

Fecha: 25-nov-2026 · Estado: aceptada (H11)

## 1. Economía: una ronda del motor por asiento
**Problema.** El ledger admite una transacción contable por transacción de PostgreSQL y cada ronda de H3 pertenece a un jugador. Una mano entre varias personas mueve créditos entre ellas. No se debía tocar el ledger ni crear liquidaciones paralelas.

**Decisión.** Sentarse es una ronda del motor (`poker_mesas`) con **una reserva** por la compra (`build_reserve`). Durante el juego las fichas solo cambian de dueño dentro de la mesa. Levantarse es **una liquidación** (`build_settle`) con pago = fichas del asiento. La cuenta `house` hace de contrapartida y, sumados los asientos de una mesa cerrada, su resultado neto es cero (no hay comisión).

**Garantía en la base.** Un disparador diferido exige en cada mesa `suma(fichas de todos los asientos) = suma(compras)`; un asiento solo se cierra con su ronda liquidada por sus fichas; una ronda de mesa con asiento nunca se reembolsa ni falla. Una mano solo puede cerrarse si conserva las fichas.

**Consecuencias.** No se reserva «por mano»: la compra reservada cubre todas las apuestas (mesa de fichas, como en H8). La billetera muestra como reservada la **compra**, no las fichas actuales. El resultado de una mano llega a la billetera al levantarse.

**Orden de bloqueos:** monedero → mesa. Las jugadas solo bloquean la mesa; sentarse y liquidar, ambos.

## 2. Registro aparte, mismas reglas
La modalidad se registra como `poker_mesas / holdem_nl_humanos`, porque su ronda significa otra cosa que la de la mesa contra bots y así H8 no cambia. Usa **las mismas** reglas (`rules.Hand`), evaluador y niveles: no hay un segundo juego de póker.

## 3. Azar y D-06
**Problema.** La semilla de H3 es de cada jugador, que puede revelarla cuando no tiene rondas abiertas: usarla permitiría conocer cartas ajenas.

**Decisión.** Cada mano tiene su propia semilla de 32 bytes del CSPRNG del servidor, con compromiso SHA-256 visible antes de jugar, guardada cifrada (AES-256-GCM, ligada a mesa y mano). La baraja usa el esquema `vogel-rng-v1` con el número de mano. La semilla se entrega a quien jugó la mano **solo cuando la mesa está cerrada**.

**Compromiso con D-06** («mazo registrado y revelado al cerrar la mano»): el mazo queda registrado (reconstruible) desde que se reparte, pero **se revela al cerrar la mesa, no cada mano**, igual que en H8. Revelarlo tras cada mano enseñaría a los rivales las cartas que otros retiraron mientras siguen jugando. Es una interpretación que conviene que el propietario confirme. Al cerrarse la mesa, quien jugó una mano puede reconstruir toda su baraja: es el precio de que sea verificable.

## 4. Tiempo real
Un único canal WebSocket (`/ws`, ya enrutado por Caddy) **sin autoridad**: el servidor envía a cada conexión la vista de su jugador; el cliente solo puede decir qué mira y «sigo aquí». Las jugadas van por HTTP y reutilizan sesión, CSRF, Origin, límites y errores existentes. Se rechaza antes de aceptar un origen distinto o una sesión no completa; la sesión se revalida cada 5 s.

Las conexiones viven en memoria de **una sola réplica**; el estado vive en PostgreSQL. Con varias réplicas el reloj seguiría siendo correcto (todo se decide con la fila de la mesa bloqueada), pero habría que repartir los avisos.

## 5. Reloj del servidor y políticas
Una tarea del backend avanza las mesas cada segundo. Turno: 30 s; vencido, pasar si se puede y si no retirarse (la regla de H8). Dos turnos seguidos vencidos levantan al jugador. Sin señales 20 s: «desconectado», no recibe manos nuevas; 120 s: se le levanta y cobra su pila. Un reinicio del servidor renueva plazos y presencia. Una mano que no se puede reconstruir se anula (las pilas solo cambian al cerrar una mano) y la mesa se cierra pagando las pilas previas.

## 6. Sin salas privadas
Las mesas las abre y cierra el servidor: en cada nivel hay siempre una con sitio (máximo 4 por nivel). No hay anfitrión, creación manual, códigos ni invitaciones.
