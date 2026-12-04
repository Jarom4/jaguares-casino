# 00 · Diagnóstico del entorno

Fecha: 2026-11-23 · Estado: solo documentación, sin código de plataforma.

## 1. Carpeta del proyecto

| Ubicación | Estado | Conclusión |
|---|---|---|
| `C:\Users\Kidin\OneDrive\Desktop\Casino Digital` | Vacía (la creé hoy, junto a un acceso directo) | Solo carpeta de acceso, no de trabajo |
| `...\scratch\image-transform-api` (carpeta de la sesión) | Proyecto ajeno (API de imágenes: `app/`, `.venv`, `Dockerfile`, etc.) | **No se tocó.** No pertenece a VOGEL CASINO |
| `...\scratch\vogel-casino` | No existía; se crea solo con `docs/` y `README.md` | Ubicación propuesta, igual que tus otros proyectos (wildrun, nebula-arena, etc.) |

No existe ningún documento maestro previo en Descargas, Escritorio ni Documentos. La única fuente es la especificación pegada en el chat.

## 2. Herramientas instaladas

| Herramienta | Estado | Observación |
|---|---|---|
| Windows 11 Home, 13.3 GB RAM, ~248 GB libres | OK | RAM justa para Postgres + Redis + API + Next + Playwright a la vez |
| Node 24.21.0 / npm 11.19.0 | OK | Compatible con Next.js actual |
| Python 3.14.7 | Instalado | **Riesgo:** algunas librerías con extensiones en C (asyncpg, argon2-cffi, etc.) pueden no tener wheels para 3.14. Fijar Python en la imagen Docker (3.12 o 3.13) y no depender del Python del host |
| Docker CLI 29.9.2 | Instalado, **daemon apagado** | Docker Desktop y WSL2 (`docker-desktop`) están en `Stopped`. Hay que iniciarlos antes de la Fase 0 |
| Git 2.51.2 | OK | La carpeta aún no es repositorio |
| `psql`, `redis-server` | No instalados | Correcto: irán dentro de Docker, no en Windows |
| `gh` (GitHub CLI) | No instalado | Opcional; se necesita para crear el repo y revisar Actions desde terminal |
| `winget` | Disponible | Sirve para instalar `gh`, gitleaks, etc. |
| Puertos 3000, 5432, 6379, 8000 | Libres | Sin conflictos |

## 3. Qué falta antes de programar

1. Iniciar Docker Desktop y comprobar `docker info`.
2. Decidir versión de Python para contenedores (recomiendo 3.13, ver decisión D-03).
3. Crear repositorio Git y decidir si será privado o público (afecta qué escáneres gratis de GitHub se pueden usar, ver D-12).
4. Decidir si se instala `gh`.

## 4. Lo que no pude verificar

- No consulté en línea las versiones vigentes de los estándares ni de las librerías. Las referencias a GLI-19, ASVS 5.0, OWASP Top 10 2025, NIST SSDF, NIST SP 800-63B-4 y UKGC RTS se basan en mi conocimiento. **Hay que contrastarlas con el texto oficial en la Fase 0** antes de citar números de requisito.
- Solo confirmé una versión de librería: FastAPI 0.165.0 en PyPI. Las demás se fijarán en la Fase 0 con `pip index versions` y `npm view`.
