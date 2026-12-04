# Caddy 2.11.9 (código fuente OFICIAL de la etiqueta v2.11.9) recompilado con Go 1.27.4 y dependencias
# actualizadas, sobre la imagen oficial caddy:2.11.9-alpine (solo se reemplaza el binario).
# Motivo (docs/11): el binario oficial incluye la biblioteca estándar de Go 1.27.3 (GO-2026-6859, fallo en
# net/http con MaxBytesReader, que usamos en `request_body`), golang.org/x/net 0.60.0 (CVE-2026-78661),
# klauspost/compress 1.20.1 y OpenTelemetry 1.46.0. Cuando exista una imagen oficial corregida
# (Caddy 2.11.10 o superior), se vuelve a la imagen oficial sin cambios y se elimina este Dockerfile.
# H6 (2026-11-24, docs/11 y docs/22): CVE-2026-116587 (GHSA-mgcc-cww5-fp2q) afecta a go-jose v3 (todas las versiones, sin
# corrección en v3). Caddy 2.11.9 lo arrastraba por smallstep/certificates 0.30.2. Se compila con go.step.sm/crypto 0.92.1
# y el commit OFICIAL de smallstep/certificates que ya migró a go-jose v4 (aún sin versión publicada; fijado por commit y
# comprobado por la base de sumas de Go). La compilación FALLA si go-jose v3 o un v4 anterior a 4.1.6 vuelven al binario.
FROM golang:1.27.4-alpine3.24@sha256:70bd7ddea8b6cbe5d6943cde279d6b67feb10cc924fb9100d1d8757c1575b280 AS build
ENV CGO_ENABLED=0 GOFLAGS=-trimpath
RUN go install github.com/caddyserver/xcaddy/cmd/xcaddy@v0.4.7
RUN xcaddy build v2.11.9 --output /out/caddy \
      --replace github.com/smallstep/certificates=github.com/smallstep/certificates@v0.30.3-0.20261124043810-6829c37cb533 \
      --replace go.step.sm/crypto=go.step.sm/crypto@v0.92.1 \
      --replace github.com/go-jose/go-jose/v4=github.com/go-jose/go-jose/v4@v4.1.9 \
      --replace golang.org/x/net=golang.org/x/net@v0.63.0 \
      --replace github.com/klauspost/compress=github.com/klauspost/compress@v1.20.2 \
      --replace go.opentelemetry.io/otel=go.opentelemetry.io/otel@v1.47.0 \
      --replace go.opentelemetry.io/otel/trace=go.opentelemetry.io/otel/trace@v1.47.0 \
      --replace go.opentelemetry.io/otel/metric=go.opentelemetry.io/otel/metric@v1.47.0 \
      --replace go.opentelemetry.io/otel/sdk=go.opentelemetry.io/otel/sdk@v1.47.0 \
      --replace go.opentelemetry.io/otel/sdk/metric=go.opentelemetry.io/otel/sdk/metric@v1.47.0 \
      --replace go.opentelemetry.io/otel/sdk/log=go.opentelemetry.io/otel/sdk/log@v1.47.0 \
      --replace go.opentelemetry.io/otel/log=go.opentelemetry.io/otel/log@v1.47.0
RUN go version -m /out/caddy > /out/modules.txt  && ! grep -q 'go-jose/go-jose/v3' /out/modules.txt  && grep -Eq 'go-jose/go-jose/v4[[:space:]]+v4\.1\.([6-9]|[1-9][0-9])' /out/modules.txt

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
# Parches de la distribución para paquetes de la imagen base (el binario de Caddy es estático y no los enlaza).
RUN apk upgrade --no-cache
COPY --from=build /out/caddy /usr/bin/caddy
COPY --from=build /out/modules.txt /usr/share/caddy-modules.txt
# Sin privilegios por defecto (Compose también lo fija). Puertos 8080/8443 > 1024: no necesita capacidades.
USER 1000:1000
