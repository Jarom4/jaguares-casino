# 13 · Resultados de H1 (base funcional: usuarios, autenticación y seguridad desde el primer día)

Fecha: 2026-11-24 (UTC). Alcance autorizado: **solo H1**. Proyecto exclusivamente local (`localhost`), sin remoto Git, sin servicios externos.
Evidencia: `docs/evidencia/h1/` (`pytest-backend.txt`, `playwright.txt`, `e2e/capturas/*.png`, `semgrep.txt`) y `docs/evidencia/h0/` (escaneos y verificación de infraestructura, reejecutados).

## 1. Veredicto
**H1 está construido y verificado tras la fase de cierre: 11 criterios APROBADOS y 1 PARCIAL** (H1-1: sin corpus de contraseñas filtradas, por la regla de proyecto local), 0 fallidos. No quedó ningún CRITICAL abierto. **D-11 (WebAuthn) ya está implementado** y probado con autenticador de software y con el autenticador virtual de Chromium (nunca con una llave física). Detalle de la fase de cierre en §12.

## 2. Funcionalidades construidas (todas conectadas y probadas; nada simulado)
| Área | Qué hace |
|---|---|
| Registro | Correo + alias público + contraseña + declaración de mayoría de edad (18+, no es verificación de edad). Respuesta **idéntica** exista o no el correo; si existe, ese correo recibe un aviso (sin token) |
| Verificación de correo | Enlace de un solo uso con token en el **fragmento** (`#token=…`: no llega a Caddy ni al servidor), caduca en 1 h. Sin verificar no hay sesión |
| Inicio y cierre de sesión | Sesión de servidor con token opaco, cookie `__Host-vc_session` (`HttpOnly`, `Secure`, `SameSite=Lax`), rotación al entrar, revocación inmediata, caducidad inactiva (30 min / admin 15) y absoluta (12 h / admin 8) |
| Recuperación y cambio de contraseña | Enlace de 30 min de un solo uso; al restablecer o cambiar se cierran las demás sesiones; la política se valida **antes** de gastar el enlace |
| Perfil y sesiones | Alias (3 cambios/día) y avatar de lista cerrada; lista de sesiones activas, cerrar una propia o todas las demás |
| Roles y permisos | RBAC en base de datos (`player`, `admin`), permisos finos, *deny-by-default*, siempre decididos en el servidor |
| MFA | TOTP (RFC 6238) + 10 códigos de recuperación de un solo uso. **Obligatorio para administradores** (sesión restringida hasta configurarlo). Opcional para jugadores. *Step-up* con MFA reciente (≤10 min) para acciones sensibles |
| Administración mínima | Listar usuarios (paginado), revocar las sesiones de un usuario (con step-up) y verificar la cadena de auditoría |
| Auditoría | Registro encadenado por flujo + puntos de control globales + verificador (CLI y panel) |
| Frontend | Identidad grafito/cian/cobre/blanco frío; portada honesta (separa "ya funciona" de "todavía no disponible"), entrar, registro, verificación, recuperar/restablecer, MFA, perfil, administración; responsive (comprobado a 390 px), navegación móvil, estados de carga/error, accesible por teclado |

## 3. Arquitectura implementada
```
Navegador ── HTTPS ──> Caddy (único puerto publicado, 127.0.0.1:8443)
                         ├─ /            -> Next.js 16 (SSR; proxy.ts = CSP con nonce por petición)
                         ├─ /api/*       -> FastAPI (REST /api/v1)
                         └─ /mailpit/*   -> Mailpit (basic auth, solo desarrollo)
FastAPI: api/ (routers, deps) -> modules/{auth, users, security(rbac, csrf, ratelimit), audit, mailer} -> db (SQLAlchemy async, rol vc_app)
PostgreSQL 18 (Alpine): users, profiles, roles, permissions, role_permissions, user_roles, sessions, email_tokens,
                        mfa_credentials, recovery_codes, audit_log, audit_checkpoints
Redis: contadores de intentos (datos desechables, falla CERRADO)
Migraciones: Alembic con el rol vc_migrator (contenedor puntual `migrate`, perfil `tools`)
```
- Next.js lee la sesión **en el servidor** (`getMe()` consulta `/api/v1/me` con la cookie) y entrega la identidad al cliente por contexto; el cliente nunca decide permisos.
- Las reglas de dependencia entre módulos se hacen cumplir con import-linter (3 contratos, en verde).
- `wallets`, ledger, juegos y bots **no existen** (límite de H1 respetado). Las tablas de `users` conservan `is_bot`/`bot_kind` del modelo aprobado.

