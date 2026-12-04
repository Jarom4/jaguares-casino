# H6 · Ruleta, dados realistas y acceso desde el teléfono — resultados (24-nov-2026)

## 1. Ruleta europea (`ruleta`, variante `europea_0`, versión 1.0.0) — `/juegos/ruleta`

- 37 casillas (0–36), un solo cero; 18 rojos, 18 negros, 0 verde; orden físico europeo.
- 157 selecciones: 37 plenos, 60 caballos, 14 transversales (12 filas + 0-1-2 y 0-2-3), 23 cuadros (22 + 0-1-2-3), 11 seisenas, 3 docenas, 3 columnas, rojo, negro, par, impar, falta, pasa.
- Pagos netos 35, 17, 11, 8, 5, 2 (docena/columna) y 1:1. Bruto = importe × (neto + 1). Ejemplo comprobado: 100 al 17 ganador ⇒ 3 600. El 0 no pertenece a ninguna apuesta externa (no hay «la partage»).
- Economía: 100–5 000 por selección (importe **acumulado**; la clave de selección es única); una ronda admite varias; el total debe ser exactamente la suma (`validate_stake`) y no superar el disponible. Tope técnico del total 1 000 000 (D-15). Reserva y liquidación por la billetera H2 y el ledger H2; motor H3 sin cambios de diseño (solo el gancho `validate_stake`). No hay migración.
- Azar: `rng.randbelow(37)` del motor H3 (rechazo sobre 6 bits; una extracción en `rng_trace`), con compromiso D-06. Verificador independiente: `python backend/tools/verify_roulette.py prueba.json`.
- Recuperación: el giro es instantáneo (reserva y liquidación). Un fallo en la liquidación deja la ronda reservada **sin resultado**; reintentar con la misma clave la completa y `recover-rounds` la reembolsa una sola vez si se abandona.
- Interfaz: rueda 3D en lienzo (proyección en perspectiva propia) con bola; la trayectoria termina en la casilla que decidió el servidor y el resultado se muestra al detenerse (≈5–6 s; inmediato con movimiento reducido); la vista se desplaza a la rueda al girar. Mesa SVG tradicional, **vertical en pantallas < 768 px**, fichas 100/500/1k/5k, modo quitar, deshacer, quitar todo, retirar una a una, repetir, panel «apuestas internas» con botones grandes, saldo, total, últimos números, historial, estadísticas, reglas y verificación.

## 2. Matemática (exacta, `Fraction`)

Una selección de k números paga bruto 36/k veces el importe y gana con probabilidad k/37:
**RTP = (k/37)·(36/k) = 36/37 = 97,2973 %; ventaja de la casa = 1/37 = 2,7027 %** en **todas** las modalidades. Por linealidad, cualquier combinación de apuestas tiene el mismo RTP (la varianza sí cambia).

| Modalidad | k | Neto | P(ganar) | Valor esperado por 100 | RTP |
|---|---:|---:|---:|---:|---:|
| Pleno | 1 | 35:1 | 2,70 % | −2,703 | 36/37 |
| Caballo | 2 | 17:1 | 5,41 % | −2,703 | 36/37 |
| Transversal | 3 | 11:1 | 8,11 % | −2,703 | 36/37 |
| Cuadro | 4 | 8:1 | 10,81 % | −2,703 | 36/37 |
| Seisena | 6 | 5:1 | 16,22 % | −2,703 | 36/37 |
| Docena / Columna | 12 | 2:1 | 32,43 % | −2,703 | 36/37 |
| Rojo, negro, par, impar, falta, pasa | 18 | 1:1 | 48,65 % | −2,703 | 36/37 |

Comprobado (independiente de la estadística): las 157 selecciones × 37 resultados contra una reconstrucción de la mesa hecha desde la cuadrícula 12×3; `analyze()` exacto por selección; 400 combinaciones aleatorias × 37 resultados; las 157 a la vez; 37 plenos a la vez (siempre cobra 3 600 de 3 700); muestreo exhaustivo de los 256 bytes (cada número exactamente 4 veces, 108 rechazados, sin módulo).
Prueba **estadística** aparte: 370 000 giros con `os.urandom`, χ² (36 g.l.) por debajo del umbral 85.

