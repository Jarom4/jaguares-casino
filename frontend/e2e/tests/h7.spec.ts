import { expect, test, type Page } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 24; // 0..7 Dados, 8..15 Blackjack, 16..23 Ruleta

type Bac = {
  id: string;
  bet: number;
  payout: number;
  net: number;
  replayed: boolean;
  result: { player: string[]; banker: string[]; player_total: number; banker_total: number; winner: "player" | "banker" | "tie"; natural: boolean };
};
type Hand = {
  id: string;
  variant_id: string;
  phase: string;
  wagered: number;
  legal: string[];
  net: number | null;
  view: { variant: string; hands: { cards: string[] }[]; dealer: { cards: string[] } };
};

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}
async function open(page: Page, game: "baccarat" | "blackjack") {
  await page.goto(`/juegos/${game}`);
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("deal")).toBeVisible();
}
const balance = async (page: Page) => Number(digits(await page.getByTestId("balance").innerText()));
const isRound = (url: string, method: string) => url.endsWith("/api/v1/games/baccarat/rounds") && method === "POST";
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
const points = (codes: string[]) => codes.reduce((a, c) => a + (c[0] === "A" ? 1 : /[2-9]/.test(c[0]) ? Number(c[0]) : 0), 0) % 10;

async function bacDeal(page: Page): Promise<Bac> {
  const waiting = page.waitForResponse((r) => isRound(r.url(), r.request().method()));
  await page.getByTestId("deal").click();
  const res = await waiting;
  expect(res.status()).toBe(200);
  return (await res.json()) as Bac;
}

/** Cajas visibles que no deben encimarse entre sí (con 2 px de tolerancia). */
async function expectNoOverlap(page: Page, selector: string) {
  const boxes = await page.locator(selector).evaluateAll((els) =>
    els.map((e) => {
      const r = e.getBoundingClientRect();
      return { l: r.left, r: r.right, t: r.top, b: r.bottom, id: e.getAttribute("data-testid") };
    }),
  );
  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i];
      const b = boxes[j];
      const hit = a.l < b.r - 2 && b.l < a.r - 2 && a.t < b.b - 2 && b.t < a.b - 2;
      expect(hit, `${a.id} se encima con ${b.id}`).toBe(false);
    }
}

