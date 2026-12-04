"""Genera docs/14-asvs-5-mapeo.md y docs/evidencia/h2/asvs-5.0-mapeo.csv a partir del CSV OFICIAL de ASVS 5.0.0
(docs/referencia/ASVS-5.0.0-en.csv) y de la tabla de evaluación de este archivo.

Uso (desde la raíz del repositorio):  python ops/scripts/gen-asvs.py

Estados (nunca "cumple" sin evidencia verificable):
  CUMPLE        implementado y con evidencia verificable (prueba automatizada, comprobación de verify-h0 o configuración citada)
  PARCIAL       implementado en parte, o sin prueba dedicada: la nota dice qué falta
  PENDIENTE     le corresponde a un hito posterior (H2 en adelante) o está por hacer
  NO CUMPLE     no cumple y se acepta de forma explícita para el entorno LOCAL (con justificación)
  NO APLICA     el requisito no tiene objeto en este sistema (con justificación)
"""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "docs" / "referencia" / "ASVS-5.0.0-en.csv"
OUT_MD = ROOT / "docs" / "14-asvs-5-mapeo.md"
OUT_CSV = ROOT / "docs" / "evidencia" / "h2" / "asvs-5.0-mapeo.csv"

C, P, PEN, NC, NA = "CUMPLE", "PARCIAL", "PENDIENTE", "NO CUMPLE", "NO APLICA"

# Abreviaturas de componentes y pruebas
SVC = "backend/app/modules/auth/service.py"
SES = "backend/app/modules/auth/sessions.py"
PWD = "backend/app/modules/auth/passwords.py"
MFA = "backend/app/modules/auth/mfa.py"
WA = "backend/app/modules/auth/webauthn_service.py"
RL = "backend/app/modules/security/ratelimit.py"
CSRF = "backend/app/modules/security/csrf.py"
RBAC = "backend/app/modules/security/rbac.py"
DEPS = "backend/app/api/deps.py"
AUD = "backend/app/modules/audit/service.py"
MAIN = "backend/app/main.py"
CADDY = "ops/caddy/Caddyfile"
PROXY = "frontend/src/proxy.ts"
COMPOSE = "docker-compose.yml"
SCHEMAS = "backend/app/api/schemas.py"
T = "backend/tests/integration/"
E2E = "frontend/e2e/tests/h1.spec.ts"


def r(status, comp, ev, note=""):
    return (status, comp, ev, note)