## 4. Endpoints (`/api/v1`)
Públicos: `POST auth/register`, `auth/verify-email`, `auth/resend-verification`, `auth/login`, `auth/forgot-password`, `auth/reset-password`; `GET /api/health`, `/api/ready`.
Con sesión: `POST auth/logout`, `auth/mfa/verify`; `GET me`; `PATCH me/profile`; `POST me/password`; `GET me/sessions`; `DELETE me/sessions/{id}`; `POST me/sessions/revoke-others`; `POST me/mfa/step-up`, `me/mfa/totp/enroll`, `me/mfa/totp/confirm`.
Administración (permiso + sesión con MFA): `GET admin/users`, `POST admin/users/{id}/sessions/revoke`, `GET admin/audit/verify`.
Toda mutación exige `Origin` exacto; las autenticadas, además, el token CSRF por sesión.

## 5. Pruebas ejecutadas y resultados reales
| Prueba | Resultado |
|---|---|
| Backend (pytest) contra **PostgreSQL, Redis y Mailpit reales** en Docker (base `vogel_casino_test`, aislada) | **91 aprobadas, 0 fallidas** (`pytest-backend.txt`) |
| E2E (Playwright + Chromium, a través de Caddy en `https://localhost:8443`) | **13 aprobadas, 0 fallidas** (`playwright.txt`); capturas en `e2e/capturas/` |
| ruff (check + format), mypy estricto (59 archivos), import-linter (3 contratos), bandit | Todas **OK** |
| Semgrep (265 reglas: python, OWASP Top 10, typescript, react, secrets; `--metrics=off`) | **0 hallazgos** en 93 archivos |
| pip-audit (3 bloqueos), npm audit (frontend y E2E) | **0 vulnerabilidades** |
| Trivy imágenes HIGH/CRITICAL | backend 0 · frontend 0 · postgres 0 · redis 0 · mailpit 0 · **caddy 1 HIGH** (go-jose v3, residual aceptado por ti con condiciones, ver §7) |
| Trivy configuración (Dockerfiles) | 0 fallos |
| Infraestructura H0 reejecutada (`verify-h0.ps1`) | **105 PASA, 0 FALLA** |
| gitleaks sobre el historial y hook de pre-commit | Sin hallazgos |

**Qué cubren las pruebas de seguridad** (todas ejecutadas): acceso no autorizado a **cada** endpoint protegido (11) y a administración por rol insuficiente; IDOR/BOLA (cerrar la sesión de otro = mismo 404 que inexistente o malformada; `/me` ignora identificadores enviados); escalamiento (roles/status/`user_id` inventados → 422, cabeceras `X-Role` ignoradas, admin sin MFA sin permisos); sesiones revocadas, robadas y rotadas; caducidad inactiva y absoluta; token nunca en claro en BD; fuerza bruta (bloqueo uniforme para cuentas reales e inexistentes, `Retry-After`, límite por IP); CSRF (sin Origin, Origin ajeno o con sufijo, sin token, token de otra sesión, cookie válida desde otro origen); XSS (alias HTML rechazado y sin inyección; cada `<script>` con nonce y cero violaciones de CSP en el navegador); MFA (reutilización de TOTP, código de recuperación de un solo uso, límite de intentos, secreto cifrado en BD, step-up); tokens de correo (un solo uso, caducidad, propósito, hash en BD); auditoría (cadena válida, `UPDATE/DELETE/TRUNCATE` rechazados incluso para el dueño, y **manipulación detectada** por el verificador y por los puntos de control); privilegios de BD (la app sin DDL ni DELETE; el rol de solo lectura no ve `password_hash`, tokens ni secretos); registros sin contraseñas ni tokens; Redis caído = autenticación **cerrada** (503); errores internos sin detalles; Caddy no registra cookies ni tokens (`Cookie: REDACTED`; 0 valores de sesión o token en 2,103 líneas de registro).

