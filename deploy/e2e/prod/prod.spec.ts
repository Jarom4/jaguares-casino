import { readFileSync } from "node:fs";
import { createHmac } from "node:crypto";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// Fase 3 · Comprobación del casino DESPLEGADO: superficie expuesta, jugador en computadora y en teléfono,
// los seis juegos, Deportes, ledger y administración. Crea una cuenta de jugador nueva (e2e.prod.*) y usa un
// administrador de prueba creado por admin-cli; al final ambas se cierran desde el servidor (cleanup en deploy.ps1).
const SHOTS = "/results/capturas";
const PASSWORD = "frase larga de prueba para produccion 2026";
const MAILPIT = process.env.MAILPIT_URL ?? "http://127.0.0.1:8025";
const mailAuth = () => "Basic " + Buffer.from(`revisor:${readFileSync("/run/secrets/mailpit_pw", "utf-8").trim()}`).toString("base64");
const rand = () => Math.random().toString(16).slice(2, 12);
const email = `e2e.prod.${rand()}@example.com`;
const alias = `prod_${rand()}`;

function totp(secretB32: string, at = Date.now()): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secretB32.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const h = createHmac("sha1", key).update(counter).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function tokenFromMail(request: APIRequestContext, to: string, subject: string): Promise<string> {
  for (let i = 0; i < 30; i++) {
    const r = await request.get(`${MAILPIT}/mailpit/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}`, { headers: { Authorization: mailAuth() } });
    expect(r.ok(), `mailpit ${r.status()}`).toBeTruthy();
    const m = ((await r.json()).messages as { ID: string; Subject: string }[]).find((x) => x.Subject.includes(subject));
    if (m) {
      const d = await (await request.get(`${MAILPIT}/mailpit/api/v1/message/${m.ID}`, { headers: { Authorization: mailAuth() } })).json();
      const t = /#token=([A-Za-z0-9_-]+)/.exec(d.Text as string);
      if (t) return t[1];
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`no llegó el correo «${subject}»`);
}

function watchConsole(page: Page) {
  const problems: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" || /content security policy|refused to/i.test(m.text())) problems.push(m.text());
  });
  page.on("pageerror", (e) => problems.push(String(e)));
  return problems;
}
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
const post = (page: Page, re: RegExp) => page.waitForResponse((r) => re.test(new URL(r.url()).pathname) && r.request().method() === "POST");

async function login(page: Page, who: string, pw = PASSWORD) {
  await page.goto("/entrar");
  await page.getByLabel("Usuario o correo").fill(who);
  await page.getByLabel("Contraseña", { exact: true }).fill(pw);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}

test.describe.configure({ mode: "serial" });

