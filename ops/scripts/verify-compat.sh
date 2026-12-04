#!/bin/sh
# Criterio H0-8 / D-17: instala el conjunto COMPLETO previsto (requirements-compat.txt) con hashes
# obligatorios, comprueba que no haya conflictos y que todo se importe en Python 3.14 / Linux.
# Uso: docker run --rm -v "${PWD}:/repo" -w /repo/backend <imagen python fijada> sh /repo/ops/scripts/verify-compat.sh
set -eu
python --version
python -m venv /tmp/compat
/tmp/compat/bin/pip install -q --disable-pip-version-check --require-hashes --no-deps -r requirements-compat.txt
echo "=== pip check"
/tmp/compat/bin/pip check
echo "=== imports"
/tmp/compat/bin/python - <<'PY'
import importlib, importlib.metadata as md
mods = {
    "fastapi": "fastapi", "uvicorn": "uvicorn", "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings", "sqlalchemy": "SQLAlchemy", "asyncpg": "asyncpg",
    "alembic": "alembic", "redis": "redis", "argon2": "argon2-cffi", "pyotp": "pyotp",
    "webauthn": "webauthn", "structlog": "structlog", "orjson": "orjson",
    "prometheus_client": "prometheus-client", "pytest": "pytest", "hypothesis": "hypothesis",
    "schemathesis": "schemathesis", "httpx": "httpx", "mypy": "mypy", "bandit": "bandit",
    "importlinter": "import-linter", "pip_audit": "pip-audit",
}
bad = []
for m, dist in mods.items():
    try:
        importlib.import_module(m)
        print(f"OK  {dist}=={md.version(dist)}")
    except Exception as e:  # noqa: BLE001
        bad.append(m)
        print(f"FALLO {dist}: {type(e).__name__}: {e}")
raise SystemExit(1 if bad else 0)
PY
echo "=== ruff"
/tmp/compat/bin/ruff --version
