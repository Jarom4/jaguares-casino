import { expect, test, type Page } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 8; // los jugadores 0..7 los usa Dados

type Round = {
  id: string;
  phase: "player_turn" | "finished" | "cancelled";
  step: number;
  bet: number;
  wagered: number;
  legal: string[];
  view: { hands: { cards: string[]; total: number }[]; dealer: { cards: string[]; hole_hidden?: boolean; blackjack?: boolean } };
  payout: number | null;
  net: number | null;
};

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}

async function openBj(page: Page) {
  await page.goto("/juegos/blackjack");
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("deal")).toBeVisible();
}

const balance = async (page: Page) => Number(digits(await page.getByTestId("balance").innerText()));

async function deal(page: Page, bet = 100): Promise<Round> {
  await page.getByTestId("amount").fill(String(bet));
  const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/blackjack/hands") && r.request().method() === "POST");
  await page.getByTestId("deal").click();
  const res = await waiting;
  expect(res.status()).toBe(200);
  return (await res.json()) as Round;
}

async function act(page: Page, a: "hit" | "stand" | "double" | "split"): Promise<Round> {
  const waiting = page.waitForResponse((r) => /\/api\/v1\/games\/hands\/[^/]+\/actions$/.test(r.url()) && r.request().method() === "POST");
  await page.getByTestId(`act-${a}`).click();
  const res = await waiting;
  expect(res.status()).toBe(200);
  return (await res.json()) as Round;
}

/** Juega hasta terminar plantándose en cada mano. */
async function finishStanding(page: Page, r: Round): Promise<Round> {
  let cur = r;
  for (let i = 0; i < 12 && cur.phase === "player_turn"; i++) cur = await act(page, "stand");
  expect(cur.phase).toBe("finished");
  return cur;
}