## 6. Criterios de H1 (documento 07)
| # | Criterio | Estado | Evidencia y motivo |
|---|---|---|---|
| H1-1 | Argon2id; ≥15 caracteres; aceptar ≥64; sin composición; contraseñas filtradas | **PARCIAL** | Argon2id (m=19 MiB, t=2, p=1), mínimo 15, máximo 128, sin composición; tras el cierre: lista local ampliada con reglas contextuales (correo, alias, nombre del casino), sustituciones tipo "leet", palabras comunes, repeticiones, secuencias y caminatas de teclado (`test_password_policy.py`, `test_passwords_netinfo.py`). **Sigue sin haber corpus de contraseñas filtradas** (consultar uno externo está prohibido por la regla de proyecto local; ASVS 6.2.4 y 6.2.12 quedan PARCIAL) |
| H1-2 | Sesión opaca, hash en BD, cookie `__Host-`, rotación, caducidades, revocación | **APROBADO** | Pruebas de logout/robo/rotación/caducidad/hash; atributos de la cookie verificados en el navegador |
| H1-3 | Límite de intentos y bloqueo con respuestas uniformes | **APROBADO** | Rediseñado en el cierre: límites combinados cuenta+IP, cuenta, IP y por operación; IPv6 por /64; identificadores normalizados; una IP no bloquea a la víctima desde otra (`test_ratelimit.py`, 9 pruebas; E2E de bloqueo) |
| H1-4 | Verificación y recuperación con tokens de un solo uso y respuesta idéntica | **APROBADO** | Pruebas de registro/forgot/resend uniformes y de tokens. Limitación menor: el tiempo de `forgot-password` no se iguala entre cuenta existente e inexistente (R-6) |
| H1-5 | RBAC deny-by-default; IDOR/BOLA en cada endpoint con datos de usuario | **APROBADO** | 11 endpoints parametrizados + BOLA + `/me` |
| H1-6 | CSRF y Origin en toda mutación | **APROBADO** | 5 pruebas de API + prueba en el navegador |
| H1-7 | MFA obligatorio para administradores (WebAuthn + TOTP + recuperación); sin acceso admin sin MFA | **APROBADO** | TOTP (con QR local) + WebAuthn + códigos de recuperación + obligatoriedad + step-up. 21 pruebas de backend de WebAuthn y 2 E2E con el autenticador virtual de Chromium. **No se probó con una llave física** |
| H1-8 | `audit_log` encadenado por flujo + puntos de control + verificador | **APROBADO** | 7 pruebas de auditoría; CLI `verify-audit`/`audit-checkpoint` y panel |
| H1-9 | Validación estricta y errores uniformes | **APROBADO** | `extra=forbid`, límites, errores sin valores ni trazas |
| H1-10 | Cabeceras y CSP con nonce, sin `unsafe-inline` | **APROBADO** | CSP por petición con `nonce` en `script-src` y `style-src`; 0 violaciones en Chromium; Caddy respeta la CSP del origen |
| H1-11 | Declaración 18+ guardada con fecha y aviso | **APROBADO** | `age_confirmed_at`; texto "no es verificación de edad" en el formulario y el perfil |
| H1-12 | Mapeo de controles de ASVS 5.0 (L2) con evidencia | **APROBADO** | `14-asvs-5-mapeo.md` y CSV: los 345 requisitos oficiales de ASVS 5.0.0 uno por uno, con estado, componente, prueba y justificación; las pruebas y rutas citadas se comprobaron automáticamente. Es una autoevaluación, no una certificación |

Resumen: **11 APROBADO · 1 PARCIAL (H1-1) · 0 FALLIDO · 0 NO VERIFICADO.**

