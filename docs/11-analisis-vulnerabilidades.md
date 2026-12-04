# 11 · Análisis de vulnerabilidades (revisión correctiva de H0)

Fecha: 2026-11-23. Herramientas: Trivy 0.76.2, govulncheck (análisis de binarios Go), Debian Security Tracker, `ldd` y `/proc/<pid>/maps` para saber qué bibliotecas se **cargan de verdad** en ejecución. Evidencia en `docs/evidencia/h0/` (`vuln-inventario.csv`, `vuln-inventario-final.csv`, `vuln-agrupado-debian.txt`, `govulncheck-*.txt`, `trivy-*.txt`).
Nada se ocultó ni se filtró: Trivy se ejecutó con `--severity HIGH,CRITICAL` sin ignorar ningún estado ni usar listas de excepciones.

## 1. Resultado: antes y después
| Imagen | Antes de H0-correctivo (Debian) | Ahora | Qué se hizo |
|---|---|---|---|
| backend | 54 HIGH sistema + 5 HIGH Python → tras 1.ª ronda 53 HIGH | **0** | Base `python:3.14.10-alpine` + `apk upgrade` + sin pip/setuptools |
| postgres | 130 (1 CRITICAL) → tras 1.ª ronda 73 (1 CRITICAL) | **0** | Base `postgres:18.7-alpine` + `apk upgrade` + sin `gosu` |
| frontend | 6 HIGH (npm incluido en la imagen) | **0** | Se eliminan npm/yarn/corepack de la imagen de ejecución (1.ª ronda) |
| redis | 0 | **0** | — |
| mailpit | 0 | **0** | — |
| caddy | 2 HIGH (Trivy) / 7 avisos (govulncheck) | **1 HIGH** (Trivy) / **1 aviso** (govulncheck) | Recompilado con Go 1.27.4 y dependencias corregidas (ver §4) |
| Dependencias Python (3 bloqueos) | — | pip-audit: 0 | — |
| Dependencias npm | — | npm audit: 0 | — |
| Dockerfiles (Trivy config) | — | 0 fallos HIGH/CRITICAL | `USER` explícito en el Dockerfile de Caddy |

**Queda 1 HIGH abierto (Caddy, go-jose v3) y 1 aviso informativo de govulncheck (openpgp).** No queda ningún CRITICAL.

## 2. El CRITICAL: libxml2 (postgres, Debian)
| Dato | Valor |
|---|---|
| CVE | **CVE-2026-6653** — *use-after-free* en `xmlParseInternalSubset` de libxml2 (denegación de servicio mediante XML con DTD manipulado) |
| Versiones afectadas (upstream) | libxml2 2.9.11 a 2.11.0. Corregido upstream en 2.11.0 |
| Versión instalada | `2.12.7+dfsg+really2.9.14-2.1+deb13u3` (Debian 13 empaqueta la rama 2.9.14 con ese nombre "really") |
| Estado según el Debian Security Tracker | **trixie: vulnerable.** Marcado `<no-dsa> (Minor issue)`: Debian **no publicará corrección** para trixie. Corregido solo en forky/sid (`2.15.4+dfsg-1`) |
| Nota sobre una fuente contradictoria | Un agregador (Vulners) afirmaba que `…deb13u3` estaba corregida. **Es incorrecto**: el propio tracker de Debian y Trivy dicen que sigue vulnerable. Se tomó el tracker oficial |
| ¿Presente en ejecución? | **Sí.** `ldd` muestra `libxml2.so.2` enlazada al binario de PostgreSQL: se carga siempre |
| ¿Se puede eliminar? | **No** sin romper PostgreSQL (dependencia dinámica del binario) |
| ¿Hay parche o imagen alternativa? | La imagen oficial `postgres:18.7-trixie` re-publicada (digest nuevo) **empeora**: 156 HIGH y 2 CRITICAL. `postgres:18.7-alpine` usa libxml2 2.13.9 (Alpine 3.24) sin ese hallazgo |
| ¿Explotable aquí? | Solo con SQL que procese XML de origen no confiable (tipo `xml`, `xpath`, etc.) y llegando a la base. La aplicación no lo usará y solo se alcanza por SQL ya autenticado. Impacto: caída del proceso (DoS) |
| **Decisión** | **Eliminar el componente cambiando la base a Alpine** (hecho). Resultado: 0 hallazgos en la imagen |

## 3. Tabla de vulnerabilidades investigadas
Se agrupan por componente (los CVE completos están en los CSV). "Presente" = la biblioteca se carga en el proceso en ejecución.

