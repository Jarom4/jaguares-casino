# ADR-0012 · Depósitos con tarjeta en modo prueba (Stripe)

Fecha: 2026-12-02. Estado: aceptado (lo pidió el dueño del proyecto para la demostración con el profesor).

## Contexto

El profesor quería depositar desde su tarjeta y que ese depósito fuera su saldo. Con dinero real no se puede: un casino
en México necesita permiso de la SEGOB, y Stripe (como casi todos los procesadores) no acepta apuestas sin licencia. Se
hizo el mismo flujo con Stripe en **modo prueba**: la página de pago es real, pero solo acepta tarjetas de prueba
(4242 4242 4242 4242) y no se cobra nada.

## Decisión

* $1 MXN = 1 crédito. De $10 a $5,000 por depósito y $10,000 por jugador en 24 horas (cuentan los depósitos creados,
  abiertos y pagados; los vencidos y fallidos no).
* Un servicio aparte, `payments` (`backend/app/payments_gateway.py`, solo biblioteca estándar), es el único proceso con la
  clave de Stripe y con salida a Internet. El backend sigue sin salida y le habla por la red interna `pay` con un token
  compartido (`secrets/payments_internal_token.txt`).
* La pasarela solo acepta claves `sk_test_`. Con una clave real se niega a operar, y descarta cualquier respuesta de
  Stripe con `livemode: true`.
* El navegador nunca ve datos de tarjeta: paga en Stripe Checkout. La sesión vence a los 35 minutos.
* Al volver (`/billetera?deposito=<id>`) el servidor consulta la sesión EN Stripe y comprueba jugador, depósito, importe,
  moneda, que esté pagada y en modo prueba. No se fía de la URL de regreso.
* Si la persona paga y cierra la pestaña antes de volver, el depósito se acredita la próxima vez que abre la billetera
  (conciliación de hasta 3 depósitos abiertos, con límite de 6 revisiones por minuto). La misma revisión marca vencidos
  los abandonados para que dejen de ocupar el límite diario.
* El crédito es un asiento nuevo del ledger, `deposit`, contra `issuance`. `ledger_grammar` exige que exista una fila de
  `payment_deposits` pagada del mismo jugador con la misma clave, y el disparador `payment_deposits_guard` impide cambiar
  el importe, el jugador, la sesión o un estado final. La clave de idempotencia es `deposit:<id>`: confirmar varias veces,
  o a la vez, acredita una sola.
* Lo que no cabe bajo el límite de 1,000,000 de fondos jugables va al excedente, igual que los premios.

## Consecuencias

* Para activarlo hace falta una cuenta de Stripe y su clave `sk_test_` en `secrets/stripe_secret_key.txt`. Vacía, la
  billetera muestra «Depósitos aún no activados».
* No hay webhook: el casino no recibe conexiones desde Internet. La conciliación al abrir la billetera cubre ese hueco.
* Para la Fase 3 (nube) habría que permitir el dominio público en la lista de orígenes de la pasarela, que hoy solo
  admite `localhost` e IPv4 privadas.
* Cobrar dinero real exigiría otro ADR, un permiso de juego y un procesador que lo acepte. No está previsto.
