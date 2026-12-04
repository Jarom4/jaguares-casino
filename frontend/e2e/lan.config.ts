import { defineConfig, devices } from "@playwright/test";

// Pruebas del acceso por RED LOCAL: certificado VALIDADO (sin ignoreHTTPSErrors) y navegador con perfil de teléfono.
export default defineConfig({
  testDir: "./lan-tests",
  outputDir: "/results/artefactos",
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    ...devices["Pixel 7"],
    baseURL: process.env.LAN_BASE,
    ignoreHTTPSErrors: false,
    locale: "es-MX",
    launchOptions: { args: ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
});