| CVE (ejemplos) | Sev. | Componente | Imagen | ¿Presente en ejecución? | ¿Explotable aquí? | Solución disponible | Decisión |
|---|---|---|---|---|---|---|---|
| CVE-2026-6653 (+7 más de libxml2) | **CRITICAL** | libxml2 (Debian) | postgres | Sí, enlazada | Solo vía SQL con XML manipulado | No en trixie (no-dsa) | **Eliminado** al pasar a Alpine |
| CVE-2025-68121 y 25 más | **CRITICAL** + HIGH | stdlib de Go dentro de `gosu` | postgres | No (solo se usa arrancando como root; Compose fija usuario no root) | No | Sí, eliminar `gosu` | **Eliminado** (1.ª ronda) |
| CVE-2026-107364 | HIGH | krb5 (4 bibliotecas) | postgres | Sí, enlazadas | Solo con autenticación GSSAPI, que `pg_hba.conf` no permite | Sí (`deb13u2`) | Parcheado en 1.ª ronda; en Alpine, 0 |
| CVE-2026-85091 | HIGH | zlib1g | backend, postgres | Sí | Datos comprimidos manipulados | Sí (`deb13u1`) | Parcheado; en Alpine, 0 |
| CVE-2026-76642, -78408, -78409 (4 CVE por paquete) | HIGH | util-linux: libmount1, libblkid1, libsmartcols1, liblastlog2-2, libuuid1, mount, login, bsdutils | backend, postgres | Solo `libuuid` lo carga Python; el resto no se carga | Requieren ejecutar esas utilidades con entrada hostil; los contenedores no las usan | No (Debian "affected") | **Eliminado** (Alpine) |
| CVE-2026-107494, -124709 | HIGH | OpenSSL: libssl3t64, openssl, openssl-provider-legacy | backend, postgres | libssl/libcrypto **sí**; proveedor *legacy* no | Depende de TLS entrante; el backend no sirve TLS | No en Debian | **Eliminado** (Alpine trae OpenSSL 3.5.9 sin hallazgos) |
| CVE-2026-119373, -119374, -119379 | HIGH | libsqlite3-0 | backend, postgres | No (ni `_sqlite3` ni el binario de PostgreSQL la cargan) | No | No | **Eliminado** (Alpine) |
| CVE-2025-69720 | HIGH | ncurses: libncursesw6, libtinfo6, ncurses-bin/base | backend, postgres | No | No | No | **Eliminado** (Alpine) |
| CVE-2026-16742 | HIGH | systemd: libsystemd0, libudev1, systemd, libsystemd-shared | backend, postgres | libsystemd **sí** en PostgreSQL Debian; no en el backend | Sin systemd en contenedores | No | **Eliminado** (Alpine) |
| CVE-2026-9538 | HIGH | perl, perl-base, libperl5.40, perl-modules | backend, postgres | No | No | `fix_deferred` | **Eliminado** (Alpine) |
| CVE-2026-24882 | HIGH | gnupg: gpg, gpgsm, gpgconf, gpg-agent, dirmngr | postgres | No (solo para verificar claves de paquetes) | No | No | **Eliminado** (Alpine) |
| CVE-2026-54369 | HIGH | libacl1 | backend, postgres | No | No | No | **Eliminado** (Alpine) |
| CVE-2026-97687, -97689 | HIGH | urllib3 2.7.0 (vendorizado en pip) | backend | No (pip no se ejecuta) | No | Sí | **Eliminado** (se retira pip) |
| CVE-2026-114613, GHSA-6v7p-g79w-8964 | HIGH | msgpack 1.1.2 (vendorizado en pip) | backend | No | No | Sí | **Eliminado** (se retira pip) |
| CVE-2025-47273 | HIGH | setuptools 70.3.0 | backend | No | No | Sí | **Eliminado** (se retira setuptools) |
| CVE-2026-109383, -109869, -19534, -87018 | HIGH | undici (dentro de npm) | frontend | No (solo corre `node`) | No | Sí | **Eliminado** (se retira npm) |
| CVE-2026-102276, -102278 | HIGH | brace-expansion (dentro de npm) | frontend | No | No | Sí | **Eliminado** (se retira npm) |
| GO-2026-6859 | (govulncheck) | net/http de Go 1.27.3 (condición de carrera con `MaxBytesReader`) | caddy | **Sí**: la configuración usa `request_body max_size` | Podría tumbar el proceso con peticiones hostiles; solo accesible desde localhost | Sí: Go 1.27.4 | **Corregido** recompilando Caddy |
| CVE-2026-78661, GO-2026-6860, GO-2026-6866 | HIGH | golang.org/x/net 0.60.0 (parser HTML) | caddy | Presente en el binario; Caddy no analiza HTML en esta configuración | Muy improbable | Sí: x/net 0.62.0 | **Corregido** recompilando |
| GO-2026-6865 | (govulncheck) | klauspost/compress 1.20.1 (`zstd`, usado por `encode`) | caddy | Sí | Frames comprimidos manipulados | Sí: 1.20.2 | **Corregido** recompilando |
| GO-2026-6974, -6975 | (govulncheck) | OpenTelemetry 1.46.0 | caddy | No hay telemetría configurada | No | Sí: 1.47.0 | **Corregido** recompilando |
| **CVE-2026-116587** | **HIGH** | **go-jose v3.0.5** (DoS por parámetros RSA manipulados en JWK) | caddy | Compilado dentro del binario; solo se invoca al procesar JWK | Ver §4: no hay entrada externa que llegue a ese código | **No** (la rama v3 no tiene corrección) | **ABIERTO: riesgo residual justificado** |
| GO-2026-5932 | (govulncheck, informativo) | golang.org/x/crypto/openpgp | caddy | No (nadie lo invoca) | No | Solo con una versión intermedia no publicada | **Aceptado, informativo** |