test.describe("H7 · Baccarat", () => {
  test("ronda completa: zonas, fichas, reparto, ganador, saldo, historial, marcador y verificación", async ({ page }) => {
    const errors = watchConsole(page);
    await player(page, 0);
    await open(page, "baccarat");
    await expect(page.getByTestId("deal")).toBeDisabled();
    await page.screenshot({ path: `${SHOTS}/bac-01-mesa.png`, fullPage: true });
    const before = await balance(page);
    await page.getByTestId("bet-player").click();
    await page.getByTestId("chip-500").click();
    await page.getByTestId("bet-banker").click();
    await page.getByTestId("chip-100").click();
    await page.getByTestId("bet-tie").click();
    await expect.poll(async () => digits(await page.getByTestId("total-bet").innerText())).toBe("700");
    const r = await bacDeal(page);
    expect(r.bet).toBe(700);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await expect(page.getByTestId("score-player")).toHaveText(String(r.result.player_total));
    await expect(page.getByTestId("score-banker")).toHaveText(String(r.result.banker_total));
    expect(points(r.result.player)).toBe(r.result.player_total);
    expect(points(r.result.banker)).toBe(r.result.banker_total);
    for (const side of ["player", "banker"] as const) {
      await expect(page.getByTestId(`cards-${side}`).locator(".pcard")).toHaveCount(r.result[side].length);
      for (let i = 0; i < r.result[side].length; i++) await expect(page.getByTestId(`${side}-card-${i}`)).toHaveAttribute("data-card", r.result[side][i]);
    }
    await expect(page.getByTestId("result-banner")).toHaveAttribute("data-winner", r.result.winner);
    await expect(page.getByTestId(`bet-${r.result.winner}`)).toHaveAttribute("data-won", "true");
    await expect.poll(() => balance(page)).toBe(before + r.net);
    await expect(page.getByTestId("history-row")).toHaveCount(1);
    await expect(page.getByTestId("road").locator(".bead")).toHaveCount(1);
    await expect.poll(async () => digits(await page.getByTestId("stat-played").innerText())).toBe("1");
    await page.screenshot({ path: `${SHOTS}/bac-02-resultado.png`, fullPage: true });
    await page.getByTestId("reveal-seed").click();
    await expect(page.getByTestId("seed-revealed")).toBeVisible();
    await expect(page.getByTestId("history-row").first()).toContainText("Verificable");
    await page.getByRole("button", { name: "prueba" }).first().click();
    await expect(page.getByTestId("proof-box")).toContainText("rng_trace");
    await expect(page.getByTestId("proof-box")).toContainText("verify_baccarat.py");
    await page.getByTestId("open-rules").click();
    await expect(page.getByTestId("tableau")).toContainText("salvo que la tercera de Player sea 8");
    await expect(page.getByTestId("rules-table")).toContainText("0,95:1");
    await page.screenshot({ path: `${SHOTS}/bac-03-reglas.png` });
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("reparto animado: cartas boca abajo, marcador progresivo, resultado al final y sin azar del navegador", async ({ page }) => {
    test.setTimeout(240_000);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 1);
    await open(page, "baccarat");
    await page.evaluate(() => {
      const w = window as unknown as { __rnd: number };
      w.__rnd = 0;
      const real = Math.random;
      Math.random = () => {
        w.__rnd++;
        return real();
      };
      // se registra DENTRO del navegador con qué valor aparece cada carta al llegar a la mesa
      const seen = ((window as unknown as { __arrivals: string[] }).__arrivals = [] as string[]);
      new MutationObserver((list) => {
        for (const m of list)
          m.addedNodes.forEach((n) => {
            if (n instanceof HTMLElement && n.classList.contains("pcard")) seen.push(`${n.dataset.up}:${n.dataset.card}:${n.querySelector(".pcard-face svg") ? "con-cara" : "sin-cara"}`);
          });
      }).observe(document.querySelector('[data-testid="bac-table"]')!, { childList: true, subtree: true });
    });
    let third = false;
    for (let i = 0; i < 20 && !third; i++) {
      await page.getByTestId("bet-banker").click();
      const r = await bacDeal(page);
      await expect(page.getByTestId("bac-table")).toHaveAttribute("data-phase", "dealing");
      await expect(page.getByTestId("result-banner")).toHaveCount(0);
      await expect(page.getByTestId("deal")).toBeDisabled();
      await expect(page.getByTestId("bet-player")).toBeDisabled();
      if (i === 0) {
        await expect(page.getByTestId("player-card-1")).toBeVisible();
        await page.getByTestId("bac-table").screenshot({ path: `${SHOTS}/bac-04-repartiendo.png` });
      }
      await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 15_000 });
      third = r.result.player.length === 3 || r.result.banker.length === 3;
      if (third) {
        const side = r.result.player.length === 3 ? "player" : "banker";
        await expect(page.getByTestId(`${side}-card-2`)).toHaveAttribute("data-sideways", "true");
        await page.waitForTimeout(600);
        await page.getByTestId("bac-table").screenshot({ path: `${SHOTS}/bac-05-tercera-carta.png` });
      }
    }
    expect(third, "no salió ninguna tercera carta en 20 rondas").toBe(true);
    const arrivals = await page.evaluate(() => (window as unknown as { __arrivals: string[] }).__arrivals);
    expect(arrivals.length).toBeGreaterThanOrEqual(5);
    expect([...new Set(arrivals)]).toEqual(["false:hidden:sin-cara"]); // todas llegan boca abajo y sin valor en el DOM
    expect(await page.evaluate(() => (window as unknown as { __rnd: number }).__rnd)).toBe(0);
  });

  test("fichas: deshacer, quitar, límites por apuesta, saldo y repetir", async ({ page }) => {
    await player(page, 2);
    await open(page, "baccarat");
    const total = async () => Number(digits(await page.getByTestId("total-bet").innerText()));
    await page.getByTestId("bet-tie").click();
    await page.getByTestId("bet-tie").click();
    await expect.poll(total).toBe(200);
    await page.getByTestId("undo").click();
    await expect.poll(total).toBe(100);
    await page.getByTestId("mode-remove").click();
    await page.getByTestId("bet-tie").click();
    await expect.poll(total).toBe(0);
    await page.getByTestId("mode-remove").click();
    await page.getByTestId("chip-5000").click();
    await page.getByTestId("bet-player").click();
    await page.getByTestId("bet-player").click();
    await expect(page.getByTestId("hint")).toContainText("Máximo");
    await page.getByTestId("bet-banker").click();
    await page.getByTestId("chip-100").click();
    await page.getByTestId("bet-tie").click();
    await expect(page.getByTestId("hint")).toContainText("créditos disponibles");
    await expect.poll(total).toBe(10000);
    await page.getByTestId("clear").click();
    await page.getByTestId("bet-player").click();
    await bacDeal(page);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await page.getByTestId("repeat").click();
    await expect.poll(total).toBe(100);
  });

  test("respuesta perdida y manipulación: el mismo cupón una sola vez; nada inventado se acepta", async ({ page }) => {
    await player(page, 3);
    await open(page, "baccarat");
    const before = await balance(page);
    let lost: Bac | null = null;
    await page.route("**/api/v1/games/baccarat/rounds", async (route) => {
      const res = await route.fetch();
      lost = (await res.json()) as Bac;
      await route.abort("connectionfailed");
    });
    await page.getByTestId("bet-banker").click();
    await page.getByTestId("deal").click();
    await expect(page.getByTestId("offline")).toBeVisible();
    await page.unroute("**/api/v1/games/baccarat/rounds");
    const waiting = page.waitForResponse((r) => isRound(r.url(), r.request().method()));
    await page.getByTestId("retry").click();
    const again = (await (await waiting).json()) as Bac;
    expect([again.id, again.replayed]).toEqual([lost!.id, true]);
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await expect.poll(() => balance(page)).toBe(before + again.net);
    await expect(page.getByTestId("history-row")).toHaveCount(1);
    const codes = await page.evaluate(async () => {
      const csrf = ((await (await fetch("/api/v1/me")).json()) as { csrf_token: string }).csrf_token;
      const post = async (body: unknown, token = csrf) =>
        (await fetch("/api/v1/games/baccarat/rounds", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": token, "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(body) })).status;
      const base = { variant_id: "punto_banco_8", bet: 100, params: { bets: { player: 100 } } };
      return {
        sinCsrf: await post(base, ""),
        ganador: await post({ ...base, params: { bets: { player: 100 }, winner: "player" } }),
        cartas: await post({ ...base, result: { player: ["9C", "KD"] } }),
        noMultiplo: await post({ ...base, bet: 110, params: { bets: { banker: 110 } } }),
        total: await post({ ...base, bet: 5000 }),
      };
    });
    expect(codes.sinCsrf).toBe(403);
    for (const k of ["ganador", "cartas", "noMultiplo", "total"] as const) expect([400, 422], k).toContain(codes[k]);
  });
});

