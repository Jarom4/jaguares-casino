# Imagen de PostgreSQL de desarrollo = imagen OFICIAL (variante Alpine) fijada por digest + parche mínimo.
# Por qué Alpine y no Debian (ver docs/11): en Debian 13 la libxml2 2.12.7+dfsg+really2.9.14 contiene
# CVE-2026-6653 (CRITICAL en Trivy) y el Debian Security Tracker la marca "no-dsa / Minor issue" para trixie:
# NO habrá corrección en esa rama. Alpine 3.24 trae libxml2 2.13.9 sin ese hallazgo y 0 paquetes del sistema
# sin corrección. Ver también el aviso de musl/ICU en docs/11.
# Cambios sobre la imagen oficial: `apk upgrade` (aplica correcciones ya publicadas) y se elimina `gosu`
# (solo se usaría arrancando como root, y Compose fija user 70; además traía la biblioteca estándar de Go
# con 1 CRITICAL y decenas de HIGH).
FROM postgres:18.7-alpine@sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71
USER root
RUN apk upgrade --no-cache \
 && rm -f /usr/local/bin/gosu
USER postgres
