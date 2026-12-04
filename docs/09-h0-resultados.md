# 09 · Resultados de H0 (estructura e infraestructura) — versión 2, tras la revisión correctiva

Fecha de ejecución inicial: 2026-11-23. Revisión correctiva: 2026-11-23 (misma jornada). Alcance: solo H0 y su corrección. No se implementó autenticación, sesiones, usuarios, billetera, ledger, motor de juegos, RNG, juegos, multijugador, bots ni panel administrativo. No se tocó ninguna decisión D-01 a D-20 ni se publicó nada en GitHub.
Evidencia en bruto: `docs/evidencia/h0/`. Análisis detallados: `11-analisis-vulnerabilidades.md` y `12-analisis-ci-github.md`. Instrucciones de uso: `10-operacion-local.md`.

> **Nota del 2026-11-24 (decisión del propietario):** VOGEL CASINO es un proyecto **exclusivamente local**; no se creará repositorio remoto ni se ejecutará GitHub Actions. Por eso H0-1 (parte de CI), H0-7 (workflow en GitHub) y H0-10 (repositorio privado en GitHub) **no son aplicables** y no se cerrarán con evidencia de GitHub. Las comprobaciones locales equivalentes se mantienen y se reejecutan (`check-backend`, `scan-security`, hook de pre-commit). El HIGH residual de Caddy se acepta solo para desarrollo local, bajo las condiciones indicadas por el propietario (ver `13` §7).

## 1. Veredicto
**H0 queda cerrado en lo que puede comprobarse en tu equipo: 6 criterios APROBADOS, 4 PARCIALES, 0 FALLIDOS, 0 NO VERIFICADOS.**
- No existe ningún hallazgo CRITICAL abierto.
- Queda **1 HIGH abierto** (Caddy, `go-jose` v3, CVE-2026-116587) sin corrección disponible, con justificación técnica y mitigaciones (`11` §4).
- Tres de los cuatro PARCIALES (H0-1, H0-7, H0-10) **solo se pueden cerrar con un repositorio privado en GitHub**, que requiere tu autorización (`12`). El cuarto (H0-6) depende del HIGH de Caddy.

## 2. Qué cambió en esta revisión
| Tema | Antes | Ahora |
|---|---|---|
| Vulnerabilidades HIGH/CRITICAL (Trivy) | backend 53, postgres 73 (1 CRITICAL), caddy 2 | backend **0**, postgres **0**, frontend 0, redis 0, mailpit 0, caddy **1** |
| Imágenes base | Debian trixie (backend y postgres) | **Alpine 3.24** (backend, postgres, frontend, redis, caddy) |
| Caddy | Imagen oficial | Código oficial v2.11.9 recompilado con Go 1.27.4 y dependencias corregidas (govulncheck: 7 → 1 aviso) |
| Mailpit | Publicado en 127.0.0.1:8025 | **Sin puertos publicados**; se sirve por Caddy en `https://localhost:8443/mailpit/` con usuario y contraseña |
| Puertos publicados | Caddy y Mailpit | **Solo Caddy** (127.0.0.1:8443 y :8080) |
| Verificación de infraestructura | 96 comprobaciones | **105 PASA, 0 FALLA** |
| Volumen `pgdata` | Debian/glibc | Recreado (Alpine/musl, proveedor ICU); solo tenía roles y la base vacía |

## 3. Herramientas y versiones
| Herramienta | Versión | Origen |
|---|---|---|
| Windows 11 Home | 10.0.26300 | equipo |
| Docker Desktop / Engine | 29.9.2 (motor con ~4 GB de RAM) | equipo |
| Git | 2.51.2 | equipo |
| Node (host) / imagen | 24.21.0 / 24.22.3-alpine | equipo / oficial |
| Python (host) / imagen | 3.14.7 / **3.14.10-alpine** | equipo / oficial |
| PostgreSQL | **18.7** (Alpine 3.24, ICU, libxml2 2.13.9) | oficial + parche mínimo |
| Redis | 8.12.0-alpine | oficial |
| Caddy | v2.11.9 recompilado (Go 1.27.4, xcaddy 0.4.7) sobre `caddy:2.11.9-alpine` | oficial + recompilación |
| Mailpit | v1.34.0 | axllent |
| Trivy / gitleaks / govulncheck / actionlint | 0.76.2 / v8.30.1 / último / último | imágenes en Docker |

