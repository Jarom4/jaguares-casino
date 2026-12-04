# 10 · Operación local (H0)

Todos los comandos se ejecutan desde la raíz del proyecto, en PowerShell:
`C:\Users\Kidin\.gemini\antigravity\scratch\vogel-casino`

## Requisitos
Docker Desktop encendido (si no arranca solo: `"$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"` y esperar 1–2 minutos) y Git.

## Primera vez
Genera los secretos locales (no sobrescribe los existentes):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/new-dev-secrets.ps1
```

Activa el hook de pre-commit (una vez por clon):

```powershell
git config core.hooksPath .githooks
```

## Iniciar

```powershell
docker compose up -d --build
```

La primera construcción de Caddy (`ops/caddy/Dockerfile`, recompilado con xcaddy) descarga módulos de Go y tarda varios minutos; las siguientes usan caché.

## Ver estado de salud

```powershell
docker compose ps
```

## Direcciones (solo desde tu equipo)
- Aplicación: <https://localhost:8443> (el navegador avisará del certificado: es la CA interna de desarrollo).
- Salud de la API: `https://localhost:8443/api/health` y `https://localhost:8443/api/ready`.
- Interfaz de correo de pruebas (Mailpit): <https://localhost:8443/mailpit/>. Usuario `dev`; la contraseña está en `secrets/mailpit_ui_password.txt` (no se muestra aquí ni se sube a Git). Mailpit no tiene puerto propio.

## Verificar que todo funciona

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/verify-h0.ps1
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/check-backend.ps1
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/scan-security.ps1
```

Cada script guarda su evidencia en `docs/evidencia/h0/` y devuelve código distinto de 0 si algo falla.

## Base de datos y administrador (desde H1)
Aplicar las migraciones (contenedor puntual con el rol migrador):

```powershell
docker compose --profile tools run --rm migrate
```

Crear un administrador (pide la contraseña por teclado, sin eco; en su primer acceso deberá configurar el segundo factor):

```powershell
docker compose exec backend python -m app.cli create-admin --email tu@correo.local --alias tu_alias
```

**Ajustes de créditos (desde H8): hacen falta DOS administradores.** En «Administración», uno usa «Ajustar» sobre un usuario y envía la solicitud con su motivo; otro distinto la revisa y la aprueba o rechaza. Con una sola cuenta de administrador las solicitudes se quedan pendientes. Crea la segunda con el mismo comando y entrégala a otra persona de confianza.

Verificar la integridad de la auditoría o crear un punto de control:

```powershell
docker compose exec backend python -m app.cli verify-audit
```

```powershell
docker compose exec backend python -m app.cli audit-checkpoint
```

## Purga de sesiones y tokens caducados (mantenimiento)
Usa un rol propio de mínimo privilegio (`vc_maintenance`); la aplicación nunca puede borrar. Solo elimina sesiones revocadas/caducadas y tokens de correo caducados o usados hace más de 7 días, y deja constancia en la auditoría:

```powershell
docker compose --profile tools run --rm maintenance
```

Primera vez (o tras recrear el volumen): generar el secreto nuevo con `new-dev-secrets.ps1` (no sobrescribe los existentes), ejecutar `ops/scripts/provision-maintenance-role.ps1` **antes** de la migración 0002 y recrear PostgreSQL (`docker compose up -d --force-recreate postgres`) para cargar el `pg_hba.conf` actualizado.

## Ledger y billetera (desde H2-B)
Rol de base de datos del ledger (una vez; **antes** de migrar) y migración:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-ledger-role.ps1
```

```powershell
docker compose --profile tools run --rm migrate
```

Verificar la integridad del ledger (cadena de hashes por monedero, saldos reconstruidos desde las entradas, identidad global y relación 1:1 con la auditoría). Termina con código 1 si hay hallazgos:

```powershell
docker compose exec backend python -m app.cli verify-ledger
```

Los movimientos del ledger son **inmutables** y un usuario con monedero **no puede borrarse** (se cierra la cuenta). Antes de migrar conviene un respaldo: `docker compose exec -T postgres sh -c 'pg_dump -U postgres -Fc vogel_casino' > backups/pre-migracion.dump` (la carpeta `backups/` no entra en Git).

## Billetera (desde H2)
Los jugadores reciben su billetera y 10,000 créditos **al verificar el correo**. En la aplicación: menú **Billetera** (saldos, bono, recarga, liberar excedente, historial) y **Clasificación**. Los administradores no tienen billetera de jugador. API: `docs/18-h2-resultados.md` §6.

## Respaldo y restauración (desde H2)
Respaldo de la base `vogel_casino` (archivo en `backups/`, con permisos solo para tu usuario de Windows; **no incluye `secrets/`**, que se guardan aparte). Genera un manifiesto con SHA-256 y huellas del ledger:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/backup-db.ps1
```

Ensayo de restauración en una base **aislada** (`vogel_casino_restore`; nunca toca la original). Verifica SHA-256, conteos y huellas contra el manifiesto, `verify-ledger` y `verify-audit` sobre la copia; con `-NegativeTest` comprueba además que una alteración de la copia se detecta:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/restore-verify.ps1 -Backup backups\vogel-casino-AAAAMMDD-HHMMSS.dump -NegativeTest
```

