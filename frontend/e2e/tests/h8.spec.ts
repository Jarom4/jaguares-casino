import { expect, test, type Browser, type Page } from "@playwright/test";
import { login, totp, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 32; // 0..7 Dados, 8..15 Blackjack, 16..23 Ruleta, 24..31 Baccarat

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
  return p;
}
const balance = async (page: Page) => Number(digits(await page.getByTestId("balance").innerText()));
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);

type Holdem = { id: string; state: string; phase: string; bet: number; wagered: number; step: number; legal: string[]; payout: number | null; net: number | null; view: Record<string, unknown> };

const isHoldem = (url: string) => /\/api\/v1\/games\/(casino_holdem\/hands|hands\/[0-9a-f-]+\/actions)$/.test(url);
async function holdemCall(page: Page, testid: string): Promise<Holdem> {
  const waiting = page.waitForResponse((r) => isHoldem(r.url()) && r.request().method() === "POST");
  await page.getByTestId(testid).click();
  const res = await waiting;
  expect(res.status(), await res.text()).toBe(200);
  return (await res.json()) as Holdem;
}
/** Antes de decidir NADA oculto llega al navegador: ni las cartas del crupier, ni turn y river, ni la baraja. */
function assertHidden(r: Holdem) {
  expect(JSON.stringify(r)).not.toMatch(/"(deck|seed|rng_trace|shoe)"/);
  if (r.phase !== "player_turn") return;
  expect(r.view.board as string[]).toHaveLength(3);
  for (const key of ["dealer", "dealer_hand", "dealer_best", "result"]) expect(r.view[key], key).toBeUndefined();
}