Backend (bloqueo con hashes): FastAPI 0.165.0, Uvicorn 0.54.0, pydantic-settings 2.16.3, asyncpg 0.32.0, redis-py 8.2.0. Frontend: Next.js 16.4.6, React 19.3.1, TypeScript 7.0.2, Tailwind 4.3.5.
No se actualizó ninguna herramienta global ni se cambió configuración de Windows.

## 4. Servicios
| Servicio | Imagen | Red(es) | Puerto en el host |
|---|---|---|---|
| caddy | `vogel-casino/caddy:h0` | public, app | 127.0.0.1:8443 (HTTPS), 127.0.0.1:8080 (HTTP/salud) |
| frontend | `vogel-casino/frontend:h0` | app | ninguno |
| backend | `vogel-casino/backend:h0` | app, data, mail | ninguno |
| postgres | `vogel-casino/postgres:h0` | data | ninguno |
| redis | redis:8.12.0-alpine (digest) | data | ninguno |
| mailpit | axllent/mailpit:v1.34.0 (digest) | mail, app | ninguno (UI solo por Caddy; SMTP solo interno) |

Redes `app`, `data` y `mail` son internas (sin salida a Internet). Única persistencia: `pgdata`.

## 5. Medidas de seguridad (todas con comprobación)
Secretos por archivo (sin variables de entorno, `inspect` ni `compose config`); PostgreSQL y Redis sin puertos; Caddy como único punto de entrada; roles de BD de mínimo privilegio con proveedor ICU; contenedores sin root, de solo lectura, `cap_drop ALL`, `no-new-privileges`, límites de memoria/CPU/procesos; imágenes por digest; dependencias con hashes; imágenes de ejecución sin `pip`/`npm`/`gosu`; documentación de la API desactivada; cabeceras base; interfaz de Mailpit con autenticación y sin acceso directo; hook de pre-commit que falla cerrado.

## 6. Estado de los criterios H0 (documento 07)
**APROBADO** = hay evidencia de que se cumple · **PARCIAL** = implementado pero falta evidencia o una parte · **FALLIDO** · **NO VERIFICADO**.

| # | Criterio | Estado | Evidencia y motivo |
|---|---|---|---|
| H0-1 | Ningún secreto en el repositorio; gitleaks en pre-commit y CI sin hallazgos | **PARCIAL** | **Local aprobado:** el hook bloquea un token falso y un `.env` forzado y permite el contenido real; gitleaks sobre el historial: "no leaks found" (`gitleaks-historial.txt`); ningún valor de secreto aparece en el historial. **Pendiente en GitHub:** el escaneo en CI no se ha ejecutado (no hay remoto) |
| H0-2 | `.env` ignorado; `.env.example` sin valores reales | **APROBADO** | `git check-ignore` confirma `.env` y `secrets/*`; ningún archivo sensible rastreado |
| H0-3 | PostgreSQL y Redis no publicados; solo Caddy expone puertos | **APROBADO** (antes PARCIAL) | `verify-h0.ps1`: Caddy es el único contenedor con puertos publicados, solo en 127.0.0.1; PostgreSQL y Redis sin puertos; Mailpit sin acceso directo en 8025/1025 desde el host; su interfaz responde 401 sin credenciales, 401 con credenciales incorrectas y 200 con las correctas |
| H0-4 | Contenedores sin root; sistema de archivos de solo lectura | **APROBADO** | 6/6 con usuario no root y rootfs de solo lectura; uid del proceso comprobado en todos (Mailpit por `/proc`); Caddy con `USER` explícito |
| H0-5 | Roles de BD separados; la app no es superusuario | **APROBADO** | 3 roles sin privilegios elevados; `vc_app` solo SELECT/INSERT por defecto; `vc_readonly` solo lee; el superusuario es rechazado por red |
| H0-6 | Dependencias con hashes; pip-audit, npm audit y Trivy sin hallazgos altos abiertos | **PARCIAL** | Hashes ✔. `pip-audit` 0 en los 3 bloqueos ✔. `npm audit` 0 ✔. **Trivy: 0 en 5 de 6 imágenes; Caddy conserva 1 HIGH** (go-jose v3, sin corrección) con riesgo residual justificado (`11` §4). El criterio literal ("sin hallazgos altos abiertos") no se cumple por ese HIGH |
| H0-7 | CI base en verde: ruff, mypy, import-linter, pruebas mínimas | **PARCIAL** | **Local aprobado:** las 7 comprobaciones pasan con los mismos comandos del CI, y `actionlint` valida el workflow sin errores. **Pendiente:** ninguna ejecución real en GitHub Actions |
| H0-8 | Compatibilidad del conjunto completo (D-17) y decisión Python | **APROBADO** | Python 3.14.10 sobre **Alpine/musl**: los 22 paquetes del conjunto completo instalan juntos con hashes, `pip check` limpio y todos se importan (`compat-python-alpine.txt`; también en Debian, `compat-python.txt`). npm: conjunto completo resuelve sin conflictos y la app mínima compila con Next 16.4.6 + TypeScript 7.0.2 + Tailwind 4.3.5. Se mantiene Python 3.14. Límite: Playwright/Vitest/zod/React Query solo se comprobaron por resolución |
| H0-9 | Health checks y procedimiento de arranque, parada y recuperación | **APROBADO** | 6/6 `healthy`; `down` + `up` ejecutados sobre la pila Alpine: todo vuelve `healthy`, un dato en PostgreSQL se conserva y `/api/ready` responde (`persistencia-y-reinicio.txt`). Procedimiento en `10`. La restauración de respaldos es H2 |
| H0-10 | Repositorio privado (D-10) y acciones fijadas por SHA | **PARCIAL** | Las 3 acciones están fijadas por SHA y las imágenes del CI por digest (verificado con `git ls-remote`). **No existe repositorio remoto**: no se puede comprobar que sea privado. No se creó nada sin tu autorización |

