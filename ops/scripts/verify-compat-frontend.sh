#!/bin/sh
# H0-8 / D-17 (frontend): comprueba que el conjunto COMPLETO previsto de paquetes npm (H1-H11) se resuelve
# sin conflictos de dependencias entre pares (peer deps). Solo resuelve; no instala ni compila.
# Uso: docker run --rm -v "${PWD}/ops/scripts:/s:ro" <imagen node fijada> sh /s/verify-compat-frontend.sh
set -eu
mkdir -p /tmp/compat && cd /tmp/compat
cat > package.json <<'EOF'
{
  "name": "compat-test", "version": "0.0.0", "private": true,
  "dependencies": {
    "next": "16.4.6", "react": "19.3.1", "react-dom": "19.3.1",
    "zod": "4.6.7", "@tanstack/react-query": "5.108.4"
  },
  "devDependencies": {
    "typescript": "7.0.2", "@types/node": "24.19.2", "@types/react": "19.3.0", "@types/react-dom": "19.3.0",
    "tailwindcss": "4.3.5", "@tailwindcss/postcss": "4.3.5", "postcss": "8.5.33",
    "@playwright/test": "1.65.1", "vitest": "5.1.1", "eslint": "10.15.0"
  }
}
EOF
node --version
npm install --package-lock-only --ignore-scripts --no-audit --no-fund
echo "RESOLUCION OK: conjunto completo sin conflictos"
npm ls --package-lock-only --depth=0 2>&1 | head -30
