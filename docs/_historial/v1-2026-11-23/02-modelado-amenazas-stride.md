# 02 · Modelado de amenazas (STRIDE)

**Activos a proteger** (por prioridad): A1 integridad de saldos y ledger · A2 integridad de resultados (RNG y reglas) · A3 cuentas y sesiones · A4 cuentas y poderes de administración · A5 disponibilidad del tiempo real · A6 datos personales mínimos · A7 cadena de suministro y CI.

**Atacantes considerados:** jugador tramposo, jugador con varias cuentas, bot automatizado, grupo colusorio (póker), atacante externo sin cuenta, administrador comprometido o malicioso, dependencia comprometida.

**Fronteras de confianza:** navegador ↔ Caddy · Caddy ↔ API/WS · API ↔ PostgreSQL/Redis · usuario ↔ administrador · repositorio/CI ↔ imágenes desplegadas · laboratorio de bots ↔ stack.

Leyenda: **S** Suplantación · **T** Manipulación · **R** Repudio · **I** Divulgación · **D** Denegación · **E** Elevación de privilegios.

## 1. Cliente / navegador

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| C1 | T | Modificar el cliente para enviar resultados o saldos | El servidor ignora cualquier resultado del cliente; solo acepta intenciones (apostar X, pedir carta) |
| C2 | I | XSS roba sesión o manipula la UI | Cookie `HttpOnly`, CSP estricta con nonce, React escapa por defecto, prohibido `dangerouslySetInnerHTML`, Trusted Types donde se pueda |
| C3 | T | CSRF sobre acciones de apuesta o retiro de créditos | Cookie `SameSite`, token CSRF en mutaciones, verificación de `Origin`/`Sec-Fetch-Site` |
| C4 | I | El cliente recibe información oculta (cartas ajenas, mazo, posición de minas, multiplicador futuro de Crash) | Regla de diseño: el servidor solo envía lo que ese jugador puede ver; pruebas que inspeccionan cada mensaje |

## 2. Autenticación y sesiones

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| A1 | S | Credential stuffing y fuerza bruta | Límite por IP y por cuenta, retardo progresivo, bloqueo temporal, mensajes genéricos, contraseñas filtradas rechazadas |
| A2 | S | Robo o fijación de sesión | Token opaco aleatorio, solo su hash en BD, rotación al iniciar sesión y al cambiar privilegios, caducidad absoluta e inactiva, cookie con prefijo `__Host-` |
| A3 | S | Secuestro de cuenta por recuperación débil | Tokens de un solo uso con caducidad corta, respuesta idéntica exista o no el correo, aviso al correo, cierre de otras sesiones |
| A4 | S | Registro masivo (multicuentas, farmeo de bonos) | Límite de registros por IP/dispositivo, verificación de correo, bono con tope y enfriamiento, detección de patrones |
| A5 | E | Fallos de autorización (IDOR: leer o apostar con la billetera de otro) | Autorización en cada endpoint por política central; el `user_id` sale de la sesión, nunca del cuerpo de la petición; pruebas negativas por endpoint |

## 3. API REST

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| R1 | T | Importes negativos, enteros enormes, decimales, NaN, campos extra | Esquemas Pydantic estrictos (`extra=forbid`), enteros acotados, rechazo por defecto |
| R2 | T | Doble envío o repetición de una apuesta | `idempotency_key` obligatoria en operaciones de dinero, restricción única en BD |
| R3 | D | Inundación de peticiones | Rate limit por usuario/IP/endpoint en Redis, tamaño máximo de cuerpo, timeouts en Caddy |
| R4 | I | Errores que filtran detalles internos, enumeración de usuarios | Respuestas de error uniformes, sin trazas al cliente, IDs no secuenciales |
| R5 | T | Inyección SQL | ORM con parámetros, sin SQL concatenado, rol de BD con mínimos privilegios |

