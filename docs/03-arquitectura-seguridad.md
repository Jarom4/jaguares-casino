# 03 · Arquitectura integral de seguridad

> Aviso: GLI-19 y las reglas de la UK Gambling Commission están pensadas para casinos con dinero real y licencia. VOGEL CASINO usa solo créditos virtuales, así que se usan como **referencia de buenas prácticas**, sin pretender certificación. Los números de requisito exactos se confirman contra los textos oficiales en la Fase 0.

## 1. Mapa de referencias

| Referencia (versión verificada el 2026-11-23, ver `00` §3) | Qué aporta aquí |
|---|---|
| OWASP ASVS **5.0.0** (may-2025) | Lista de verificación principal: autenticación, sesiones, control de acceso, validación, API, WebSocket, registros. Nivel objetivo: **L2** en general, **L3** en billetera y administración |
| OWASP Top 10 **2025** | Control de acceso roto (A01), configuración incorrecta (A02), cadena de suministro (A03), criptografía, inyección, diseño inseguro, autenticación, integridad (A08), registro y alertas, manejo de condiciones excepcionales (A10). Cada categoría se enlaza a pruebas concretas |
| NIST SSDF SP 800-218 **v1.1** (final; v1.2 sigue en borrador) | Proceso: requisitos de seguridad, revisión de diseño, revisión de código, pruebas, gestión de vulnerabilidades |
| NIST SP 800-63B-**4** (final, jul-2025) | Contraseña como único factor: **mínimo 15 caracteres**, aceptar al menos 64, sin reglas de composición; lista de contraseñas filtradas; sin rotación periódica forzada; autenticadores resistentes a phishing para administradores |
| GLI-19 **v3.0** (v4.0 es solo borrador) | Ideas: RNG con pruebas estadísticas, integridad del software de juego, registros de eventos, control de acceso, segregación de funciones |
| UKGC RTS (actualizado 31-oct-2025) | Ideas: resultados justos y aleatorios, historial de jugador, límites y herramientas de juego responsable, reloj sincronizado |

## 2. Capas de defensa

### 2.1 Borde (Caddy)
TLS siempre (HSTS), cabeceras: CSP con nonce, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, `frame-ancestors 'none'`. Límite de tamaño de cuerpo y timeouts. Un solo origen para web, API y WS.

### 2.2 Identidad y sesiones
- Contraseñas con **Argon2id**; **mínimo 15 caracteres** mientras la contraseña sea el único factor (verificado en el texto oficial de NIST SP 800-63B-4), aceptar al menos 64, sin reglas de composición, sin caducidad forzada, permitir pegar, comparar con lista de contraseñas filtradas.
- Sesión **de servidor**: token aleatorio de 256 bits en cookie `__Host-` (`HttpOnly`, `Secure`, `SameSite`), solo el hash en BD, rotación en login/escalado, caducidad absoluta e inactiva, revocación inmediata.
- Jugadores: MFA opcional (TOTP). **Administradores: MFA obligatorio**, WebAuthn preferido; códigos de recuperación guardados con hash.
- Recuperación de cuenta con tokens de un solo uso y respuesta uniforme.

### 2.3 Autorización
Política central (deny by default). Roles `player/support/admin/superadmin` con permisos finos. El identificador del usuario siempre sale de la sesión. Acciones sensibles piden reautenticación y, para créditos, **doble aprobación**.

### 2.4 API y validación
Pydantic estricto con `extra=forbid`, límites en todos los enteros y cadenas, `idempotency_key` en toda operación con créditos, rate limit en Redis (token bucket atómico en Lua), errores uniformes sin detalles internos.

### 2.5 WebSocket
Ticket de un solo uso (~30 s), verificación de `Origin`, mensajes con esquema y secuencia, tamaño y frecuencia limitados, conexiones máximas por usuario/IP, latido, autorización por canal, cierre ante abuso, revocación de sesión que corta el socket.

### 2.6 Billetera y ledger
Doble entrada, importes enteros, tres cuentas por jugador (disponible, reservado, excedente), excedente nunca apostable directamente, append-only con cadena de hashes por monedero, permisos de BD que impiden `UPDATE/DELETE`, transacciones atómicas con bloqueo de fila, idempotencia, conciliación periódica saldo ↔ ledger, ajustes manuales con aprobación de otra persona. La apuesta se debita y la ronda se registra **en la misma transacción**; la liquidación también.