## 3. Dados: rediseño visual (reglas, pagos y matemática de H4 sin cambios)

- Antes: seis `div` CSS con esquinas muy redondeadas (parecían huevos) y puntos de color.
- Ahora: render WebGL por trazado de rayos de dos cubos con bisel pequeño, marfil mate, **puntos negros perforados** (resta de esferas: sombra y borde propios), luz principal y ambiental, brillo suave, sombras proyectadas y de contacto sobre el paño. Sin librerías.
- Dado estándar: caras opuestas suman 7 y 1-2-3 en sentido antihorario.
- Lanzamiento determinista (≈1,45 s): se levantan girando mientras responde el servidor y caen con rebotes; la orientación final se construye desde la cara recibida. La cara superior se **calcula de la geometría** (`data-top`) y el E2E exige que coincida con el servidor. Sin `Math.random` (comprobado). Respeta movimiento reducido. Sin WebGL se muestran las caras en plano.

## 4. Caddy: CVE-2026-116587 (GHSA-mgcc-cww5-fp2q) — **eliminada del binario**

- Estado al empezar: Caddy 2.11.9 (la última publicada) con `go-jose` **v3.0.5**; la rama v3 no tiene versión corregida (afecta ≤ 3.0.5). Ruta: `caddytls → smallstep/certificates 0.30.2 → go.step.sm/crypto 0.91.0 → go-jose v3`.
- Solución: recompilar Caddy 2.11.9 con `go.step.sm/crypto` **v0.92.1** y el commit oficial `6829c37cb533` de `smallstep/certificates` (ya en go-jose v4), `go-jose/v4` **v4.1.9** (≥ 4.1.6 corregida) y `golang.org/x/net` v0.63.0; parches Alpine de OpenSSL y zlib. La compilación **falla** si vuelve v3 o un v4 < 4.1.6; la lista de módulos queda en `/usr/share/caddy-modules.txt` dentro de la imagen.
- Evidencia: `govulncheck -mode=binary` → *No vulnerabilities found*; Trivy → 0 HIGH/CRITICAL en las 6 imágenes (también 0 MEDIUM en la de Caddy); `caddy validate` correcto; E2E y `verify-h0` pasan.
- **Riesgo residual:** `smallstep/certificates` se usa en un commit de `master` **sin versión publicada** (fijado y verificado por la base de sumas de Go). Volver a la imagen oficial cuando Caddy publique una versión sin v3.

## 5. Acceso por red local (guía: `docs/23`; decisión: ADR-0006)

- Apagado por defecto. `lan-start.ps1` detecta la IP privada real, exige confirmar la red (huella MAC del router), genera certificados, publica **solo** `IP_PRIVADA:8443 → Caddy:8444`, comprueba los puertos y se revierte si hay algo inesperado. `lan-stop.ps1` vuelve a solo localhost.
- Sitio LAN separado: Mailpit, `/admin`, `/api/v1/admin`, documentación, `/healthz` y `/ws` → 404; la cuenta de administración además se rechaza en el backend. Backend, frontend, PostgreSQL, Redis y Mailpit sin puertos.
- Origen exacto por canal: Caddy escribe `X-Vogel-Channel` (sobrescribe lo del cliente); localhost solo acepta `https://localhost:8443`, la LAN solo `https://IP:8443`; `LAN_ORIGIN` solo admite IP RFC 1918. Cookie `__Host-vc_session`, CSRF, CSP con nonce y sesiones sin cambios.
- CA propia con restricciones de nombre críticas (solo RFC 1918, 127/8 y `localhost`), `pathlen 0`; certificado de servidor de 397 días; la clave de la CA no entra en contenedores en marcha.

## 6. Pruebas