## 4. Riesgo residual: Caddy y go-jose v3 (CVE-2026-116587)

> **Actualización H6 (24-nov-2026): corregido.** Caddy se compila sin `go-jose` v3 (ver `22-h6-resultados.md` §4: govulncheck sin hallazgos y Trivy sin HIGH). Lo que sigue es el historial anterior.

- **Qué es:** denegación de servicio al procesar un JWK con parámetros RSA manipulados.
- **Por qué sigue:** la rama v3 de `go-jose` no tiene versión corregida y es una dependencia indirecta de Caddy 2.11.9 (la rama v4, que sí tiene corrección, la usan otros módulos). Cambiarla por v4 requeriría modificar código de Caddy, algo que no corresponde en H0 y que el proyecto no debe mantener.
- **Qué se hizo:** se recompiló Caddy v2.11.9 con Go 1.27.4 y las dependencias que sí tenían corrección (x/net 0.62.0, klauspost/compress 1.20.2, OpenTelemetry 1.47.0 incluidos `sdk/log` y `log`). govulncheck bajó de **7 avisos a 1**, y Trivy de 2 HIGH a 1 HIGH.
- **Exposición real:** el código solo se activa al **analizar JWK**. En esta configuración eso solo ocurriría con (a) el API de administración de Caddy, que está **desactivado** (`admin off`), (b) ACME/EAB, que **no se usa** (`tls internal` con CA local), o (c) un proveedor JWK de la CA interna, sin configurar. Ninguna petición HTTP de un cliente llega a ese código.
- **Contexto de exposición:** Caddy solo escucha en `127.0.0.1` (8443/8080), corre sin root, con sistema de archivos de solo lectura, sin capacidades y con límite de recursos; si el proceso cayera, Compose lo reinicia.
- **Seguimiento:** `ops/caddy/Dockerfile` documenta el motivo. Al publicarse una versión de Caddy que resuelva go-jose, se vuelve a la imagen oficial. Dependabot y el re-escaneo (`ops/scripts/scan-security.ps1`) lo detectarán.
- **Para producción:** este riesgo se reevalúa; no se acepta de forma permanente.

## 5. Contrapartidas de las decisiones tomadas
| Decisión | Beneficio | Coste / riesgo | Mitigación |
|---|---|---|---|
| Backend y PostgreSQL pasan de Debian a **Alpine (musl)** | De 126 hallazgos HIGH/CRITICAL a 0; menos paquetes, superficie menor | musl se comporta distinto de glibc (rendimiento, resolución de nombres, ordenación de texto) | Las 22 bibliotecas del conjunto completo se instalaron con hashes e importaron en Alpine (`compat-python-alpine.txt`); PostgreSQL se inicializa con proveedor **ICU** (`--locale-provider=icu`, comprobado por `verify-h0.ps1`), independiente de la libc |
| `apk upgrade` en el build | Aplica correcciones ya publicadas | La imagen resultante cambia con el tiempo (no es reproducible bit a bit) | Base fijada por digest; se re-escanea y se registra la fecha; reconstrucción periódica |
| Caddy recompilado | Elimina 6 de 7 avisos y una condición real de la configuración | Binario no oficial, hay que mantenerlo | Código fuente oficial v2.11.9, toolchain y xcaddy fijados, `replace` solo de versiones de parche, vuelta a la imagen oficial cuando se corrija |
| Se recreó el volumen `pgdata` | Necesario: cambia la libc y el proveedor de ordenación | Se borraron datos de desarrollo | Solo contenía los roles y una base vacía creados por el script de inicio |

## 6. Cómo reproducir
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/scan-security.ps1
```
Los avisos de govulncheck se obtienen extrayendo `/usr/bin/caddy` de la imagen y ejecutando `govulncheck -mode=binary` (ver `docs/evidencia/h0/govulncheck-*.txt`). Nota: en modo binario govulncheck indica símbolos **presentes**, no que el código sea alcanzable.
