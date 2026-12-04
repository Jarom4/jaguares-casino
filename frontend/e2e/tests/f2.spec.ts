import { expect, test, type Page } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 64; // 0..63 los usan H4..H10b

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);

test.describe("Fase 2 · salón, deportes y permisos", () => {
  test("el lobby ofrece los seis juegos y Deportes, en escritorio y en teléfono", async ({ page }) => {
    const problems = watchConsole(page);
    await player(page, 0);
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: width > 800 ? 800 : 812 });
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Siete maneras de jugar" })).toBeVisible();
      for (const name of ["Jugar Blackjack", "Jugar Ruleta", "Jugar Baccarat", "Jugar Póker", "Jugar Dados", "Jugar Crash", "Ver partidos"])
        await expect(page.getByRole("link", { name })).toBeVisible();
      await noOverflow(page);
      await page.screenshot({ path: `${SHOTS}/f2-lobby-${width}.png`, fullPage: true });
    }
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("Deportes no inventa partidos: sin proveedor configurado lo dice y no ofrece cuotas", async ({ page }) => {
    const problems = watchConsole(page);
    await player(page, 1);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("navigation", { name: "Principal", exact: true }).getByRole("link", { name: "Deportes" }).click();
    await expect(page).toHaveURL(/\/deportes$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("local, empate o visitante");
    const events = await page.request.get("/api/v1/sports/events");
    expect(events.status()).toBe(200);
    const body = (await events.json()) as { status: { configured: boolean }; events: unknown[] };
    if (!body.status.configured) {
      await expect(page.getByText("Esperando al proveedor de datos")).toBeVisible();
      await expect(page.getByTestId("no-events")).toBeVisible();
      expect(body.events).toEqual([]);
    }
    await expect(page.getByTestId("slip")).toContainText("Elige una cuota");
    await expect(page.getByText("The Odds API").first()).toBeVisible();
    await noOverflow(page);
    await page.screenshot({ path: `${SHOTS}/f2-deportes-1280.png`, fullPage: true });
    await page.setViewportSize({ width: 375, height: 812 });
    await noOverflow(page);
    await page.screenshot({ path: `${SHOTS}/f2-deportes-375.png`, fullPage: true });
    // Un boleto inventado (partido inexistente) lo rechaza el servidor
    const me = await (await page.request.get("/api/v1/me")).json();
    const bad = await page.request.post("/api/v1/sports/tickets", {
      headers: { "X-CSRF-Token": me.csrf_token, Origin: new URL(page.url()).origin, "Idempotency-Key": `f2-${Date.now()}-abcdef` },
      data: { event_id: "inventado0000000", selection: "home", odds_id: "00000000-0000-4000-8000-000000000000", odds_x100: 200, stake: 100 },
    });
    expect([404, 409, 422]).toContain(bad.status());
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("un jugador no entra al panel ni a sus servicios", async ({ page }) => {
    await player(page, 2);
    await page.goto("/admin");
    await expect(page).toHaveURL(/\/perfil$/);
    for (const path of ["/api/v1/admin/monitor", "/api/v1/admin/reports", "/api/v1/admin/games", "/api/v1/admin/sports"])
      expect((await page.request.get(path)).status(), path).toBe(403);
  });
});