# --------------------------------------------------------------------------------- evaluación por requisito
EX: dict[str, tuple[str, str, str, str]] = {
    # V1
    "1.1.1": r(P, "FastAPI/Starlette + Next.js", "—", "La decodificación la hace una sola vez el framework; sin prueba dedicada."),
    "1.1.2": r(C, "React (escape automático), FastAPI (JSON)", f"{E2E}: «alias malicioso rechazado y sin inyección de HTML»"),
    "1.2.1": r(C, "React (escape contextual), JSON de la API", f"{E2E}: alias malicioso; CSP con nonce"),
    "1.2.2": r(C, "backend/app/api/v1/me.py (parse_uuid); el frontend no construye URLs con datos no confiables", f"{T}test_authorization.py"),
    "1.2.3": r(C, "FastAPI serializa JSON; sin JavaScript dinámico", f"{E2E}: sin violaciones de CSP"),
    "1.2.4": r(C, "SQLAlchemy (consultas parametrizadas)", "bandit sin hallazgos (scan-security.ps1); " + f"{T}test_registration_login.py::test_entradas_estrictas"),
    "1.2.5": r(NA, "—", "bandit (B602–B607) sin hallazgos", "La aplicación no ejecuta comandos del sistema operativo."),
    "1.2.6": r(NA, "—", "—", "No hay LDAP."),
    "1.2.7": r(NA, "—", "—", "No se usa XML/XPath."),
    "1.2.8": r(NA, "—", "—", "No hay procesadores LaTeX."),
    "1.2.9": r(C, "backend/app/core/logging.py, passwords.py (expresiones fijas)", "revisión de código: ninguna expresión regular se construye con datos del usuario"),
    "1.2.10": r(NA, "—", "—", "H1 no genera CSV ni hojas de cálculo; se reevaluará si H4 exporta datos."),
    "1.3.1": r(NA, "—", "—", "No hay entrada HTML enriquecida (editores WYSIWYG)."),
    "1.3.2": r(C, "backend/ + frontend/", "ruff (reglas S307/S102) y bandit sin hallazgos", "No se usa eval()/exec()."),
    "1.3.3": r(C, SCHEMAS, f"{T}test_registration_login.py::test_alias_repetido_y_reservado, test_entradas_estrictas"),
    "1.3.4": r(NA, "—", "—", "No hay SVG subido por usuarios. El QR de TOTP lo genera el servidor y se muestra como <img>, no como marcado."),
    "1.3.5": r(NA, "—", "—", "No se admite Markdown/BBCode/CSS/XSL de usuarios."),
    "1.3.6": r(NA, "—", "—", "El servidor no solicita URL proporcionadas por usuarios (SSRF sin superficie)."),
    "1.3.7": r(C, "backend/app/modules/mailer/service.py", "revisión de código + bandit B701", "Los correos usan plantillas fijas; no se crean plantillas con datos no confiables."),
    "1.3.8": r(NA, "—", "—", "No hay JNDI (no es una aplicación Java)."),
    "1.3.9": r(NA, "—", "—", "No hay memcache."),
    "1.3.10": r(P, "backend/app/core/logging.py", "—", "Los registros son JSON estructurados; sin prueba dedicada de cadenas de formato."),
    "1.3.11": r(C, "backend/app/modules/mailer/service.py (email.message.EmailMessage)", "revisión de código", "EmailMessage rechaza saltos de línea en cabeceras; el destinatario es el correo ya validado."),
    "1.3.12": r(P, "—", "—", "Las expresiones son fijas y simples; sin análisis formal de ReDoS (L3)."),
    "1.4.1": r(NA, "—", "—", "Python y TypeScript son lenguajes con gestión de memoria; no hay código nativo propio."),
    "1.4.2": r(NA, "—", "—", "Sin aritmética de enteros de ancho fijo (Python); el contador de WebAuthn es BIGINT."),
    "1.4.3": r(NA, "—", "—", "Sin gestión manual de memoria."),
    "1.5.1": r(NA, "—", "—", "No se procesa XML."),
    "1.5.2": r(C, "Pydantic (modelos estrictos, extra=forbid)", f"{T}test_registration_login.py::test_entradas_estrictas", "Solo JSON hacia modelos tipados; no se usa pickle ni formatos con objetos arbitrarios."),
    "1.5.3": r(P, "—", "—", "Un único analizador JSON por componente; sin análisis de diferenciales (L3)."),
    # V2
    "2.1.1": r(P, SCHEMAS, f"{T}test_registration_login.py::test_entradas_estrictas", "Las reglas están en los esquemas (código) y en docs/13; falta un catálogo documental único."),
    "2.1.2": r(P, "docs/06-juegos-y-economia.md", "—", "Reglas de coherencia entre campos de la economía documentadas; se implementan en H2."),
    "2.1.3": r(C, "docs/06-juegos-y-economia.md, backend/app/modules/wallet/economy.py", "backend/tests/integration/test_wallet_operations.py; backend/tests/unit/test_economy.py", "Límites de la economía (bono, recarga, tope, liberación) documentados e implementados con reglas puras y pruebas."),
    "2.2.1": r(C, SCHEMAS, f"{T}test_registration_login.py::test_entradas_estrictas"),
    "2.2.2": r(C, "validación en el servidor (Pydantic); el frontend solo mejora la usabilidad", f"{T}test_registration_login.py (las pruebas llaman a la API directamente)"),
    "2.2.3": r(P, SVC, f"{T}test_password_policy.py", "Relaciones entre campos (contraseña vs. correo/alias) verificadas; sin otras combinaciones en H1."),
    "2.3.1": r(C, DEPS + " (niveles de sesión) y backend/app/modules/wallet/service.py (reserva → liquidación/reembolso)", f"{T}test_mfa.py::test_login_de_administrador_exige_segundo_factor; backend/tests/integration/test_wallet_operations.py::test_liquidaciones_duplicadas_y_cierres_incompatibles"),
    "2.3.2": r(C, "backend/app/modules/wallet/economy.py, ledger_grammar (PostgreSQL), " + RL, "backend/tests/integration/test_wallet_operations.py (bono, recarga, premios, liberación); backend/tests/integration/test_ratelimit.py", "Límites de negocio de la economía aplicados en el servidor y exigidos de nuevo por la base de datos."),
    "2.3.3": r(C, "backend/app/modules/wallet/ledger.py (execute: una transacción atómica)", "backend/tests/integration/test_ledger_service.py::test_un_fallo_de_auditoria_deshace_todo; backend/tests/integration/test_wallet_concurrency.py::test_bono_caida_despues_del_commit_el_reintento_devuelve_el_original", "Toda operación con créditos ocurre en una sola transacción de PostgreSQL."),
    "2.3.4": r(C, "backend/app/modules/wallet/ledger.py (FOR NO KEY UPDATE del monedero)", "backend/tests/integration/test_wallet_concurrency.py::test_reservas_simultaneas_no_gastan_dos_veces_el_mismo_saldo; backend/tests/integration/test_ledger_concurrency.py::test_cientos_de_operaciones_sobre_un_monedero", "Bloqueo de fila por monedero, índices únicos y restricciones diferidas."),
    "2.3.5": r(PEN, "—", "—", "Aprobación de varias personas para acciones de alto valor: administración avanzada (H4)."),
    "2.4.1": r(C, RL, f"{T}test_ratelimit.py (9 pruebas); backend/tests/integration/test_wallet_api.py::test_limite_de_uso_en_las_operaciones; {T}test_registration_login.py::test_fuerza_bruta_bloquea_y_es_uniforme"),
    "2.4.2": r(PEN, "—", "—", "Tiempos humanos en flujos de negocio: juegos (H2+)."),
    # V3
    "3.1.1": r(P, "docs/03-arquitectura-seguridad.md", "—", "El requisito de navegadores modernos (HTTPS, CSP) está implícito; falta declararlo expresamente."),
    "3.2.1": r(C, CADDY + ", " + MAIN, f"{T}test_audit_database.py::test_cabeceras_de_seguridad_de_la_api", "Content-Type correcto y nosniff."),
    "3.2.2": r(C, "React (texto, nunca dangerouslySetInnerHTML)", f"{E2E}: alias malicioso"),
    "3.2.3": r(P, "React", "—", "Sin acceso a variables globales por nombre; sin prueba dedicada (L3)."),
    "3.3.1": r(C, SES + " (set_session_cookie)", f"{E2E}: cookie __Host-vc_session Secure"),
    "3.3.2": r(C, SES, f"{E2E}: SameSite=Lax"),
    "3.3.3": r(C, SES, f"{E2E}: cookie con prefijo __Host- (path=/, sin Domain)"),
    "3.3.4": r(C, SES, f"{E2E}: HttpOnly y document.cookie no la contiene"),
    "3.3.5": r(C, SES, "la cookie contiene solo un identificador opaco de 43 caracteres"),
    "3.4.1": r(C, CADDY, "verify-h0.ps1 (cabeceras); " + f"{T}test_audit_database.py::test_cabeceras_de_seguridad_de_la_api", "HSTS max-age=31536000."),
    "3.4.2": r(C, MAIN, f"{T}test_sessions_csrf.py::test_csrf_origin_cross_site_con_cookie_valida_es_rechazado", "No se habilita CORS: mismo origen."),
    "3.4.3": r(C, PROXY, f"{E2E}: «sin violaciones de CSP» y todo script con nonce", "CSP con nonce por petición."),
    "3.4.4": r(C, CADDY + ", " + MAIN, f"{T}test_audit_database.py::test_cabeceras_de_seguridad_de_la_api"),
    "3.4.5": r(C, CADDY, "verify-h0.ps1", "Referrer-Policy: strict-origin-when-cross-origin."),
    "3.4.6": r(C, PROXY + ", " + CADDY, "frame-ancestors 'none' en CSP (verify-h0.ps1)"),
    "3.4.7": r(PEN, "—", "—", "Informe de violaciones de CSP (L3): no se envía a ningún sistema externo; se evaluará con un receptor local."),
    "3.4.8": r(C, CADDY, "verify-h0.ps1", "Cross-Origin-Opener-Policy: same-origin."),
    "3.5.1": r(C, CSRF, f"{T}test_sessions_csrf.py::test_csrf_origin_obligatorio_en_mutaciones, test_csrf_token_por_sesion"),
    "3.5.2": r(C, CSRF, f"{T}test_sessions_csrf.py::test_csrf_origin_cross_site_con_cookie_valida_es_rechazado"),
    "3.5.3": r(C, "routers de api/v1 (mutaciones solo POST/PATCH/DELETE)", f"{T}test_sessions_csrf.py::test_csrf_origin_obligatorio_en_mutaciones"),
    "3.5.4": r(NA, "—", "—", "Una sola aplicación y un solo origen; no hay aplicaciones separadas que aislar por nombre de host."),
    "3.5.5": r(NA, "—", "—", "No se usa postMessage."),
    "3.5.6": r(C, "—", "revisión: no existe ningún endpoint JSONP"),
    "3.5.7": r(C, "frontend/", "los datos autenticados solo viajan por la API JSON con cookie SameSite", "No hay datos de usuario en archivos JavaScript."),
    "3.5.8": r(P, CADDY + ", " + CSRF, "—", "Los recursos autenticados son JSON; sin imágenes/vídeos autenticados. Sin prueba específica de Sec-Fetch (L3)."),
    "3.6.1": r(C, PROXY, f"{E2E}: sin recursos externos (CSP default-src 'self')", "No se carga ningún activo desde CDN."),
    "3.7.1": r(C, "frontend/", "revisión: sin plugins ni tecnologías obsoletas"),
    "3.7.2": r(C, "frontend/ (solo rutas internas)", f"{E2E}: ruta protegida redirige a /entrar", "Sin redirecciones a dominios externos."),
    "3.7.3": r(NA, "—", "—", "No hay enlaces/redirecciones a sitios externos."),
    "3.7.4": r(NA, "—", "—", "El proyecto es local y nunca tendrá dominio público (precarga HSTS sin sentido)."),
    "3.7.5": r(PEN, "—", "—", "Aviso por navegador no compatible: pendiente (L3)."),
    # V4
    "4.1.1": r(C, MAIN + ", FastAPI", f"{T}test_audit_database.py::test_cabeceras_de_seguridad_de_la_api"),
    "4.1.2": r(C, CADDY + " (puerto 8080 redirige 308 a HTTPS)", "verify-h0.ps1"),
    "4.1.3": r(C, "backend/app/modules/security/netinfo.py", f"{T}test_ratelimit.py::test_cabecera_xff_de_un_cliente_directo_no_evade_el_limite", "X-Forwarded-For solo se acepta de pares privados/loopback (Caddy)."),
    "4.1.4": r(P, "FastAPI (405 para métodos no definidos)", "—", "Sin prueba que recorra todos los métodos HTTP (L3)."),
    "4.1.5": r(NA, "—", "—", "No hay transacciones que requieran firma por mensaje."),
    "4.2.1": r(P, "Caddy → Uvicorn/Next", "—", "Sin prueba de contrabando de peticiones; componentes actuales y de un solo salto."),
    "4.2.2": r(P, "Caddy/Uvicorn", "—", "Gestionado por componentes estándar; sin prueba dedicada (L3)."),
    "4.2.3": r(P, "Caddy/Uvicorn", "—", "Gestionado por componentes estándar; sin prueba dedicada (L3)."),
    "4.2.4": r(P, "Caddy/Uvicorn", "—", "Gestionado por componentes estándar; sin prueba dedicada (L3)."),
    "4.2.5": r(NA, "—", "—", "El servidor no construye peticiones HTTP salientes con datos del usuario."),
    "4.3.1": r(NA, "—", "—", "No hay GraphQL."),
    "4.3.2": r(NA, "—", "—", "No hay GraphQL."),
    # V6
    "6.1.1": r(C, "docs/13-h1-resultados.md, " + RL, f"{T}test_ratelimit.py", "Diseño de límites combinados documentado."),
    "6.1.2": r(C, PWD + " (docstring) y backend/app/modules/auth/data/", f"{T}test_password_policy.py", "Lista de palabras contextuales: nombre del casino, correo, alias."),
    "6.1.3": r(C, "docs/13-h1-resultados.md", f"{T}test_authorization.py::test_anonimo_recibe_401_en_cada_endpoint_protegido", "Rutas: contraseña, contraseña+TOTP, contraseña+llave, códigos de recuperación."),
    "6.2.1": r(C, PWD + " (mínimo 15)", f"{T}test_registration_login.py::test_politica_de_contrasenas"),
    "6.2.2": r(C, SVC + " (change_password)", f"{T}test_recovery_passwords.py::test_cambiar_contrasena"),
    "6.2.3": r(C, SVC, f"{T}test_recovery_passwords.py::test_cambiar_contrasena"),
    "6.2.4": r(P, PWD + " + data/common_passwords.txt (~140 entradas)", f"{T}test_password_policy.py", "Lista local reducida (no las 3000 principales) más reglas contextuales y heurísticas; no hay corpus offline."),
    "6.2.5": r(C, PWD, f"{T}test_registration_login.py::test_frase_larga_sin_reglas_de_composicion_es_valida"),
    "6.2.6": r(C, "frontend/src/components/forms/*Form.tsx (type=password)", "revisión de código"),
    "6.2.7": r(C, "frontend/src/components/forms/", "revisión: sin bloqueo de pegado ni de gestores de contraseñas (autocomplete correcto)"),
    "6.2.8": r(C, PWD, f"{T}test_registration_login.py", "La contraseña se verifica tal cual (solo normalización Unicode NFKC, sin truncar ni cambiar mayúsculas)."),
    "6.2.9": r(C, PWD + " (máximo 128)", "backend/tests/unit/test_passwords_netinfo.py::test_politica"),
    "6.2.10": r(C, SVC, "revisión: no hay caducidad periódica de contraseñas"),
    "6.2.11": r(C, PWD, f"{T}test_password_policy.py::test_contrasenas_prohibidas_se_rechazan_sin_revelar_nada"),
    "6.2.12": r(P, PWD, f"{T}test_password_policy.py", "Sin corpus de contraseñas filtradas: el proyecto es local y no consulta servicios externos (decisión del propietario). Limitación documentada."),
    "6.3.1": r(C, RL, f"{T}test_ratelimit.py; {E2E}: fuerza bruta"),
    "6.3.2": r(C, "backend/app/cli.py (create-admin)", "revisión: no existen cuentas predeterminadas; el administrador se crea con contraseña elegida"),
    "6.3.3": r(P, SVC + ", " + MFA, f"{T}test_mfa.py::test_login_de_administrador_exige_segundo_factor", "Obligatorio para administradores; opcional para jugadores (decisión de producto)."),
    "6.3.4": r(C, DEPS, f"{T}test_authorization.py::test_anonimo_recibe_401_en_cada_endpoint_protegido"),
    "6.3.5": r(PEN, "—", "—", "Aviso al usuario por intentos sospechosos (L3): pendiente."),
    "6.3.6": r(P, SVC, "—", "El correo no es un factor de inicio de sesión, pero sí recupera la contraseña (L3)."),
    "6.3.7": r(PEN, "—", "—", "Avisos por cambio de credenciales (L3): no verificados; pendiente."),
    "6.3.8": r(C, SVC, f"{T}test_registration_login.py::test_login_mismo_error_para_usuario_inexistente_y_clave_incorrecta, test_registro_respuesta_uniforme_con_correo_existente; {T}test_recovery_passwords.py::test_olvide_mi_contrasena_respuesta_identica_exista_o_no"),
    "6.4.1": r(C, SVC, f"{T}test_recovery_passwords.py::test_token_de_restablecimiento_caducado", "No hay contraseñas iniciales; los enlaces son aleatorios y caducan."),
    "6.4.2": r(C, PWD, f"{T}test_password_policy.py (sin pistas en las respuestas)", "No existen preguntas secretas ni pistas."),
    "6.4.3": r(C, SVC, f"{T}test_recovery_passwords.py::test_restablecer_contrasena_un_solo_uso_y_revoca_sesiones", "Restablecer no inicia sesión: el siguiente acceso sigue exigiendo el segundo factor."),
    "6.4.4": r(PEN, "—", "—", "Recuperación con comprobación de identidad si se pierde un factor: hoy solo códigos de recuperación (sin recuperación asistida)."),
    "6.4.5": r(NA, "—", "—", "Ningún mecanismo de autenticación caduca."),
    "6.4.6": r(NA, "—", "—", "En H1 los administradores no inician restablecimientos de contraseña de otros usuarios."),
    "6.5.1": r(C, MFA + ", " + WA, f"{T}test_mfa.py::test_un_codigo_totp_no_se_puede_reutilizar, test_codigo_de_recuperacion_funciona_una_sola_vez; {T}test_webauthn.py (desafío de un solo uso)"),
    "6.5.2": r(C, MFA, f"{T}test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados", "Códigos de recuperación hasheados; semilla TOTP cifrada con AES-256-GCM."),
    "6.5.3": r(C, MFA + ", " + WA, "revisión: secrets/os.urandom para semillas, códigos y desafíos"),
    "6.5.4": r(C, MFA, f"{T}test_mfa.py", "Códigos de recuperación de 16 caracteres alfanuméricos."),
    "6.5.5": r(C, MFA + ", " + WA, f"{T}test_webauthn.py (desafío caduca a los 120 s); TOTP de 30 s"),
    "6.5.6": r(P, WA, f"{T}test_webauthn.py (revocación de llaves)", "Las llaves se pueden revocar; el TOTP solo se sustituye reconfigurando (sin revocación individual)."),
    "6.5.7": r(NA, "—", "—", "No se usa biometría propia; la verificación de usuario ocurre dentro del autenticador."),
    "6.5.8": r(C, MFA, "revisión: la hora la fija el servidor, nunca el cliente"),
    "6.6.1": r(NA, "—", "—", "No se envían OTP por SMS/telefonía."),
    "6.6.2": r(NA, "—", "—", "No hay autenticación fuera de banda; los enlaces de correo son de verificación/recuperación (un solo uso, ligados a propósito)."),
    "6.6.3": r(NA, "—", "—", "No hay códigos fuera de banda."),
    "6.6.4": r(NA, "—", "—", "No hay notificaciones push."),
    "6.7.1": r(P, "tabla webauthn_credentials", f"{T}test_webauthn.py::test_solo_se_guarda_la_clave_publica", "Las claves públicas viven en la base de datos; el rol de aplicación solo puede actualizar contador y revocación."),
    "6.7.2": r(C, WA, f"{T}test_webauthn.py", "Desafío de 32 bytes aleatorios, de un solo uso, ligado a sesión y usuario."),
    "6.8.1": r(NA, "—", "—", "No hay proveedor de identidad externo."),
    "6.8.2": r(NA, "—", "—", "No hay proveedor de identidad externo."),
    "6.8.3": r(NA, "—", "—", "No hay proveedor de identidad externo."),
    "6.8.4": r(NA, "—", "—", "No hay proveedor de identidad externo."),
    # V7
    "7.1.1": r(C, "docs/13-h1-resultados.md", f"{T}test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta", "Inactividad y duración absoluta documentadas (más cortas para administradores)."),
    "7.1.2": r(P, SES, f"{T}test_sessions_csrf.py::test_listar_y_cerrar_otras_sesiones", "Se permiten varias sesiones y se pueden cerrar; el máximo concurrente no está limitado."),
    "7.1.3": r(NA, "—", "—", "No hay federación ni inicio de sesión único."),
    "7.2.1": r(C, DEPS + ", " + SES, f"{T}test_sessions_csrf.py::test_logout_revoca_y_el_token_robado_no_sirve"),
    "7.2.2": r(C, SES, f"{T}test_sessions_csrf.py::test_token_no_se_guarda_en_claro", "Token opaco de referencia."),
    "7.2.3": r(C, SES, f"{T}test_sessions_csrf.py::test_token_no_se_guarda_en_claro", "256 bits de CSPRNG; solo se guarda el hash SHA-256."),
    "7.2.4": r(C, SES, f"{T}test_sessions_csrf.py::test_login_rota_la_sesion_previa; {T}test_webauthn.py (rotación al elevar la sesión)"),
    "7.3.1": r(C, SES, f"{T}test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta"),
    "7.3.2": r(C, SES, f"{T}test_sessions_csrf.py::test_caducidad_inactiva_y_absoluta"),
    "7.4.1": r(C, SES, f"{T}test_sessions_csrf.py::test_logout_revoca_y_el_token_robado_no_sirve"),
    "7.4.2": r(P, SVC + " (revocar sesiones de un usuario)", f"{T}test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente", "La suspensión/borrado de cuentas se implementa con la administración avanzada (H4)."),
    "7.4.3": r(C, SVC, f"{T}test_recovery_passwords.py::test_restablecer_contrasena_un_solo_uso_y_revoca_sesiones; {T}test_recovery_passwords.py::test_cambiar_contrasena"),
    "7.4.4": r(C, "frontend/src/components/SiteHeader.tsx", f"{E2E}: botón «Salir» visible en las páginas autenticadas"),
    "7.4.5": r(C, "backend/app/api/v1/admin.py", f"{T}test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente"),
    "7.5.1": r(C, SVC + " (contraseña actual, step-up)", f"{T}test_recovery_passwords.py::test_cambiar_contrasena; {T}test_webauthn.py::test_agregar_una_llave_exige_mfa_reciente"),
    "7.5.2": r(C, "backend/app/api/v1/me.py", f"{T}test_sessions_csrf.py::test_listar_y_cerrar_otras_sesiones"),
    "7.5.3": r(C, DEPS + " (require_recent_mfa)", f"{T}test_authorization.py::test_revocar_sesiones_de_un_usuario_exige_mfa_reciente"),
    "7.6.1": r(NA, "—", "—", "No hay federación."),
    "7.6.2": r(C, SVC, f"{T}test_registration_login.py", "Las sesiones solo se crean con una acción explícita de inicio de sesión."),
    # V8
    "8.1.1": r(C, "docs/03-arquitectura-seguridad.md, " + RBAC, f"{T}test_authorization.py"),
    "8.1.2": r(P, "docs/03-arquitectura-seguridad.md", "—", "Reglas por campo documentadas de forma general (perfil: alias/avatar)."),
    "8.1.3": r(NA, "—", "—", "No se usan atributos de contexto (hora, ubicación) para autorizar."),
    "8.1.4": r(NA, "—", "—", "No se usan factores contextuales en las decisiones."),
    "8.2.1": r(C, RBAC + ", " + DEPS, f"{T}test_authorization.py::test_jugador_no_accede_a_administracion, test_anonimo_recibe_401_en_cada_endpoint_protegido"),
    "8.2.2": r(C, "backend/app/api/v1/me.py y wallet.py (filtran por el usuario de la sesión)", f"{T}test_authorization.py::test_bola_no_se_puede_cerrar_la_sesion_de_otro; {T}test_webauthn.py (otro usuario no puede revocar); backend/tests/integration/test_wallet_api.py::test_un_jugador_no_ve_ni_mueve_la_billetera_de_otro"),
    "8.2.3": r(C, SCHEMAS + " (extra=forbid)", f"{T}test_authorization.py::test_el_cliente_no_puede_declararse_administrador, test_actualizar_perfil"),
    "8.2.4": r(NA, "—", "—", "Sin controles adaptativos por contexto."),
    "8.3.1": r(C, RBAC + ", " + DEPS, f"{T}test_authorization.py", "Los permisos se leen de la base de datos en cada petición; nada depende del cliente."),
    "8.3.2": r(C, RBAC, f"{T}test_authorization.py::test_admin_sin_segundo_factor_no_tiene_permisos", "Roles y permisos se consultan por petición; la revocación de sesión es inmediata."),
    "8.3.3": r(NA, "—", "—", "No hay servicios intermedios que actúen en nombre del usuario."),
    "8.4.1": r(NA, "—", "—", "Aplicación de un solo inquilino."),
    "8.4.2": r(P, "admin: MFA obligatorio + step-up + sesión corta", f"{T}test_authorization.py; {E2E}", "Varias capas (contraseña + segundo factor + reconfirmación); sin verificación de dispositivo (L3)."),
    # V9
    "9.1.1": r(NA, "—", "—", "No hay tokens autocontenidos (JWT): las sesiones son tokens opacos de referencia."),
    "9.1.2": r(NA, "—", "—", "No hay tokens autocontenidos."),
    "9.1.3": r(NA, "—", "—", "No hay tokens autocontenidos."),
    "9.2.1": r(C, SVC, f"{T}test_recovery_passwords.py::test_token_de_restablecimiento_caducado", "Los tokens de correo se rechazan fuera de su vigencia."),
    "9.2.2": r(C, SVC, f"{T}test_recovery_passwords.py::test_token_de_verificacion_no_sirve_para_restablecer", "Cada token está ligado a su propósito."),
    "9.2.3": r(NA, "—", "—", "No hay tokens con audiencia (un solo servicio)."),
    "9.2.4": r(NA, "—", "—", "No se emiten tokens firmados."),
    # V11
    "11.1.1": r(P, "docs/03-arquitectura-seguridad.md, docs/14 (inventario)", "—", "Claves y ciclo de vida descritos; sin una política formal alineada con NIST SP 800-57."),
    "11.1.2": r(C, "docs/14-asvs-5-mapeo.md (inventario criptográfico)", "inventario al final de este documento"),
    "11.1.3": r(PEN, "—", "—", "Descubrimiento automático de criptografía (L3): pendiente."),
    "11.1.4": r(PEN, "—", "—", "Plan de migración poscuántica (L3): pendiente."),
    "11.2.1": r(C, "cryptography, argon2-cffi, py_webauthn", "backend/requirements.txt (hashes) y pip-audit", "Solo bibliotecas validadas por la industria; ningún algoritmo propio."),
    "11.2.2": r(P, PWD + " (needs_rehash), backend/app/core/crypto.py", "—", "Argon2id con reajuste de parámetros; el cifrado AES-GCM no lleva identificador de versión de clave."),
    "11.2.3": r(C, "AES-256-GCM, SHA-256, HMAC-SHA-256, ES256 (verificación)", "inventario"),
    "11.2.4": r(P, "hmac.compare_digest / argon2 / cryptography", "—", "Comparaciones de secretos en tiempo constante por revisión; sin prueba formal (L3)."),
    "11.2.5": r(P, "backend/app/core/crypto.py", "—", "Los fallos de descifrado se rechazan sin detalles; sin prueba de oráculos (L3)."),
    "11.3.1": r(C, "backend/app/core/crypto.py", "revisión: solo AES-GCM; sin ECB ni PKCS#1 v1.5"),
    "11.3.2": r(C, "backend/app/core/crypto.py", f"{T}test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados"),
    "11.3.3": r(C, "backend/app/core/crypto.py (AES-GCM autenticado)", f"{T}test_mfa.py::test_secreto_totp_cifrado_y_codigos_hasheados"),
    "11.3.4": r(P, "backend/app/core/crypto.py", "—", "Nonce aleatorio por cifrado; sin análisis de reutilización por clave (L3)."),
    "11.3.5": r(NA, "—", "—", "Se usa cifrado autenticado (AEAD); no hay combinaciones cifrado+MAC separadas."),
    "11.4.1": r(C, "SHA-256 / HMAC-SHA-256", "inventario"),
    "11.4.2": r(C, PWD + " (Argon2id 19 MiB, t=2, p=1)", f"{T}test_recovery_passwords.py::test_la_contrasena_se_guarda_con_argon2id"),
    "11.4.3": r(C, "SHA-256", "inventario"),
    "11.4.4": r(NA, "—", "—", "No se derivan claves de contraseñas."),
    "11.5.1": r(C, "secrets / os.urandom", "revisión de código; bandit B311 sin hallazgos"),
    "11.5.2": r(P, "os.urandom", "—", "El generador del sistema operativo; sin prueba de carga (L3)."),
    "11.6.1": r(C, WA + " (py_webauthn)", f"{T}test_webauthn.py", "Solo verificación de firmas ES256/RS256; la aplicación no genera claves asimétricas."),
    "11.6.2": r(NA, "—", "—", "El intercambio de claves lo hace TLS en Caddy; la aplicación no implementa ninguno."),
    "11.7.1": r(NC, "—", "—", "Sin cifrado de memoria en uso (L3). Aceptado: entorno local sin multiusuario del anfitrión."),
    "11.7.2": r(P, "backend/app/core/crypto.py", "—", "Los secretos TOTP se cifran en reposo y se descifran solo al verificar (L3)."),
    # V12
    "12.1.1": r(P, CADDY + " (valores predeterminados de Caddy: TLS 1.2/1.3)", "verify-h0.ps1 (HTTPS operativo)", "Sin prueba que rechace protocolos antiguos explícitamente."),
    "12.1.2": r(P, CADDY, "—", "Suites predeterminadas de Caddy (modernas); sin prueba dedicada."),
    "12.1.3": r(NA, "—", "—", "No se usa mTLS."),
    "12.1.4": r(NA, "—", "—", "Autoridad certificadora interna local; OCSP no aplica."),
    "12.1.5": r(NC, CADDY, "—", "ECH (L3) no está habilitado. Aceptado: sin exposición a Internet."),
    "12.2.1": r(C, CADDY, "verify-h0.ps1", "El único servicio publicado atiende HTTPS; el puerto HTTP solo redirige."),
    "12.2.2": r(NA, "—", "—", "No hay certificados de confianza pública: el proyecto es local y usa una CA interna (tls internal). Prohibido publicarlo."),
    "12.3.1": r(NC, COMPOSE, "—", "El tráfico backend↔PostgreSQL/Redis/Mailpit va sin TLS dentro de redes de Docker internas y aisladas. Aceptado solo para desarrollo local."),
    "12.3.2": r(NA, "—", "—", "No hay clientes TLS salientes hacia servicios externos."),
    "12.3.3": r(NC, COMPOSE, "—", "Comunicación interna sin TLS (redes internas). Aceptado solo para desarrollo local."),
    "12.3.4": r(NA, "—", "—", "No hay conexiones TLS internas entre servicios."),
    "12.3.5": r(P, COMPOSE + ", ops/postgres/pg_hba.conf", "verify-h0.ps1", "Cada servicio se autentica con credencial propia (scram-sha-256, contraseña de Redis), sin autenticación mutua fuerte (L3)."),
    # V13
    "13.1.1": r(C, "docs/07-arquitectura-final-y-criterios-h0-h4.md, " + COMPOSE, "verify-h0.ps1", "Servicios y redes documentados; no hay salida a Internet."),
    "13.1.2": r(P, COMPOSE, "—", "Límites de recursos por contenedor; sin documento de conexiones máximas por servicio (L3)."),
    "13.1.3": r(P, COMPOSE, "—", "Límites de memoria/CPU definidos; estrategia de agotamiento no documentada aparte (L3)."),
    "13.1.4": r(PEN, "docs/10-operacion-local.md", "—", "Calendario de rotación de secretos (L3): pendiente."),
    "13.2.1": r(C, "backend/app/db/session.py, " + COMPOSE, "verify-h0.ps1", "Cada servicio interno se autentica con credencial propia."),
    "13.2.2": r(C, "ops/postgres/init/10-roles.sh, migrations", f"{T}test_audit_database.py::test_rol_de_la_aplicacion_no_tiene_ddl_ni_delete; {T}test_purge.py"),
    "13.2.3": r(C, "ops/scripts/ (generador de credenciales de desarrollo)", "verify-h0.ps1", "Credenciales aleatorias; ninguna predeterminada."),
    "13.2.4": r(C, COMPOSE + " (redes internal: true)", "verify-h0.ps1 (sin salida a Internet)"),
    "13.2.5": r(C, COMPOSE, "verify-h0.ps1"),
    "13.2.6": r(P, "backend/app/db/session.py", "—", "Parámetros de pool y tiempos de espera configurados; sin documento por conexión (L3)."),
    "13.3.1": r(P, COMPOSE + " (secretos como archivos), secrets/", "verify-h0.ps1 (sin secretos en imágenes ni registros)", "Sin bóveda de secretos dedicada: secretos de Docker en archivos locales (aceptado en local)."),
    "13.3.2": r(C, COMPOSE, "verify-h0.ps1", "Cada servicio recibe solo los secretos que necesita."),
    "13.3.3": r(NC, "—", "—", "Sin módulo de seguridad aislado/HSM (L3). Aceptado en local."),
    "13.3.4": r(PEN, "—", "—", "Caducidad/rotación automática de secretos (L3): pendiente."),
    "13.4.1": r(C, "backend/.dockerignore, frontend/.dockerignore", "revisión + Trivy de imágenes (scan-security.ps1)", "Las imágenes no incluyen .git."),
    "13.4.2": r(C, MAIN, "revisión: FastAPI sin modo debug ni docs/OpenAPI expuestos; Next en modo producción"),
    "13.4.3": r(C, CADDY, "revisión: no hay file_server ni listados de directorios"),
    "13.4.4": r(P, CADDY, "—", "No hay manejadores de TRACE; sin prueba dedicada."),
    "13.4.5": r(C, MAIN + " (docs_url/openapi_url=None), " + CADDY, "revisión; Mailpit solo detrás de autenticación básica"),
    "13.4.6": r(C, CADDY + " (-Server), frontend/next.config.ts (poweredByHeader: false)", "verify-h0.ps1"),
    "13.4.7": r(P, CADDY, "—", "Solo se enruta a los servicios; sin lista blanca de extensiones (L3)."),
    # V14
    "14.1.1": r(C, "docs/03-arquitectura-seguridad.md, docs/01-arquitectura-y-datos.md", "revisión documental (docs/03 y docs/01)", "Datos sensibles clasificados (credenciales, secretos MFA, sesiones, auditoría)."),
    "14.1.2": r(P, "docs/03-arquitectura-seguridad.md", "—", "Requisitos de protección por tipo de dato descritos; sin tabla formal de niveles."),
    "14.2.1": r(C, "frontend/src/lib/api.ts, " + SVC, f"{E2E}: token de correo en el fragmento, se borra de la URL", "Los datos sensibles van en el cuerpo; los enlaces usan fragmento."),
    "14.2.2": r(C, MAIN + " (Cache-Control: no-store)", f"{T}test_audit_database.py::test_cabeceras_de_seguridad_de_la_api"),
    "14.2.3": r(C, PROXY, f"{E2E}: sin recursos externos", "Sin rastreadores ni terceros."),
    "14.2.4": r(P, "backend/app/core/logging.py, " + AUD, f"{T}test_audit_database.py::test_el_log_no_contiene_contrasenas_ni_tokens", "Controles de registro y cifrado verificados; sin matriz formal por dato."),
    "14.2.5": r(C, MAIN + ", " + PROXY, "Cache-Control: no-store en API y frontend"),
    "14.2.6": r(C, SCHEMAS + " (modelos de salida)", f"{T}test_audit_database.py::test_rol_de_solo_lectura_no_ve_secretos", "Las respuestas solo incluyen los campos necesarios."),
    "14.2.7": r(C, "backend/app/cli.py (purge-expired); ops/scripts/backup-db.ps1", f"{T}test_purge.py", "Retención y purga automática de sesiones y tokens caducados; los movimientos financieros son permanentes por diseño y se respaldan."),
    "14.2.8": r(NA, "—", "—", "No hay archivos subidos por usuarios."),
    "14.3.1": r(P, "frontend/ (la sesión es HttpOnly; sin datos autenticados en almacenamiento)", f"{E2E}", "No se envía Clear-Site-Data al cerrar sesión; el estado en el DOM se pierde al navegar."),
    "14.3.2": r(C, MAIN + ", " + PROXY, "Cache-Control: no-store"),
    "14.3.3": r(C, "frontend/", "revisión: no se usa localStorage/sessionStorage; la sesión es una cookie HttpOnly"),
    # V15
    "15.1.1": r(C, "docs/11-analisis-vulnerabilidades.md", "revisión documental (docs/11)", "Plazos de corrección basados en riesgo; CRITICAL/HIGH no se aceptan sin justificación (la excepción de Caddy está documentada)."),
    "15.1.2": r(P, "backend/requirements.txt, frontend/package-lock.json, docs/11", "pip-audit, npm audit", "Dependencias fijadas con hashes; sin SBOM en formato estándar."),
    "15.1.3": r(P, "backend/app/modules/auth/passwords.py (semáforo Argon2id)", f"{T}test_ratelimit.py", "Funciones costosas identificadas (Argon2id) y limitadas."),
    "15.1.4": r(PEN, "—", "—", "Lista de componentes riesgosos (L3): pendiente."),
    "15.1.5": r(PEN, "—", "—", "Lista de funcionalidad peligrosa (L3): pendiente."),
    "15.2.1": r(C, "docs/11-analisis-vulnerabilidades.md", "pip-audit, npm audit, Trivy (scan-security.ps1)", "Excepción vigente: Caddy/go-jose (HIGH) aceptada solo en local con 7 condiciones (docs/11)."),
    "15.2.2": r(C, RL + ", " + PWD, f"{T}test_ratelimit.py", "Límites de intentos, semáforo de Argon2id y límites de recursos en Compose."),
    "15.2.3": r(C, "imágenes mínimas (Alpine, no root, solo lectura)", "Trivy; verify-h0.ps1"),
    "15.2.4": r(P, "backend/requirements.txt (hashes), package-lock.json", "—", "Hashes en Python y integridad en npm; sin repositorio interno de paquetes (L3)."),
    "15.2.5": r(P, PWD, "—", "Argon2id y verificación de WebAuthn aisladas con semáforos/límites (L3)."),
    "15.3.1": r(C, SCHEMAS, f"{T}test_audit_database.py::test_rol_de_solo_lectura_no_ve_secretos", "Modelos de salida explícitos."),
    "15.3.2": r(NA, "—", "—", "El servidor no hace llamadas salientes a URL externas."),
    "15.3.3": r(C, SCHEMAS + " (extra=forbid)", f"{T}test_authorization.py::test_el_cliente_no_puede_declararse_administrador"),
    "15.3.4": r(C, "backend/app/modules/security/netinfo.py", f"{T}test_ratelimit.py::test_cabecera_xff_de_un_cliente_directo_no_evade_el_limite"),
    "15.3.5": r(C, "mypy --strict + TypeScript estricto", "scripts de verificación (check-backend.ps1, tsc)"),
    "15.3.6": r(P, "frontend/", "—", "No se fusionan objetos del usuario; sin análisis específico de contaminación de prototipos."),
    "15.3.7": r(P, "FastAPI/Pydantic", "—", "Los parámetros duplicados no se usan; sin prueba dedicada."),
    "15.4.1": r(P, "backend/app/modules/security/ratelimit.py (Redis atómico)", f"{T}test_ratelimit.py", "Estado compartido solo en Redis/PostgreSQL con operaciones atómicas."),
    "15.4.2": r(C, WA + " (UPDATE condicional), GETDEL de desafíos; " + "backend/app/modules/wallet/ledger.py (comprobación+acción bajo bloqueo)", f"{T}test_webauthn.py::test_contador_que_no_avanza_indica_clonado; backend/tests/integration/test_wallet_concurrency.py::test_liquidar_y_reembolsar_a_la_vez_solo_un_cierre"),
    "15.4.3": r(P, "—", "—", "Sin bloqueos propios; sin análisis de interbloqueos (L3)."),
    "15.4.4": r(P, "Semáforo de Argon2id", "—", "Reparto limitado; sin prueba de inanición (L3)."),
    # V16
    "16.1.1": r(C, "docs/03-arquitectura-seguridad.md, docs/13-h1-resultados.md", "revisión documental (docs/03 y docs/13)", "Eventos, formato y destino de los registros documentados."),
    "16.2.1": r(C, AUD + ", backend/app/core/logging.py", f"{T}test_audit_database.py::test_la_auditoria_registra_eventos_y_la_cadena_es_valida", "Cuándo, quién, qué y desde dónde."),
    "16.2.2": r(C, "backend/app/core/logging.py (UTC ISO 8601)", f"{T}test_audit_database.py"),
    "16.2.3": r(C, "backend/app/core/logging.py", "revisión: solo salida estándar de los contenedores y la tabla de auditoría"),
    "16.2.4": r(C, "backend/app/core/logging.py (JSON)", "revisión: formato JSON común"),
    "16.2.5": r(C, "backend/app/core/logging.py (_SENSITIVE_KEYS)", f"{T}test_audit_database.py::test_el_log_no_contiene_contrasenas_ni_tokens, test_login_fallido_se_audita_sin_datos_sensibles"),
    "16.3.1": r(C, AUD + ", " + SVC, f"{T}test_audit_database.py::test_login_fallido_se_audita_sin_datos_sensibles; {T}test_webauthn.py (auditoría de altas, fallos y revocaciones)"),
    "16.3.2": r(C, AUD + ", " + DEPS, f"{T}test_authorization.py (accesos denegados)", "Se registran las denegaciones de permisos."),
    "16.3.3": r(P, AUD, f"{T}test_registration_login.py::test_entradas_estrictas", "Se auditan los intentos relevantes de autenticación; no todos los rechazos de validación."),
    "16.3.4": r(P, "backend/app/main.py", f"{T}test_audit_database.py::test_errores_internos_no_filtran_detalles", "Los errores inesperados se registran sin detalles al cliente; sin alertas."),
    "16.4.1": r(C, "backend/app/core/logging.py (JSON)", "revisión: la serialización JSON escapa saltos de línea"),
    "16.4.2": r(C, "migraciones: disparadores sin UPDATE/DELETE/TRUNCATE (auditoría y ledger); cadenas de hashes", f"{T}test_audit_database.py::test_la_aplicacion_no_puede_modificar_ni_borrar_la_auditoria, test_el_verificador_detecta_manipulaciones; backend/tests/integration/test_ledger_db_guards.py::test_ni_el_dueno_del_esquema_puede_modificar_el_ledger"),
    "16.4.3": r(PEN, "—", "—", "Envío a un sistema separado: no se envía a ningún servicio externo (proyecto local); queda pendiente un destino local separado."),
    "16.5.1": r(C, MAIN + ", backend/app/core/errors.py", f"{T}test_audit_database.py::test_errores_internos_no_filtran_detalles"),
    "16.5.2": r(C, RL, f"{T}test_audit_database.py::test_si_redis_falla_las_rutas_de_autenticacion_se_cierran", "Falla cerrado ante la caída de Redis."),
    "16.5.3": r(C, MAIN + ", " + RL, f"{T}test_audit_database.py::test_si_redis_falla_las_rutas_de_autenticacion_se_cierran"),
    "16.5.4": r(C, MAIN, f"{T}test_audit_database.py::test_errores_internos_no_filtran_detalles", "Manejador global de excepciones."),
}