Resumen: **6 APROBADO · 4 PARCIAL · 0 FALLIDO · 0 NO VERIFICADO.**

## 7. Vulnerabilidades: encontradas, corregidas y residuales
Detalle completo, con CVE, componente, imagen, presencia en ejecución, explotabilidad y decisión: `11-analisis-vulnerabilidades.md`.
- **CRITICAL: CVE-2026-6653 (libxml2, PostgreSQL sobre Debian).** Debian lo marca "no-dsa / Minor issue" para trixie: no habrá parche. Estaba enlazada al binario y no se podía quitar → **eliminado cambiando a Alpine**.
- **Corregidos o eliminados:** 126 hallazgos de paquetes Debian (sistema), `gosu`, `pip`/`setuptools`, `npm`/`yarn`/`corepack`; y en Caddy la biblioteca estándar de Go (afectaba a `request_body`), `x/net`, `klauspost/compress` y OpenTelemetry.
- **Residual: Caddy, `go-jose` v3 (CVE-2026-116587, HIGH).** Sin corrección en esa rama. Solo se activa al analizar JWK, y esa ruta está inalcanzable desde peticiones HTTP (`admin off`, sin ACME, sin proveedor JWK). Caddy solo escucha en loopback, sin root y con recursos limitados. Se reevalúa en cada actualización y para producción.
- **Informativo (govulncheck):** `x/crypto/openpgp` presente en Caddy; no se invoca.

## 8. Pruebas ejecutadas y resultados reales
| Prueba | Resultado |
|---|---|
| `verify-h0.ps1` (infraestructura) | **105 PASA, 0 FALLA** (`verify-h0.txt`). Fallos anteriores fueron del propio script (comillas, expresiones regulares, un `SET ROLE` no permitido), corregidos en el script y no en la infraestructura |
| Backend en Alpine: ruff, ruff format, mypy estricto, import-linter (3 contratos), pytest (5), bandit, pip-audit | 7/7 OK |
| Trivy imágenes | backend 0, frontend 0, postgres 0, redis 0, mailpit 0, caddy 1 HIGH |
| Trivy configuración (4 Dockerfiles) | 0 fallos HIGH/CRITICAL (se detectó y corrigió la falta de `USER` en el Dockerfile de Caddy) |
| pip-audit (3 bloqueos) / npm audit | 0 / 0 |
| govulncheck sobre Caddy | oficial: 7 avisos; recompilado: 1 |
| gitleaks sobre el historial / hook | sin hallazgos / 2 negativas + 1 positiva |
| Reinicio y persistencia | OK sobre la pila Alpine |
| actionlint sobre el workflow | sin errores |

## 9. Estabilidad y recursos
Instantánea en `recursos-docker.txt` (solo lectura):
- Los 6 servicios están `healthy`.
- Uso real de VOGEL CASINO ≈ **283 MiB** de **1,728 MiB** de límites; el mayor es el frontend (110 MiB de 384 MiB).
- El motor de Docker tiene **~4 GB** de RAM (no se cambió `.wslconfig`); los 5 contenedores de OrbiAI/Supabase usan ≈ 335 MiB. Hay margen.
- Los contenedores de **OrbiAI/Supabase no se detuvieron, eliminaron ni modificaron**: siguen con la misma antigüedad y estado.
- Disco: la caché de compilación de Docker ocupa ≈ 11 GB (compartida con otros proyectos; no se limpió).