test.describe("H7 · Blackjack divide por valor", () => {
  test("dividir dos cartas de distinto rango y mismo valor desde la interfaz", async ({ page }) => {
    test.setTimeout(300_000);
    const errors = watchConsole(page);
    await player(page, 4);
    await open(page, "blackjack");
    let expected = await balance(page);
    let found = false;
    for (let i = 0; i < 220 && !found; i++) {
      await expect.poll(() => balance(page)).toBe(expected);
      const before = expected;
      const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/blackjack/hands") && r.request().method() === "POST");
      await page.getByTestId("amount").fill("100");
      await page.getByTestId("deal").click();
      let r = (await (await waiting).json()) as Hand;
      expect(r.variant_id).toBe("bj6_s17_value_split");
      const first = r.view.hands[0].cards;
      const mixedTens = r.phase === "player_turn" && first[0][0] !== first[1][0] && "TJQK".includes(first[0][0]) && "TJQK".includes(first[1][0]);
      if (r.phase === "player_turn") {
        const samePoints = (c: string) => (c[0] === "A" ? 1 : "TJQK".includes(c[0]) ? 10 : Number(c[0]));
        expect(r.legal.includes("SPLIT")).toBe(samePoints(first[0]) === samePoints(first[1])); // el servidor decide por VALOR
        await expect(page.getByTestId("act-split"))[samePoints(first[0]) === samePoints(first[1]) ? "toBeEnabled" : "toBeDisabled"]();
      }
      if (mixedTens) {
        found = true;
        await page.screenshot({ path: `${SHOTS}/bj7-01-pareja-distinto-rango.png`, fullPage: true });
        const split = page.waitForResponse((x) => /\/actions$/.test(x.url()) && x.request().method() === "POST");
        await page.getByTestId("act-split").click();
        r = (await (await split).json()) as Hand;
        expect(r.view.hands.length).toBe(2);
        expect(r.wagered).toBe(200);
        expect([r.view.hands[0].cards[0], r.view.hands[1].cards[0]]).toEqual(first);
        await expect(page.getByTestId("hand-1")).toBeVisible();
        await page.screenshot({ path: `${SHOTS}/bj7-02-dividida.png`, fullPage: true });
      }
      for (let s = 0; s < 12 && r.phase === "player_turn"; s++) {
        const act = page.waitForResponse((x) => /\/actions$/.test(x.url()) && x.request().method() === "POST");
        await page.getByTestId("act-stand").click();
        r = (await (await act).json()) as Hand;
      }
      await expect(page.getByTestId("result-banner")).toBeVisible();
      expected = before + (r.net as number);
    }
    expect(found, "no salió una pareja de dieces de distinto rango en 220 manos").toBe(true);
    await expect.poll(() => balance(page)).toBe(expected);
    await expect(page.getByTestId("history-rules").first()).toContainText("Divide por valor");
    await page.screenshot({ path: `${SHOTS}/bj7-03-resultado.png`, fullPage: true });
    await page.getByTestId("open-rules").click();
    await expect(page.getByTestId("rules-list")).toContainText("mismo valor");
    expect(errors, errors.join("\n")).toEqual([]);
  });

  // Solo DISTRIBUCIÓN: se sustituye la respuesta del navegador por una mesa de cuatro manos largas (no toca el servidor).
  for (const [width, height] of [[1280, 800], [768, 900], [390, 800], [360, 740]] as const) {
    test(`cuatro manos largas no se enciman ni desbordan a ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await player(page, 5);
      const hands = [
        ["KC", "2D", "3H", "AS", "2C"],
        ["QD", "9H"],
        ["JS", "4C", "5D"],
        ["TH", "AC"],
      ].map((cards) => ({ cards, total: 18, soft: false, stake: 100, doubled: false, from_split: true }));
      const view = { variant: "bj6_s17_value_split", phase: "player_turn", bet: 100, actions: ["SPLIT", "SPLIT", "SPLIT"], active: 0, hands, dealer: { cards: ["9S"], total: 9, soft: false, hole_hidden: true }, wagered: 400 };
      await page.route("**/api/v1/games/blackjack/hands/active", (route) =>
        route.fulfill({
          json: { round: { id: "00000000-0000-4000-8000-000000000000", game_id: "blackjack", variant_id: "bj6_s17_value_split", state: "RESERVED", phase: "player_turn", step: 3, bet: 100, wagered: 400, legal: ["HIT", "STAND"], view, payout: null, net: null, created_at: new Date().toISOString(), resolved_at: null, replayed: false, fairness: null, game_version: "1.0.0", rules_version: "2.0.0", paytable_version: "1.0.0" } },
        }),
      );
      await page.goto("/juegos/blackjack");
      await expect(page.getByTestId("balance")).toBeVisible();
      await expect(page.getByTestId("player-hands")).toHaveAttribute("data-hands", "4");
      await expect(page.getByTestId("actions")).toBeVisible();
      await expect(page.getByTestId("deal")).toBeHidden(); // con una mano en curso solo se ofrecen jugadas
      await page.waitForTimeout(500);
      await noOverflow(page);
      await expectNoOverlap(page, '[data-testid="player-hands"] > [data-testid^="hand-"]');
      await expectNoOverlap(page, '[data-testid="actions"] button');
      if (width < 640) {
        const tops = await page.locator('[data-testid="player-hands"] > [data-testid^="hand-"]').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
        expect(new Set(tops).size).toBe(2);
      }
      await expectNoOverlap(page, '[data-testid="player-hands"] .bet-circle');
      const table = (await page.getByTestId("bj-table").boundingBox())!;
      for (const card of await page.locator('[data-testid="player-hands"] .pcard').all()) {
        const box = (await card.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(table.x - 1);
        expect(box.x + box.width).toBeLessThanOrEqual(table.x + table.width + 1);
      }
      await page.screenshot({ path: `${SHOTS}/bj7-cuatro-manos-${width}.png`, fullPage: true });
    });
  }

  test("animación de reparto, volteo y fichas con movimiento normal", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 6);
    await open(page, "blackjack");
    let r: Hand | null = null;
    for (let i = 0; i < 10; i++) {
      const waiting = page.waitForResponse((x) => x.url().endsWith("/api/v1/games/blackjack/hands") && x.request().method() === "POST");
      await page.getByTestId("deal").click();
      r = (await (await waiting).json()) as Hand;
      await expect(page.getByTestId("hand-0-card-0")).toHaveAttribute("data-new", /true|false/);
      if (r.phase === "player_turn") break;
      await expect(page.getByTestId("result-banner")).toBeVisible();
    }
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-up", "false");
    await expect(page.getByTestId("hand-0-chips")).toHaveAttribute("data-stake", "100");
    await page.waitForTimeout(1200);
    // la pila de fichas queda DENTRO y centrada en su círculo de apuesta
    const circle = (await page.getByTestId("hand-0-chips").boundingBox())!;
    const stack = (await page.getByTestId("hand-0-chips").locator(".chip-stack").first().boundingBox())!;
    expect(Math.abs(stack.x + stack.width / 2 - (circle.x + circle.width / 2))).toBeLessThanOrEqual(3);
    expect(stack.y).toBeGreaterThanOrEqual(circle.y - 2);
    expect(stack.y + stack.height).toBeLessThanOrEqual(circle.y + circle.height + 2);
    await page.screenshot({ path: `${SHOTS}/bj7-04-mesa-en-juego.png`, fullPage: true });
    const act = page.waitForResponse((x) => /\/actions$/.test(x.url()) && x.request().method() === "POST");
    await page.getByTestId("act-stand").click();
    await act;
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-up", "true");
    await expect(page.getByTestId("result-banner")).toBeVisible();
    await page.waitForTimeout(1300);
    await page.screenshot({ path: `${SHOTS}/bj7-05-resuelta.png`, fullPage: true });
  });
});

for (const width of [390, 360]) {
  test.describe(`H7 · teléfono ${width}px`, () => {
    test.use({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true });

    test("Baccarat se usa con el dedo, sin desbordar ni encimar", async ({ page }) => {
      const errors = watchConsole(page);
      await player(page, 7);
      await open(page, "baccarat");
      await noOverflow(page);
      for (const side of ["player", "tie", "banker"]) {
        const box = (await page.getByTestId(`bet-${side}`).boundingBox())!;
        expect(box.width).toBeGreaterThanOrEqual(70);
        expect(box.height).toBeGreaterThanOrEqual(100);
      }
      await expectNoOverlap(page, ".bac-bets > button");
      await page.getByTestId("bet-player").tap();
      await page.getByTestId("bet-tie").tap();
      await page.getByTestId("deal").tap();
      await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 15_000 });
      await noOverflow(page);
      await expectNoOverlap(page, ".bac-side");
      for (const card of await page.locator(".bac-cards .pcard").all()) {
        const box = (await card.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(width);
      }
      await page.screenshot({ path: `${SHOTS}/bac-movil-${width}.png`, fullPage: true });
      await page.getByRole("button", { name: "Abrir menú" }).tap();
      for (const name of ["Dados", "Blackjack", "Ruleta", "Baccarat"]) await expect(page.getByRole("link", { name, exact: true }).first()).toBeVisible();
      expect(errors, errors.join("\n")).toEqual([]);
    });
  });
}

test("la navegación no se desborda en tablet (768 y 1024 px)", async ({ page }) => {
  await player(page, 7);
  for (const width of [768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/juegos/baccarat");
    await expect(page.getByTestId("balance")).toBeVisible();
    await noOverflow(page);
  }
});