## 4. WebSocket (tiempo real)

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| W1 | S | Conexión no autenticada o con sesión robada | Ticket de un solo uso (~30 s) emitido por la API autenticada; se valida al abrir; se revalida si la sesión se revoca |
| W2 | S | Cross-Site WebSocket Hijacking | Lista blanca de `Origin`, ticket obligatorio (la cookie sola no basta) |
| W3 | D | Inundación de mensajes, conexiones masivas, mensajes enormes | Límite de tamaño, de mensajes por segundo, de conexiones por usuario/IP, latido (ping/pong), cierre ante mensajes inválidos |
| W4 | T | Mensajes fuera de turno, repetidos o reordenados | Máquina de estados en el servidor, número de secuencia por mensaje, rechazo de acciones ilegales |
| W5 | T | Carrera de “cash-out” en Crash o de apuesta al cerrar ronda | Orden definido por el servidor (marca de tiempo del servidor), cierre atómico de ronda |
| W6 | I | Suscripción a canales ajenos | Autorización por canal en cada suscripción; canales con nombres no adivinables, pero sin depender de eso |

## 5. Billetera y ledger

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| L1 | T | Condición de carrera: gastar el mismo saldo dos veces | Transacción atómica con bloqueo de fila (`SELECT … FOR UPDATE`), `CHECK balance >= 0`, pruebas de concurrencia con cientos de peticiones paralelas |
| L2 | T | Alterar el historial | Ledger append-only (sin `UPDATE/DELETE` para el rol de la app), cadena de hashes, verificación periódica |
| L3 | T | Saldo desincronizado del historial | Job que recalcula saldos desde el ledger y alerta ante diferencias |
| L4 | R | “Yo no hice esa apuesta” | Cada movimiento enlaza ronda, apuesta, solicitud, IP y actor en la auditoría |
| L5 | E | Un administrador se otorga créditos | Los ajustes manuales exigen aprobación de un segundo administrador (`approval_requests`); nadie aprueba lo propio |

## 6. Motor de juegos y RNG

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| G1 | T | RNG predecible | Solo CSPRNG (`secrets`/`os.urandom`), nunca `random`; prohibido por regla de linter |
| G2 | T | Sesgo estadístico (módulo, barajado incorrecto) | Muestreo por rechazo, Fisher-Yates, pruebas estadísticas (chi-cuadrado) en CI |
| G3 | R | El jugador sospecha que la casa manipula | “Provably fair” en juegos instantáneos: compromiso (hash) de la semilla del servidor + semilla del cliente + nonce; revelación al rotar |
| G4 | T | RTP real distinto del teórico por un error | Simulaciones masivas por juego en CI y monitoreo del RTP real contra el teórico con alerta por desvío |
| G5 | T | Colusión en póker (varias cuentas coordinadas, “chip dumping”) | Señales de riesgo (transferencias anómalas, mismo origen), revisión administrativa, bots adversarios que lo simulan en el laboratorio |

## 7. Administración

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| M1 | S | Toma de cuenta admin | MFA obligatorio (WebAuthn preferido, TOTP alternativa), sesiones cortas, reautenticación para acciones sensibles |
| M2 | E | Un jugador llega al panel | Rutas admin separadas, RBAC con permisos finos, comprobación en el servidor, no solo ocultar botones |
| M3 | R | Admin niega una acción | Auditoría de toda acción administrativa, inmutable y encadenada |
| M4 | I | Exportar datos de jugadores | Mínimo privilegio, registro de consultas masivas, sin PII en exportaciones por defecto |

## 8. Datos e infraestructura

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| I1 | I | Secretos en el repositorio o en logs | `.env` fuera de Git, gitleaks en pre-commit y CI, filtros de redacción en logs |
| I2 | I | Respaldo expuesto | Respaldos cifrados, prueba de restauración programada |
| I3 | D | Caída de Redis o PostgreSQL | Redis desechable (reconstruible); Postgres con respaldo; la app falla cerrada (sin apuestas) ante duda |
| I4 | E | Contenedor con privilegios de más | Usuario no root, sistema de archivos de solo lectura, sin puertos de BD/Redis publicados fuera de localhost |
| I5 | T | Dependencia o imagen comprometida | Versiones fijadas con hashes, Dependabot, pip-audit/npm audit/Trivy en CI, revisión de acciones de terceros en Actions |

## 9. Laboratorio de bots

| ID | Cat. | Amenaza | Mitigación |
|---|---|---|---|
| B1 | E | Un “bot malicioso” se ejecuta contra datos reales o un entorno expuesto | Se niega a arrancar si `ENV=production`, red Docker aislada, base de datos de laboratorio separada, interruptor de apagado |
| B2 | T | Cuentas de bot contaminan estadísticas reales | `is_bot`/`bot_kind` en el modelo, excluidas de métricas de RTP y de rankings reales |
