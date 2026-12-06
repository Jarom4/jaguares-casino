# ADR-0014 · Compra de fichas con Mercado Pago (Checkout Pro)

Fecha: 2026-12-04. Estado: aceptado (lo pidió el equipo para el proyecto escolar).

## Regla principal

**Solo entra dinero.** No existe ninguna ruta para retirar, cobrar premios en dinero ni cambiar fichas por dinero. Las
fichas compradas valen lo mismo que las de regalo y se quedan en el casino. Una prueba (`test_no_existe_ruta_de_retiro`)
lo comprueba.

## Decisión

* Checkout Pro: el jugador paga en la página de Mercado Pago; el casino nunca ve datos de tarjeta.
* Paquetes fijos en pesos (por defecto 50, 100 y 200) y 1 peso = 20 fichas; máximo 500 pesos por cuenta en 24 horas
  (cuentan las compras acreditadas y las pendientes de los últimos 35 minutos; la preferencia vence a los 30).
  Límite de 10 intentos de compra por hora.
* Configuración por **variables de entorno** en `.env` (fuera de git; ver `.env.example`): `MP_ACCESS_TOKEN` (solo lo
  recibe la pasarela `payments`; vacío = compra desactivada), `MP_MODO` (prueba/real), `MP_WEBHOOK_SECRET`,
  `SITIO_URL_PUBLICA`, `FICHAS_POR_PESO`, `PAQUETES_MXN`, `MAX_DIARIO_MXN`. Es una excepción pedida a la regla de
  «secretos en archivos» del resto del proyecto.
* Tabla `chip_purchases` (migración 0019): id aleatorio, jugador, pesos, fichas, estado
  (pendiente/acreditada/rechazada/devuelta), id del pago de Mercado Pago **único**, fechas.
* La preferencia lleva `external_reference` = id de la compra y `back_urls` a `/billetera?compra=<id>`.
  `notification_url` y `auto_return` solo si la URL pública es https (y no es localhost, porque Mercado Pago no puede
  avisar ahí). Se usa siempre `init_point`: con credenciales de un vendedor de prueba, `sandbox_init_point` falla («algo anduvo mal»). En modo prueba se paga con el comprador de prueba en una ventana de incógnito.
* **El navegador nunca dice cuánto se pagó ni si se aprobó.** Solo pide «revisa mi compra X». El servidor busca el pago
  en la API (`/v1/payments/search?external_reference=` o `/v1/payments/{id}`) y acredita solo si `status = approved`,
  `currency_id = MXN`, monto exacto del paquete y `external_reference` = esa compra.
* Una sola acreditación: el asiento `chip_purchase` tiene clave única por compra, se hace en la misma transacción que
  marca la compra acreditada, y la base (`ledger_grammar`) rechaza cualquier asiento sin compra acreditada detrás.
* Webhook público `POST /api/pagos/webhook`: sin sesión ni Origin; valida `x-signature` si hay `MP_WEBHOOK_SECRET`
  (HMAC-SHA256 de `id:{data.id};request-id:{x-request-id};ts:{ts};`) y solo usa `data.id` para volver a consultar.
* `refunded` / `charged_back`: asiento `chip_purchase_refund` que retira las fichas de esa compra del disponible y luego
  del excedente. Si ya se gastaron, retira lo que quede (nunca saldo negativo ni deuda) y lo anota en `chips_removed`.

## Consecuencias

* En la compu, sin URL pública, no llegan avisos: el regreso desde Mercado Pago y el botón «Revisar» cubren ese caso.
* `MP_MODO=real` cobra dinero de verdad. Un casino con dinero real en México necesita permiso de la SEGOB y Mercado
  Pago no lo acepta sin él (ver ADR-0012). Para el proyecto escolar usar siempre `prueba`.
* La compra de prueba con Stripe (ADR-0012) sigue existiendo aparte; queda desactivada mientras no tenga clave.
