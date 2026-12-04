# 07 · Arquitectura final consolidada y criterios de seguridad H0–H4

Versión 1 · 2026-11-23. Documento de diseño. **Nada de esto está implementado ni autorizado todavía.**

## 1. Arquitectura final

```
Navegador / PWA (Next.js 16, React 19, TypeScript, Tailwind 4)
        │ HTTPS (certificado local en desarrollo)
   Caddy: TLS, cabeceras, límites de tamaño y tiempo
    ├── /          → Next.js
    ├── /api/*     → FastAPI (REST)
    └── /ws        → FastAPI (WebSocket)
                       │
   Monolito modular Python (FastAPI, Pydantic, SQLAlchemy async, asyncpg)
   core · users · profiles · auth · security · audit · wallet · game_engine
   games/* · multiplayer · bots · admin · notifications · stats · mailer
          │                              │
   PostgreSQL 18 (fuente de verdad)   Redis (desechable)
   ledger de doble entrada            sesiones en caché, rate limit,
   rondas, auditoría, excedentes      tickets WS, presencia, pub/sub
          │
   Mailpit (solo desarrollo) → adaptador de correo configurable en producción

   Perfil aparte: security-lab (bots), red Docker aislada, solo línea de comandos
```

Principios: servidor autoritativo; créditos solo en PostgreSQL; un único origen web; juegos que solo dependen del motor; cuentas de sistema sin fila de saldo caliente; excedentes como cuenta del ledger.

## 2. Decisiones D-01 a D-20
Consolidadas en `04` §A. **Las 20 están aprobadas** (D-09, D-15 y D-20 con tus aclaraciones y condiciones).

## 3. Saldo máximo
Tratamiento definitivo (D-15 y D-20 aprobadas): tope de 1,000,000 sobre fondos jugables `A + R`; premios íntegros; lo que no cabe va a `S`; `S` no se apuesta directamente y el jugador lo libera, de forma atómica e idempotente, por `min(S, holgura)`; clasificaciones por patrimonio total; todo en el ledger y en la auditoría. Análisis en `08`.

## 4. Modelo de datos
Definido en `01` §5 (identidad, billetera y ledger con tres cuentas por jugador, concesiones de créditos, juegos y rondas, social, auditoría). Cambios de esta versión: columna `surplus`, restricción `available + reserved <= 1000000`, tipo de cuenta `player_surplus`, tipo de transacción `surplus_release`, cuentas de sistema sin saldo en fila.

## 5. Economía
Definida en `06` §1.

## 6. Criterios de seguridad que deberán cumplirse en H0–H4

Un hito no se cierra si algún criterio falla o no fue ejecutado. Cada criterio debe quedar con evidencia (resultado de prueba, captura o salida de comando) guardada en `docs/evidencia/`.

### H0 · Estructura e infraestructura
| # | Criterio |
|---|---|
| H0-1 | Ningún secreto en el repositorio; `gitleaks` en pre-commit y CI sin hallazgos |
| H0-2 | `.env` ignorado por Git; `.env.example` sin valores reales |
| H0-3 | PostgreSQL y Redis **no publicados** fuera de `127.0.0.1`; solo Caddy expone puertos |
| H0-4 | Contenedores sin root; sistema de archivos de solo lectura donde sea posible |
| H0-5 | Roles de BD separados: migraciones, aplicación, solo lectura; la aplicación no es superusuario |
| H0-6 | Dependencias fijadas con bloqueo y hashes; `pip-audit`, `npm audit` y Trivy sin hallazgos altos abiertos |
| H0-7 | CI base en verde: ruff, mypy, import-linter, pruebas mínimas |
| H0-8 | Prueba de compatibilidad del conjunto completo de versiones (D-17) y decisión final sobre Python 3.14/3.13 |
| H0-9 | Health checks y procedimiento documentado de arranque, parada y recuperación |
| H0-10 | Repositorio privado (D-10) y acciones de GitHub fijadas por SHA |

### H1 · Usuarios y seguridad base
| # | Criterio |
|---|---|
| H1-1 | Contraseñas con Argon2id; mínimo 15 caracteres, aceptar 64 o más, sin reglas de composición, comprobación contra lista de contraseñas filtradas |
| H1-2 | Sesión de servidor con token opaco, solo hash en BD, cookie `__Host-` `HttpOnly` `Secure` `SameSite`; rotación al iniciar sesión; caducidad absoluta e inactiva; revocación inmediata |
| H1-3 | Límite de intentos y bloqueo temporal con respuestas uniformes; pruebas de fuerza bruta ejecutadas |
| H1-4 | Verificación de correo y recuperación de cuenta con tokens de un solo uso y caducidad corta; respuesta idéntica exista o no el correo |
| H1-5 | RBAC deny-by-default; pruebas negativas de IDOR/BOLA en **cada** endpoint con datos de usuario |
| H1-6 | CSRF y verificación de `Origin` en toda mutación; pruebas ejecutadas |
| H1-7 | MFA obligatorio para administradores (WebAuthn + TOTP + códigos de recuperación); sin acceso admin sin MFA |
| H1-8 | `audit_log` encadenado **por flujo** con puntos de control globales: registro de autenticación, cambios de rol y acciones admin; verificador de las cadenas |
| H1-9 | Validación estricta de entrada (`extra=forbid`, límites); errores uniformes sin detalles internos |
| H1-10 | Cabeceras de seguridad y CSP con nonce; sin `unsafe-inline` |
| H1-11 | Declaración de 18+ guardada con fecha y aviso de créditos virtuales, sin presentarla como verificación de edad |
| H1-12 | Mapeo de controles aplicables de ASVS 5.0 (L2) con evidencia |

