# 14 · Mapeo OWASP ASVS 5.0.0 — requisito por requisito (H1)

> Fuente de los requisitos: ASVS 5.0.0 oficial (`docs/referencia/ASVS-5.0.0-en.csv`, repositorio público OWASP/ASVS, etiqueta v5.0.0, 345 requisitos).
> Este documento lo genera `ops/scripts/gen-asvs.py`; la versión en CSV (con las descripciones completas) es `docs/evidencia/h2/asvs-5.0-mapeo.csv`.
> **No es una certificación.** Es una autoevaluación con evidencia citada. Un requisito solo figura como CUMPLE si hay una prueba, una comprobación o una configuración concreta que se puede verificar.

## Estados

| Estado | Significado |
|---|---|
| CUMPLE | Implementado y con evidencia verificable (prueba automatizada, comprobación de `verify-h0.ps1` o configuración/código citado). |
| PARCIAL | Implementado en parte o sin prueba dedicada; la nota dice qué falta. |
| PENDIENTE | Corresponde a un hito posterior (H2 en adelante) o está por hacer. |
| NO CUMPLE | No cumple y se **acepta de forma explícita** solo para el entorno local, con justificación. |
| NO APLICA | El requisito no tiene objeto en este sistema; se explica por qué. |

## Resumen

| | CUMPLE | PARCIAL | PENDIENTE | NO CUMPLE | NO APLICA | Total |
|---|---|---|---|---|---|---|
| **Todos** | 150 | 55 | 14 | 5 | 121 | 345 |
| L1 | 48 | 5 | 0 | 0 | 17 | 70 |
| L2 | 86 | 22 | 2 | 2 | 71 | 183 |
| L3 | 16 | 28 | 12 | 3 | 33 | 92 |

### Por capítulo

| Capítulo | CUMPLE | PARCIAL | PENDIENTE | NO CUMPLE | NO APLICA |
|---|---|---|---|---|---|
| V1 Encoding and Sanitization | 11 | 4 | 0 | 0 | 15 |
| V2 Validation and Business Logic | 8 | 3 | 2 | 0 | 0 |
| V3 Web Frontend Security | 22 | 3 | 2 | 0 | 4 |
| V4 API and Web Service | 3 | 5 | 0 | 0 | 8 |
| V5 File Handling | 0 | 0 | 0 | 0 | 13 |
| V6 Authentication | 27 | 6 | 3 | 0 | 11 |
| V7 Session Management | 15 | 2 | 0 | 0 | 2 |
| V8 Authorization | 6 | 2 | 0 | 0 | 5 |
| V9 Self-contained Tokens | 2 | 0 | 0 | 0 | 5 |
| V10 OAuth and OIDC | 0 | 0 | 0 | 0 | 36 |
| V11 Cryptography | 11 | 7 | 2 | 1 | 3 |
| V12 Secure Communication | 1 | 3 | 0 | 3 | 5 |
| V13 Configuration | 12 | 6 | 2 | 1 | 0 |
| V14 Data Protection | 9 | 3 | 0 | 0 | 1 |
| V15 Secure Coding and Architecture | 9 | 9 | 2 | 0 | 1 |
| V16 Security Logging and Error Handling | 14 | 2 | 1 | 0 | 0 |
| V17 WebRTC | 0 | 0 | 0 | 0 | 12 |

## Requisitos de nivel 1 que no están en CUMPLE ni NO APLICA

| ID | Estado | Nota |
|---|---|---|
| V2.1.1 | PARCIAL | Las reglas están en los esquemas (código) y en docs/13; falta un catálogo documental único. |
| V6.2.4 | PARCIAL | Lista local reducida (no las 3000 principales) más reglas contextuales y heurísticas; no hay corpus offline. |
| V7.4.2 | PARCIAL | La suspensión/borrado de cuentas se implementa con la administración avanzada (H4). |
| V12.1.1 | PARCIAL | Sin prueba que rechace protocolos antiguos explícitamente. |
| V14.3.1 | PARCIAL | No se envía Clear-Site-Data al cerrar sesión; el estado en el DOM se pierde al navegar. |

## Lectura honesta del resultado

- El alcance de H1 es identidad, sesiones y control de acceso. Los capítulos de lógica de negocio, créditos y juegos (V2.3, V2.4, V8 de datos económicos) se evalúan en H2 en adelante.
- Los NO CUMPLE (TLS entre contenedores, ECH, bóveda de secretos/HSM, cifrado de memoria) son decisiones **solo válidas para el entorno local aislado**. Dejan de ser aceptables si algún día se cambiara la naturaleza del proyecto, algo que el propietario ha prohibido.
- `6.2.4` y `6.2.12` (contraseñas habituales/filtradas) son PARCIAL porque el proyecto no consulta servicios externos y no incluye un corpus grande; se compensa con reglas contextuales y heurísticas locales (ver docs/13).

## Inventario criptográfico (V11.1.2)

| Uso | Algoritmo y parámetros | Biblioteca | Clave / origen |
|---|---|---|---|
| Contraseñas | Argon2id (19 MiB, t=2, p=1, sal 16 B, hash 32 B) | argon2-cffi | Aplicación; sin clave |
| Semilla TOTP | AES-256-GCM, nonce aleatorio | cryptography | Clave de aplicación en secrets/ (archivo, no en la imagen) |
| Códigos de recuperación y tokens de correo | SHA-256 (solo se guarda el hash) | hashlib | Sin clave |
| Token de sesión | 256 bits CSPRNG; SHA-256 en la base de datos | secrets / hashlib | Sin clave |
| Token CSRF | HMAC-SHA-256 por sesión | hmac | Clave de aplicación en secrets/ |
| Auditoría | Cadena de hashes SHA-256 con puntos de control globales | hashlib | Sin clave |
| Llaves de seguridad (WebAuthn) | Verificación de firmas ES256/RS256; desafío de 32 B CSPRNG | py_webauthn + cryptography | Solo claves públicas en la base de datos |
| Transporte | TLS 1.2/1.3 en Caddy (CA interna local) | Caddy 2.11.9 | Certificado local |
| Códigos QR | No es criptografía: SVG generado localmente | segno | — |

## Detalle por requisito


### V1.1 · Encoding and Sanitization Architecture

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V1.1.1 | L2 | **PARCIAL** | FastAPI/Starlette + Next.js | — | La decodificación la hace una sola vez el framework; sin prueba dedicada. |
| V1.1.2 | L2 | **CUMPLE** | React (escape automático), FastAPI (JSON) | frontend/e2e/tests/h1.spec.ts: «alias malicioso rechazado y sin inyección de HTML» |  |

### V1.2 · Injection Prevention

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V1.2.1 | L1 | **CUMPLE** | React (escape contextual), JSON de la API | frontend/e2e/tests/h1.spec.ts: alias malicioso; CSP con nonce |  |
| V1.2.2 | L1 | **CUMPLE** | backend/app/api/v1/me.py (parse_uuid); el frontend no construye URLs con datos no confiables | backend/tests/integration/test_authorization.py |  |
| V1.2.3 | L1 | **CUMPLE** | FastAPI serializa JSON; sin JavaScript dinámico | frontend/e2e/tests/h1.spec.ts: sin violaciones de CSP |  |
| V1.2.4 | L1 | **CUMPLE** | SQLAlchemy (consultas parametrizadas) | bandit sin hallazgos (scan-security.ps1); backend/tests/integration/test_registration_login.py::test_entradas_estrictas |  |
| V1.2.5 | L1 | **NO APLICA** | — | bandit (B602–B607) sin hallazgos | La aplicación no ejecuta comandos del sistema operativo. |
| V1.2.6 | L2 | **NO APLICA** | — | — | No hay LDAP. |
| V1.2.7 | L2 | **NO APLICA** | — | — | No se usa XML/XPath. |
| V1.2.8 | L2 | **NO APLICA** | — | — | No hay procesadores LaTeX. |
| V1.2.9 | L2 | **CUMPLE** | backend/app/core/logging.py, passwords.py (expresiones fijas) | revisión de código: ninguna expresión regular se construye con datos del usuario |  |
| V1.2.10 | L3 | **NO APLICA** | — | — | H1 no genera CSV ni hojas de cálculo; se reevaluará si H4 exporta datos. |

