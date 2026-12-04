import { expect, test, type Page } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 16; // 0..7 Dados, 8..15 Blackjack

type Spin = { id: string; bet: number; payout: number; net: number; result: { number: number; color: string; wins: Record<string, number> }; replayed: boolean };

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}

async function open(page: Page, game: "ruleta" | "dados" | "blackjack") {
  await page.goto(`/juegos/${game}`);
  await expect(page.getByTestId("balance")).toBeVisible();
}

const balance = async (page: Page) => Number(digits(await page.getByTestId("balance").innerText()));
const cell = (page: Page, key: string) => page.locator(`[data-testid="betting-table"] [data-sel="${key}"]`);
const isSpin = (url: string, method: string) => url.endsWith("/api/v1/games/ruleta/rounds") && method === "POST";

async function spin(page: Page): Promise<Spin> {
  const waiting = page.waitForResponse((r) => isSpin(r.url(), r.request().method()));
  await page.getByTestId("spin").click();
  const res = await waiting;
  expect(res.status()).toBe(200);
  return (await res.json()) as Spin;
}

const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);

test.describe("H6 · Ruleta", () => {
  test("partida completa: mesa, varias apuestas, giro, resultado, saldo, historial y verificación", async ({ page }) => {
    const errors = watchConsole(page);
    await player(page, 0);
    await open(page, "ruleta");
    const keys = await page.locator('[data-testid="betting-table"] [data-sel]').evaluateAll((els) => els.map((e) => e.getAttribute("data-sel")));
    expect(keys).toHaveLength(157);
    expect(new Set(keys).size).toBe(157);
    await expect(page.getByTestId("spin")).toBeDisabled();
    await page.screenshot({ path: `${SHOTS}/rl-01-mesa.png`, fullPage: true });
    const before = await balance(page);

    await cell(page, "straight:17").click();
    await page.getByTestId("chip-500").click();
    await cell(page, "red").click();
    await page.getByTestId("chip-100").click();
    await cell(page, "split:17-20").click();
    await cell(page, "corner:25-26-28-29").click();
    await cell(page, "street:0-1-2").click();
    await cell(page, "line:31-32-33-34-35-36").click();
    await cell(page, "dozen2").click();
    await cell(page, "column3").click();
    await expect.poll(async () => digits(await page.getByTestId("total-bet").innerText())).toBe("1200");
    await page.screenshot({ path: `${SHOTS}/rl-02-apuestas.png`, fullPage: true });

    const r = await spin(page);
    expect(r.bet).toBe(1200);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await expect(page.getByTestId("winning-number")).toHaveText(String(r.result.number));
    await expect(page.getByTestId("wheel")).toHaveAttribute("data-ball", String(r.result.number));
    await expect.poll(() => balance(page)).toBe(before + r.net);
    await expect(page.getByTestId("history-row")).toHaveCount(1);
    await expect.poll(async () => digits(await page.getByTestId("stat-played").innerText())).toBe("1");
    await page.screenshot({ path: `${SHOTS}/rl-03-resultado.png`, fullPage: true });

    await page.getByTestId("reveal-seed").click();
    await expect(page.getByTestId("seed-revealed")).toBeVisible();
    await expect(page.getByTestId("history-row").first()).toContainText("Verificable");
    await page.getByRole("button", { name: "prueba" }).first().click();
    await expect(page.getByTestId("proof-box")).toContainText("rng_trace");
    await page.getByTestId("open-rules").click();
    await expect(page.getByTestId("rules-table")).toContainText("35:1");
    await page.screenshot({ path: `${SHOTS}/rl-04-reglas.png` });
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("retirar, deshacer, límites por selección, saldo y repetir apuesta", async ({ page }) => {
    await player(page, 1);
    await open(page, "ruleta");
    const total = async () => Number(digits(await page.getByTestId("total-bet").innerText()));
    await cell(page, "black").click();
    await cell(page, "black").click();
    expect(await total()).toBe(200);
    await page.getByTestId("undo").click();
    await expect.poll(total).toBe(100);
    await page.getByTestId("mode-remove").click();
    await cell(page, "black").click();
    await expect.poll(total).toBe(0);
    await page.getByTestId("mode-remove").click();
    await page.getByTestId("chip-5000").click();
    await cell(page, "even").click();
    await cell(page, "even").click();
    await expect(page.getByTestId("hint")).toContainText("Máximo");
    await expect.poll(total).toBe(5000);
    await cell(page, "odd").click(); // 10.000 = todo el saldo
    await page.getByTestId("chip-100").click();
    await cell(page, "red").click();
    await expect(page.getByTestId("hint")).toContainText("créditos disponibles");
    await expect.poll(total).toBe(10000);
    await page.getByRole("button", { name: /Retirar Impar/ }).click();
    await expect.poll(total).toBe(5000);
    await page.getByTestId("clear").click();
    await expect.poll(total).toBe(0);
    await cell(page, "red").click();
    await spin(page);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await page.getByTestId("repeat").click();
    await expect.poll(total).toBe(100);
  });

  test("animación real: la bola termina exactamente en el número del servidor y el resultado espera a que caiga", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 2);
    await open(page, "ruleta");
    await page.evaluate(() => {
      const w = window as unknown as { __rnd: number };
      w.__rnd = 0;
      const real = Math.random;
      Math.random = () => {
        w.__rnd++;
        return real();
      };
    });
    const before = await balance(page);
    await cell(page, "high").click();
    // Se mide DENTRO del navegador cuánto dura el giro y que el resultado no aparece antes de que la bola caiga.
    await page.evaluate(() => {
      const w = window as unknown as { __t: { start: number; end: number; early: boolean } };
      w.__t = { start: 0, end: 0, early: false };
      const wheel = document.querySelector('[data-testid="wheel"]')!;
      new MutationObserver(() => {
        if (wheel.getAttribute("data-spinning") === "true" && !w.__t.start) w.__t.start = performance.now();
      }).observe(wheel, { attributes: true });
      new MutationObserver(() => {
        if (document.querySelector('[data-testid="result-banner"]') && !w.__t.end) {
          w.__t.end = performance.now();
          w.__t.early = wheel.getAttribute("data-spinning") === "true";
        }
      }).observe(document.body, { childList: true, subtree: true });
    });
    const r = await spin(page);
    await expect(page.getByTestId("wheel")).toHaveAttribute("data-spinning", "true");
    await expect(page.getByTestId("result-banner")).toHaveCount(0);
    await expect(page.getByTestId("spin")).toBeDisabled();
    await expect.poll(() => balance(page)).toBe(before - 100);
    await page.waitForTimeout(700);
    await page.screenshot({ path: `${SHOTS}/rl-05-girando.png` });
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 12_000 });
    const timing = await page.evaluate(() => (window as unknown as { __t: { start: number; end: number; early: boolean } }).__t);
    const duration = timing.end - timing.start;
    console.log(`duracion del giro: ${Math.round(duration)} ms`);
    expect(duration).toBeGreaterThanOrEqual(5000);
    expect(duration).toBeLessThan(7000);
    expect(timing.early).toBe(false);
    await expect(page.getByTestId("wheel")).toBeInViewport({ ratio: 0.6 }); // la vista siguió a la rueda
    await expect(page.getByTestId("wheel")).toHaveAttribute("data-ball", String(r.result.number));
    await expect(page.getByTestId("winning-number")).toHaveText(String(r.result.number));
    await page.getByTestId("wheel").screenshot({ path: `${SHOTS}/rl-06-bola.png` });
    expect(await page.evaluate(() => (window as unknown as { __rnd: number }).__rnd)).toBe(0);
  });

  test("respuesta perdida: reintentar muestra el MISMO giro y cobra una sola vez", async ({ page }) => {
    await player(page, 3);
    await open(page, "ruleta");
    const before = await balance(page);
    let lost: Spin | null = null;
    await page.route("**/api/v1/games/ruleta/rounds", async (route) => {
      const res = await route.fetch(); // el servidor SÍ lo procesa
      lost = (await res.json()) as Spin;
      await route.abort("connectionfailed"); // …pero la respuesta no llega
    });
    await cell(page, "low").click();
    await page.getByTestId("spin").click();
    await expect(page.getByTestId("offline")).toBeVisible();
    await page.unroute("**/api/v1/games/ruleta/rounds");
    const waiting = page.waitForResponse((r) => isSpin(r.url(), r.request().method()));
    await page.getByTestId("retry").click();
    const again = (await (await waiting).json()) as Spin;
    expect(again.id).toBe(lost!.id);
    expect(again.replayed).toBe(true);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await expect.poll(() => balance(page)).toBe(before + again.net);
    await expect(page.getByTestId("history-row")).toHaveCount(1);
  });

  test("manipulación desde el navegador: nada inventado por el cliente se acepta", async ({ page }) => {
    await player(page, 4);
    await open(page, "ruleta");
    const codes = await page.evaluate(async () => {
      const csrf = ((await (await fetch("/api/v1/me")).json()) as { csrf_token: string }).csrf_token;
      const post = async (body: unknown, token = csrf) =>
        (
          await fetch("/api/v1/games/ruleta/rounds", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": token, "Idempotency-Key": crypto.randomUUID() },
            body: JSON.stringify(body),
          })
        ).status;
      const base = { variant_id: "europea_0", bet: 100, params: { bets: { red: 100 } } };
      return {
        sinCsrf: await post(base, ""),
        resultado: await post({ ...base, result: { number: 7 } }),
        total: await post({ ...base, bet: 5000 }),
        inventada: await post({ ...base, params: { bets: { "split:1-9": 100 } } }),
        negativa: await post({ ...base, bet: -100, params: { bets: { red: -100 } } }),
      };
    });
    expect(codes.sinCsrf).toBe(403);
    for (const k of ["resultado", "total", "inventada", "negativa"] as const) expect([400, 403, 422], k).toContain(codes[k]);
    await expect.poll(() => balance(page)).toBe(10_000);
  });
});

