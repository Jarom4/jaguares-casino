# Ejecutor de pruebas E2E. Imagen oficial de Microsoft con los navegadores de la versión exacta de Playwright.
# Solo se usa para pruebas locales contra https://localhost:8443 (se comparte la red de Caddy al ejecutarla).
FROM mcr.microsoft.com/playwright:v1.65.1-noble@sha256:1507cbfc550a63a6b7396791ca4f00df17beb56342d2447b3f106c306f525579
WORKDIR /e2e
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY playwright.config.ts tsconfig.json ./
COPY tests ./tests
RUN mkdir -p /results && chown -R pwuser:pwuser /e2e /results
USER pwuser
CMD ["npx", "playwright", "test"]