test.describe("Póker contra la casa", () => {
  test("igualar y retirarse: cartas ocultas, resultado, saldo, historial y verificación", async ({ page }) => {
    test.setTimeout(180_000);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    const errors = watchConsole(page);
    await player(page, 0);
    await page.goto("/juegos/poker");
    await expect(page.getByTestId("deal")).toBeInViewport();
    for (const decision of ["act-call", "act-fold", "act-call", "act-call"]) {
      await expect(page.getByTestId("deal")).toBeEnabled({ timeout: 20_000 });
      const before = await balance(page);
      const dealt = await holdemCall(page, "deal");
      assertHidden(dealt);
      expect(dealt.phase).toBe("player_turn");
      await expect(page.getByTestId(decision)).toBeEnabled({ timeout: 15_000 });
      for (const i of [0, 1]) await expect(page.getByTestId(`dealer-card-${i}`)).toHaveAttribute("data-card", "hidden");
      await expect(page.getByTestId("board")).toHaveAttribute("data-cards", "3");
      await expect(page.getByTestId("result-banner")).toHaveCount(0);
      const done = await holdemCall(page, decision);
      expect(done.state).toBe("SETTLED");
      expect(done.wagered).toBe(decision === "act-call" ? 300 : 100);
      expect(done.net).toBe((done.payout as number) - done.wagered);
      await expect(page.getByTestId("result-banner")).toHaveAttribute("data-net", String(done.net), { timeout: 15_000 });
      await expect(page.getByTestId("result-banner")).toHaveAttribute("data-result", done.view.result as string);
      await expect(page.getByTestId("board")).toHaveAttribute("data-cards", decision === "act-call" ? "5" : "3");
      for (const i of [0, 1]) await expect(page.getByTestId(`dealer-card-${i}`)).toHaveAttribute("data-card", (done.view.dealer as string[])[i]);
      await expect.poll(() => balance(page)).toBe(before + (done.net as number));
    }
    await page.getByTestId("holdem-table").screenshot({ path: `${SHOTS}/pk-01-resultado.png` });
    await expect(page.getByTestId("history-row")).toHaveCount(4);
    await page.getByTestId("reveal-seed").click();
    await expect(page.getByTestId("history-row").first()).toContainText("Verificable");
    await page.getByRole("button", { name: "prueba" }).first().click();
    await expect(page.getByTestId("proof-box")).toContainText("verify_casino_holdem.py");
    await page.getByTestId("open-rules").click();
    await expect(page.getByTestId("rules-table").locator("tbody tr")).toHaveCount(6);
    await expect(page.getByTestId("rules-edge")).toContainText("2,16 %");
    await expect(page.getByTestId("rules-dialog")).toContainText("No hay bots");
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("recargar a media partida la recupera sin cobrar dos veces; el doble clic es una sola decisión", async ({ page }) => {
    await player(page, 1);
    await page.goto("/juegos/poker");
    const before = await balance(page);
    const dealt = await holdemCall(page, "deal");
    await page.reload();
    await expect(page.getByTestId("notice")).toContainText("Recuperamos tu partida");
    await expect(page.getByTestId("holdem-table")).toHaveAttribute("data-phase", "player_turn");
    await expect.poll(() => balance(page)).toBe(before - dealt.bet);
    const posts: string[] = [];
    page.on("request", (r) => {
      if (isHoldem(r.url()) && r.method() === "POST") posts.push(r.url());
    });
    await page.getByTestId("act-call").evaluate((b: HTMLButtonElement) => {
      b.click();
      b.click();
      b.click();
    });
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 15_000 });
    expect(posts).toHaveLength(1);
    const net = Number(await page.getByTestId("result-banner").getAttribute("data-net"));
    await expect.poll(() => balance(page)).toBe(before + net);
  });

  for (const [width, height] of [[390, 780], [360, 740], [820, 1000], [1280, 800]] as const) {
    test(`la mesa se ve completa y legible a ${width}px, sin desbordar ni tapar tus cartas`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await player(page, 2);
      await page.goto("/juegos/poker");
      await expect(page.getByTestId("balance")).toBeVisible();
      if ((await page.getByTestId("holdem-table").getAttribute("data-phase")) !== "player_turn") await holdemCall(page, "deal");
      await expect(page.getByTestId("act-call")).toBeEnabled({ timeout: 15_000 });
      await noOverflow(page);
      await page.locator('section[aria-label^="Mesa"]').evaluate((el) => el.scrollIntoView({ block: "start" }));
      await expect(page.getByTestId("act-call")).toBeInViewport();
      await expect(page.getByTestId("act-fold")).toBeInViewport();
      const card = (await page.getByTestId("player-card-0").boundingBox())!;
      expect(card.width).toBeGreaterThanOrEqual(44);
      await page.screenshot({ path: `${SHOTS}/pk-vista-${width}.png` });
      await expect
        .poll(
          async () => {
            const c = (await page.getByTestId("player-card-0").boundingBox())!;
            const dock = (await page.getByTestId("play-dock").boundingBox())!;
            return Math.round(c.y + c.height - dock.y);
          },
          { message: "la barra de juego tapa tus cartas" },
        )
        .toBeLessThanOrEqual(1);
      await page.screenshot({ path: `${SHOTS}/pk-mesa-${width}.png`, fullPage: true });
    });
  }
});