### V1.3 · Sanitization

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V1.3.1 | L1 | **NO APLICA** | — | — | No hay entrada HTML enriquecida (editores WYSIWYG). |
| V1.3.2 | L1 | **CUMPLE** | backend/ + frontend/ | ruff (reglas S307/S102) y bandit sin hallazgos | No se usa eval()/exec(). |
| V1.3.3 | L2 | **CUMPLE** | backend/app/api/schemas.py | backend/tests/integration/test_registration_login.py::test_alias_repetido_y_reservado, test_entradas_estrictas |  |
| V1.3.4 | L2 | **NO APLICA** | — | — | No hay SVG subido por usuarios. El QR de TOTP lo genera el servidor y se muestra como <img>, no como marcado. |
| V1.3.5 | L2 | **NO APLICA** | — | — | No se admite Markdown/BBCode/CSS/XSL de usuarios. |
| V1.3.6 | L2 | **NO APLICA** | — | — | El servidor no solicita URL proporcionadas por usuarios (SSRF sin superficie). |
| V1.3.7 | L2 | **CUMPLE** | backend/app/modules/mailer/service.py | revisión de código + bandit B701 | Los correos usan plantillas fijas; no se crean plantillas con datos no confiables. |
| V1.3.8 | L2 | **NO APLICA** | — | — | No hay JNDI (no es una aplicación Java). |
| V1.3.9 | L2 | **NO APLICA** | — | — | No hay memcache. |
| V1.3.10 | L2 | **PARCIAL** | backend/app/core/logging.py | — | Los registros son JSON estructurados; sin prueba dedicada de cadenas de formato. |
| V1.3.11 | L2 | **CUMPLE** | backend/app/modules/mailer/service.py (email.message.EmailMessage) | revisión de código | EmailMessage rechaza saltos de línea en cabeceras; el destinatario es el correo ya validado. |
| V1.3.12 | L3 | **PARCIAL** | — | — | Las expresiones son fijas y simples; sin análisis formal de ReDoS (L3). |

### V1.4 · Memory, String, and Unmanaged Code

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V1.4.1 | L2 | **NO APLICA** | — | — | Python y TypeScript son lenguajes con gestión de memoria; no hay código nativo propio. |
| V1.4.2 | L2 | **NO APLICA** | — | — | Sin aritmética de enteros de ancho fijo (Python); el contador de WebAuthn es BIGINT. |
| V1.4.3 | L2 | **NO APLICA** | — | — | Sin gestión manual de memoria. |

### V1.5 · Safe Deserialization

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V1.5.1 | L1 | **NO APLICA** | — | — | No se procesa XML. |
| V1.5.2 | L2 | **CUMPLE** | Pydantic (modelos estrictos, extra=forbid) | backend/tests/integration/test_registration_login.py::test_entradas_estrictas | Solo JSON hacia modelos tipados; no se usa pickle ni formatos con objetos arbitrarios. |
| V1.5.3 | L3 | **PARCIAL** | — | — | Un único analizador JSON por componente; sin análisis de diferenciales (L3). |

### V2.1 · Validation and Business Logic Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V2.1.1 | L1 | **PARCIAL** | backend/app/api/schemas.py | backend/tests/integration/test_registration_login.py::test_entradas_estrictas | Las reglas están en los esquemas (código) y en docs/13; falta un catálogo documental único. |
| V2.1.2 | L2 | **PARCIAL** | docs/06-juegos-y-economia.md | — | Reglas de coherencia entre campos de la economía documentadas; se implementan en H2. |
| V2.1.3 | L2 | **CUMPLE** | docs/06-juegos-y-economia.md, backend/app/modules/wallet/economy.py | backend/tests/integration/test_wallet_operations.py; backend/tests/unit/test_economy.py | Límites de la economía (bono, recarga, tope, liberación) documentados e implementados con reglas puras y pruebas. |

### V2.2 · Input Validation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V2.2.1 | L1 | **CUMPLE** | backend/app/api/schemas.py | backend/tests/integration/test_registration_login.py::test_entradas_estrictas |  |
| V2.2.2 | L1 | **CUMPLE** | validación en el servidor (Pydantic); el frontend solo mejora la usabilidad | backend/tests/integration/test_registration_login.py (las pruebas llaman a la API directamente) |  |
| V2.2.3 | L2 | **PARCIAL** | backend/app/modules/auth/service.py | backend/tests/integration/test_password_policy.py | Relaciones entre campos (contraseña vs. correo/alias) verificadas; sin otras combinaciones en H1. |

### V2.3 · Business Logic Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V2.3.1 | L1 | **CUMPLE** | backend/app/api/deps.py (niveles de sesión) y backend/app/modules/wallet/service.py (reserva → liquidación/reembolso) | backend/tests/integration/test_mfa.py::test_login_de_administrador_exige_segundo_factor; backend/tests/integration/test_wallet_operations.py::test_liquidaciones_duplicadas_y_cierres_incompatibles |  |
| V2.3.2 | L2 | **CUMPLE** | backend/app/modules/wallet/economy.py, ledger_grammar (PostgreSQL), backend/app/modules/security/ratelimit.py | backend/tests/integration/test_wallet_operations.py (bono, recarga, premios, liberación); backend/tests/integration/test_ratelimit.py | Límites de negocio de la economía aplicados en el servidor y exigidos de nuevo por la base de datos. |
| V2.3.3 | L2 | **CUMPLE** | backend/app/modules/wallet/ledger.py (execute: una transacción atómica) | backend/tests/integration/test_ledger_service.py::test_un_fallo_de_auditoria_deshace_todo; backend/tests/integration/test_wallet_concurrency.py::test_bono_caida_despues_del_commit_el_reintento_devuelve_el_original | Toda operación con créditos ocurre en una sola transacción de PostgreSQL. |
| V2.3.4 | L2 | **CUMPLE** | backend/app/modules/wallet/ledger.py (FOR NO KEY UPDATE del monedero) | backend/tests/integration/test_wallet_concurrency.py::test_reservas_simultaneas_no_gastan_dos_veces_el_mismo_saldo; backend/tests/integration/test_ledger_concurrency.py::test_cientos_de_operaciones_sobre_un_monedero | Bloqueo de fila por monedero, índices únicos y restricciones diferidas. |
| V2.3.5 | L3 | **PENDIENTE** | — | — | Aprobación de varias personas para acciones de alto valor: administración avanzada (H4). |

### V2.4 · Anti-automation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V2.4.1 | L2 | **CUMPLE** | backend/app/modules/security/ratelimit.py | backend/tests/integration/test_ratelimit.py (9 pruebas); backend/tests/integration/test_wallet_api.py::test_limite_de_uso_en_las_operaciones; backend/tests/integration/test_registration_login.py::test_fuerza_bruta_bloquea_y_es_uniforme |  |
| V2.4.2 | L3 | **PENDIENTE** | — | — | Tiempos humanos en flujos de negocio: juegos (H2+). |

### V3.1 · Web Frontend Security Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.1.1 | L3 | **PARCIAL** | docs/03-arquitectura-seguridad.md | — | El requisito de navegadores modernos (HTTPS, CSP) está implícito; falta declararlo expresamente. |

### V3.2 · Unintended Content Interpretation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.2.1 | L1 | **CUMPLE** | ops/caddy/Caddyfile, backend/app/main.py | backend/tests/integration/test_audit_database.py::test_cabeceras_de_seguridad_de_la_api | Content-Type correcto y nosniff. |
| V3.2.2 | L1 | **CUMPLE** | React (texto, nunca dangerouslySetInnerHTML) | frontend/e2e/tests/h1.spec.ts: alias malicioso |  |
| V3.2.3 | L3 | **PARCIAL** | React | — | Sin acceso a variables globales por nombre; sin prueba dedicada (L3). |