test.describe("H6 · Dados 3D", () => {
  test("render 3D, caras coherentes con el servidor y capturas de las seis caras posibles", async ({ page }) => {
    test.setTimeout(150_000);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    const errors = watchConsole(page);
    await player(page, 5);
    await open(page, "dados");
    await expect(page.locator(".dice-scene")).toHaveAttribute("data-renderer", "webgl");
    await page.waitForTimeout(600);
    await page.getByTestId("dice-table").screenshot({ path: `${SHOTS}/dados-01-reposo.png` });
    const seen = new Set<number>();
    for (let i = 0; i < 24 && seen.size < 6; i++) {
      const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/dados/rounds") && r.request().method() === "POST");
      await page.getByTestId("roll").click();
      const round = (await (await waiting).json()) as { result: { dice: [number, number] } };
      if (i === 0) {
        await page.waitForTimeout(350);
        await page.getByTestId("dice-table").screenshot({ path: `${SHOTS}/dados-02-en-el-aire.png` });
      }
      await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 10_000 });
      for (const d of [0, 1]) {
        await expect(page.getByTestId(`die-${d}`)).toHaveAttribute("data-face", String(round.result.dice[d]));
        await expect(page.getByTestId(`die-${d}`)).toHaveAttribute("data-top", String(round.result.dice[d])); // geometría = servidor
      }
      if (!round.result.dice.every((f) => seen.has(f))) {
        round.result.dice.forEach((f) => seen.add(f));
        await page.waitForTimeout(150);
        await page.getByTestId("dice-table").screenshot({ path: `${SHOTS}/dados-caras-${round.result.dice.join("-")}.png` });
      }
    }
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("movimiento reducido: sin animación y resultado inmediato con las caras del servidor", async ({ page }) => {
    await player(page, 6);
    await open(page, "dados");
    const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/dados/rounds") && r.request().method() === "POST");
    await page.getByTestId("roll").click();
    const round = (await (await waiting).json()) as { result: { dice: [number, number] } };
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 1500 });
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-top", String(round.result.dice[0]));
    await expect(page.getByTestId("die-1")).toHaveAttribute("data-top", String(round.result.dice[1]));
  });
});

