# syntax=docker/dockerfile:1
# Imagen base (Alpine/musl) fijada por versión y digest. Dependencias instaladas SOLO con hashes verificados.
# Se eligió Alpine porque la variante Debian trixie arrastra ~53 hallazgos HIGH de paquetes del sistema
# sin corrección disponible (ver docs/11). La compatibilidad de TODO el conjunto de librerías con musl
# se comprobó con ops/scripts/verify-compat.sh (docs/evidencia/h0/compat-python-alpine.txt).
ARG PY_IMAGE=python:3.14.10-alpine@sha256:5862d971d1f0ae26b258cefa4e893556b1d3aba81bd2ff30888704ad378bab67

FROM ${PY_IMAGE} AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt requirements-dev.txt ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --require-hashes --no-deps -r requirements.txt

# Imagen de verificación (ruff, mypy, pytest, import-linter, bandit, pip-audit). No se despliega.
FROM builder AS dev
RUN /opt/venv/bin/pip install --require-hashes --no-deps -r requirements-dev.txt
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY . .
CMD ["pytest", "-q"]

# Imagen de ejecución: parches del sistema, sin pip/setuptools, usuario sin privilegios y sin shell de login.
FROM ${PY_IMAGE} AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apk upgrade --no-cache \
 && addgroup -S -g 10001 app \
 && adduser -S -u 10001 -G app -H -s /sbin/nologin app \
 && python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1 || true
COPY --from=builder /opt/venv /opt/venv
# pip/setuptools no hacen falta en ejecución y traían librerías vendorizadas vulnerables
# (urllib3, msgpack, setuptools): se eliminan del sistema y del entorno virtual.
RUN rm -rf /opt/venv/lib/python3.14/site-packages/pip* /opt/venv/bin/pip* \
           /usr/local/lib/python3.14/site-packages/pip* /usr/local/lib/python3.14/site-packages/setuptools* \
           /usr/local/bin/pip*
WORKDIR /srv
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--ws", "none"]