### H2 · Ledger y billetera
| # | Criterio |
|---|---|
| H2-1 | Doble entrada con suma cero por transacción (trigger diferido) |
| H2-2 | Restricciones `CHECK`: `available`, `reserved`, `surplus` ≥ 0 y `available + reserved ≤ 1000000` |
| H2-3 | El rol de la aplicación no puede `UPDATE`/`DELETE` en `ledger_*`; el intento directo falla (probado) |
| H2-4 | Idempotencia en toda operación con créditos; reintento sin efecto (probado) |
| H2-5 | Pruebas de concurrencia (cientos de operaciones paralelas) sin saldos negativos ni sobrepasar el tope |
| H2-6 | Pruebas de propiedades (Hypothesis) con la identidad global de conservación y `Δ(A+R+S) = premio − apuesta` |
| H2-7 | Reglas de economía de `06` §1.3 cubiertas por pruebas: bono, recarga, reserva, desbordamiento, liberación |
| H2-8 | Conciliación saldo ↔ ledger y verificación de la cadena de hashes; detecta una alteración introducida a propósito |
| H2-9 | Respaldo y restauración ensayados con resultado verificado |
| H2-10 | Ajustes administrativos con doble aprobación; nadie aprueba lo propio |
| H2-11 | **Concurrencia:** cientos de apuestas, liquidaciones, liberaciones y cobros simultáneos sobre una misma cuenta cerca del tope; al final, ledger y monedero concilian y no se rompe ninguna restricción |
| H2-12 | **Límites:** el tope de `A + R` nunca se supera por ninguna vía (premio, reembolso, bono, recarga, liberación, ajuste admin, SQL directo); montos de 0, negativos y desbordamiento de entero rechazados |
| H2-13 | **Premios:** el premio siempre se acredita íntegro (`a_A + a_S = premio`); casos fijos de `08` §4 como pruebas de regresión; premio justo en el límite, uno por encima, y premio mayor que la holgura |
| H2-14 | **Liberaciones:** atómicas, idempotentes (reintento con la misma clave no mueve créditos), nunca superan `min(S, holgura)`, `S` nunca se apuesta directamente; cada movimiento tiene su evento de auditoría con `ledger_tx_id` en el mismo `COMMIT` |
| H2-15 | **Recargas y bonos:** la recarga solo con `A + R + S = 0` y sin apuestas abiertas, 1 cada 12 h y 3 por semana; el bono solo con holgura ≥ 1,000 y sin gastar enfriamiento si no cabe; sin doble cobro con solicitudes simultáneas |
| H2-16 | **Clasificaciones:** el cálculo usa `A + R + S` y excluye bots y cuentas suspendidas |

### H3 · Motor central, RNG y Dados
| # | Criterio |
|---|---|
| H3-1 | Solo `secrets`/`os.urandom`; `random` prohibido en `game_engine` y `games` por regla de linter |
| H3-2 | Muestreo sin sesgo; pruebas estadísticas (chi-cuadrado) ejecutadas |
| H3-3 | Equidad comprobable: compromiso de la semilla del servidor, semilla del cliente, nonce; verificación independiente posible |
| H3-4 | El resultado y el premio se calculan solo en el servidor; el cliente solo envía intenciones |
| H3-5 | Máquina de estados de ronda con transiciones válidas; las inválidas se rechazan |
| H3-6 | Cada apuesta reserva créditos y se liquida o reembolsa en transacción atómica; cancelación de rondas vencidas |
| H3-7 | Simulación de millones de rondas de Dados: RTP observado dentro del margen esperado del RTP teórico del 99 % |
| H3-8 | Apuesta mínima/máxima y probabilidad válida aplicadas en el servidor |

### H4 · Frontend base y piloto visible
| # | Criterio |
|---|---|
| H4-1 | CSP estricta sin `unsafe-inline`; sin `dangerouslySetInnerHTML` |
| H4-2 | El cliente nunca calcula resultados, saldos ni fechas de bonos |
| H4-3 | Cookies no accesibles desde JavaScript; sin tokens en `localStorage` |
| H4-4 | La interfaz muestra disponible, reservado y excedente por separado, y el aviso de créditos virtuales y de edad |
| H4-5 | Pruebas E2E (Playwright) de registro, login, cierre de sesión, billetera y una partida de Dados |
| H4-6 | Estados de carga, error y desconexión visibles; sin mensajes con detalles internos |
| H4-7 | PWA instalable que no cachea datos de cuenta ni respuestas de apuestas |
| H4-8 | Accesible con mouse, teclado y táctil; verificado en escritorio y móvil |

### Después de H4
**Parada.** Revisión contigo del piloto y nueva autorización antes de H5.

## 7. Lo que no se afirma
Ninguna prueba descrita en este documento ha sido ejecutada. No se afirma que el sistema sea invulnerable.
