# ADR-0007 · Sesiones de póker sobre H3 y doble aprobación impuesta por la base de datos

Fecha: 24-nov-2026 · Estado: aceptada (H8)

## 1. Sesiones de póker
**Problema.** El ledger de H2 admite una apuesta (`bet_place`) y un cierre por reserva, y una transacción contable por transacción de PostgreSQL. En póker hay muchas apuestas por sesión y varios botes.

**Decisión.** Una sesión de mesa es **una** ronda del motor H3 (`poker` / `holdem_nl_bots`, apuesta = buy-in): se reserva al sentarse y se liquida **una sola vez** al levantarse, con pago = fichas finales. Las fichas de la mesa no son créditos aparte: son el estado de esa reserva. Cada mano se guarda con sus acciones (solo inserción) y se reconstruye de forma determinista. El juego se marca como *gestionado*: los endpoints genéricos no pueden apostarlo ni reembolsarlo.

**Consecuencias.** No hay economía paralela ni cambios en el ledger. Los créditos de la sesión siguen como reservados hasta levantarse. Una mesa abandonada se cierra con la recuperación del motor: el jugador se retira de la mano y cobra sus fichas; lo apostado y perdido no se reembolsa.

**Azar y D-06.** La baraja de la mano *k* sale de `HMAC(semilla, "vogel-poker-v1" ‖ nonce ‖ k)` con el generador de H3. No se guarda la baraja. Con la semilla revelada (y la mesa cerrada) se pueden reconstruir todas las cartas, incluidas las que los bots retiraron sin mostrar: es inherente a que sea verificable.

## 2. Doble aprobación (H2-10)
**Problema.** Un control solo en el panel o en la API no protege contra un error de código o una llamada directa.

**Decisión.** Un disparador diferido en PostgreSQL rechaza cualquier transacción `admin_adjust` o `reversal` que no tenga una solicitud `admin_requests` **ejecutada**, decidida por un administrador distinto del solicitante y que coincida en usuario, importe y transacción revertida. Otro disparador hace inmutables los datos de la solicitud, impide reutilizarla y exige administradores activos. La aprobación presenta la huella SHA-256 de lo revisado y el servidor la recalcula. La API exige además sesión con MFA, permiso, CSRF y verificación reciente.

**Límites.** La base no puede saber si dos cuentas son de dos personas distintas. Quien controle el rol de la aplicación podría fabricar una solicitud con los identificadores de dos administradores reales; esto protege contra errores y abuso por la aplicación, no contra el compromiso del servidor. Los administradores solo se crean por línea de comandos.

**Pruebas.** Para no reescribir las pruebas contables de H2–H7, que publican ajustes directamente, la base **de pruebas** instala un autoaprobador (`aaa_test_autoapprove`, solo en `tests/conftest.py`; ninguna migración lo crea). Las pruebas de aprobación lo desactivan y trabajan con la misma configuración que producción.