**Recuperación ante un fallo:** (1) no borres volúmenes ni contenedores; (2) detén la aplicación (`docker compose stop backend frontend caddy`); (3) restaura el último respaldo en la base aislada con el comando anterior y confirma `RESTAURACION VERIFICADA`; (4) solo entonces decide, con calma, reemplazar los datos (hazlo con el respaldo ya verificado y guarda antes una copia de la base actual); (5) ejecuta `verify-ledger` y `verify-audit` sobre la base recuperada. Un respaldo se considera válido **solo** después de restaurarlo y verificarlo; nunca copies una base con redirecciones de PowerShell (`>`), que corrompen archivos binarios.

## Pruebas (desde H1)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e.ps1
```

El primero usa la base `vogel_casino_test` (aislada, solo desarrollo). El segundo ejecuta Chromium en un contenedor contra `https://localhost:8443` y borra después los usuarios `e2e.*` que creó.

## Motor de juegos (desde H3)

Migración `0005_motor_juegos` (haz antes un respaldo con `ops/scripts/backup-db.ps1`). El registro de producción está **vacío**: no hay juegos jugables todavía.

```powershell
docker compose exec backend python -m app.cli verify-rounds
```
```powershell
docker compose exec backend python -m app.cli recover-rounds
```
`verify-rounds` reconstruye cada ronda (estados, huella, pago recalculado con la versión exacta, enlace con el ledger y la auditoría) y avisa de rondas abiertas vencidas. `recover-rounds` reembolsa las rondas abiertas que superaron `GAME_ROUND_TIMEOUT_SECONDS` (120 s por defecto); es idempotente.

### Verificar un resultado (D-06)
Con una sesión iniciada: `POST /api/v1/games/fairness/commit` devuelve el compromiso vigente (guárdalo antes de jugar); `POST /api/v1/games/fairness/rotate` revela la semilla y compromete otra; `GET /api/v1/games/fairness/rounds/{id}` entrega el paquete de la ronda. Guarda ese JSON como `prueba.json` y ejecuta, en tu equipo (solo Python estándar):

```powershell
python backend/tools/verify_fairness.py prueba.json
```
Límite: un compromiso demuestra que la semilla no se cambió, no que se eligiera al azar (ver ADR-0004).

### Simulacro de caída de PostgreSQL
Detiene y reinicia **el PostgreSQL de este proyecto** (sin tocar volúmenes) mientras un jugador autenticado apuesta, y usa la base de pruebas `vogel_casino_test` (no la de desarrollo):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/drill-postgres.ps1
```

## Acceso desde el teléfono (opcional, desde H6)

Se activa con `ops/scripts/lan-start.ps1` y se apaga con `ops/scripts/lan-stop.ps1`. Guía completa: `23-acceso-desde-el-telefono.md`. Prueba del acceso (con la LAN activa): `ops/scripts/e2e-lan.ps1`.

## Detener (conserva los datos)

```powershell
docker compose down
```

## Reiniciar un servicio

```powershell
docker compose restart backend
```

## Ver registros

```powershell
docker compose logs --tail 100 backend
```

## Recuperación
- **Un servicio no arranca:** `docker compose ps` y `docker compose logs <servicio>`.
- **Reiniciar todo conservando datos:** `docker compose down` y luego `docker compose up -d`.
- **Borrar TODOS los datos de desarrollo y empezar de cero** (destruye la base de datos local; los roles se vuelven a crear):

```powershell
docker compose down -v
```

- **Rotar secretos:** detener, borrar los archivos de `secrets/`, ejecutar `new-dev-secrets.ps1` y recrear los volúmenes con `down -v` (las contraseñas viven dentro del volumen de datos). Para rotar solo la contraseña de Mailpit: borrar `mailpit_ui_password.txt` y `mailpit_ui_hash.txt`, ejecutar el script y reiniciar Caddy.
- **Actualizar imágenes y re-escanear:** `docker compose build --pull` y luego `ops/scripts/scan-security.ps1`; las imágenes de Alpine se parchean con `apk upgrade` en cada construcción.
- **Respaldos y restauración de la base:** se implementan y prueban en H2.

## Actualizar bloqueos de dependencias (en Linux, dentro de un contenedor)

```powershell
docker run --rm -v "${PWD}:/repo" -w /repo/backend python:3.14.10-slim-trixie@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f sh /repo/ops/scripts/lock-deps.sh
```

## Lo que no se debe hacer
No publiques puertos de PostgreSQL ni Redis, no subas `secrets/` ni `.env` a Git, no desactives el hook, no ejecutes los contenedores como root.

## Mesas multijugador (H11)

- Se juegan en `https://localhost:8443/juegos/poker/mesas`. Para probar solo, usa dos navegadores o una ventana privada, con **dos cuentas distintas**.
- El reloj de las mesas arranca con el backend. Si un asiento quedara atascado: `docker compose exec -T backend python -m app.cli recover-rounds`.
- Detalle, políticas y comprobaciones: `docs/29-h11-resultados.md`.

## Bots y simulaciones (H12)

- Bots: pestaña «Contra bots» de `https://localhost:8443/juegos/poker`. Las mesas entre personas no usan bots.
- Simulaciones (contenedor aparte, sin red ni base de datos; el casino puede estar apagado):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/simulate.ps1 -Game dice,roulette -Rounds 20000 -Out docs/evidencia/h12/prueba
```

- La corrida completa tarda unos 10 minutos. Parámetros, tipos de comprobación y resultados: `docs/30-h12-resultados.md`.

