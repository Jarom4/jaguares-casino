# Imagen oficial de Redis (por digest) + parches de Alpine ya publicados (busybox, OpenSSL). Sin otros cambios.
FROM redis:8.12.0-alpine@sha256:ff55e25203f915f2fe9cc1428e6da969fec257dd6e6feb71a34fd0cf3a86b289
RUN apk upgrade --no-cache
# Sin privilegios (Compose fija el mismo usuario).
USER 999:1000
