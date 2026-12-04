# 12 · Análisis de CI y de GitHub (H0-1, H0-7, H0-10)

Fecha: 2026-11-23. **No se creó ningún repositorio remoto, no se publicó nada y no se usó ninguna cuenta de GitHub.** Este documento separa lo que está comprobado **en tu equipo** de lo que **todavía no se ha ejecutado en GitHub**.

## 1. Qué está comprobado localmente
| Comprobación del CI | Cómo se ejecutó aquí | Resultado |
|---|---|---|
| Sintaxis y semántica del workflow | `actionlint` (imagen `rhysd/actionlint`, ejecutada en Docker) sobre `.github/workflows/ci.yml` | Sin errores (código de salida 0). Es un análisis estático: no prueba que el workflow corra en GitHub |
| Job `backend` (ruff, format, mypy, import-linter, pytest, bandit, pip-audit) | Los mismos comandos, dentro de la misma imagen de verificación (`ops/scripts/check-backend.ps1`) | 7/7 OK |
| Job `frontend` (construcción con `npm ci`, `tsc`, `next build`) y `npm audit` | `docker build frontend` y `npm audit` en un contenedor Node | OK / 0 vulnerabilidades |
| Job `compose` (`docker compose config` y `build`) | Ejecutados en el equipo | OK |
| Job `secretos` (gitleaks sobre el historial completo) | `gitleaks git` sobre el repositorio local | 0 hallazgos |
| Hook de pre-commit | Pruebas negativas y positiva | Bloquea y permite como corresponde |

## 2. Qué NO se ha ejecutado (y por tanto no puede declararse aprobado)
- **Ninguna ejecución real en GitHub Actions.** No hay remoto, así que no se sabe si el runner de GitHub reproduce los resultados locales.
- **La visibilidad privada de un repositorio de GitHub:** no existe el repositorio.
- **Dependabot:** el archivo existe, pero solo actúa cuando el repositorio está en GitHub.
- **Trivy no forma parte del workflow** (solo se ejecuta con `ops/scripts/scan-security.ps1`). Recomiendo añadir un job de Trivy antes del primer push.
- **`verify-h0.ps1` no está en el CI:** usa comandos propios de Windows (`Get-NetTCPConnection`, `NUL`), no corre en `ubuntu-latest`. Habría que portarlo a Bash para el CI.

## 3. Lo que falta para ejecutar el CI y comprobar la privacidad
| # | Paso | Quién | Nota |
|---|---|---|---|
| 1 | Decidir cuenta y nombre del repositorio | Tú | Cuenta personal o del Tec, nombre sugerido `vogel-casino` |
| 2 | Crear el repositorio **privado** | Tú, o yo con tu autorización explícita | Recomiendo crearlo tú desde la web de GitHub marcando *Private*. Si prefieres que lo haga yo, hay que instalar `gh` (GitHub CLI) y que tú inicies sesión: yo nunca manejo tus credenciales |
| 3 | Comprobar la visibilidad | Yo, tras crearlo | Con `gh repo view --json visibility,isPrivate` o la API pública; debe decir `PRIVATE` |
| 4 | Añadir el remoto y hacer el primer `push` | Yo, con tu autorización | Antes del push: reescaneo de secretos y revisión del historial (2 commits) |
| 5 | Primera ejecución del CI y revisión de resultados | Yo | Corregir lo que difiera del entorno local |
| 6 | Ajustes del repositorio | Tú | Permisos del token de Actions en solo lectura, limitar las acciones permitidas a las fijadas por SHA, desactivar *Actions* en forks, revisar notificaciones de Dependabot |

## 4. Puntos de fallo previsibles en la primera ejecución
1. **Build de Caddy (`xcaddy`)** descarga módulos de Go: necesita red y tarda varios minutos en el runner.
2. **Postgres y Caddy se construyen en el job `compose`**; si Docker Hub limita descargas anónimas, el job puede fallar por cuota (no por el código).
3. **Cuota de minutos de Actions en repositorios privados:** el plan gratuito tiene una bolsa mensual limitada (cifra a **verificar en tu cuenta**; no la confirmé en línea). Cada ejecución completa dura varios minutos.
4. **Secretos de CI:** el job `compose` crea secretos efímeros aleatorios; no usa ningún secreto real y no hay `GitHub Secrets` configurados.
5. **Protección de ramas y escaneo nativo de secretos:** en repositorios privados gratuitos pueden no estar disponibles (**a verificar**). Por eso el control real de secretos es nuestro gitleaks (hook y CI), no el de GitHub.
6. **Salida de `pip-audit`/`npm audit` dependen de bases de datos en línea:** pueden aparecer hallazgos nuevos entre una ejecución y otra sin que el código haya cambiado.

## 5. Estado resultante de los criterios
| Criterio | Aprobado localmente | Pendiente de GitHub |
|---|---|---|
| H0-1 (secretos) | Hook y escaneo de historial | Escaneo en CI |
| H0-7 (CI en verde) | Todas las comprobaciones, mismos comandos | Ejecución del workflow en GitHub |
| H0-10 (repositorio privado y acciones fijadas) | Acciones fijadas por SHA (verificado con `git ls-remote`); imágenes del CI por digest; `actionlint` | Existencia y visibilidad privada del repositorio |

Los tres permanecen **PARCIAL** hasta que exista el repositorio privado y haya una ejecución real. **No se pueden cerrar sin tu autorización para crear el repositorio.**