| Batería | Resultado |
|---|---|
| Pytest completo (PostgreSQL y Redis reales) | **1187 pasan**, 0 fallos (937 previas + 250 nuevas) |
| E2E Playwright (localhost) | **42 pasan** (25 H1/H4 + 8 H5 + 9 H6; incluye 390 y 360 px en los tres juegos) |
| E2E por la LAN (`e2e-lan.ps1`, contenedor aparte, Pixel 7, CA instalada, sin ignorar certificados) | 1 pasa: TLS 1.3, cookie segura, CSRF, administración bloqueada, tres juegos, cierre de sesión, sin violaciones CSP |
| Sondeo LAN con curl (`evidencia/h6/lan/sondeo-lan-activa.txt`) | rutas internas 404 (también con mayúsculas, `//`, `%61`, `../`); sin CA se rechaza; TLS 1.1 rechazado; 8080/8000/3000/5432/6379/8025/1025/2019/8444 cerrados en la IP LAN |
| Puertos | LAN activa: solo `127.0.0.1:8443`, `127.0.0.1:8080`, `192.168.100.4:8443`. Apagada: la IP no responde |
| check-backend / scan-security / verify-h0 | todo OK / 0 HIGH-CRITICAL, 0 en npm, pip, Semgrep, Gitleaks / 105 |
| Ledger, auditoría, respaldo y restauración | OK; 0 saldos negativos, 0 reservas cerradas dos veces |

Cambios a pruebas anteriores: solo las listas del catálogo/registro ahora incluyen `ruleta`. No se debilitó ninguna.

## 7. Problemas encontrados y corregidos

- La mesa de la rueda se redibujaba entera en cada cuadro (giro de 7,3 s sin GPU) → capas fijas en caché (6,0 s).
- Al girar desde el botón inferior la rueda quedaba fuera de la pantalla → la vista la sigue.
- Las fichas tapaban el texto de las apuestas externas → se colocan en la esquina.
- El certificado de la LAN con CN igual a la IP **violaba las restricciones de nombre** (OpenSSL, error 47); lo detectó la validación real → CN no interpretable como DNS y pruebas con handshake real (incluida la que demuestra que la CA no puede firmar sitios públicos).
- Reemitir el certificado con Caddy en marcha fallaba (archivo montado) → el script detiene Caddy antes.

## 8. Limitaciones pendientes

- **No se ha probado con un teléfono físico** (Android/iPhone) ni desde otro equipo real de la Wi-Fi: la prueba LAN usa un contenedor separado en la misma computadora. La instalación del certificado en el teléfono la hace el propietario.
- **Bloqueo desde redes externas no probado desde fuera.** Se basa en: publicar solo una IPv4 privada (sin IPv6), el NAT del router y no configurar reenvío ni UPnP (no se ha auditado la configuración del router). No se tocó el firewall.
- Docker Desktop oculta la IP real (todo llega como la puerta de enlace de Docker): no se puede filtrar por IP en Caddy y los límites por IP se comparten entre dispositivos (los límites por cuenta siguen). En la auditoría no se distingue qué dispositivo fue.
- Firewall de Windows desactivado en perfiles Privado y Dominio en esta PC, y regla previa de Docker que permite entradas en red pública (no se modificó nada).
- Registro, correo y administración solo en la computadora; sin llaves de seguridad al entrar por IP.
- La CA local no está instalada en la computadora (`https://localhost:8443` sigue mostrando el aviso de la CA interna de Caddy).
- Dados 3D por trazado de rayos: pueden consumir más batería en teléfonos modestos; no se midió en hardware móvil.
- Sin cambios en lo ya conocido: un compromiso D-06 no demuestra que la semilla se eligiera al azar.

## 9. Veredicto

| Parte | Veredicto |
|---|---|
| Ruleta | **APROBADA** |
| Rediseño de Dados | **APROBADO** |
| Caddy (CVE-2026-116587) | **Corregida en el binario**, con el residual de dependencia sin versión publicada |
| Acceso por LAN | **Implementado y probado desde un cliente simulado. Aprobación PARCIAL** hasta que el propietario confirme que entra con su teléfono físico |

No se inició H7 ni ningún otro juego.
