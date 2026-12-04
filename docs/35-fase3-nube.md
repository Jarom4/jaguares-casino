# Fase 3 — Nube y lanzamiento

Estado: **todo preparado y ensayado; no hay nada desplegado en Internet todavía.** Crear el servidor tiene costo
mensual y la sesión de AWS de esta PC está vencida, así que el lanzamiento espera dos cosas del propietario (sección 8).

## 0. Cambios pedidos por el propietario (1-dic-2026)

- **Registro inmediato, sin verificar el correo**: la cuenta queda activa al registrarse, recibe los mismos 10 000
  créditos iniciales (una sola vez, en la misma transacción) y la sesión queda iniciada. Ajuste
  `EMAIL_VERIFICATION_REQUIRED` (por defecto `false`; con `true` vuelve el flujo con enlace). Las cuentas que quedaron
  pendientes se activan al entrar con su contraseña. Consecuencias aceptadas: el formulario dice abiertamente si un
  correo ya tiene cuenta, y nadie comprueba que el correo sea de quien se registra.
- **Entrar con usuario (alias) o correo** y contraseña. Los intentos fallidos se cuentan por cuenta: alternar alias y
  correo no da intentos extra. Al salir, la sesión se revoca y hay que volver a escribir usuario y contraseña.
- **Nueva marca visible: «Jaguares»** (logo «J», títulos, correos, emisor del segundo factor). Los nombres internos
  (carpetas, contenedores, proyecto `vogel-casino`) no cambian.
- **Mascota «El Honesto»** (`components/ElHonesto.tsx`): retrato vectorial original de un jaguar con saco de brocado,
  monóculo y moño dorado; pelaje y rosetas generados por código; en la portada sus ojos siguen el cursor. **Intro**
  (`components/JaguarIntro.tsx`): escena en CSS más un motor de partículas en JavaScript (canvas) con chispas, onda,
  lluvia de fichas con gravedad y ases que caen. Una vez por sesión, se puede saltar, no aparece con «reducir movimiento».
  Lleva fichas y cartas, nunca billetes: el casino solo usa créditos virtuales.
- Pruebas: 88 del backend (registro, login, billetera, canal público, auditoría; 6 nuevas del registro inmediato) y
  revisión en navegador de computadora y teléfono.

## 1. Infraestructura elegida

| Opción | Costo/mes | Por qué sí / por qué no |
|---|---|---|
| **AWS Lightsail 2 GB (Ohio, us-east-2)** | **12 USD** + instantáneas | Elegida. Precio fijo (incluye 60 GB SSD, 3 TB de transferencia e IPv4), la cuenta ya existe y us-east-2 es su región permitida, IP fija gratis, instantáneas automáticas, el mismo Docker Compose que ya funciona en local. |
| Lightsail 1 GB | 7 USD | Postgres + backend + frontend + Redis + Caddy no caben con margen en 1 GB. |
| EC2 t3.small + EBS + IP | ~17–20 USD | Mismo resultado, precio variable y más piezas que configurar. |
| ECS/Fargate + RDS | > 40 USD | Sobredimensionado para un proyecto privado. |
| Nubes "gratis" (Render, Fly, etc.) | 0–5 USD | Duermen, sin disco persistente fiable para Postgres o sin el stack completo; romperían el ledger y los respaldos. |

Precios publicados verificados en aws.amazon.com/lightsail/pricing y en la guía de planes de Lightsail.
Instantáneas automáticas: ≈ 0.05 USD por GB-mes almacenado (estimación: 1–3 USD/mes con los 7 días que conserva Lightsail).

**Dominio**: provisional `vogel-casino.<IP-con-guiones>.sslip.io` (servicio público que resuelve el nombre a la IP; sin
compra). Caddy obtiene un certificado real de Let's Encrypt (ZeroSSL como respaldo). Si después se compra un dominio,
basta un registro A hacia la IP fija y `deploy.ps1 -SkipBuild -Domain casino.midominio.com`.

## 2. Arquitectura en el servidor

Una VM Ubuntu 24.04 con Docker. El mismo stack de Compose que en local, proyecto `vogel-casino` en `/opt/vogel-casino`:

- **Caddy** (único servicio expuesto: 80 → redirección a HTTPS, 443). HSTS, CSP con nonce, cabeceras de seguridad,
  `admin off`, `/mailpit` devuelve 404. Marca cada petición con `X-Vogel-Channel: public`.
