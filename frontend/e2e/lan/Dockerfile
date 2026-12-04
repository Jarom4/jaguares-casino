# Cliente de PRUEBA que hace de teléfono en la red local: el mismo Chromium de las pruebas E2E, con certutil para
# instalar la CA local DE VERDAD (no se ignora ningún error de certificado).
FROM vogel-casino/e2e:h1
USER root
COPY lan.config.ts ./
COPY lan-tests ./lan-tests
RUN apt-get update && apt-get install -y --no-install-recommends libnss3-tools && rm -rf /var/lib/apt/lists/*
USER pwuser
CMD ["sh", "-c", "mkdir -p $HOME/.pki/nssdb && certutil -d sql:$HOME/.pki/nssdb -N --empty-password && certutil -d sql:$HOME/.pki/nssdb -A -n vogel-lan -t C,, -i /ca.crt && npx playwright test --config=lan.config.ts"]