### 2.7 RNG y equidad
- Solo `secrets`/`os.urandom`; el módulo `random` queda prohibido por regla de linter en `game_engine` y `games`.
- Muestreo sin sesgo (rechazo) y barajado Fisher-Yates.
- Juegos instantáneos (dados, plinko, crash, mines, tragamonedas): **provably fair** con HMAC-SHA256 (semilla del servidor comprometida con hash, semilla del cliente, nonce).
- Juegos de mesa multijugador (póker, blackjack, baccarat): barajado con CSPRNG en servidor, registro del orden del mazo cifrado y revelado al cerrar la mano (decisión D-06).
- Pruebas estadísticas y simulaciones masivas de RTP en CI.

### 2.8 Auditoría y monitoreo
`audit_log` append-only con cadena de hashes **por flujo** (usuario, administración, sistema) y puntos de control globales periódicos: todos los movimientos del ledger (con su `ledger_tx_id`, en la misma transacción de BD), autenticación, cambios de rol, acciones admin, ajustes de créditos, cambios de configuración de juegos, eventos de seguridad. Logs JSON con `request_id`, sin secretos ni contraseñas. Métricas Prometheus (errores 4xx/5xx, intentos fallidos, rate limits, desvío de RTP, diferencias de conciliación) y alertas básicas. Reloj del servidor como única hora válida.

### 2.9 Infraestructura y cadena de suministro
Contenedores sin root y con sistema de archivos de solo lectura donde se pueda; Postgres y Redis sin exposición pública; cuentas de BD separadas (migraciones, aplicación, solo lectura, auditoría); secretos fuera de Git; escaneo en CI: gitleaks, Semgrep, Bandit, pip-audit, npm audit, Trivy; Dependabot; acciones de GitHub fijadas por SHA; respaldos cifrados con prueba de restauración.

## 3. Laboratorio de bots

**Bots jugadores (`lab/player-bots`)**: simulan comportamiento normal para pruebas de carga, balance económico y RTP.

**Bots adversarios (`lab/adversary`)**: catálogo de ataques simulados contra el stack local:

| Escenario | Qué intenta | Resultado esperado |
|---|---|---|
| credential-stuffing | Muchos logins con lista de contraseñas | Bloqueo y alerta |
| double-spend | Cientos de apuestas simultáneas con un saldo | Solo las cubiertas por el saldo; ledger consistente |
| replay | Reenviar peticiones y mensajes WS capturados | Rechazo por idempotencia/secuencia |
| tamper | Importes negativos, enormes, decimales, campos extra | 4xx sin efecto |
| idor | Pedir datos o apostar con IDs de otro usuario | 403/404 |
| ws-flood | Inundar mensajes y conexiones | Cierre del socket, servidor estable |
| session-theft | Reusar cookie desde otro contexto/tras revocar | Rechazo |
| csrf / cswsh | Acciones desde otro origen | Rechazo |
| collusion | Cuentas coordinadas en póker | Señales de riesgo generadas |
| multi-account | Altas masivas para bonos | Límites y señales |

**Decisión tuya:** el panel administrativo **solo consulta** los resultados de las ejecuciones (`bot_runs`); no puede lanzarlas. Una ejecución se inicia únicamente desde línea de comandos local y exige: entorno no productivo, confirmación explícita con una frase fija, un token de laboratorio de corta duración, registro previo en la auditoría y un administrador con MFA reciente. Nunca en producción.

Reglas obligatorias: se niega a arrancar si `ENV=production`; red Docker aislada y base de datos de laboratorio propia; solo apunta a hosts de una lista blanca local; cuentas marcadas `is_bot`; interruptor de apagado; cada ejecución queda en `bot_runs`. Nunca se apuntan a servicios de terceros.

## 4. Definición de “terminado” en seguridad (por fase)
Una fase no se cierra sin: pruebas de seguridad de esa fase en verde, escaneos de CI sin hallazgos altos abiertos, elementos de ASVS aplicables marcados con evidencia, y revisión de amenazas actualizada.