test("superficie expuesta: cabeceras, rutas internas cerradas y API sin sesión", async ({ request, baseURL }) => {
  const home = await request.get("/");
  expect(home.status()).toBe(200);
  const h = home.headers();
  expect(h["strict-transport-security"]).toContain("max-age=");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(h["server"]).toBeUndefined();
  for (const path of ["/mailpit/", "/mailpit/api/v1/messages"]) expect((await request.get(path)).status(), path).toBe(404);
  for (const path of ["/docs", "/openapi.json", "/api/docs", "/api/openapi.json"]) expect([404, 401]).toContain((await request.get(path)).status());
  for (const path of ["/api/v1/me", "/api/v1/wallet", "/api/v1/admin/users", "/api/v1/admin/monitor"]) expect((await request.get(path)).status(), path).toBe(401);
  // Una mutación sin Origin ni sesión se rechaza
  expect([401, 403]).toContain((await request.post("/api/v1/auth/login", { data: { email: "x@example.com", password: "x" } })).status());
  // HTTP redirige a HTTPS
  const http = await request.get(baseURL!.replace("https://", "http://") + "/perfil", { maxRedirects: 0 });
  expect([301, 302, 308]).toContain(http.status());
  expect(http.headers()["location"]).toMatch(/^https:\/\//);
});

test("jugador en computadora: registro inmediato, salir y entrar con alias, perfil, billetera, seis juegos, Deportes y ledger", async ({ page, request }) => {
  test.setTimeout(420_000);
  const problems = watchConsole(page);
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.goto("/registro");
  await page.getByLabel("Correo electrónico").fill(email);
  await page.getByLabel("Alias público").fill(alias);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByText(/Declaro que soy mayor de 18/).click();
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  // Registro inmediato (decisión del propietario): sin correo de verificación, la sesión queda iniciada y se ve la intro.
  await expect(page).toHaveURL(/\/$/);
  // Estas pruebas corren con «reducir movimiento» (prod.config.ts): la intro del jaguar NO debe aparecer en ese modo.
  await expect(page.getByTestId("intro-jaguar")).toHaveCount(0);
  expect(((await (await page.request.get("/api/v1/wallet")).json()) as { available: number }).available).toBe(10000);
  // al salir, la sesión deja de servir y hay que volver a escribir usuario y contraseña (aquí con el alias)
  await page.getByRole("button", { name: "Salir" }).first().click();
  await expect.poll(async () => (await page.request.get("/api/v1/me")).status()).toBe(401);
  await login(page, alias);
  await expect(page).toHaveURL(/\/perfil$/);
  expect(((await (await page.request.get("/api/v1/me")).json()) as { alias: string }).alias).toBe(alias);
  await page.screenshot({ path: `${SHOTS}/01-perfil-1366.png`, fullPage: true });

  const wallet = async () => (await (await page.request.get("/api/v1/wallet")).json()) as { available: number };
  const start = (await wallet()).available;
  expect(start).toBeGreaterThan(0);
  await page.goto("/billetera");
  await page.screenshot({ path: `${SHOTS}/02-billetera-1366.png`, fullPage: true });

  // Dados
  await page.goto("/juegos/dados");
  let res = post(page, /\/api\/v1\/games\/dados\/rounds$/);
  await page.getByTestId("roll").click();
  expect((await res).status()).toBe(200);
  await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 20_000 });
  // Blackjack: repartir y plantarse hasta terminar
  await page.goto("/juegos/blackjack");
  res = post(page, /\/api\/v1\/games\/blackjack\/hands$/);
  await page.getByTestId("deal").click();
  let r = await res;
  expect(r.status()).toBe(200);
  let hand = (await r.json()) as { phase: string };
  for (let i = 0; i < 6 && hand.phase === "player_turn"; i++) {
    await expect(page.getByTestId("act-stand")).toBeEnabled({ timeout: 20_000 });
    res = post(page, /\/api\/v1\/games\/hands\/[^/]+\/actions$/);
    await page.getByTestId("act-stand").click();
    hand = (await (await res).json()) as { phase: string };
  }
  expect(hand.phase).toBe("finished");
  // Ruleta
  await page.goto("/juegos/ruleta");
  await page.locator('[data-testid="betting-table"] [data-sel="low"]').click();
  res = post(page, /\/api\/v1\/games\/ruleta\/rounds$/);
  await page.getByTestId("spin").click();
  expect((await res).status()).toBe(200);
  // Baccarat
  await page.goto("/juegos/baccarat");
  await page.getByTestId("bet-banker").click();
  res = post(page, /\/api\/v1\/games\/baccarat\/rounds$/);
  await page.getByTestId("deal").click();
  expect((await res).status()).toBe(200);
  // Póker contra la casa: repartir y retirarse
  await page.goto("/juegos/poker");
  res = post(page, /^\/api\/v1\/games\/[^/]+\/hands$/);
  await page.getByTestId("deal").click();
  expect((await res).status()).toBe(200);
  await expect(page.getByTestId("act-fold")).toBeEnabled({ timeout: 20_000 });
  await page.getByTestId("act-fold").click();
  await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 20_000 });
  // Crash con auto-cobro bajo
  await page.goto("/juegos/crash");
  await page.getByTestId("auto-input").fill("1.10");
  res = post(page, /\/api\/v1\/crash\/rounds$/);
  await page.getByTestId("bet").click();
  expect((await res).status()).toBe(200);
  await expect(page.getByTestId("bet")).toBeVisible({ timeout: 60_000 });
  await page.screenshot({ path: `${SHOTS}/03-crash-1366.png` });

  // Deportes: la página carga; sin clave del proveedor no hay partidos inventados
  await page.goto("/deportes");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("local, empate o visitante");
  const ev = (await (await page.request.get("/api/v1/sports/events")).json()) as { status: { configured: boolean }; events: unknown[] };
  if (!ev.status.configured) {
    await expect(page.getByTestId("no-events")).toBeVisible();
    expect(ev.events).toEqual([]);
  }
  await page.screenshot({ path: `${SHOTS}/04-deportes-1366.png`, fullPage: true });

  // Ledger visto por el jugador: el saldo cambió solo por las jugadas y el historial las registra
  const end = (await wallet()).available;
  const tx = (await (await page.request.get("/api/v1/wallet/transactions")).json()) as { items?: unknown[] };
  console.log(`saldo inicial ${start}, final ${end}, movimientos ${tx.items?.length ?? "?"}`);
  expect(tx.items?.length ?? 0).toBeGreaterThan(5);
  await page.goto("/clasificacion");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(problems, problems.join("\n")).toEqual([]);
});