# Valores por defecto por capítulo/sección cuando no hay una entrada específica.
SECTION_DEFAULT = {
    "V5": r(NA, "—", "—", "H1 no incluye carga ni descarga de archivos (el avatar es un color predefinido). Se reevaluará si una fase posterior los añade."),
    "V10": r(NA, "—", "—", "El proyecto no actúa como cliente, servidor de recursos ni servidor de autorización OAuth/OIDC: la autenticación es propia."),
    "V17": r(NA, "—", "—", "No hay WebRTC (TURN, medios ni señalización)."),
    "V4.4": r(NA, "—", "—", "H1 no usa WebSocket; si H3 (multijugador) lo añade, se evaluará allí."),
}

INVENTARIO = [
    ("Contraseñas", "Argon2id (19 MiB, t=2, p=1, sal 16 B, hash 32 B)", "argon2-cffi", "Aplicación; sin clave"),
    ("Semilla TOTP", "AES-256-GCM, nonce aleatorio", "cryptography", "Clave de aplicación en secrets/ (archivo, no en la imagen)"),
    ("Códigos de recuperación y tokens de correo", "SHA-256 (solo se guarda el hash)", "hashlib", "Sin clave"),
    ("Token de sesión", "256 bits CSPRNG; SHA-256 en la base de datos", "secrets / hashlib", "Sin clave"),
    ("Token CSRF", "HMAC-SHA-256 por sesión", "hmac", "Clave de aplicación en secrets/"),
    ("Auditoría", "Cadena de hashes SHA-256 con puntos de control globales", "hashlib", "Sin clave"),
    ("Llaves de seguridad (WebAuthn)", "Verificación de firmas ES256/RS256; desafío de 32 B CSPRNG", "py_webauthn + cryptography", "Solo claves públicas en la base de datos"),
    ("Transporte", "TLS 1.2/1.3 en Caddy (CA interna local)", "Caddy 2.11.9", "Certificado local"),
    ("Códigos QR", "No es criptografía: SVG generado localmente", "segno", "—"),
]