### 6.1 Mapeo por capítulo de OWASP ASVS 5.0 (referencia de ingeniería, no certificación)
| Capítulo | Cubierto en H1 | Evidencia |
|---|---|---|
| Validación y lógica de negocio | Esquemas estrictos, límites, idempotencia de tokens | `test_entradas_estrictas`, tokens de un solo uso |
| Seguridad del frontend web | CSP con nonce, sin `dangerouslySetInnerHTML`, `form-action`, `frame-ancestors` | E2E de CSP, cabeceras |
| API y servicios web | Origin/CSRF, `Content-Type` JSON, errores uniformes, sin CORS | pruebas CSRF |
| Autenticación | Argon2id, política NIST, MFA, limitación, recuperación segura | pruebas de login/MFA/recuperación |
| Gestión de sesiones | Token opaco, rotación, revocación, caducidades, cookie `__Host-` | pruebas de sesión + navegador |
| Autorización | RBAC en servidor, BOLA, step-up | pruebas de autorización |
| Criptografía | AES-256-GCM para TOTP, HMAC con separación de usos, RNG del SO | pruebas unitarias y de cifrado en reposo |
| Comunicación segura | HTTPS local, HSTS, redes internas | verify-h0 |
| Configuración | Secretos por archivo, contenedores endurecidos, sin documentación de la API | verify-h0, Trivy |
| Protección de datos | Mínimo de datos, tokens hasheados, sin PII en registros | pruebas de registros |
| Arquitectura y código seguro | Módulos con contratos, linters, Semgrep | import-linter, ruff, bandit, Semgrep |
| Registro y manejo de errores | Auditoría encadenada, redacción de registros, fallo cerrado | pruebas de auditoría |

## 7. Vulnerabilidades y auditorías de seguridad
- **CRITICAL:** ninguno. **HIGH abiertos:** 1 — Caddy `go-jose` v3 (CVE-2026-116587), el riesgo residual que aceptaste solo para desarrollo local. Condiciones comprobadas: Caddy solo en `127.0.0.1`; API de administración de Caddy **desactivada** (`admin off`); sin root; límites de recursos; escaneos continuos (Trivy en cada ejecución de `scan-security.ps1`). Sin cambios de contexto; no se interpreta como permiso para publicar.
- Hallazgos encontrados **durante H1 y resueltos**: (1) la CSP de Caddy sobrescribía la de Next.js → Caddy ahora usa `?Content-Security-Policy` (solo si el origen no envía una); (2) `asyncpg` no admite varias sentencias por llamada en las migraciones → divisor de sentencias; (3) `pg_hba.conf` no admitía la base de pruebas → añadida (solo desarrollo); (4) el límite por IP acumulaba entre ejecuciones E2E → el script vacía los contadores de Redis (no desactiva el límite; la prueba lo ejercita).
- Dependencias nuevas (todas justificadas, mantenidas y con licencia permisiva según su metadato; no es dictamen legal): SQLAlchemy 2.1.9 (MIT), Alembic 1.20.1 (MIT), argon2-cffi 25.1.0 (MIT), pyotp 2.12.1 (MIT), cryptography 50.0.2 (Apache-2.0 o BSD-3), email-validator 2.4.0 (Unlicense; sin consultas DNS: `check_deliverability=False`); transitivas: dnspython (ISC), greenlet (MIT/PSF), Mako (MIT), MarkupSafe (BSD-3), cffi (MIT-0), pycparser (BSD-3). Frontend: **ninguna** nueva en ejecución. E2E (paquete aparte, no entra en la imagen): `@playwright/test` 1.65.1 (Apache-2.0).

