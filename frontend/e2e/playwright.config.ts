import { defineConfig, devices } from "@playwright/test";

// Las pruebas corren dentro del espacio de red de Caddy: `localhost:8443` ES el proxy de VOGEL CASINO.
// El certificado es la CA interna de desarrollo (no confiable por diseño): solo aquí se ignora el error.
export default defineConfig({
  testDir: "./tests",
  outputDir: "/results/artefactos",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["json", { outputFile: "/results/resultado.json" }]],
  use: {
    baseURL: "https://localhost:8443",
    ignoreHTTPSErrors: true,
    locale: "es-MX",
    reducedMotion: "reduce", // capturas deterministas (sin animaciones a medio camino)
    trace: "off",
    screenshot: "off",
    launchOptions: { args: ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] }, // contenedor aislado (WebGL por software para los dados 3D)
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
