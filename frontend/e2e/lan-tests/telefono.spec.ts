import { expect, test } from "@playwright/test";

const BASE = process.env.LAN_BASE ?? "";
const PLAYER = (JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[])[0];

test("teléfono en la red local: HTTPS validado, sesión segura, los tres juegos y cierre de sesión", async ({ page, context }) => {
  expect(BASE).toMatch(/^https:\/\/(192\.168|10|172)\./);
  const violations: string[] = [];
  page.on("console", (m) => {
    if (/content security policy|refused to (execute|load|apply)/i.test(m.text())) violations.push(m.text());
  });
  page.on("pageerror", (e) => violations.push(e.message));

  // 1) HTTPS válido con la CA instalada: si el certificado no fuera de confianza, goto fallaría.
  const first = await page.goto("/entrar");
  expect(first!.status()).toBe(200);
  const security = await first!.securityDetails();
  expect(security?.protocol).toBe("TLS 1.3");
  expect(await page.evaluate(() => window.isSecureContext)).toBe(true);
  expect((await first!.allHeaders())["content-security-policy"]).toContain("'nonce-");

  // 2) Inicio de sesión y cookie __Host- segura
  await page.getByLabel("Correo electrónico").fill(PLAYER.email);
  await page.locator('input[type="password"]').fill(PLAYER.password);
  await page.getByRole("button", { name: "Entrar" }).tap();
  await expect(page).toHaveURL(/\/perfil$/);
  const cookie = (await context.cookies()).find((c) => c.name === "__Host-vc_session");
  expect(cookie).toBeTruthy();
  expect([cookie!.secure, cookie!.httpOnly, cookie!.sameSite, cookie!.path]).toEqual([true, true, "Lax", "/"]);

  // 3) CSRF por la red local
  const codes = await page.evaluate(async () => {
    const csrf = ((await (await fetch("/api/v1/me")).json()) as { csrf_token: string }).csrf_token;
    const post = async (token: string) =>
      (await fetch("/api/v1/games/fairness/commit", { method: "POST", headers: token ? { "X-CSRF-Token": token } : {} })).status;
    return { sin: await post(""), falso: await post("x".repeat(43)), bueno: await post(csrf), admin: (await fetch("/api/v1/admin/users")).status };
  });
  expect(codes).toEqual({ sin: 403, falso: 403, bueno: 200, admin: 404 });

  // 4) Los tres juegos
  const noOverflow = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  await page.goto("/juegos/ruleta");
  await page.locator('[data-testid="betting-table"] [data-sel="red"]').tap();
  await page.getByTestId("spin").tap();
  await expect(page.getByTestId("result-banner")).toBeVisible();
  await noOverflow();
  await page.screenshot({ path: "/results/capturas/lan-ruleta.png" });

  await page.goto("/juegos/dados");
  await page.getByTestId("roll").tap();
  await expect(page.getByTestId("result-banner")).toBeVisible();
  await noOverflow();
  await page.screenshot({ path: "/results/capturas/lan-dados.png" });

  await page.goto("/juegos/blackjack");
  await page.getByTestId("deal").tap();
  await expect(page.getByTestId("status")).not.toHaveAttribute("data-phase", "idle");
  for (let i = 0; i < 12; i++) {
    if ((await page.getByTestId("status").getAttribute("data-phase")) !== "player_turn") break;
    if (await page.getByTestId("act-stand").isEnabled()) await page.getByTestId("act-stand").tap();
    await page.waitForTimeout(400);
  }
  await expect(page.getByTestId("result-banner")).toBeVisible();
  await noOverflow();
  await page.screenshot({ path: "/results/capturas/lan-blackjack.png" });

  // 5) Cierre de sesión desde el menú táctil
  await page.getByRole("button", { name: "Abrir menú" }).tap();
  await page.getByRole("button", { name: "Salir" }).first().tap();
  await expect.poll(async () => (await context.cookies()).some((c) => c.name === "__Host-vc_session")).toBe(false);
  await page.goto("/juegos/ruleta");
  await expect(page).toHaveURL(/\/entrar/);
  expect(violations, violations.join("\n")).toEqual([]);
});
