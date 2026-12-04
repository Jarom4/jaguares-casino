import { defineConfig, devices } from "@playwright/test";

// Pruebas del casino DESPLEGADO (Fase 3). Se montan en la imagen de pruebas E2E (vogel-casino/e2e) y apuntan a
// BASE_URL. Solo el ensayo local (CA interna de Caddy) pone IGNORE_TLS=1: en Internet el certificado debe ser válido.
const base = process.env.BASE_URL ?? "https://localhost";
export default defineConfig({
  testDir: "./prod",
  outputDir: "/results/artefactos",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["json", { outputFile: "/results/resultado.json" }]],
  use: {
    baseURL: base,
    ignoreHTTPSErrors: process.env.IGNORE_TLS === "1",
    locale: "es-MX",
    reducedMotion: "reduce",
    trace: "off",
    screenshot: "off",
    launchOptions: { args: ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