## 8. Desviaciones, límites y riesgos pendientes
| ID | Tema | Detalle / propuesta |
|---|---|---|
| ~~R-1~~ | WebAuthn (D-11) | **Resuelto en el cierre** (§12). Solo probado con autenticadores de software/virtual; una llave física real no se ha probado |
| R-2 | Contraseñas filtradas | Solo lista local. Mejora: descargar una vez una lista offline de contraseñas filtradas como dependencia de desarrollo (no consulta externa en ejecución) |
| R-3 | La IP de origen en local es la del gateway/`::1` | Los clientes locales comparten la IP. El rediseño del cierre reduce el impacto: el contador cuenta+IP aísla a las víctimas y el de cuenta es independiente; el tope por IP sigue compartido en local |
| ~~R-4~~ | Sin `DELETE` para la aplicación | **Resuelto en el cierre**: purga con el rol `vc_maintenance` (§12). La aplicación sigue sin `DELETE` |
| R-5 | El flujo `anon-auth` de auditoría es compartido | Intentos anónimos se serializan por un bloqueo; acotado por el límite por IP |
| R-6 | Tiempo de `forgot-password` | Cuenta existente (token + correo) vs inexistente difiere en milisegundos. Mejora: encolar el envío |
| ~~R-7~~ | Sin código QR para el TOTP | **Resuelto en el cierre**: QR generado localmente con `segno` (§12) |
| R-8 | Panel de administración mínimo | Cambios de rol solo por CLI; el panel completo es una etapa posterior (fuera de H1) |
| R-9 | Mi navegador integrado no abre `https://localhost:8443` (CA interna) | La verificación visual se hizo con Chromium headless en Docker (`ignoreHTTPSErrors` solo en las pruebas). En **tu** navegador verás el aviso de certificado; acéptalo para `localhost` |
| R-10 | H0-1, H0-7 y H0-10 (CI y GitHub) | Por tu decisión el proyecto es local y sin remoto: **no aplican**. Se mantienen las comprobaciones locales. Quedan como "PARCIAL por decisión del propietario" en `09` |
| R-11 | Avisos de Starlette sobre `httpx` en el cliente de pruebas | Solo en pruebas; revisar cuando cambie |
| R-12 | Argon2id con 3 derivaciones simultáneas | Acota la memoria (3×19 MiB) y limita el rendimiento bajo avalancha; el límite por IP lo mitiga |

## 9. Archivos
**Nuevos (94) y modificados (27)** en este hito. Principales:
- Backend: `backend/app/{core,db,api,modules/{auth,users,security,audit,mailer}}`, `app/cli.py`, `migrations/versions/0001_identidad.py`, `tests/{conftest.py,unit,integration}`, `requirements*.{in,txt}`, `Dockerfile`, `pyproject.toml`.
- Frontend: `frontend/src/{app,components,lib,proxy.ts}`, `frontend/e2e/*` (paquete de pruebas aparte).
- Infraestructura: `docker-compose.yml` (servicios `migrate` y `tests` en el perfil `tools`; claves nuevas `app_secret_key` y `app_encryption_key`; `BACKEND_URL`), `ops/caddy/Caddyfile`, `ops/postgres/pg_hba.conf`, `ops/scripts/{prepare-test-db,test-backend,e2e,new-dev-secrets,scan-security,check-backend,lock-deps}.ps1|sh`.
- Documentación: `13` (este), `10` actualizado, README, memoria del proyecto.

