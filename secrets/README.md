# secrets/

Esta carpeta guarda los secretos de desarrollo local (contraseñas de PostgreSQL y Redis).

- **Nada de esta carpeta entra a Git**, salvo este README (ver `.gitignore`).
- Se generan con `ops/scripts/new-dev-secrets.ps1`, que **no sobrescribe** archivos existentes.
- Docker Compose los monta como `/run/secrets/<nombre>` dentro de los contenedores; no se pasan como variables de entorno.
- Si sospechas que se filtraron, rota todos los secretos y recrea los volúmenes de datos de desarrollo.
