# 00 · Diagnóstico del entorno y verificación de referencias

Versión 2 · 2026-11-23 · Solo documentación. La versión 1 está en `_historial/v1-2026-11-23/`.

## 1. Carpeta del proyecto

| Ubicación | Estado |
|---|---|
| `...\scratch\vogel-casino` | Solo `README.md` y `docs/`. Sin código, sin Git, sin Docker Compose |
| `...\scratch\image-transform-api` (carpeta de la sesión) | Proyecto ajeno. No se toca |
| `...\Desktop\Casino Digital` | Carpeta vacía de acceso directo |

## 2. Herramientas del equipo

| Herramienta | Estado | Observación |
|---|---|---|
| Windows 11 Home, 13.3 GB RAM, ~248 GB libres | OK | RAM justa para correr todo a la vez (ver K-5) |
| Node 24.21.0 / npm 11.19.0 | OK | La imagen oficial `node:24` existe (24.22.3 en Docker Hub) |
| Python 3.14.7 (host) | OK | Ya no es riesgo: ver §4 |
| Docker CLI 29.9.2 | Instalado | **Daemon apagado**: Docker Desktop y WSL2 `docker-desktop` en `Stopped` |
| Git 2.51.2 | OK | La carpeta aún no es repositorio |
| `psql`, `redis-server` | No instalados | Correcto: irán en Docker |
| `gh` | No instalado | Opcional |
| Puertos 3000, 5432, 6379, 8000 | Libres | |

## 3. Referencias de seguridad: verificadas hoy

| Referencia | Resultado de la verificación | Fuente |
|---|---|---|
| OWASP ASVS | **5.0.0**, publicada el 30-may-2025. Última versión estable; no encontré 5.0.1 | [github.com/OWASP/ASVS](https://github.com/OWASP/ASVS), [owasp.org/www-project-asvs](https://owasp.org/www-project-asvs/) |
| OWASP Top 10 | Edición **2025** publicada. Confirmado: A01 Control de acceso roto, A02 Configuración de seguridad incorrecta, A03 Fallos en la cadena de suministro, A08 Fallos de integridad de software y datos, A10 Manejo incorrecto de condiciones excepcionales. Las posiciones 4–7 y 9 no las pude confirmar con una fuente completa | [owasp.org/Top10/2025](https://owasp.org/Top10/2025/0x00_2025-Introduction/) |
| NIST SP 800-63B-4 | **Final**, publicada el 31-jul-2025. Texto oficial leído: contraseña como único factor **mínimo 15 caracteres**; el verificador debe permitir **al menos 64**; sin reglas de composición | [pages.nist.gov/800-63-4/sp800-63b/authenticators](https://pages.nist.gov/800-63-4/sp800-63b/authenticators/) |
| NIST SP 800-218 (SSDF) | **v1.1 es la final vigente** (02/2022). La v1.2 sigue en **borrador** (publicado 17-dic-2025, comentarios cerrados 30-ene-2026). Usamos v1.1 | [csrc.nist.gov/projects/ssdf/publications](https://csrc.nist.gov/projects/ssdf/publications) |
| GLI-19 | Última versión final confirmada: **v3.0**. Existe **v4.0 solo como borrador** de comentarios públicos (7-jul-2026). Referencia orientativa, sin certificación | [gaminglabs.com](https://gaminglabs.com/wp-content/uploads/2024/06/GLI-19-Interactive-Gaming-Systems-v3.0.pdf) |
| UKGC RTS | Documento vigente, **última actualización 31-oct-2025** (cambio en RTS 12, límites financieros). Hay consulta suplementaria sin resultado publicado. Es para licenciatarios; aquí es referencia | [gamblingcommission.gov.uk](https://www.gamblingcommission.gov.uk/standards/remote-gambling-and-software-technical-standards) |

Pendiente de verificar: números de requisito concretos de ASVS 5.0 y orden completo del Top 10 2025. Se hará al enlazar cada control con su evidencia (H1).

## 4. Versiones técnicas verificadas (PyPI, npm y Docker Hub, hoy)

**Backend:** FastAPI 0.165.0 · Uvicorn 0.54.0 · Pydantic 2.14.4 · SQLAlchemy 2.1.9 · Alembic 1.20.1 · asyncpg 0.32.0 · psycopg 3.3.9 · redis-py 8.2.0 · argon2-cffi 25.1.0 · pyotp 2.12.1 · webauthn 3.0.1 · structlog 26.1.0.
**Pruebas y calidad:** pytest 9.2.0 · pytest-asyncio 1.5.0 · httpx 0.28.1 · hypothesis 6.170.17 · schemathesis 4.34.0 · ruff 0.17.6 · mypy 2.4.1 · import-linter 2.17 · bandit 1.9.4 · pip-audit 2.10.1 · semgrep 1.186.0.
**Frontend:** Next.js 16.4.6 · React 19.3.1 · TypeScript 7.0.2 · Tailwind CSS 4.3.5 · zod 4.6.7 · TanStack Query 5.108.4 · Playwright 1.65.1 · Vitest 5.1.1 · ESLint 10.15.0.
**Imágenes Docker (etiquetas existentes):** postgres 19.0 (también 15 y 16 visibles; confirmar la 18 en H0) · redis 8.12 · caddy 2.11.9 · python 3.14.10 y 3.12.16 · node 24.22.3.

**Compatibilidad con Python 3.13 y 3.14 en Linux:** descargué, sin instalar, las ruedas binarias de asyncpg, argon2-cffi, psycopg-binary, orjson, pydantic-core y uvloop. **Existen para ambas versiones** (6 de 6). Esto no demuestra que todo el conjunto resuelva sin conflictos; eso se prueba al generar el bloqueo de dependencias en H0.

Los números son de hoy (2026-11-23). En H0 se fijarán con bloqueo de versiones y hashes; hasta entonces no son definitivos.

## 5. Qué falta antes de programar
1. Tu autorización explícita de H0.
2. Iniciar Docker Desktop (cuando lo autorices).
3. ~~Aprobación de D-01 a D-14~~ Hecha: D-01 a D-20 aprobadas (ver `04`). Falta solo tu autorización de H0.
