# 34 · Fase 2: administración, apuestas deportivas y diseño

Fecha: 2026-11-30. Sigue a la Fase 1 (docs/33). No cambia las reglas económicas de los seis juegos (saldo inicial,
bonos, topes, pagos). El proyecto sigue siendo local: no se despliega ni se publica.

## 1. Panel administrativo

`/admin`, con pestañas según los permisos de cada administrador. Todo endpoint exige su permiso en el backend; la
interfaz solo oculta lo que no se puede usar.

| Sección | Qué hace | Permiso | Segundo factor reciente |
|---|---|---|---|
| Usuarios | búsqueda, ficha (saldo, rondas por juego, últimas rondas, eventos de su cuenta, sesiones), revocar sesiones, ajustes con doble aprobación (H8) | `admin.users.read` | revocar y ajustar |
| Suspender / reactivar | suspender cierra todas las sesiones e impide entrar; exige motivo; no se aplica a uno mismo ni a otro administrador | `admin.users.suspend` | sí |
| Monitoreo | base de datos y su revisión, Redis, sesiones, rondas abiertas (y las de más de 15 min), accesos fallidos, ajustes pendientes, últimas acciones administrativas | `admin.reports.read` | no |
| Juegos | catálogo con estado, límites, rondas abiertas, actividad 24 h / 30 días y retorno observado; **pausar / reactivar** (no cambia reglas ni pagos; un juego retirado no se reactiva) | `admin.games.manage` | sí |
| Reportes | 7 / 30 / 90 días: apostado, pagado, resultado de la casa, gráfica diaria, por juego, jugadores con más volumen, cuentas nuevas y suspendidas | `admin.reports.read` | no |
| Deportes | ligas (activar / pausar), exposición por partido (lo que se pagaría con 1, X o 2), anular partido con reembolso, pedir sincronización, registro del proveedor y créditos restantes | `admin.sports.manage` | anular |
| Auditoría (en Usuarios) | verificación de las cadenas de hashes y los puntos de control (H1) | `admin.audit.read` | no |

Cada acción queda en la auditoría encadenada (`admin.user_suspended`, `admin.user_reactivated`, `admin.game_paused`,
`admin.game_enabled`, `admin.sports_event_voided`, `admin.sports_league_*`, `admin.sports_sync_requested`, y también
`admin.user_viewed`). Las suspensiones se anotan además en el flujo del propio usuario.

## 2. Apuestas deportivas

### 2.1 Proveedor: The Odds API

Se compararon proveedores con datos y cuotas de fútbol verificables. Se eligió **The Odds API** (the-odds-api.com):

- Cuotas reales de muchas casas de apuestas (mercado `h2h` = local / empate / visitante) y marcadores finales.
- Plan gratuito de 500 créditos al mes, sin tarjeta. Clave en la cabecera `x-api-key`.
- Costo: `/sports` y `/events` gratis; `/odds` 1 crédito por región y mercado; `/scores` con días anteriores, 2.
- Cada respuesta informa los créditos usados y restantes (`x-requests-*`), y se guardan en el registro.
- Sus términos permiten mostrar los datos en una aplicación propia; no se redistribuyen como fuente de datos.

Presupuesto: 3 ligas (Liga MX, Premier League, LaLiga). Las cuotas se piden cada 8 h (≈ 270 créditos al mes) y los
resultados cada 3 h solo mientras haya boletos esperando. Se guarda una reserva de 25 créditos: por debajo no se piden
cuotas.

### 2.2 Arquitectura

- Servicio nuevo `sports-sync`: es el **único contenedor con salida a Internet** (red `egress`) y solo habla con el host
  del proveedor por HTTPS, rutas `/v4/`, máximo 8 MB por respuesta.
- Usa el rol de base de datos `vc_sports`: es el único que escribe ligas, partidos, cuotas y resultados.
- La aplicación (`vc_app`) solo lee esos datos y crea boletos, anulaciones y solicitudes de sincronización.
- Si no hay clave, el sincronizador no llama a nadie y anota «sin clave» cada 6 h.
- **No hay partidos ni cuotas inventados.** Los datos sintéticos de las pruebas («Prueba Local» / «Prueba Visita»)
  solo existen en la base de pruebas.

### 2.3 Cuota del casino

Mediana baja de los precios decimales de las casas, truncada a centésimas. Exige al menos 2 casas con los tres
resultados y precios entre 1.01 y 50.00. Se guarda la fuente (precios por casa) y su huella SHA-256, de modo que la
cuota se puede recalcular después.

### 2.4 Boleto

Un boleto es una ronda del motor (`futbol_1x2` / `partido_1x2` 1.0.0) más una fila en `sports_tickets`.

| Regla | Valor |
|---|---|
| Importe | 10 a 5 000 créditos, entero |
| Cierre | 2 minutos antes del inicio |
| Antigüedad máxima de la cuota | 12 h |
| Cuota cambiada | 409 `odds_changed`: la interfaz muestra la nueva y pide confirmar de nuevo |
| Boletos abiertos | máximo 30 por jugador |
| Ganancia | `importe × cuota / 100`, hacia abajo |
| Sin resultado en 72 h o partido anulado | reembolso del importe |

### 2.5 Controles de integridad (en la base de datos)