for (const width of [390, 360]) {
  test.describe(`H6 · teléfono ${width}px`, () => {
    test.use({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true });

    test("los tres juegos se usan con el dedo sin desbordamiento horizontal", async ({ page }) => {
      test.setTimeout(120_000);
      const errors = watchConsole(page);
      await player(page, 7);
      await open(page, "ruleta");
      await expect(page.getByTestId("betting-table")).toHaveAttribute("data-layout", "vertical");
      await noOverflow(page);
      const box = await cell(page, "straight:17").boundingBox();
      expect(box!.width).toBeGreaterThanOrEqual(width === 390 ? 60 : 55); // casillas cómodas para el dedo
      expect(box!.height).toBeGreaterThanOrEqual(38);
      await cell(page, "straight:17").tap();
      await page.getByTestId("helper").locator("summary").tap();
      await page.getByTestId("helper-split:17-20").tap();
      await page.screenshot({ path: `${SHOTS}/movil-${width}-ruleta.png`, fullPage: true });
      await page.getByTestId("spin").tap();
      await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 12_000 });
      await noOverflow(page);
      await page.screenshot({ path: `${SHOTS}/movil-${width}-ruleta-resultado.png`, fullPage: true });

      // menú táctil
      await page.getByRole("button", { name: "Abrir menú" }).tap();
      await expect(page.getByRole("link", { name: "Blackjack" }).first()).toBeVisible();
      await page.screenshot({ path: `${SHOTS}/movil-${width}-menu.png` });

      await open(page, "dados");
      await expect(page.getByTestId("dice-table")).toBeVisible();
      await page.getByTestId("roll").tap();
      await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 12_000 });
      await noOverflow(page);
      await page.screenshot({ path: `${SHOTS}/movil-${width}-dados.png`, fullPage: true });

      await open(page, "blackjack");
      await page.getByTestId("deal").tap();
      await expect(page.getByTestId("status")).not.toHaveAttribute("data-phase", "idle");
      for (let i = 0; i < 12; i++) {
        if ((await page.getByTestId("status").getAttribute("data-phase")) !== "player_turn") break;
        const stand = page.getByTestId("act-stand");
        if (await stand.isEnabled()) await stand.tap();
        await page.waitForTimeout(300);
      }
      await expect(page.getByTestId("result-banner")).toBeVisible();
      await noOverflow(page);
      await page.screenshot({ path: `${SHOTS}/movil-${width}-blackjack.png`, fullPage: true });
      expect(errors, errors.join("\n")).toEqual([]);
    });
  });
}
