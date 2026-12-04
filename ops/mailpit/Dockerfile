# Imagen oficial de Mailpit (por digest) + parches de Alpine ya publicados (busybox, OpenSSL). Sin otros cambios.
FROM axllent/mailpit:v1.34.0@sha256:23a2ef85bc50853ab3093645d1d64679afd8887e89da5e48a88940c172591a4e
RUN apk upgrade --no-cache
# Sin privilegios (Compose fija el mismo usuario).
USER 10001:10001
