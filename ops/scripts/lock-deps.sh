#!/bin/sh
# Se ejecuta DENTRO de un contenedor python:3.14 (Alpine, la misma base que usa el backend), para que el
# bloqueo corresponda a la plataforma real. Genera requirements*.txt con hashes a partir de los .in.
# Uso (desde la raíz del repo, PowerShell):
#   docker run --rm -v "${PWD}:/repo" -w /repo/backend <imagen python alpine fijada> sh /repo/ops/scripts/lock-deps.sh
set -eu
pip install -q pip-tools
pip --version
pip-compile --version
for f in requirements requirements-dev requirements-compat; do
  echo "=== compilando $f"
  pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-header \
    --annotation-style=line --output-file "$f.txt" "$f.in"
  echo "ok $f"
done