- **frontend** (Next.js) y **backend** (FastAPI) en la red `app`; **Postgres** y **Redis** en la red interna `data`.
- **Mailpit** solo en la red interna; su interfaz escucha en `127.0.0.1:8025` del servidor, con usuario y contraseña,
  y se ve únicamente por túnel SSH.
- Las imágenes se construyen en esta PC (`build-images.ps1`) y se suben ya hechas: el servidor no compila nada.
- Los **secretos se generan en el servidor** (`gen-secrets.sh`, `openssl rand`); nunca salen de él ni pasan por esta PC.

## 3. Revisión de seguridad

| Área | Resultado |
|---|---|
| Puertos | Cortafuegos de Lightsail: 22 solo desde la IP de esta PC; 80 y 443 abiertos. En el ensayo solo escuchan 80, 443 y 127.0.0.1:8025. |
| SSH | Solo llave (ed25519 propia del casino), sin contraseña, sin root; `known_hosts` dedicado. |
| HTTPS | Certificado real, HTTP → HTTPS 308, HSTS. Cookie `__Host-vc_session` HttpOnly, Secure, SameSite=Lax. |
| Autenticación | Sin cambios: verificación de correo, bloqueo por intentos (429 tras 4 fallos aunque se falsifique `X-Forwarded-For`), MFA obligatorio para administradores. |
| Administración por Internet | **Nueva barrera**: el backend rechaza a los administradores que llegan por el canal público salvo que `ADMIN_FROM_INTERNET=true`. El despliegue la activa (el propietario necesita el panel) y sigue exigiendo MFA; se puede apagar con `deploy.ps1 -SkipBuild -AdminFromInternet:$false`. |
| API | Origen falso → 403; sin sesión → 401; cabecera de canal falsificada sin sesión → 401. |
| Imágenes | Trivy sobre las 6 imágenes: 0 vulnerabilidades HIGH/CRITICAL. Redis y Mailpit fijados por digest. |
| Base de datos | Roles separados (vc_app, vc_readonly, vc_migrator); Postgres no expuesto. |
| Servidor | Actualizaciones automáticas de seguridad, `no-new-privileges`, límites de logs, swap de 2 GB. |
| Correo | Sin proveedor SMTP real los correos se quedan en Mailpit (ver riesgos). Con proveedor: TLS/STARTTLS obligatorio para enviar credenciales (el backend se niega a autenticarse sin cifrado). |

## 4. Respaldos y recuperación

| Qué | Cuándo | Dónde |
|---|---|---|
| `backup.sh`: `pg_dump` + verificación + SHA-256 + manifiesto (conteos y huellas del ledger y auditoría) | diario 03:15 UTC y antes de cada actualización | servidor `backups/db`, 14 días |
| `restore-verify.sh`: restaura en una base aislada y compara con el manifiesto, suma cero del ledger, verify-ledger/audit/rounds | domingos 04:30 UTC | servidor (base temporal que se borra) |
| `verify.sh`: checkpoint de auditoría + verificaciones de integridad | diario 03:45 UTC | servidor |
| Instantánea completa del disco | diario 09:00 UTC (Lightsail guarda 7) | AWS |
| `pull-backups.ps1`: copia fuera del servidor y comprueba SHA-256 | cuando el propietario lo ejecute o lo programe | esta PC, `backups/nube/` (solo tu usuario) |

**Recuperar la base de datos** (por ejemplo, tras un error humano):
1. `ssh` al servidor, `cd /opt/vogel-casino`.
2. `sudo bash server/restore-verify.sh backups/db/<archivo>.dump`: comprueba que el respaldo es válido.
3. Detener la app: `sudo docker compose stop backend frontend caddy`.
4. Restaurar sobre la base: `sudo docker compose exec -T postgres pg_restore -U postgres -d vogel_casino --clean --if-exists /backups/<archivo>.dump`.
5. `sudo docker compose up -d` y `sudo bash server/verify.sh`.

**Recuperar el servidor completo**: en Lightsail, crear una instancia desde la última instantánea, mover la IP fija a
ella y volver a ejecutar `lightsail.ps1 -IUnderstandItCosts` (ajusta cortafuegos). Si la instantánea no sirve: crear
servidor nuevo, `deploy.ps1`, copiar el respaldo de `backups/nube/` a `backups/db` y seguir los pasos anteriores.
Importante: los secretos viven en `/opt/vogel-casino/secrets`; la clave de cifrado de semillas (`app_encryption_key`)
es necesaria para `verify-rounds`, por eso se respalda con las instantáneas del disco.

## 5. Ensayo (servidor simulado)