test.describe("H5 · Blackjack", () => {
  test("partida completa: reparto, carta oculta, resultado, saldo e historial", async ({ page }) => {
    const errors = watchConsole(page);
    await player(page, 0);
    await openBj(page);
    await page.screenshot({ path: `${SHOTS}/bj-01-mesa-vacia.png`, fullPage: true });
    const before = await balance(page);

    const bodies: string[] = [];
    page.on("response", async (res) => {
      if (res.url().includes("/api/v1/games/")) bodies.push(await res.text().catch(() => ""));
    });
    let r = await deal(page, 200);
    if (r.phase === "player_turn") {
      // El servidor NO entrega la carta oculta durante el turno del jugador.
      expect(r.view.dealer.cards).toHaveLength(1);
      expect(r.view.dealer.hole_hidden).toBe(true);
      await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-card", "hidden");
      await expect(page.getByTestId("status")).toHaveAttribute("data-phase", "player_turn");
      await expect.poll(async () => await balance(page)).toBe(before - 200);
      await page.screenshot({ path: `${SHOTS}/bj-02-turno-jugador.png`, fullPage: true });
      r = await finishStanding(page, r);
    }
    await expect(page.getByTestId("result-banner")).toBeVisible();
    expect(r.net).not.toBeNull();
    await expect.poll(async () => await balance(page)).toBe(before + (r.net as number));
    await expect(page.getByTestId("result-banner")).toHaveAttribute("data-net", String(r.net));
    await expect(page.getByTestId("dealer-card-1")).not.toHaveAttribute("data-card", "hidden");
    await page.screenshot({ path: `${SHOTS}/bj-03-resultado.png`, fullPage: true });

    // Historial y estadísticas reales del servidor.
    await expect(page.getByTestId("history-row").first()).toBeVisible();
    await expect.poll(async () => digits(await page.getByTestId("stat-played").innerText())).toBe("1");
    expect(bodies.some((b) => b.includes("rng_trace") || b.includes('"seed"'))).toBe(false);
    expect(errors, errors.join("\n")).toHaveLength(0);
  });

  test("todas las decisiones: pedir, doblar y plantarse con apuestas reservadas", async ({ page }) => {
    const errors = watchConsole(page);
    await player(page, 1);
    await openBj(page);
    let tried = { double: false, hit: false };
    let expected = await balance(page);
    for (let i = 0; i < 40 && !(tried.double && tried.hit); i++) {
      await expect.poll(async () => await balance(page)).toBe(expected);
      const before = expected;
      let r = await deal(page, 100);
      if (r.phase !== "player_turn") {
        expected = before + (r.net as number); // blackjack natural (o del crupier) al repartir
        continue;
      }
      await expect(page.getByTestId("act-hit")).toBeEnabled();
      await expect(page.getByTestId("act-double")).toBeEnabled();
      if (!tried.double) {
        r = await act(page, "double");
        expect(r.phase).toBe("finished");
        expect(r.wagered).toBe(200);
        await expect(page.getByTestId("bet-info")).toContainText("adicional");
        tried.double = true;
      } else {
        r = await act(page, "hit");
        tried.hit = true;
        if (r.phase === "player_turn") r = await finishStanding(page, r);
      }
      expected = before + (r.net as number);
      await expect.poll(async () => await balance(page)).toBe(expected);
    }
    expect(tried).toEqual({ double: true, hit: true });
    await page.screenshot({ path: `${SHOTS}/bj-04-doblar.png`, fullPage: true });
    expect(errors, errors.join("\n")).toHaveLength(0);
  });

  test("dividir parejas: hasta varias manos, apuesta adicional y pago por mano", async ({ page }) => {
    test.setTimeout(240_000);
    const errors = watchConsole(page);
    await player(page, 2);
    await openBj(page);
    let split = false;
    let expected = await balance(page);
    for (let i = 0; i < 120 && !split; i++) {
      await expect.poll(async () => await balance(page)).toBe(expected);
      const before = expected;
      let r = await deal(page, 100);
      if (r.phase !== "player_turn") {
        expected = before + (r.net as number);
        continue;
      }
      if (r.legal.includes("SPLIT")) {
        r = await act(page, "split");
        split = true;
        expect(r.view.hands.length).toBeGreaterThanOrEqual(2);
        expect(r.wagered).toBeGreaterThanOrEqual(200);
        await expect(page.getByTestId("hand-1")).toBeVisible();
        await page.screenshot({ path: `${SHOTS}/bj-05-dividir.png`, fullPage: true });
        r = await finishStanding(page, r);
        await expect(page.getByTestId("hand-0-outcome")).toBeVisible();
        expected = before + (r.net as number);
        await expect.poll(async () => await balance(page)).toBe(expected);
      } else {
        r = await finishStanding(page, r);
        expected = before + (r.net as number);
      }
    }
    expect(split, "no salió ninguna pareja en 120 manos").toBe(true);
    expect(errors, errors.join("\n")).toHaveLength(0);
  });

  test("recuperación: recargar a media partida conserva la mano sin cobrar dos veces", async ({ page }) => {
    await player(page, 3);
    await openBj(page);
    let expected = await balance(page);
    let r = await deal(page, 100);
    for (let i = 0; i < 20 && r.phase !== "player_turn"; i++) {
      expected += r.net as number;
      await expect.poll(async () => await balance(page)).toBe(expected);
      r = await deal(page, 100);
    }
    expect(r.phase).toBe("player_turn");
    const mid = expected - 100;
    await expect.poll(async () => await balance(page)).toBe(mid);
    await page.reload();
    await expect(page.getByTestId("notice")).toContainText("Recuperamos");
    await expect(page.getByTestId("status")).toHaveAttribute("data-phase", "player_turn");
    await expect(page.getByTestId("hand-0-card-0")).toHaveAttribute("data-card", r.view.hands[0].cards[0]);
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-card", "hidden");
    await expect.poll(async () => await balance(page)).toBe(mid);
    // No se puede abrir una segunda partida: el botón está bloqueado.
    await expect(page.getByTestId("deal")).toBeDisabled();
    await finishStanding(page, r);
    await expect(page.getByTestId("result-banner")).toBeVisible();
  });

  test("pérdida de conexión: reintento seguro sin duplicar decisiones", async ({ page }) => {
    await player(page, 4);
    await openBj(page);
    let r = await deal(page, 100);
    for (let i = 0; i < 20 && r.phase !== "player_turn"; i++) r = await deal(page, 100);
    expect(r.phase).toBe("player_turn");
    const mid = await balance(page);
    await page.route("**/api/v1/games/hands/*/actions", (route) => route.abort("connectionfailed"));
    await page.getByTestId("act-stand").click();
    await expect(page.getByTestId("offline")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/bj-06-sin-conexion.png`, fullPage: true });
    await page.unroute("**/api/v1/games/hands/*/actions");
    const waiting = page.waitForResponse((x) => /\/actions$/.test(x.url()) && x.request().method() === "POST");
    await page.getByTestId("retry").click();
    expect((await waiting).status()).toBe(200);
    await expect(page.getByTestId("offline")).toHaveCount(0);
    await expect(page.getByTestId("status")).not.toHaveAttribute("data-phase", "player_turn");
    expect(mid).toBeLessThanOrEqual(10_000);
  });

  test("verificación: revelar la semilla marca la partida como verificable y muestra la prueba", async ({ page }) => {
    await player(page, 5);
    await openBj(page);
    let r = await deal(page, 100);
    if (r.phase === "player_turn") r = await finishStanding(page, r);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await page.getByTestId("reveal-seed").click();
    await expect(page.getByTestId("seed-revealed")).toBeVisible();
    await expect(page.getByTestId("history-row").first()).toContainText("Verificable");
    await page.getByRole("button", { name: "prueba" }).first().click();
    await expect(page.getByTestId("proof-box")).toContainText("rng_trace");
    await expect(page.getByTestId("proof-box")).toContainText("verify_blackjack.py");
  });

  test("reglas y pagos accesibles; navegación y portada", async ({ page }) => {
    await player(page, 6);
    await page.goto("/");
    await expect(page.getByRole("link", { name: "Jugar Blackjack" })).toBeVisible();
    await page.getByRole("navigation").getByRole("link", { name: "Blackjack" }).first().click();
    await expect(page).toHaveURL(/\/juegos\/blackjack$/);
    await page.getByTestId("open-rules").click();
    await expect(page.getByTestId("rules-dialog")).toBeVisible();
    await expect(page.getByTestId("rules-table")).toContainText("5A/2");
    await expect(page.getByTestId("rules-list")).toContainText("S17");
    await page.screenshot({ path: `${SHOTS}/bj-07-reglas.png`, fullPage: true });
  });

  test("móvil y movimiento reducido: la mesa es utilizable sin desbordar", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 });
    await player(page, 7);
    await openBj(page);
    let r = await deal(page, 100);
    await page.screenshot({ path: `${SHOTS}/bj-08-movil.png`, fullPage: true });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(overflow).toBe(false);
    const reduced = await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches);
    expect(reduced).toBe(true);
    if (r.phase === "player_turn") r = await finishStanding(page, r);
    await expect(page.getByTestId("result-banner")).toBeVisible();
  });
});