### V3.3 · Cookie Setup

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.3.1 | L1 | **CUMPLE** | backend/app/modules/auth/sessions.py (set_session_cookie) | frontend/e2e/tests/h1.spec.ts: cookie __Host-vc_session Secure |  |
| V3.3.2 | L2 | **CUMPLE** | backend/app/modules/auth/sessions.py | frontend/e2e/tests/h1.spec.ts: SameSite=Lax |  |
| V3.3.3 | L2 | **CUMPLE** | backend/app/modules/auth/sessions.py | frontend/e2e/tests/h1.spec.ts: cookie con prefijo __Host- (path=/, sin Domain) |  |
| V3.3.4 | L2 | **CUMPLE** | backend/app/modules/auth/sessions.py | frontend/e2e/tests/h1.spec.ts: HttpOnly y document.cookie no la contiene |  |
| V3.3.5 | L3 | **CUMPLE** | backend/app/modules/auth/sessions.py | la cookie contiene solo un identificador opaco de 43 caracteres |  |

### V3.4 · Browser Security Mechanism Headers

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.4.1 | L1 | **CUMPLE** | ops/caddy/Caddyfile | verify-h0.ps1 (cabeceras); backend/tests/integration/test_audit_database.py::test_cabeceras_de_seguridad_de_la_api | HSTS max-age=31536000. |
| V3.4.2 | L1 | **CUMPLE** | backend/app/main.py | backend/tests/integration/test_sessions_csrf.py::test_csrf_origin_cross_site_con_cookie_valida_es_rechazado | No se habilita CORS: mismo origen. |
| V3.4.3 | L2 | **CUMPLE** | frontend/src/proxy.ts | frontend/e2e/tests/h1.spec.ts: «sin violaciones de CSP» y todo script con nonce | CSP con nonce por petición. |
| V3.4.4 | L2 | **CUMPLE** | ops/caddy/Caddyfile, backend/app/main.py | backend/tests/integration/test_audit_database.py::test_cabeceras_de_seguridad_de_la_api |  |
| V3.4.5 | L2 | **CUMPLE** | ops/caddy/Caddyfile | verify-h0.ps1 | Referrer-Policy: strict-origin-when-cross-origin. |
| V3.4.6 | L2 | **CUMPLE** | frontend/src/proxy.ts, ops/caddy/Caddyfile | frame-ancestors 'none' en CSP (verify-h0.ps1) |  |
| V3.4.7 | L3 | **PENDIENTE** | — | — | Informe de violaciones de CSP (L3): no se envía a ningún sistema externo; se evaluará con un receptor local. |
| V3.4.8 | L3 | **CUMPLE** | ops/caddy/Caddyfile | verify-h0.ps1 | Cross-Origin-Opener-Policy: same-origin. |

### V3.5 · Browser Origin Separation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.5.1 | L1 | **CUMPLE** | backend/app/modules/security/csrf.py | backend/tests/integration/test_sessions_csrf.py::test_csrf_origin_obligatorio_en_mutaciones, test_csrf_token_por_sesion |  |
| V3.5.2 | L1 | **CUMPLE** | backend/app/modules/security/csrf.py | backend/tests/integration/test_sessions_csrf.py::test_csrf_origin_cross_site_con_cookie_valida_es_rechazado |  |
| V3.5.3 | L1 | **CUMPLE** | routers de api/v1 (mutaciones solo POST/PATCH/DELETE) | backend/tests/integration/test_sessions_csrf.py::test_csrf_origin_obligatorio_en_mutaciones |  |
| V3.5.4 | L2 | **NO APLICA** | — | — | Una sola aplicación y un solo origen; no hay aplicaciones separadas que aislar por nombre de host. |
| V3.5.5 | L2 | **NO APLICA** | — | — | No se usa postMessage. |
| V3.5.6 | L3 | **CUMPLE** | — | revisión: no existe ningún endpoint JSONP |  |
| V3.5.7 | L3 | **CUMPLE** | frontend/ | los datos autenticados solo viajan por la API JSON con cookie SameSite | No hay datos de usuario en archivos JavaScript. |
| V3.5.8 | L3 | **PARCIAL** | ops/caddy/Caddyfile, backend/app/modules/security/csrf.py | — | Los recursos autenticados son JSON; sin imágenes/vídeos autenticados. Sin prueba específica de Sec-Fetch (L3). |

### V3.6 · External Resource Integrity

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.6.1 | L3 | **CUMPLE** | frontend/src/proxy.ts | frontend/e2e/tests/h1.spec.ts: sin recursos externos (CSP default-src 'self') | No se carga ningún activo desde CDN. |

### V3.7 · Other Browser Security Considerations

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V3.7.1 | L2 | **CUMPLE** | frontend/ | revisión: sin plugins ni tecnologías obsoletas |  |
| V3.7.2 | L2 | **CUMPLE** | frontend/ (solo rutas internas) | frontend/e2e/tests/h1.spec.ts: ruta protegida redirige a /entrar | Sin redirecciones a dominios externos. |
| V3.7.3 | L3 | **NO APLICA** | — | — | No hay enlaces/redirecciones a sitios externos. |
| V3.7.4 | L3 | **NO APLICA** | — | — | El proyecto es local y nunca tendrá dominio público (precarga HSTS sin sentido). |
| V3.7.5 | L3 | **PENDIENTE** | — | — | Aviso por navegador no compatible: pendiente (L3). |

### V4.1 · Generic Web Service Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V4.1.1 | L1 | **CUMPLE** | backend/app/main.py, FastAPI | backend/tests/integration/test_audit_database.py::test_cabeceras_de_seguridad_de_la_api |  |
| V4.1.2 | L2 | **CUMPLE** | ops/caddy/Caddyfile (puerto 8080 redirige 308 a HTTPS) | verify-h0.ps1 |  |
| V4.1.3 | L2 | **CUMPLE** | backend/app/modules/security/netinfo.py | backend/tests/integration/test_ratelimit.py::test_cabecera_xff_de_un_cliente_directo_no_evade_el_limite | X-Forwarded-For solo se acepta de pares privados/loopback (Caddy). |
| V4.1.4 | L3 | **PARCIAL** | FastAPI (405 para métodos no definidos) | — | Sin prueba que recorra todos los métodos HTTP (L3). |
| V4.1.5 | L3 | **NO APLICA** | — | — | No hay transacciones que requieran firma por mensaje. |

### V4.2 · HTTP Message Structure Validation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V4.2.1 | L2 | **PARCIAL** | Caddy → Uvicorn/Next | — | Sin prueba de contrabando de peticiones; componentes actuales y de un solo salto. |
| V4.2.2 | L3 | **PARCIAL** | Caddy/Uvicorn | — | Gestionado por componentes estándar; sin prueba dedicada (L3). |
| V4.2.3 | L3 | **PARCIAL** | Caddy/Uvicorn | — | Gestionado por componentes estándar; sin prueba dedicada (L3). |
| V4.2.4 | L3 | **PARCIAL** | Caddy/Uvicorn | — | Gestionado por componentes estándar; sin prueba dedicada (L3). |
| V4.2.5 | L3 | **NO APLICA** | — | — | El servidor no construye peticiones HTTP salientes con datos del usuario. |

### V4.3 · GraphQL

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V4.3.1 | L2 | **NO APLICA** | — | — | No hay GraphQL. |
| V4.3.2 | L2 | **NO APLICA** | — | — | No hay GraphQL. |

### V4.4 · WebSocket

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V4.4.1 | L1 | **NO APLICA** | — | — | H1 no usa WebSocket; si H3 (multijugador) lo añade, se evaluará allí. |
| V4.4.2 | L2 | **NO APLICA** | — | — | H1 no usa WebSocket; si H3 (multijugador) lo añade, se evaluará allí. |
| V4.4.3 | L2 | **NO APLICA** | — | — | H1 no usa WebSocket; si H3 (multijugador) lo añade, se evaluará allí. |
| V4.4.4 | L2 | **NO APLICA** | — | — | H1 no usa WebSocket; si H3 (multijugador) lo añade, se evaluará allí. |

### V5.1 · File Handling Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V5.1.1 | L2 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |

### V5.2 · File Upload and Content

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V5.2.1 | L1 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.2.2 | L1 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.2.3 | L2 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.2.4 | L3 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.2.5 | L3 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.2.6 | L3 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |

### V5.3 · File Storage

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V5.3.1 | L1 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.3.2 | L1 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.3.3 | L3 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |

### V5.4 · File Download

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V5.4.1 | L2 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.4.2 | L2 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |
| V5.4.3 | L2 | **NO APLICA** | — | — | H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade. |

### V6.1 · Authentication Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.1.1 | L1 | **CUMPLE** | docs/13-h1-resultados.md, backend/app/modules/security/ratelimit.py | backend/tests/integration/test_ratelimit.py | Diseño de límites combinados documentado. |
| V6.1.2 | L2 | **CUMPLE** | backend/app/modules/auth/passwords.py (docstring) y backend/app/modules/auth/data/ | backend/tests/integration/test_password_policy.py | Lista de palabras contextuales: nombre del casino, correo, alias. |
| V6.1.3 | L2 | **CUMPLE** | docs/13-h1-resultados.md | backend/tests/integration/test_authorization.py::test_anonimo_recibe_401_en_cada_endpoint_protegido | Rutas: contraseña, contraseña+TOTP, contraseña+llave, códigos de recuperación. |

### V6.2 · Password Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.2.1 | L1 | **CUMPLE** | backend/app/modules/auth/passwords.py (mínimo 15) | backend/tests/integration/test_registration_login.py::test_politica_de_contrasenas |  |
| V6.2.2 | L1 | **CUMPLE** | backend/app/modules/auth/service.py (change_password) | backend/tests/integration/test_recovery_passwords.py::test_cambiar_contrasena |  |
| V6.2.3 | L1 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_cambiar_contrasena |  |
| V6.2.4 | L1 | **PARCIAL** | backend/app/modules/auth/passwords.py + data/common_passwords.txt (~140 entradas) | backend/tests/integration/test_password_policy.py | Lista local reducida (no las 3000 principales) más reglas contextuales y heurísticas; no hay corpus offline. |
| V6.2.5 | L1 | **CUMPLE** | backend/app/modules/auth/passwords.py | backend/tests/integration/test_registration_login.py::test_frase_larga_sin_reglas_de_composicion_es_valida |  |
| V6.2.6 | L1 | **CUMPLE** | frontend/src/components/forms/*Form.tsx (type=password) | revisión de código |  |
| V6.2.7 | L1 | **CUMPLE** | frontend/src/components/forms/ | revisión: sin bloqueo de pegado ni de gestores de contraseñas (autocomplete correcto) |  |
| V6.2.8 | L1 | **CUMPLE** | backend/app/modules/auth/passwords.py | backend/tests/integration/test_registration_login.py | La contraseña se verifica tal cual (solo normalización Unicode NFKC, sin truncar ni cambiar mayúsculas). |
| V6.2.9 | L2 | **CUMPLE** | backend/app/modules/auth/passwords.py (máximo 128) | backend/tests/unit/test_passwords_netinfo.py::test_politica |  |
| V6.2.10 | L2 | **CUMPLE** | backend/app/modules/auth/service.py | revisión: no hay caducidad periódica de contraseñas |  |
| V6.2.11 | L2 | **CUMPLE** | backend/app/modules/auth/passwords.py | backend/tests/integration/test_password_policy.py::test_contrasenas_prohibidas_se_rechazan_sin_revelar_nada |  |
| V6.2.12 | L2 | **PARCIAL** | backend/app/modules/auth/passwords.py | backend/tests/integration/test_password_policy.py | Sin corpus de contraseñas filtradas: el proyecto es local y no consulta servicios externos (decisión del propietario). Limitación documentada. |

### V6.3 · General Authentication Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.3.1 | L1 | **CUMPLE** | backend/app/modules/security/ratelimit.py | backend/tests/integration/test_ratelimit.py; frontend/e2e/tests/h1.spec.ts: fuerza bruta |  |
| V6.3.2 | L1 | **CUMPLE** | backend/app/cli.py (create-admin) | revisión: no existen cuentas predeterminadas; el administrador se crea con contraseña elegida |  |
| V6.3.3 | L2 | **PARCIAL** | backend/app/modules/auth/service.py, backend/app/modules/auth/mfa.py | backend/tests/integration/test_mfa.py::test_login_de_administrador_exige_segundo_factor | Obligatorio para administradores; opcional para jugadores (decisión de producto). |
| V6.3.4 | L2 | **CUMPLE** | backend/app/api/deps.py | backend/tests/integration/test_authorization.py::test_anonimo_recibe_401_en_cada_endpoint_protegido |  |
| V6.3.5 | L3 | **PENDIENTE** | — | — | Aviso al usuario por intentos sospechosos (L3): pendiente. |
| V6.3.6 | L3 | **PARCIAL** | backend/app/modules/auth/service.py | — | El correo no es un factor de inicio de sesión, pero sí recupera la contraseña (L3). |
| V6.3.7 | L3 | **PENDIENTE** | — | — | Avisos por cambio de credenciales (L3): no verificados; pendiente. |
| V6.3.8 | L3 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_registration_login.py::test_login_mismo_error_para_usuario_inexistente_y_clave_incorrecta, test_registro_respuesta_uniforme_con_correo_existente; backend/tests/integration/test_recovery_passwords.py::test_olvide_mi_contrasena_respuesta_identica_exista_o_no |  |

### V6.4 · Authentication Factor Lifecycle and Recovery

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.4.1 | L1 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_token_de_restablecimiento_caducado | No hay contraseñas iniciales; los enlaces son aleatorios y caducan. |
| V6.4.2 | L1 | **CUMPLE** | backend/app/modules/auth/passwords.py | backend/tests/integration/test_password_policy.py (sin pistas en las respuestas) | No existen preguntas secretas ni pistas. |
| V6.4.3 | L2 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_restablecer_contrasena_un_solo_uso_y_revoca_sesiones | Restablecer no inicia sesión: el siguiente acceso sigue exigiendo el segundo factor. |
| V6.4.4 | L2 | **PENDIENTE** | — | — | Recuperación con comprobación de identidad si se pierde un factor: hoy solo códigos de recuperación (sin recuperación asistida). |
| V6.4.5 | L3 | **NO APLICA** | — | — | Ningún mecanismo de autenticación caduca. |
| V6.4.6 | L3 | **NO APLICA** | — | — | En H1 los administradores no inician restablecimientos de contraseña de otros usuarios. |

### V6.5 · General Multi-factor authentication requirements

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.5.1 | L2 | **CUMPLE** | backend/app/modules/auth/mfa.py, backend/app/modules/auth/webauthn_service.py | backend/tests/integration/test_mfa.py::test_un_codigo_totp_no_se_puede_reutilizar, test_codigo_de_recuperacion_funciona_una_sola_vez; backend/tests/integration/test_webauthn.py (desafío de un solo uso) |  |
| V6.5.2 | L2 | **CUMPLE** | backend/app/modules/auth/mfa.py | backend/tests/integration/test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados | Códigos de recuperación hasheados; semilla TOTP cifrada con AES-256-GCM. |
| V6.5.3 | L2 | **CUMPLE** | backend/app/modules/auth/mfa.py, backend/app/modules/auth/webauthn_service.py | revisión: secrets/os.urandom para semillas, códigos y desafíos |  |
| V6.5.4 | L2 | **CUMPLE** | backend/app/modules/auth/mfa.py | backend/tests/integration/test_mfa.py | Códigos de recuperación de 16 caracteres alfanuméricos. |
| V6.5.5 | L2 | **CUMPLE** | backend/app/modules/auth/mfa.py, backend/app/modules/auth/webauthn_service.py | backend/tests/integration/test_webauthn.py (desafío caduca a los 120 s); TOTP de 30 s |  |
| V6.5.6 | L3 | **PARCIAL** | backend/app/modules/auth/webauthn_service.py | backend/tests/integration/test_webauthn.py (revocación de llaves) | Las llaves se pueden revocar; el TOTP solo se sustituye reconfigurando (sin revocación individual). |
| V6.5.7 | L3 | **NO APLICA** | — | — | No se usa biometría propia; la verificación de usuario ocurre dentro del autenticador. |
| V6.5.8 | L3 | **CUMPLE** | backend/app/modules/auth/mfa.py | revisión: la hora la fija el servidor, nunca el cliente |  |

### V6.6 · Out-of-Band authentication mechanisms

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.6.1 | L2 | **NO APLICA** | — | — | No se envían OTP por SMS/telefonía. |
| V6.6.2 | L2 | **NO APLICA** | — | — | No hay autenticación fuera de banda; los enlaces de correo son de verificación/recuperación (un solo uso, ligados a propósito). |
| V6.6.3 | L2 | **NO APLICA** | — | — | No hay códigos fuera de banda. |
| V6.6.4 | L3 | **NO APLICA** | — | — | No hay notificaciones push. |

### V6.7 · Cryptographic authentication mechanism

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.7.1 | L3 | **PARCIAL** | tabla webauthn_credentials | backend/tests/integration/test_webauthn.py::test_solo_se_guarda_la_clave_publica | Las claves públicas viven en la base de datos; el rol de aplicación solo puede actualizar contador y revocación. |
| V6.7.2 | L3 | **CUMPLE** | backend/app/modules/auth/webauthn_service.py | backend/tests/integration/test_webauthn.py | Desafío de 32 bytes aleatorios, de un solo uso, ligado a sesión y usuario. |

### V6.8 · Authentication with an Identity Provider

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V6.8.1 | L2 | **NO APLICA** | — | — | No hay proveedor de identidad externo. |
| V6.8.2 | L2 | **NO APLICA** | — | — | No hay proveedor de identidad externo. |
| V6.8.3 | L2 | **NO APLICA** | — | — | No hay proveedor de identidad externo. |
| V6.8.4 | L2 | **NO APLICA** | — | — | No hay proveedor de identidad externo. |

### V7.1 · Session Management Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.1.1 | L2 | **CUMPLE** | docs/13-h1-resultados.md | backend/tests/integration/test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta | Inactividad y duración absoluta documentadas (más cortas para administradores). |
| V7.1.2 | L2 | **PARCIAL** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_listar_y_cerrar_otras_sesiones | Se permiten varias sesiones y se pueden cerrar; el máximo concurrente no está limitado. |
| V7.1.3 | L2 | **NO APLICA** | — | — | No hay federación ni inicio de sesión único. |

### V7.2 · Fundamental Session Management Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.2.1 | L1 | **CUMPLE** | backend/app/api/deps.py, backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_logout_revoca_y_el_token_robado_no_sirve |  |
| V7.2.2 | L1 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_token_no_se_guarda_en_claro | Token opaco de referencia. |
| V7.2.3 | L1 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_token_no_se_guarda_en_claro | 256 bits de CSPRNG; solo se guarda el hash SHA-256. |
| V7.2.4 | L1 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_login_rota_la_sesion_previa; backend/tests/integration/test_webauthn.py (rotación al elevar la sesión) |  |

### V7.3 · Session Timeout

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.3.1 | L2 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta |  |
| V7.3.2 | L2 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta |  |

### V7.4 · Session Termination

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.4.1 | L1 | **CUMPLE** | backend/app/modules/auth/sessions.py | backend/tests/integration/test_sessions_csrf.py::test_logout_revoca_y_el_token_robado_no_sirve |  |
| V7.4.2 | L1 | **PARCIAL** | backend/app/modules/auth/service.py (revocar sesiones de un usuario) | backend/tests/integration/test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente | La suspensión/borrado de cuentas se implementa con la administración avanzada (H4). |
| V7.4.3 | L2 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_restablecer_contrasena_un_solo_uso_y_revoca_sesiones; backend/tests/integration/test_recovery_passwords.py::test_cambiar_contrasena |  |
| V7.4.4 | L2 | **CUMPLE** | frontend/src/components/SiteHeader.tsx | frontend/e2e/tests/h1.spec.ts: botón «Salir» visible en las páginas autenticadas |  |
| V7.4.5 | L2 | **CUMPLE** | backend/app/api/v1/admin.py | backend/tests/integration/test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente |  |

### V7.5 · Defenses Against Session Abuse

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.5.1 | L2 | **CUMPLE** | backend/app/modules/auth/service.py (contraseña actual, step-up) | backend/tests/integration/test_recovery_passwords.py::test_cambiar_contrasena; backend/tests/integration/test_webauthn.py::test_agregar_una_llave_exige_mfa_reciente |  |
| V7.5.2 | L2 | **CUMPLE** | backend/app/api/v1/me.py | backend/tests/integration/test_sessions_csrf.py::test_listar_y_cerrar_otras_sesiones |  |
| V7.5.3 | L3 | **CUMPLE** | backend/app/api/deps.py (require_recent_mfa) | backend/tests/integration/test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente |  |

### V7.6 · Federated Re-authentication

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V7.6.1 | L2 | **NO APLICA** | — | — | No hay federación. |
| V7.6.2 | L2 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_registration_login.py | Las sesiones solo se crean con una acción explícita de inicio de sesión. |

### V8.1 · Authorization Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V8.1.1 | L1 | **CUMPLE** | docs/03-arquitectura-seguridad.md, backend/app/modules/security/rbac.py | backend/tests/integration/test_authorization.py |  |
| V8.1.2 | L2 | **PARCIAL** | docs/03-arquitectura-seguridad.md | — | Reglas por campo documentadas de forma general (perfil: alias/avatar). |
| V8.1.3 | L3 | **NO APLICA** | — | — | No se usan atributos de contexto (hora, ubicación) para autorizar. |
| V8.1.4 | L3 | **NO APLICA** | — | — | No se usan factores contextuales en las decisiones. |

### V8.2 · General Authorization Design

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V8.2.1 | L1 | **CUMPLE** | backend/app/modules/security/rbac.py, backend/app/api/deps.py | backend/tests/integration/test_authorization.py::test_jugador_no_accede_a_administracion, test_anonimo_recibe_401_en_cada_endpoint_protegido |  |
| V8.2.2 | L1 | **CUMPLE** | backend/app/api/v1/me.py y wallet.py (filtran por el usuario de la sesión) | backend/tests/integration/test_authorization.py::test_bola_no_se_puede_cerrar_la_sesion_de_otro; backend/tests/integration/test_webauthn.py (otro usuario no puede revocar); backend/tests/integration/test_wallet_api.py::test_un_jugador_no_ve_ni_mueve_la_billetera_de_otro |  |
| V8.2.3 | L2 | **CUMPLE** | backend/app/api/schemas.py (extra=forbid) | backend/tests/integration/test_authorization.py::test_el_cliente_no_puede_declararse_administrador, test_actualizar_perfil |  |
| V8.2.4 | L3 | **NO APLICA** | — | — | Sin controles adaptativos por contexto. |

### V8.3 · Operation Level Authorization

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V8.3.1 | L1 | **CUMPLE** | backend/app/modules/security/rbac.py, backend/app/api/deps.py | backend/tests/integration/test_authorization.py | Los permisos se leen de la base de datos en cada petición; nada depende del cliente. |
| V8.3.2 | L3 | **CUMPLE** | backend/app/modules/security/rbac.py | backend/tests/integration/test_authorization.py::test_admin_sin_segundo_factor_no_tiene_permisos | Roles y permisos se consultan por petición; la revocación de sesión es inmediata. |
| V8.3.3 | L3 | **NO APLICA** | — | — | No hay servicios intermedios que actúen en nombre del usuario. |

### V8.4 · Other Authorization Considerations

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V8.4.1 | L2 | **NO APLICA** | — | — | Aplicación de un solo inquilino. |
| V8.4.2 | L3 | **PARCIAL** | admin: MFA obligatorio + step-up + sesión corta | backend/tests/integration/test_authorization.py; frontend/e2e/tests/h1.spec.ts | Varias capas (contraseña + segundo factor + reconfirmación); sin verificación de dispositivo (L3). |

### V9.1 · Token source and integrity

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V9.1.1 | L1 | **NO APLICA** | — | — | No hay tokens autocontenidos (JWT): las sesiones son tokens opacos de referencia. |
| V9.1.2 | L1 | **NO APLICA** | — | — | No hay tokens autocontenidos. |
| V9.1.3 | L1 | **NO APLICA** | — | — | No hay tokens autocontenidos. |

### V9.2 · Token content

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V9.2.1 | L1 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_token_de_restablecimiento_caducado | Los tokens de correo se rechazan fuera de su vigencia. |
| V9.2.2 | L2 | **CUMPLE** | backend/app/modules/auth/service.py | backend/tests/integration/test_recovery_passwords.py::test_token_de_verificacion_no_sirve_para_restablecer | Cada token está ligado a su propósito. |
| V9.2.3 | L2 | **NO APLICA** | — | — | No hay tokens con audiencia (un solo servicio). |
| V9.2.4 | L2 | **NO APLICA** | — | — | No se emiten tokens firmados. |

### V10.1 · Generic OAuth and OIDC Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.1.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.1.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.2 · OAuth Client

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.2.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.2.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.2.3 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.3 · OAuth Resource Server

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.3.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.3.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.3.3 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.3.4 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.3.5 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.4 · OAuth Authorization Server

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.4.1 | L1 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.2 | L1 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.3 | L1 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.4 | L1 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.5 | L1 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.6 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.7 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.8 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.9 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.10 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.11 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.12 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.13 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.14 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.15 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.4.16 | L3 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.5 · OIDC Client

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.5.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.5.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.5.3 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.5.4 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.5.5 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.6 · OpenID Provider

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.6.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.6.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V10.7 · Consent Management

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V10.7.1 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.7.2 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |
| V10.7.3 | L2 | **NO APLICA** | — | — | El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia. |

### V11.1 · Cryptographic Inventory and Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.1.1 | L2 | **PARCIAL** | docs/03-arquitectura-seguridad.md, docs/14 (inventario) | — | Claves y ciclo de vida descritos; sin una política formal alineada con NIST SP 800-57. |
| V11.1.2 | L2 | **CUMPLE** | docs/14-asvs-5-mapeo.md (inventario criptográfico) | inventario al final de este documento |  |
| V11.1.3 | L3 | **PENDIENTE** | — | — | Descubrimiento automático de criptografía (L3): pendiente. |
| V11.1.4 | L3 | **PENDIENTE** | — | — | Plan de migración poscuántica (L3): pendiente. |

### V11.2 · Secure Cryptography Implementation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.2.1 | L2 | **CUMPLE** | cryptography, argon2-cffi, py_webauthn | backend/requirements.txt (hashes) y pip-audit | Solo bibliotecas validadas por la industria; ningún algoritmo propio. |
| V11.2.2 | L2 | **PARCIAL** | backend/app/modules/auth/passwords.py (needs_rehash), backend/app/core/crypto.py | — | Argon2id con reajuste de parámetros; el cifrado AES-GCM no lleva identificador de versión de clave. |
| V11.2.3 | L2 | **CUMPLE** | AES-256-GCM, SHA-256, HMAC-SHA-256, ES256 (verificación) | inventario |  |
| V11.2.4 | L3 | **PARCIAL** | hmac.compare_digest / argon2 / cryptography | — | Comparaciones de secretos en tiempo constante por revisión; sin prueba formal (L3). |
| V11.2.5 | L3 | **PARCIAL** | backend/app/core/crypto.py | — | Los fallos de descifrado se rechazan sin detalles; sin prueba de oráculos (L3). |

### V11.3 · Encryption Algorithms

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.3.1 | L1 | **CUMPLE** | backend/app/core/crypto.py | revisión: solo AES-GCM; sin ECB ni PKCS#1 v1.5 |  |
| V11.3.2 | L1 | **CUMPLE** | backend/app/core/crypto.py | backend/tests/integration/test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados |  |
| V11.3.3 | L2 | **CUMPLE** | backend/app/core/crypto.py (AES-GCM autenticado) | backend/tests/integration/test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados |  |
| V11.3.4 | L3 | **PARCIAL** | backend/app/core/crypto.py | — | Nonce aleatorio por cifrado; sin análisis de reutilización por clave (L3). |
| V11.3.5 | L3 | **NO APLICA** | — | — | Se usa cifrado autenticado (AEAD); no hay combinaciones cifrado+MAC separadas. |

### V11.4 · Hashing and Hash-based Functions

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.4.1 | L1 | **CUMPLE** | SHA-256 / HMAC-SHA-256 | inventario |  |
| V11.4.2 | L2 | **CUMPLE** | backend/app/modules/auth/passwords.py (Argon2id 19 MiB, t=2, p=1) | backend/tests/integration/test_recovery_passwords.py::test_la_contrasena_se_guarda_con_argon2id |  |
| V11.4.3 | L2 | **CUMPLE** | SHA-256 | inventario |  |
| V11.4.4 | L2 | **NO APLICA** | — | — | No se derivan claves de contraseñas. |

### V11.5 · Random Values

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.5.1 | L2 | **CUMPLE** | secrets / os.urandom | revisión de código; bandit B311 sin hallazgos |  |
| V11.5.2 | L3 | **PARCIAL** | os.urandom | — | El generador del sistema operativo; sin prueba de carga (L3). |

### V11.6 · Public Key Cryptography

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.6.1 | L2 | **CUMPLE** | backend/app/modules/auth/webauthn_service.py (py_webauthn) | backend/tests/integration/test_webauthn.py | Solo verificación de firmas ES256/RS256; la aplicación no genera claves asimétricas. |
| V11.6.2 | L3 | **NO APLICA** | — | — | El intercambio de claves lo hace TLS en Caddy; la aplicación no implementa ninguno. |

### V11.7 · In-Use Data Cryptography

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V11.7.1 | L3 | **NO CUMPLE** | — | — | Sin cifrado de memoria en uso (L3). Aceptado: entorno local sin multiusuario del anfitrión. |
| V11.7.2 | L3 | **PARCIAL** | backend/app/core/crypto.py | — | Los secretos TOTP se cifran en reposo y se descifran solo al verificar (L3). |

### V12.1 · General TLS Security Guidance

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V12.1.1 | L1 | **PARCIAL** | ops/caddy/Caddyfile (valores predeterminados de Caddy: TLS 1.2/1.3) | verify-h0.ps1 (HTTPS operativo) | Sin prueba que rechace protocolos antiguos explícitamente. |
| V12.1.2 | L2 | **PARCIAL** | ops/caddy/Caddyfile | — | Suites predeterminadas de Caddy (modernas); sin prueba dedicada. |
| V12.1.3 | L2 | **NO APLICA** | — | — | No se usa mTLS. |
| V12.1.4 | L3 | **NO APLICA** | — | — | Autoridad certificadora interna local; OCSP no aplica. |
| V12.1.5 | L3 | **NO CUMPLE** | ops/caddy/Caddyfile | — | ECH (L3) no está habilitado. Aceptado: sin exposición a Internet. |

### V12.2 · HTTPS Communication with External Facing Services

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V12.2.1 | L1 | **CUMPLE** | ops/caddy/Caddyfile | verify-h0.ps1 | El único servicio publicado atiende HTTPS; el puerto HTTP solo redirige. |
| V12.2.2 | L1 | **NO APLICA** | — | — | No hay certificados de confianza pública: el proyecto es local y usa una CA interna (tls internal). Prohibido publicarlo. |

### V12.3 · General Service to Service Communication Security

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V12.3.1 | L2 | **NO CUMPLE** | docker-compose.yml | — | El tráfico backend↔PostgreSQL/Redis/Mailpit va sin TLS dentro de redes de Docker internas y aisladas. Aceptado solo para desarrollo local. |
| V12.3.2 | L2 | **NO APLICA** | — | — | No hay clientes TLS salientes hacia servicios externos. |
| V12.3.3 | L2 | **NO CUMPLE** | docker-compose.yml | — | Comunicación interna sin TLS (redes internas). Aceptado solo para desarrollo local. |
| V12.3.4 | L2 | **NO APLICA** | — | — | No hay conexiones TLS internas entre servicios. |
| V12.3.5 | L3 | **PARCIAL** | docker-compose.yml, ops/postgres/pg_hba.conf | verify-h0.ps1 | Cada servicio se autentica con credencial propia (scram-sha-256, contraseña de Redis), sin autenticación mutua fuerte (L3). |

### V13.1 · Configuration Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V13.1.1 | L2 | **CUMPLE** | docs/07-arquitectura-final-y-criterios-h0-h4.md, docker-compose.yml | verify-h0.ps1 | Servicios y redes documentados; no hay salida a Internet. |
| V13.1.2 | L3 | **PARCIAL** | docker-compose.yml | — | Límites de recursos por contenedor; sin documento de conexiones máximas por servicio (L3). |
| V13.1.3 | L3 | **PARCIAL** | docker-compose.yml | — | Límites de memoria/CPU definidos; estrategia de agotamiento no documentada aparte (L3). |
| V13.1.4 | L3 | **PENDIENTE** | docs/10-operacion-local.md | — | Calendario de rotación de secretos (L3): pendiente. |

### V13.2 · Backend Communication Configuration

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V13.2.1 | L2 | **CUMPLE** | backend/app/db/session.py, docker-compose.yml | verify-h0.ps1 | Cada servicio interno se autentica con credencial propia. |
| V13.2.2 | L2 | **CUMPLE** | ops/postgres/init/10-roles.sh, migrations | backend/tests/integration/test_audit_database.py::test_rol_de_la_aplicacion_no_tiene_ddl_ni_delete; backend/tests/integration/test_purge.py |  |
| V13.2.3 | L2 | **CUMPLE** | ops/scripts/ (generador de credenciales de desarrollo) | verify-h0.ps1 | Credenciales aleatorias; ninguna predeterminada. |
| V13.2.4 | L2 | **CUMPLE** | docker-compose.yml (redes internal: true) | verify-h0.ps1 (sin salida a Internet) |  |
| V13.2.5 | L2 | **CUMPLE** | docker-compose.yml | verify-h0.ps1 |  |
| V13.2.6 | L3 | **PARCIAL** | backend/app/db/session.py | — | Parámetros de pool y tiempos de espera configurados; sin documento por conexión (L3). |

### V13.3 · Secret Management

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V13.3.1 | L2 | **PARCIAL** | docker-compose.yml (secretos como archivos), secrets/ | verify-h0.ps1 (sin secretos en imágenes ni registros) | Sin bóveda de secretos dedicada: secretos de Docker en archivos locales (aceptado en local). |
| V13.3.2 | L2 | **CUMPLE** | docker-compose.yml | verify-h0.ps1 | Cada servicio recibe solo los secretos que necesita. |
| V13.3.3 | L3 | **NO CUMPLE** | — | — | Sin módulo de seguridad aislado/HSM (L3). Aceptado en local. |
| V13.3.4 | L3 | **PENDIENTE** | — | — | Caducidad/rotación automática de secretos (L3): pendiente. |

### V13.4 · Unintended Information Leakage

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V13.4.1 | L1 | **CUMPLE** | backend/.dockerignore, frontend/.dockerignore | revisión + Trivy de imágenes (scan-security.ps1) | Las imágenes no incluyen .git. |
| V13.4.2 | L2 | **CUMPLE** | backend/app/main.py | revisión: FastAPI sin modo debug ni docs/OpenAPI expuestos; Next en modo producción |  |
| V13.4.3 | L2 | **CUMPLE** | ops/caddy/Caddyfile | revisión: no hay file_server ni listados de directorios |  |
| V13.4.4 | L2 | **PARCIAL** | ops/caddy/Caddyfile | — | No hay manejadores de TRACE; sin prueba dedicada. |
| V13.4.5 | L2 | **CUMPLE** | backend/app/main.py (docs_url/openapi_url=None), ops/caddy/Caddyfile | revisión; Mailpit solo detrás de autenticación básica |  |
| V13.4.6 | L3 | **CUMPLE** | ops/caddy/Caddyfile (-Server), frontend/next.config.ts (poweredByHeader: false) | verify-h0.ps1 |  |
| V13.4.7 | L3 | **PARCIAL** | ops/caddy/Caddyfile | — | Solo se enruta a los servicios; sin lista blanca de extensiones (L3). |

### V14.1 · Data Protection Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V14.1.1 | L2 | **CUMPLE** | docs/03-arquitectura-seguridad.md, docs/01-arquitectura-y-datos.md | revisión documental (docs/03 y docs/01) | Datos sensibles clasificados (credenciales, secretos MFA, sesiones, auditoría). |
| V14.1.2 | L2 | **PARCIAL** | docs/03-arquitectura-seguridad.md | — | Requisitos de protección por tipo de dato descritos; sin tabla formal de niveles. |

### V14.2 · General Data Protection

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V14.2.1 | L1 | **CUMPLE** | frontend/src/lib/api.ts, backend/app/modules/auth/service.py | frontend/e2e/tests/h1.spec.ts: token de correo en el fragmento, se borra de la URL | Los datos sensibles van en el cuerpo; los enlaces usan fragmento. |
| V14.2.2 | L2 | **CUMPLE** | backend/app/main.py (Cache-Control: no-store) | backend/tests/integration/test_audit_database.py::test_cabeceras_de_seguridad_de_la_api |  |
| V14.2.3 | L2 | **CUMPLE** | frontend/src/proxy.ts | frontend/e2e/tests/h1.spec.ts: sin recursos externos | Sin rastreadores ni terceros. |
| V14.2.4 | L2 | **PARCIAL** | backend/app/core/logging.py, backend/app/modules/audit/service.py | backend/tests/integration/test_audit_database.py::test_el_log_no_contiene_contrasenas_ni_tokens | Controles de registro y cifrado verificados; sin matriz formal por dato. |
| V14.2.5 | L3 | **CUMPLE** | backend/app/main.py, frontend/src/proxy.ts | Cache-Control: no-store en API y frontend |  |
| V14.2.6 | L3 | **CUMPLE** | backend/app/api/schemas.py (modelos de salida) | backend/tests/integration/test_audit_database.py::test_rol_de_solo_lectura_no_ve_secretos | Las respuestas solo incluyen los campos necesarios. |
| V14.2.7 | L3 | **CUMPLE** | backend/app/cli.py (purge-expired); ops/scripts/backup-db.ps1 | backend/tests/integration/test_purge.py | Retención y purga automática de sesiones y tokens caducados; los movimientos financieros son permanentes por diseño y se respaldan. |
| V14.2.8 | L3 | **NO APLICA** | — | — | No hay archivos subidos por usuarios. |

### V14.3 · Client-side Data Protection

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V14.3.1 | L1 | **PARCIAL** | frontend/ (la sesión es HttpOnly; sin datos autenticados en almacenamiento) | frontend/e2e/tests/h1.spec.ts | No se envía Clear-Site-Data al cerrar sesión; el estado en el DOM se pierde al navegar. |
| V14.3.2 | L2 | **CUMPLE** | backend/app/main.py, frontend/src/proxy.ts | Cache-Control: no-store |  |
| V14.3.3 | L2 | **CUMPLE** | frontend/ | revisión: no se usa localStorage/sessionStorage; la sesión es una cookie HttpOnly |  |

### V15.1 · Secure Coding and Architecture Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V15.1.1 | L1 | **CUMPLE** | docs/11-analisis-vulnerabilidades.md | revisión documental (docs/11) | Plazos de corrección basados en riesgo; CRITICAL/HIGH no se aceptan sin justificación (la excepción de Caddy está documentada). |
| V15.1.2 | L2 | **PARCIAL** | backend/requirements.txt, frontend/package-lock.json, docs/11 | pip-audit, npm audit | Dependencias fijadas con hashes; sin SBOM en formato estándar. |
| V15.1.3 | L2 | **PARCIAL** | backend/app/modules/auth/passwords.py (semáforo Argon2id) | backend/tests/integration/test_ratelimit.py | Funciones costosas identificadas (Argon2id) y limitadas. |
| V15.1.4 | L3 | **PENDIENTE** | — | — | Lista de componentes riesgosos (L3): pendiente. |
| V15.1.5 | L3 | **PENDIENTE** | — | — | Lista de funcionalidad peligrosa (L3): pendiente. |

### V15.2 · Security Architecture and Dependencies

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V15.2.1 | L1 | **CUMPLE** | docs/11-analisis-vulnerabilidades.md | pip-audit, npm audit, Trivy (scan-security.ps1) | Excepción vigente: Caddy/go-jose (HIGH) aceptada solo en local con 7 condiciones (docs/11). |
| V15.2.2 | L2 | **CUMPLE** | backend/app/modules/security/ratelimit.py, backend/app/modules/auth/passwords.py | backend/tests/integration/test_ratelimit.py | Límites de intentos, semáforo de Argon2id y límites de recursos en Compose. |
| V15.2.3 | L2 | **CUMPLE** | imágenes mínimas (Alpine, no root, solo lectura) | Trivy; verify-h0.ps1 |  |
| V15.2.4 | L3 | **PARCIAL** | backend/requirements.txt (hashes), package-lock.json | — | Hashes en Python y integridad en npm; sin repositorio interno de paquetes (L3). |
| V15.2.5 | L3 | **PARCIAL** | backend/app/modules/auth/passwords.py | — | Argon2id y verificación de WebAuthn aisladas con semáforos/límites (L3). |

### V15.3 · Defensive Coding

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V15.3.1 | L1 | **CUMPLE** | backend/app/api/schemas.py | backend/tests/integration/test_audit_database.py::test_rol_de_solo_lectura_no_ve_secretos | Modelos de salida explícitos. |
| V15.3.2 | L2 | **NO APLICA** | — | — | El servidor no hace llamadas salientes a URL externas. |
| V15.3.3 | L2 | **CUMPLE** | backend/app/api/schemas.py (extra=forbid) | backend/tests/integration/test_authorization.py::test_el_cliente_no_puede_declararse_administrador |  |
| V15.3.4 | L2 | **CUMPLE** | backend/app/modules/security/netinfo.py | backend/tests/integration/test_ratelimit.py::test_cabecera_xff_de_un_cliente_directo_no_evade_el_limite |  |
| V15.3.5 | L2 | **CUMPLE** | mypy --strict + TypeScript estricto | scripts de verificación (check-backend.ps1, tsc) |  |
| V15.3.6 | L2 | **PARCIAL** | frontend/ | — | No se fusionan objetos del usuario; sin análisis específico de contaminación de prototipos. |
| V15.3.7 | L2 | **PARCIAL** | FastAPI/Pydantic | — | Los parámetros duplicados no se usan; sin prueba dedicada. |

### V15.4 · Safe Concurrency

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V15.4.1 | L3 | **PARCIAL** | backend/app/modules/security/ratelimit.py (Redis atómico) | backend/tests/integration/test_ratelimit.py | Estado compartido solo en Redis/PostgreSQL con operaciones atómicas. |
| V15.4.2 | L3 | **CUMPLE** | backend/app/modules/auth/webauthn_service.py (UPDATE condicional), GETDEL de desafíos; backend/app/modules/wallet/ledger.py (comprobación+acción bajo bloqueo) | backend/tests/integration/test_webauthn.py::test_contador_que_no_avanza_indica_clonado; backend/tests/integration/test_wallet_concurrency.py::test_liquidar_y_reembolsar_a_la_vez_solo_un_cierre |  |
| V15.4.3 | L3 | **PARCIAL** | — | — | Sin bloqueos propios; sin análisis de interbloqueos (L3). |
| V15.4.4 | L3 | **PARCIAL** | Semáforo de Argon2id | — | Reparto limitado; sin prueba de inanición (L3). |

### V16.1 · Security Logging Documentation

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V16.1.1 | L2 | **CUMPLE** | docs/03-arquitectura-seguridad.md, docs/13-h1-resultados.md | revisión documental (docs/03 y docs/13) | Eventos, formato y destino de los registros documentados. |

### V16.2 · General Logging

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V16.2.1 | L2 | **CUMPLE** | backend/app/modules/audit/service.py, backend/app/core/logging.py | backend/tests/integration/test_audit_database.py::test_la_auditoria_registra_eventos_y_la_cadena_es_valida | Cuándo, quién, qué y desde dónde. |
| V16.2.2 | L2 | **CUMPLE** | backend/app/core/logging.py (UTC ISO 8601) | backend/tests/integration/test_audit_database.py |  |
| V16.2.3 | L2 | **CUMPLE** | backend/app/core/logging.py | revisión: solo salida estándar de los contenedores y la tabla de auditoría |  |
| V16.2.4 | L2 | **CUMPLE** | backend/app/core/logging.py (JSON) | revisión: formato JSON común |  |
| V16.2.5 | L2 | **CUMPLE** | backend/app/core/logging.py (_SENSITIVE_KEYS) | backend/tests/integration/test_audit_database.py::test_el_log_no_contiene_contrasenas_ni_tokens, test_login_fallido_se_audita_sin_datos_sensibles |  |

### V16.3 · Security Events

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V16.3.1 | L2 | **CUMPLE** | backend/app/modules/audit/service.py, backend/app/modules/auth/service.py | backend/tests/integration/test_audit_database.py::test_login_fallido_se_audita_sin_datos_sensibles; backend/tests/integration/test_webauthn.py (auditoría de altas, fallos y revocaciones) |  |
| V16.3.2 | L2 | **CUMPLE** | backend/app/modules/audit/service.py, backend/app/api/deps.py | backend/tests/integration/test_authorization.py (accesos denegados) | Se registran las denegaciones de permisos. |
| V16.3.3 | L2 | **PARCIAL** | backend/app/modules/audit/service.py | backend/tests/integration/test_registration_login.py::test_entradas_estrictas | Se auditan los intentos relevantes de autenticación; no todos los rechazos de validación. |
| V16.3.4 | L2 | **PARCIAL** | backend/app/main.py | backend/tests/integration/test_audit_database.py::test_errores_internos_no_filtran_detalles | Los errores inesperados se registran sin detalles al cliente; sin alertas. |

### V16.4 · Log Protection

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V16.4.1 | L2 | **CUMPLE** | backend/app/core/logging.py (JSON) | revisión: la serialización JSON escapa saltos de línea |  |
| V16.4.2 | L2 | **CUMPLE** | migraciones: disparadores sin UPDATE/DELETE/TRUNCATE (auditoría y ledger); cadenas de hashes | backend/tests/integration/test_audit_database.py::test_la_aplicacion_no_puede_modificar_ni_borrar_la_auditoria, test_el_verificador_detecta_manipulaciones; backend/tests/integration/test_ledger_db_guards.py::test_ni_el_dueno_del_esquema_puede_modificar_el_ledger |  |
| V16.4.3 | L2 | **PENDIENTE** | — | — | Envío a un sistema separado: no se envía a ningún servicio externo (proyecto local); queda pendiente un destino local separado. |

### V16.5 · Error Handling

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V16.5.1 | L2 | **CUMPLE** | backend/app/main.py, backend/app/core/errors.py | backend/tests/integration/test_audit_database.py::test_errores_internos_no_filtran_detalles |  |
| V16.5.2 | L2 | **CUMPLE** | backend/app/modules/security/ratelimit.py | backend/tests/integration/test_audit_database.py::test_si_redis_falla_las_rutas_de_autenticacion_se_cierran | Falla cerrado ante la caída de Redis. |
| V16.5.3 | L2 | **CUMPLE** | backend/app/main.py, backend/app/modules/security/ratelimit.py | backend/tests/integration/test_audit_database.py::test_si_redis_falla_las_rutas_de_autenticacion_se_cierran |  |
| V16.5.4 | L3 | **CUMPLE** | backend/app/main.py | backend/tests/integration/test_audit_database.py::test_errores_internos_no_filtran_detalles | Manejador global de excepciones. |

### V17.1 · TURN Server

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V17.1.1 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.1.2 | L3 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |

### V17.2 · Media

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V17.2.1 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.2 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.3 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.4 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.5 | L3 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.6 | L3 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.7 | L3 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.2.8 | L3 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |

### V17.3 · Signaling

| ID | Nivel | Estado | Componente | Evidencia | Nota |
|---|---|---|---|---|---|
| V17.3.1 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
| V17.3.2 | L2 | **NO APLICA** | — | — | No hay WebRTC (TURN, medios ni señalización). |