`ensayo.ps1` levanta un Docker dentro de Docker (contenedor `vc-ensayo`) y ejecuta exactamente los mismos scripts y
las mismas imágenes con `DOMAIN=localhost`. Resultado: instalación nueva y actualización (con respaldo previo) correctas;
4/4 pruebas de producción (superficie expuesta; jugador en computadora con registro, correo, verificación, login, los
6 juegos, Deportes, billetera y ranking; jugador en teléfono iPhone 13 sin desbordes; administrador con MFA, panel,
monitoreo y búsqueda); respaldo, `RESTAURACION VERIFICADA` e integridad posteriores correctos. También se ensayó el
procedimiento de recuperación de la sección 4 (pasos 3–5, restauración sobre la base en uso): `pg_restore` sin errores,
las cinco verificaciones de integridad pasan y el sitio vuelve a responder 200.

## 6. Scripts

| Script | Dónde | Qué hace |
|---|---|---|
| `deploy/local/lightsail.ps1 -IUnderstandItCosts` | PC | Crea llave SSH, instancia, IP fija, cortafuegos, instantáneas; escribe `deploy/out/servidor.json`. **Genera costo.** |
| `deploy/local/deploy.ps1` | PC | Construye, sube, prepara el servidor e instala/actualiza (respaldo previo automático). |
| `deploy/local/prod-test.ps1` | PC | Pruebas reales contra Internet (computadora y teléfono) y cierra las cuentas de prueba. |
| `deploy/local/pull-backups.ps1` | PC | Trae los respaldos a `backups/nube/` y comprueba su huella. |
| `deploy/local/ensayo.ps1 [-Down]` | PC | Ensayo completo sin nube. |
| `deploy/server/*.sh` + `systemd/` | servidor | bootstrap, secretos, instalación, respaldo, restauración, verificación, temporizadores. |

## 7. Operación

- Actualizar el casino: `deploy.ps1` (o `-SkipBuild` si solo cambió la configuración).
- Crear tu administrador real (pide la contraseña sin mostrarla; luego activas MFA en el panel):
  `ssh -i ~/.ssh/vogel_casino_ed25519 ubuntu@<IP>` y
  `cd /opt/vogel-casino && sudo docker compose --profile tools run --rm admin-cli create-admin --email <tu correo> --alias <alias>`.
- Ver correos de Mailpit: `ssh -i ~/.ssh/vogel_casino_ed25519 -L 8025:127.0.0.1:8025 ubuntu@<IP>` y abrir
  `http://127.0.0.1:8025` (usuario `revisor`, contraseña en `secrets/mailpit_ui_password.txt` del servidor).
- Si cambia tu IP de casa, SSH dejará de entrar: vuelve a ejecutar `lightsail.ps1 -IUnderstandItCosts` (solo actualiza el cortafuegos).

## 8. Lo que necesita el propietario

**Obligatorio para desplegar**
1. `aws login` en esta PC (la sesión está vencida).
2. Autorizar el costo: ~12 USD/mes del servidor + ~1–3 USD/mes de instantáneas.

**Recomendable**
3. Una cuenta de un proveedor de correo SMTP (por ejemplo Amazon SES, Resend o Brevo) con un remitente verificado:
   `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `MAIL_FROM` en `/opt/vogel-casino/.env` y la contraseña en
   `secrets/smtp_password.txt`; luego `deploy.ps1 -SkipBuild`. El registro ya no lo necesita; sin él, «¿Olvidaste tu
   contraseña?» no llega a nadie (el administrador puede ayudar desde el servidor).

**Opcional**
4. Clave de The Odds API en `secrets/odds_api_key.txt` (sin ella Deportes no muestra partidos).
5. Un dominio propio (con costo; ver sección 1).

## 9. Riesgos

- **Registro sin verificación**: cualquiera puede crear cuentas con correos ajenos o inventados (límite: 10 registros por IP y hora). Son créditos virtuales, así que el daño es bajo; se puede volver a exigir con `EMAIL_VERIFICATION_REQUIRED=true` (requiere SMTP real).
- **Correo**: sin SMTP real, la recuperación de contraseña no llega a nadie.
- **sslip.io**: dominio de un tercero gratuito; si deja de funcionar o alcanza límites de Let's Encrypt, el sitio pierde HTTPS. Un dominio propio lo elimina.
- **Un solo servidor**: si falla, se recupera desde instantánea (minutos a una hora); no hay alta disponibilidad.
- **Administración por Internet** activada: protegida por contraseña + MFA + límite de intentos; se puede apagar.
- **Créditos virtuales**: el casino no maneja dinero real; publicarlo en Internet no cambia eso, pero conviene mantenerlo privado.
