#!/bin/bash
# VOGEL CASINO · Fase 3 · Secretos de PRODUCCIÓN, generados en el propio servidor (nunca se copian los de desarrollo
# ni salen del servidor). No sobrescribe los que ya existen. Nunca imprime valores.
# Permisos: carpeta root 0700; archivos 0444 (los contenedores corren con usuarios sin privilegios y leen el archivo
# montado; nadie más en el servidor puede entrar a la carpeta).
set -euo pipefail
cd /opt/vogel-casino
install -d -m 0700 -o root -g root secrets secrets/admin-keys
umask 0222

rand() { openssl rand -hex 32; }
for n in postgres_superuser_password vc_migrator_password vc_app_password vc_readonly_password \
         vc_maintenance_password vc_treasurer_password vc_sports_password redis_password \
         app_secret_key app_encryption_key; do
  f="secrets/$n.txt"
  if [ -s "$f" ]; then echo "se conserva: $n"; continue; fi
  rand | tr -d '\n' > "$f"; echo "creado: $n"
done

# Claves de terceros: las pone el propietario. Vacías = Deportes en espera / correo por Mailpit interno.
for n in odds_api_key smtp_password; do
  [ -e "secrets/$n.txt" ] || { : > "secrets/$n.txt"; echo "vacío (lo completa el propietario): $n"; }
done

# Interfaz de Mailpit (solo por túnel SSH): usuario `revisor` y contraseña aleatoria guardada solo para root.
if [ ! -s secrets/mailpit_ui_auth.txt ]; then
  pw="$(openssl rand -hex 16)"
  ( umask 0277; printf '%s' "$pw" > secrets/mailpit_ui_password.txt )
  # Se pasa al contenedor por variable de entorno (no queda en el historial ni en los registros de Docker).
  hash="$(PW="$pw" docker run --rm -e PW vogel-casino/caddy:prod sh -c 'caddy hash-password --plaintext "$PW"' | tail -n1)"
  printf 'revisor:%s\n' "$hash" > secrets/mailpit_ui_auth.txt
  unset pw hash
  echo "creado: mailpit_ui_auth (usuario revisor)"
fi
chmod 0444 secrets/*.txt
chmod 0400 secrets/mailpit_ui_password.txt
echo "LISTO: secretos de producción en /opt/vogel-casino/secrets (valores no mostrados)."