test.describe("H8 · el botón de jugar siempre a la vista", () => {
  const GAMES: [string, string][] = [["dados", "roll"], ["blackjack", "deal"], ["ruleta", "spin"], ["baccarat", "deal"], ["poker", "deal"]];
  for (const [width, height] of [[1280, 720], [390, 740]] as const) {
    test(`en los cinco juegos de mesa se ve sin bajar y al empezar se ve la mesa (${width}px)`, async ({ page }) => {
      test.setTimeout(120_000);
      await page.setViewportSize({ width, height });
      await player(page, width === 390 ? 3 : 4);
      for (const [game, button] of GAMES) {
        await page.goto(`/juegos/${game}`);
        await expect(page.getByTestId("balance")).toBeVisible();
        await expect(page.getByTestId(button), `${game}: el botón debe verse sin bajar`).toBeInViewport({ ratio: 0.95 });
        if (game === "ruleta") await page.locator('[data-testid="betting-table"] [data-sel="red"]').click();
        if (game === "baccarat") await page.getByTestId("bet-player").click();
        await page.getByTestId(button).click();
        const stage = page.locator('section[aria-label^="Mesa"]');
        // tras empezar, el borde superior de la mesa queda a la vista (la página se coloca sola)
        await expect.poll(async () => Math.round((await stage.boundingBox())!.y), { message: `${game}: no se ve el inicio` }).toBeLessThan(160);
        await expect.poll(async () => (await stage.boundingBox())!.y).toBeGreaterThan(-60);
        await page.screenshot({ path: `${SHOTS}/dock-${width}-${game}.png` });
      }
    });
  }

  test("Blackjack también reparte una por una cuando la mano termina al repartir", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 7);
    const hand = { cards: ["KC", "5H"], total: 15, soft: false, stake: 100, doubled: false, from_split: false, outcome: "lose", payout: 0 };
    const view = { variant: "bj6_s17_value_split", phase: "finished", bet: 100, actions: [], active: null, hands: [hand], dealer: { cards: ["AC", "JD"], total: 21, soft: true, hole_hidden: false, blackjack: true }, wagered: 100 };
    await page.route(/\/api\/v1\/games\/blackjack\/hands$/, (route) =>
      route.request().method() === "POST"
        ? route.fulfill({ json: { id: "00000000-0000-4000-8000-000000000001", game_id: "blackjack", variant_id: "bj6_s17_value_split", state: "SETTLED", phase: "finished", step: 0, bet: 100, wagered: 100, legal: [], view, payout: 0, net: -100, created_at: new Date().toISOString(), resolved_at: new Date().toISOString(), replayed: false, fairness: null, game_version: "1.0.0", rules_version: "2.0.0", paytable_version: "1.0.0" } })
        : route.continue(),
    );
    await page.goto("/juegos/blackjack");
    await expect(page.getByTestId("balance")).toBeVisible();
    await page.getByTestId("deal").click();
    await expect(page.getByTestId("dealer-card-1")).toBeAttached();
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-new", "true");
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-card", "hidden");
    expect(await page.getByTestId("dealer-card-1").evaluate((e) => getComputedStyle(e).animationDelay)).toBe("1.5s");
    await expect(page.getByTestId("result-banner")).toHaveCount(0);
    await expect(page.getByTestId("dealer-card-1")).toHaveAttribute("data-card", "JD", { timeout: 8000 });
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 8000 });
  });

  test("Blackjack reparte las cartas una por una aunque la pantalla se redibuje", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 5);
    await page.goto("/juegos/blackjack");
    await expect(page.getByTestId("balance")).toBeVisible();
    await page.evaluate(() => {
      const w = window as unknown as { __deal?: Record<string, unknown> };
      const q = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`);
      const watcher = new MutationObserver(() => {
        if (!q("dealer-card-1")) return;
        watcher.disconnect();
        window.setTimeout(() => {
          // 250 ms después: ya llegó el saldo y la pantalla se redibujó
          w.__deal = {
            fourth: Number(getComputedStyle(q("dealer-card-1")!).opacity),
            third: Number(getComputedStyle(q("hand-0-card-1")!).opacity),
            fresh: ["hand-0-card-0", "dealer-card-0", "hand-0-card-1", "dealer-card-1"].map((id) => q(id)!.getAttribute("data-new")),
            status: q("status")!.textContent,
            banner: !!q("result-banner"),
          };
        }, 250);
      });
      watcher.observe(document.body, { subtree: true, childList: true });
    });
    await page.getByTestId("deal").click();
    const sample = await page.waitForFunction(() => (window as unknown as { __deal?: unknown }).__deal, undefined, { timeout: 20_000 });
    const at = (await sample.jsonValue()) as { fourth: number; third: number; fresh: string[]; status: string; banner: boolean };
    expect(at.fourth, "la cuarta carta todavía no debe verse").toBeLessThan(0.2);
    expect(at.third).toBeLessThan(0.2);
    expect(at.fresh).toEqual(["true", "true", "true", "true"]);
    expect(at.status).toContain("Repartiendo");
    expect(at.banner).toBe(false);
    const opacity = (id: string) => page.getByTestId(id).evaluate((e) => Number(getComputedStyle(e).opacity));
    await page.getByTestId("bj-table").screenshot({ path: `${SHOTS}/bj8-repartiendo.png` });
    await expect.poll(() => opacity("dealer-card-1"), { timeout: 5000 }).toBeGreaterThan(0.95);
    await expect(page.getByTestId("status")).not.toContainText("Repartiendo", { timeout: 8000 });
  });
});

// ------------------------------------------------------------------------------------------------ doble aprobación
async function adminLogin(browser: Browser, email: string, password: string) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: "https://localhost:8443", locale: "es-MX", viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
  const page = await context.newPage();
  await login(page, email, password);
  await expect(page).toHaveURL(/\/mfa$/);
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
  await expect(page.getByTestId("adjustments")).toBeVisible();
  return { context, page };
}

async function newRequest(page: Page, email: string, amount: string, reason: string) {
  await page.getByTestId("user-search").fill(email);
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(page.getByRole("cell", { name: email })).toBeVisible();
  await page.getByRole("button", { name: /^Ajustar créditos de/ }).first().click();
  await expect(page.getByTestId("adj-balance")).toBeVisible();
  await page.getByTestId("adj-amount").fill(amount);
  await expect(page.getByTestId("adj-submit")).toBeDisabled(); // el motivo es obligatorio
  await page.getByTestId("adj-reason").fill(reason);
  await page.getByTestId("adj-submit").click();
  await expect(page.getByTestId("adj-notice")).toContainText("OTRO administrador");
}

test.describe("H8 · doble aprobación en el panel", () => {
  test("crear, no poder aprobar desde la web, cancelar, rechazar y ver el historial", async ({ browser, page }) => {
    test.setTimeout(180_000);
    const victim = await player(page, 6);
    await page.goto("/billetera");
    const a = await adminLogin(browser, process.env.E2E_ADMIN3_EMAIL!, process.env.E2E_ADMIN3_PW!);
    const b = await adminLogin(browser, process.env.E2E_ADMIN4_EMAIL!, process.env.E2E_ADMIN4_PW!);
    const reason = `Compensación de prueba ${Date.now()} acordada con el jugador`;
    await newRequest(a.page, victim.email, "750", reason);

    const mine = a.page.getByTestId("adj-row").filter({ hasText: victim.email }).first();
    await mine.getByTestId("adj-open").click();
    await expect(a.page.getByTestId("adj-own")).toBeVisible();
    await expect(a.page.getByTestId("adj-approve")).toHaveCount(0);
    // aunque llame a la API directamente, el servidor lo impide
    const direct = await a.page.evaluate(async () => {
      const me = (await (await fetch("/api/v1/me")).json()) as { csrf_token: string };
      const list = (await (await fetch("/api/v1/admin/adjustments?status=pending")).json()) as { items: { id: string; payload_hash: string; can_cancel: boolean }[] };
      const q = list.items.find((x) => x.can_cancel)!;
      const r = await fetch(`/api/v1/admin/adjustments/${q.id}/approve`, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf_token }, body: JSON.stringify({ payload_hash: q.payload_hash }) });
      return { status: r.status, code: ((await r.json()) as { error?: { code: string } }).error?.code };
    });
    expect(direct).toEqual({ status: 409, code: "signature_required" });

    await b.page.reload();
    const theirs = b.page.getByTestId("adj-row").filter({ hasText: victim.email }).first();
    await theirs.getByTestId("adj-open").click();
    const detail = b.page.getByTestId("adj-detail");
    for (const text of [victim.email, "+750", reason, "Solicitud creada"]) await expect(detail).toContainText(text);
    // R1: la web no aprueba. No hay botón y las dos firmas figuran pendientes, con el comando para firmar fuera de la web
    await expect(b.page.getByTestId("adj-approve")).toHaveCount(0);
    await expect(b.page.getByTestId("adj-sig-request")).toContainText("pendiente");
    await expect(b.page.getByTestId("adj-sig-approval")).toContainText("pendiente");
    await expect(b.page.getByTestId("adj-command")).toContainText(/treasury sign --request [0-9a-f-]{36} --key/);
    // y el segundo administrador, con sesión y segundo factor válidos, tampoco puede aprobar por la API
    const other = await b.page.evaluate(async (motivo) => {
      const me = (await (await fetch("/api/v1/me")).json()) as { csrf_token: string };
      const list = (await (await fetch("/api/v1/admin/adjustments?status=pending")).json()) as { items: { id: string; reason: string; payload_hash: string }[] };
      const q = list.items.find((x) => x.reason === motivo)!;
      const r = await fetch(`/api/v1/admin/adjustments/${q.id}/approve`, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf_token }, body: JSON.stringify({ payload_hash: q.payload_hash }) });
      return { status: r.status, code: ((await r.json()) as { error?: { code: string } }).error?.code };
    }, reason);
    expect(other).toEqual({ status: 409, code: "signature_required" });
    await b.page.screenshot({ path: `${SHOTS}/adm-01-revision.png`, fullPage: true });
    await expect(b.page.getByTestId("adj-detail")).toHaveAttribute("data-status", "pending");

    await page.goto("/billetera");
    await expect(page.getByText("10,000").first()).toBeVisible(); // nada se movió
    // quien la creó la cancela desde la web
    await a.page.reload();
    await a.page.getByTestId("adj-row").filter({ hasText: victim.email }).first().getByTestId("adj-open").click();
    await a.page.getByTestId("adj-cancel").click();
    await expect(a.page.getByTestId("adj-detail")).toHaveAttribute("data-status", "cancelled");

    await newRequest(a.page, victim.email, "-300", `Segunda solicitud ${Date.now()} que será rechazada`);
    await b.page.reload();
    await b.page.getByTestId("adj-row").filter({ hasText: victim.email }).first().getByTestId("adj-open").click();
    await expect(b.page.getByTestId("adj-reject")).toBeDisabled();
    await b.page.getByTestId("adj-note").fill("No procede: falta el comprobante de la reclamación");
    let delayed = 0;
    await b.page.route(/\/api\/v1\/admin\/adjustments\?status=pending$/, async (route) => {
      delayed++;
      await new Promise((resolve) => setTimeout(resolve, 2000));
      await route.continue();
    });
    await b.page.getByTestId("adj-reject").click();
    await expect(b.page.getByTestId("adj-detail")).toHaveAttribute("data-status", "rejected");
    await expect.poll(() => delayed).toBeGreaterThan(0);
    await b.page.getByRole("tab", { name: "Aprobadas" }).click();
    await b.page.waitForTimeout(2600); // la respuesta atrasada ya llegó: no debe pisar la pestaña actual
    await expect(b.page.getByTestId("adj-row").first()).toHaveAttribute("data-status", "executed");
    for (const [tab, status] of [["Aprobadas", "executed"], ["Rechazadas", "rejected"]] as const) {
      await b.page.getByRole("tab", { name: tab }).click();
      await expect(b.page.getByTestId("adj-row").first()).toHaveAttribute("data-status", status);
    }
    await b.page.getByRole("tab", { name: "Historial completo" }).click();
    await expect(b.page.getByTestId("adj-row").filter({ hasText: victim.email })).toHaveCount(2);
    await b.page.screenshot({ path: `${SHOTS}/adm-02-historial.png`, fullPage: true });
    await page.goto("/billetera");
    await expect(page.getByText("10,000").first()).toBeVisible();
    await a.context.close();
    await b.context.close();
  });
});