## 10. Problemas encontrados y soluciones
1. Docker Desktop apagado → iniciado (autorizado). Al arrancar reinició contenedores de otros proyectos por sus políticas; no se tocaron.
2. Fuente contradictoria sobre libxml2 (un agregador la daba por corregida) → se contrastó con el Debian Security Tracker y Trivy.
3. `docker manifest inspect` no sirvió → se verificó descargando las imágenes.
4. Pruebas con comillas en PowerShell/cmd → pasar el SQL y el código por entrada estándar y credenciales por archivo temporal en `secrets/`.
5. `core.safecrlf` abortaba `git add` → desactivado; `.gitattributes` normaliza a LF.
6. Trivy flaggeó el Dockerfile de Caddy (sin `USER`) → añadido.
7. La imagen de PostgreSQL oficial re-publicada (digest nuevo) empeoró: 156 HIGH → se descartó la variante Debian.

## 11. Desviaciones y riesgos pendientes
| ID | Riesgo / desviación | Cuándo resolver |
|---|---|---|
| R-1 | **H0-6:** 1 HIGH abierto en Caddy (go-jose v3), justificado | Seguimiento continuo; volver a Caddy oficial cuando se corrija; reevaluar antes de producción |
| R-2 | **H0-1/H0-7/H0-10:** el CI y la privacidad del repositorio no se han comprobado en GitHub | Cuando autorices crear el repositorio privado; antes del primer despliegue o al cierre de H1, lo que ocurra primero |
| R-3 | Caddy es un binario recompilado (no la imagen oficial sin cambios) y `apk upgrade` hace que las imágenes cambien con el tiempo | Reconstruir y re-escanear periódicamente; volver a la imagen oficial al salir una versión corregida |
| R-4 | PostgreSQL sobre Alpine/musl: comportamiento distinto de glibc en producción si se usara Debian | Mantener ICU; probar ordenación y `citext` en H1/H2 |
| R-5 | CSP estricta, CSRF y límites por usuario no existen aún | H1 (H1-6, H1-10) y H4 |
| R-6 | La CA interna de Caddy vive en memoria: aviso de certificado en cada arranque | Aceptable en desarrollo |
| R-7 | Los secretos de desarrollo son archivos en disco (D-19), protegidos solo por permisos de Windows; la contraseña de Mailpit está en `secrets/mailpit_ui_password.txt` | Revisar al desplegar |
| R-8 | El hook exige Docker encendido | Intencional |
| R-9 | `semgrep` previsto en el documento 01 no se incluyó | Evaluar en H1 |
| R-10 | Compatibilidad npm de Playwright/Vitest/zod/React Query comprobada solo por resolución | H4 |
| R-11 | Propuesta C-3 (monedero derivado por disparador) sigue pendiente de ADR y autorización de H2 | H2 |
| R-12 | `verify-h0.ps1` usa comandos de Windows y no puede correr en el CI | Portarlo a Bash antes de H1 si se quiere en CI |
| R-13 | Trivy no está en el workflow de CI | Añadirlo antes del primer push |

## 12. Recomendación técnica: ¿H0 es suficientemente seguro para iniciar H1?
**Sí, con condiciones.** Razones y límites:
- **A favor:** no hay CRITICAL; 5 de 6 imágenes están en 0 HIGH; el único HIGH (go-jose v3 en Caddy) no es alcanzable desde peticiones HTTP en esta configuración y está acotado por aislamiento; la infraestructura se comprueba con 105 pruebas reales y se ha reiniciado y verificado después de los cambios; no hay secretos en Git ni en su historial; PostgreSQL y Redis no tienen puertos.
- **Condiciones:**
  1. Aceptar de forma explícita el riesgo residual R-1 (HIGH de Caddy) solo para desarrollo local.
  2. Crear el repositorio privado y ejecutar el CI **antes de cerrar H1** (no necesariamente antes de empezar), para cerrar H0-1, H0-7 y H0-10 con evidencia real.
  3. Incluir en H1, desde el primer día, CSP/CSRF/limitación de intentos (H1-6, H1-10) y la revisión de ordenación/`citext` sobre Alpine.
- **Lo que no puedo afirmar:** que el sistema sea invulnerable, ni que el CI funcione en GitHub: no se ha ejecutado.

## 13. Límites respetados
Sin H1, sin autenticación, usuarios o sesiones, sin billetera ni ledger, sin juegos, sin publicar en GitHub, sin cambiar D-01 a D-20 y sin tocar contenedores de otros proyectos.