## 10. Cómo iniciar, detener y probar localmente
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/new-dev-secrets.ps1
docker compose up -d --build
docker compose --profile tools run --rm migrate
docker compose exec backend python -m app.cli create-admin --email tu@correo.local --alias tu_alias
```
Aplicación: <https://localhost:8443> · Correo de pruebas: <https://localhost:8443/mailpit/> (usuario `dev`, clave en `secrets/mailpit_ui_password.txt`).
Detener: `docker compose down` (conserva los datos). Pruebas: `ops/scripts/test-backend.ps1`, `ops/scripts/e2e.ps1`, `ops/scripts/check-backend.ps1`, `ops/scripts/scan-security.ps1`, `ops/scripts/verify-h0.ps1`.

## 11. Recomendación técnica para H2
La base es sólida para construir la billetera encima: PostgreSQL con roles de mínimo privilegio, auditoría inmutable y encadenada, sesiones y CSRF probados, y un patrón de pruebas de concurrencia reutilizable. Antes de H2 recomiendo: (1) [hecho en el cierre: WebAuthn]; (2) en H2 aplicar la propuesta C-3 (monedero derivado por disparador) con su ADR; (3) añadir una tarea de purga de sesiones/tokens con un rol propio (R-4); (4) reutilizar `tests/` (base real, Redis real) para las pruebas de concurrencia del ledger.

## 12. Fase de cierre de H1 (pendientes corregidos)
Tras la revisión del propietario se completaron, sin tocar D-01..D-20 y sin iniciar H2:

| # | Pendiente | Qué se hizo | Evidencia |
|---|---|---|---|
| 1 | **WebAuthn (D-11)** | `py_webauthn` 3.0.1. Registro y autenticación con desafío aleatorio de 32 B, de un solo uso (GETDEL en Redis), de 120 s, ligado a **sesión y usuario**; `expected_origin` exacto y `rp_id=localhost`; solo se guarda la clave pública, el id de credencial y el contador (detección de clonado con UPDATE condicional); gestión (listar/revocar), no se puede quitar el último factor a quien debe tener MFA; añadir una llave exige MFA reciente; TOTP y códigos de recuperación se mantienen | `webauthn_service.py`, `test_webauthn.py` (21), E2E con autenticador virtual (2) |
| 2 | **QR local de TOTP** | `segno` (SVG como data URI, sin red); el secreto no aparece hasta pedir la clave manual; se mantiene la confirmación con código | `qr.py`, `test_totp_qr.py`, E2E |
| 3 | **Purga segura** | Rol `vc_maintenance` (SELECT/DELETE solo en `sessions` y `email_tokens`; INSERT/SELECT en `audit_log`; 2 conexiones máx.). La aplicación sigue sin `DELETE`. Solo borra lo caducado/revocado/usado con 7 días de retención; registra `maintenance.purge` en la auditoría | `cli.py purge-expired`, `docker compose --profile tools run --rm maintenance`, `test_purge.py` (7) |
| 4 | **Contraseñas locales** | Reglas contextuales y heurísticas descritas en H1-1; las respuestas no revelan qué palabra coincidió | `passwords.py`, `test_password_policy.py` |
| 5 | **ASVS 5.0** | 345 requisitos: 146 CUMPLE · 57 PARCIAL · 16 PENDIENTE · 5 NO CUMPLE (aceptados solo en local) · 121 NO APLICA. L1: 48 CUMPLE, 5 PARCIAL, 17 NO APLICA | `14-asvs-5-mapeo.md`, `evidencia/h1/asvs-5.0-mapeo.csv` |
| 6 | **Rate limiting** | Combinado cuenta+IP (5/15 min), cuenta (15/60 min), IP (25/10 min) y tope de solicitudes por IP; IPv6 por /64; XFF solo de pares privados; límite por correo en registro | `ratelimit.py`, `test_ratelimit.py` (9) |

**Resultados de la verificación final:** pytest **173 aprobadas, 0 fallidas**; E2E **15 aprobadas, 0 fallidas**; ruff, mypy estricto (62 archivos), import-linter (3 contratos), bandit y pip-audit **OK**; Semgrep (265 reglas) **0 hallazgos**; npm audit (frontend y E2E) **0**; Trivy: todas las imágenes 0 HIGH/CRITICAL salvo Caddy (1 HIGH residual aceptado, §7); Trivy de configuración 0; gitleaks sin hallazgos; `verify-h0.ps1` **105 PASA** (la comprobación de roles se actualizó de 3 a 4). Evidencia en `docs/evidencia/h1/cierre/` (la de H0 no se tocó).

**Límites que se mantienen:** no hay llave física probada; no hay corpus de contraseñas filtradas; la comunicación entre contenedores va sin TLS dentro de redes internas aisladas (aceptado solo en local); el máximo de sesiones simultáneas no está limitado.

**Archivos de esta fase:** `backend/app/modules/auth/{webauthn_service,qr,passwords,mfa,service,models}.py` y `data/`, `backend/app/modules/security/ratelimit.py`, `backend/app/api/{schemas.py,v1/me.py,v1/auth.py}`, `backend/app/cli.py`, `backend/app/core/config.py`, `backend/migrations/versions/0002_webauthn_y_mantenimiento.py`, `frontend/src/{components/forms/{MfaFlow,SecurityKeys}.tsx,lib/{webauthn,useWebauthnSupport}.ts,lib/types.ts,app/{mfa,perfil}/page.tsx}`, `frontend/e2e/tests/h1.spec.ts`, `docker-compose.yml`, `ops/postgres/{pg_hba.conf,init/10-roles.sh}`, `ops/scripts/{provision-maintenance-role,new-dev-secrets,prepare-test-db,test-backend,e2e,verify-h0}.ps1`, `ops/scripts/gen-asvs.py`, y las pruebas nuevas `test_{webauthn,totp_qr,purge,ratelimit,password_policy}.py`.