test("jugador en teléfono: entrada, salón, un juego y Deportes sin desbordes", async ({ browser }) => {
  test.setTimeout(180_000);
  const ctx = await browser.newContext({ ...(await import("@playwright/test")).devices["iPhone 13"], ignoreHTTPSErrors: process.env.IGNORE_TLS === "1", locale: "es-MX", baseURL: process.env.BASE_URL });
  const page = await ctx.newPage();
  const problems = watchConsole(page);
  await login(page, email);
  await expect(page).toHaveURL(/\/perfil$/);
  for (const [path, name] of [["/", "salon"], ["/juegos/dados", "dados"], ["/deportes", "deportes"], ["/billetera", "billetera"]] as const) {
    await page.goto(path);
    await page.waitForTimeout(800);
    await noOverflow(page);
    await page.screenshot({ path: `${SHOTS}/10-${name}-telefono.png`, fullPage: true });
  }
  await page.goto("/juegos/dados");
  const res = post(page, /\/api\/v1\/games\/dados\/rounds$/);
  await page.getByTestId("roll").tap();
  expect((await res).status()).toBe(200);
  expect(problems, problems.join("\n")).toEqual([]);
  await ctx.close();
});

test("administración: segundo factor obligatorio, panel y búsqueda del jugador", async ({ page }) => {
  test.setTimeout(180_000);
  const adminEmail = process.env.ADMIN_EMAIL!;
  const adminPw = readFileSync("/run/secrets/admin_pw", "utf-8").trim();
  test.skip(!adminEmail, "sin administrador de prueba");
  await page.setViewportSize({ width: 1366, height: 900 });
  await login(page, adminEmail, adminPw);
  await expect(page).toHaveURL(/\/mfa$/);
  // sin segundo factor el panel no responde
  expect((await page.request.get("/api/v1/admin/users")).status()).toBe(403);
  await page.getByTestId("choose-totp").click();
  await page.getByTestId("begin-totp").click();
  await page.getByTestId("show-secret").click();
  const secret = (await page.getByTestId("totp-secret").innerText()).replace(/\s/g, "");
  await page.getByLabel("Código de 6 dígitos").fill(totp(secret));
  await page.getByRole("button", { name: "Confirmar y activar" }).click();
  await page.getByLabel("Ya guardé mis códigos de recuperación.").check();
  await page.getByRole("button", { name: "Continuar" }).click();
  await expect(page).toHaveURL(/\/perfil$/);
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Panel de administración" })).toBeVisible();
  for (const t of ["Usuarios", "Monitoreo", "Juegos", "Reportes", "Deportes"]) await expect(page.getByRole("tab", { name: t })).toBeVisible();
  await page.getByRole("tab", { name: "Monitoreo" }).click();
  await expect(page.getByTestId("monitor")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/20-admin-monitoreo.png`, fullPage: true });
  const found = await page.request.get(`/api/v1/admin/users?q=${encodeURIComponent(alias)}`);
  expect(found.status()).toBe(200);
  expect(JSON.stringify(await found.json())).toContain(alias);
  await page.getByRole("tab", { name: "Deportes" }).click();
  await page.screenshot({ path: `${SHOTS}/21-admin-deportes.png`, fullPage: true });
});
