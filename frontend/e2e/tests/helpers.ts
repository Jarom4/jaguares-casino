import { createHmac, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const PASSWORD = "mi gato come pescado los jueves por la tarde";
export const NEW_PASSWORD = "otra frase larga y muy distinta 2026!";

export const rand = () => randomBytes(5).toString("hex");

const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function base32Decode(input: string): Buffer {
  const clean = input.replace(/[\s=]/g, "").toUpperCase();
  let bits = "";
  for (const ch of clean) bits += B32.indexOf(ch).toString(2).padStart(5, "0");
  const bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}

/** TOTP RFC 6238 (SHA-1, 6 dígitos, 30 s). `stepOffset` permite pedir el código de un paso futuro. */
export function totp(secret: string, stepOffset = 0): string {
  const counter = Math.floor(Date.now() / 1000 / 30) + stepOffset;
  const buf = Buffer.alloc(8);
  buf.writeBigUInt64BE(BigInt(counter));
  const h = createHmac("sha1", base32Decode(secret)).update(buf).digest();
  const o = h[h.length - 1] & 0x0f;
  const n = ((h[o] & 0x7f) << 24) | (h[o + 1] << 16) | (h[o + 2] << 8) | h[o + 3];
  return String(n % 1_000_000).padStart(6, "0");
}

function mailpitAuth(): string {
  const pw = readFileSync("/run/secrets/mailpit_pw", "utf-8").trim();
  return "Basic " + Buffer.from(`dev:${pw}`).toString("base64");
}

/** Lee de Mailpit (por Caddy, con su autenticación) el token del último correo con ese asunto. */
export async function tokenFromMail(request: APIRequestContext, email: string, subjectPart: string): Promise<string> {
  const headers = { Authorization: mailpitAuth() };
  for (let i = 0; i < 20; i++) {
    const search = await request.get(`/mailpit/api/v1/search?query=${encodeURIComponent(`to:"${email}"`)}`, { headers });
    expect(search.ok()).toBeTruthy();
    const msgs = (await search.json()).messages as { ID: string; Subject: string }[];
    const m = msgs.find((x) => x.Subject.includes(subjectPart));
    if (m) {
      const detail = await (await request.get(`/mailpit/api/v1/message/${m.ID}`, { headers })).json();
      const found = /#token=([A-Za-z0-9_-]+)/.exec(detail.Text as string);
      if (found) return found[1];
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`No llegó el correo "${subjectPart}" a ${email}`);
}

/** Alerta de la aplicación (excluye el anunciador de rutas de Next, que también tiene role="alert"). */
export const alerta = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');

/** Recoge violaciones de CSP y errores de la consola del navegador. */
export function watchConsole(page: Page) {
  const problems: string[] = [];
  page.on("console", (m) => {
    const t = m.text();
    if (/content security policy|refused to (execute|load|apply)/i.test(t)) problems.push(t);
  });
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  return problems;
}

export async function registerAndVerify(
  page: Page,
  request: APIRequestContext,
  email: string,
  alias: string,
  password = PASSWORD,
) {
  await page.goto("/registro");
  await page.getByLabel("Correo electrónico").fill(email);
  await page.getByLabel("Alias público").fill(alias);
  await page.getByLabel("Contraseña", { exact: true }).fill(password);
  await page.getByLabel(/Declaro que soy mayor de 18/).check();
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await expect(page.getByText("Revisa tu correo")).toBeVisible();
  const token = await tokenFromMail(request, email, "Verifica");
  await page.goto(`/verificar-correo#token=${token}`);
  await expect(page.getByText("Correo verificado")).toBeVisible();
}

export async function login(page: Page, email: string, password = PASSWORD) {
  await page.goto("/entrar");
  await page.getByLabel("Correo electrónico").fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}