- `sports_ticket_guard`: al crear el boleto revisa que el partido esté programado y a más de 2 min, que la liga esté
  activa y no anulada, y que la cuota sea la más reciente, tenga menos de 12 h y coincida con la selección.
- `sports_round_guard`: solo se liquida con el partido terminado y su marcador exacto, y el pago debe ser exactamente
  `importe × cuota / 100` o 0. Solo se reembolsa si el partido está anulado o pasaron 72 h sin resultado.
- Partidos: no se borran, no hay resultado antes del inicio, un resultado no cambia y un partido con boletos no cambia
  de equipos. Cuotas, boletos y anulaciones son solo de inserción.
- La verificación de integridad (`verify`) recalcula cada boleto liquidado; los topes de R1 incluyen `futbol_1x2`
  (pago máximo 50 veces la apuesta).
- El liquidador corre cada 60 s dentro del backend.

## 3. Diseño

Paleta de salón: negro cálido, oro champán, esmeralda y marfil. Títulos en Cormorant Garamond y texto en Manrope.
Logo nuevo (ficha octogonal con la «V»). Cambian la portada (lobby con los siete accesos), el acceso y el registro (dos
paneles), la cabecera, los títulos, los botones, las mesas de los seis juegos (filetes dorados en lugar de cobre y cian),
la página de deportes y el panel. Sin estilos en línea (la CSP no cambia) y sin imágenes externas.

## 4. Pruebas (2026-12-01, proyecto aislado `vcf2`, puertos 9443/9080; el casino local no se tocó)

| Prueba | Resultado |
|---|---|
| Backend completo (pytest) | **1907 pasan, 0 fallan** (18 min). Nuevas: 11 unitarias del proveedor y del boleto, 16 de deportes (compra, idempotencia, cuota cambiada, cierre, saldo, liquidación, pago falso rechazado por la base, anulación, vencimiento a 72 h, permisos de `vc_app`, cuota falsificada, sincronizador sin clave y con proveedor simulado) y 5 del panel |
| Lint backend | ruff, ruff format, mypy (121 archivos), import-linter (10 contratos, 2 nuevos) y bandit: limpios |
| Frontend | `tsc --noEmit` y `next build` sin errores (21 rutas, incluida `/deportes`) |
| Navegador (Playwright, Chromium) | corrida completa 92 de 93; la que falló era la prueba nueva de boleto inventado, que no enviaba la cabecera `Origin` y la protección CSRF la rechazó (403). Corregida la prueba, `f2.spec.ts` pasa 3 de 3 |
| Base aislada | migrada a `0014_deportes_admin`; el sincronizador, sin clave, anota «sin clave del proveedor» y no llama a Internet |

Se ajustaron las pruebas que esperaban exactamente seis juegos registrados: ahora el registro y la publicación
incluyen `futbol_1x2`, pero el catálogo de juegos de casino (`/games`) sigue mostrando seis. La prueba de MFA que falló
una vez (código TOTP en el cambio de paso de tiempo) pasó en la corrida completa siguiente.

## 5. Pendientes y bloqueos

- **Bloqueo: clave del proveedor.** Hace falta registrarse en the-odds-api.com (plan gratuito) y guardar la clave en
  `secrets/odds_api_key.txt`. Es un alta con datos personales y aceptación de términos: la hace el responsable, no el
  asistente. Mientras tanto `/deportes` dice «Esperando al proveedor de datos» y no ofrece cuotas.
- Al aplicarla al casino en marcha: `ops/scripts/provision-sports-role.ps1`, migración 0014 y reconstruir imágenes.
- El nombre del empate («Draw») se toma de la forma documentada de la API; se confirmará con la primera respuesta real.
- Con datos reales se debe revisar una liquidación de punta a punta (partido terminado, boleto ganado y perdido).

## 6. Correcciones tras la revisión (2026-12-01)

- **Registro.** El backend funcionaba (registro → correo → verificación → entrada probados). Había dos problemas de
  interfaz: el botón «Crear cuenta» quedaba gris sin decir por qué hasta tener contraseña de 15 caracteres y la casilla
  de edad, y `/registro` con una sesión abierta redirigía en silencio a `/perfil`. Ahora el botón siempre responde y
  lista lo que falta, y con sesión abierta se muestra un aviso con «Cerrar sesión y crear cuenta».
- **Deportes.** Portada con ilustración de cancha y estado del proveedor, tarjetas de las 3 ligas, vista previa vacía
  de un partido (sin equipos ni cuotas), «Cómo funciona», estados vacíos de boletos y resultados, boleto de muestra y
  tarjeta de la fuente de datos. Sigue sin inventar partidos ni cuotas.
- **Diseño.** Títulos de tarjetas en Cormorant como los de página, baranda de las mesas lacada en negro con filete
  dorado (antes madera café), fondo del blackjack en negro cálido, columnas de los juegos alineadas arriba y texto viejo
  de Perfil actualizado.
- Respaldo previo `backups/vogel-casino-20261201-002658.dump`; imagen anterior `vogel-casino/frontend:pre-f2fix`.
  Solo se reconstruyó el frontend. Prueba en navegador contra el casino local: pasa. Las cuentas `e2e.diag.*`
  quedaron cerradas.