def evaluate(row):
    rid = row["req_id"].removeprefix("V")
    if rid in EX:
        return EX[rid]
    sec = row["section_id"]
    chap = row["chapter_id"]
    for key in (sec, chap):
        if key in SECTION_DEFAULT:
            return SECTION_DEFAULT[key]
    return r(PEN, "—", "—", "Sin evaluar: revisar.")


def main() -> int:
    rows = list(csv.DictReader(SRC.open(encoding="utf-8")))
    out = []
    for row in rows:
        st, comp, ev, note = evaluate(row)
        if st == C and ev in ("", "—"):
            print(f"ERROR: {row['req_id']} figura como CUMPLE sin evidencia", file=sys.stderr)
            return 1
        out.append({**row, "estado": st, "componente": comp, "evidencia": ev, "nota": note})
    unevaluated = [o["req_id"] for o in out if o["nota"] == "Sin evaluar: revisar."]
    if unevaluated:
        print("ERROR: requisitos sin evaluar:", unevaluated, file=sys.stderr)
        return 1

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "nivel", "capitulo", "seccion", "descripcion", "estado", "componente", "evidencia", "nota"])
        for o in out:
            w.writerow([o["req_id"], f"L{o['L']}", o["chapter_name"], o["section_name"], o["req_description"], o["estado"], o["componente"], o["evidencia"], o["nota"]])

    total = Counter(o["estado"] for o in out)
    by_level = defaultdict(Counter)
    by_chapter = defaultdict(Counter)
    for o in out:
        by_level[f"L{o['L']}"][o["estado"]] += 1
        by_chapter[f"{o['chapter_id']} {o['chapter_name']}"][o["estado"]] += 1

    order = [C, P, PEN, NC, NA]
    lines = [
        "# 14 · Mapeo OWASP ASVS 5.0.0 — requisito por requisito (H1)",
        "",
        "> Fuente de los requisitos: ASVS 5.0.0 oficial (`docs/referencia/ASVS-5.0.0-en.csv`, repositorio público OWASP/ASVS, etiqueta v5.0.0, 345 requisitos).",
        "> Este documento lo genera `ops/scripts/gen-asvs.py`; la versión en CSV (con las descripciones completas) es `docs/evidencia/h2/asvs-5.0-mapeo.csv`.",
        "> **No es una certificación.** Es una autoevaluación con evidencia citada. Un requisito solo figura como CUMPLE si hay una prueba, una comprobación o una configuración concreta que se puede verificar.",
        "",
        "## Estados",
        "",
        "| Estado | Significado |",
        "|---|---|",
        "| CUMPLE | Implementado y con evidencia verificable (prueba automatizada, comprobación de `verify-h0.ps1` o configuración/código citado). |",
        "| PARCIAL | Implementado en parte o sin prueba dedicada; la nota dice qué falta. |",
        "| PENDIENTE | Corresponde a un hito posterior (H2 en adelante) o está por hacer. |",
        "| NO CUMPLE | No cumple y se **acepta de forma explícita** solo para el entorno local, con justificación. |",
        "| NO APLICA | El requisito no tiene objeto en este sistema; se explica por qué. |",
        "",
        "## Resumen",
        "",
        "| | " + " | ".join(order) + " | Total |",
        "|---|" + "---|" * (len(order) + 1),
        "| **Todos** | " + " | ".join(str(total[s]) for s in order) + f" | {len(out)} |",
    ]
    for lv in ("L1", "L2", "L3"):
        c = by_level[lv]
        lines.append(f"| {lv} | " + " | ".join(str(c[s]) for s in order) + f" | {sum(c.values())} |")
    lines += ["", "### Por capítulo", "", "| Capítulo | " + " | ".join(order) + " |", "|---|" + "---|" * len(order)]
    for ch, c in by_chapter.items():
        lines.append(f"| {ch} | " + " | ".join(str(c[s]) for s in order) + " |")

    l1_open = [o for o in out if o["L"] == "1" and o["estado"] in (P, PEN, NC)]
    lines += ["", "## Requisitos de nivel 1 que no están en CUMPLE ni NO APLICA", ""]
    if l1_open:
        lines += ["| ID | Estado | Nota |", "|---|---|---|"]
        lines += [f"| {o['req_id']} | {o['estado']} | {o['nota']} |" for o in l1_open]
    else:
        lines.append("Ninguno.")
    lines += [
        "",
        "## Lectura honesta del resultado",
        "",
        "- El alcance de H1 es identidad, sesiones y control de acceso. Los capítulos de lógica de negocio, créditos y juegos (V2.3, V2.4, V8 de datos económicos) se evalúan en H2 en adelante.",
        "- Los NO CUMPLE (TLS entre contenedores, ECH, bóveda de secretos/HSM, cifrado de memoria) son decisiones **solo válidas para el entorno local aislado**. Dejan de ser aceptables si algún día se cambiara la naturaleza del proyecto, algo que el propietario ha prohibido.",
        "- `6.2.4` y `6.2.12` (contraseñas habituales/filtradas) son PARCIAL porque el proyecto no consulta servicios externos y no incluye un corpus grande; se compensa con reglas contextuales y heurísticas locales (ver docs/13).",
        "",
        "## Inventario criptográfico (V11.1.2)",
        "",
        "| Uso | Algoritmo y parámetros | Biblioteca | Clave / origen |",
        "|---|---|---|---|",
    ]
    lines += [f"| {a} | {b} | {c_} | {d} |" for a, b, c_, d in INVENTARIO]
    lines += ["", "## Detalle por requisito", ""]
    current = None
    for o in out:
        if o["section_id"] != current:
            current = o["section_id"]
            lines += ["", f"### {o['section_id']} · {o['section_name']}", "", "| ID | Nivel | Estado | Componente | Evidencia | Nota |", "|---|---|---|---|---|---|"]
        def esc(s):
            return s.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {o['req_id']} | L{o['L']} | **{o['estado']}** | {esc(o['componente'])} | {esc(o['evidencia'])} | {esc(o['nota'])} |")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Resumen:", dict(total), "· total", len(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
