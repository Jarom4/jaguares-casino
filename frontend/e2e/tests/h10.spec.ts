import { expect, test, type Page, type Response } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 48; // 0..7 Dados, 8..15 Blackjack, 16..23 Ruleta, 24..31 Baccarat, 32..39 H8, 40..47 H9

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}
const num = async (page: Page, id: string) => Number(digits(await page.getByTestId(id).innerText()));
const fmt = (n: number) => new Intl.NumberFormat("en-US").format(n);
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
const post = (page: Page, re: RegExp) => page.waitForResponse((r: Response) => re.test(r.url()) && r.request().method() === "POST");
async function spyRandom(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { __rnd: number };
    w.__rnd = 0;
    const real = Math.random;
    Math.random = () => {
      w.__rnd++;
      return real();
    };
  });
}
const randomCalls = (page: Page) => page.evaluate(() => (window as unknown as { __rnd: number }).__rnd);

/** El elemento principal del juego y su botón deben verse a la vez, sin que la barra de juego tape el juego. */
async function stageAndButtonVisible(page: Page, stage: string, button: string) {
  await expect(page.getByTestId(button)).toBeInViewport({ ratio: 0.99 });
  await expect(page.getByTestId(stage)).toBeInViewport({ ratio: 0.99 });
  await expect
    .poll(
      async () => {
        const a = (await page.getByTestId(stage).boundingBox())!;
        const dock = (await page.getByTestId("play-dock").boundingBox())!;
        return Math.round(a.y + a.height - dock.y);
      },
      { message: `la barra de juego tapa ${stage}` },
    )
    .toBeLessThanOrEqual(1);
}

// ================================================================================================ CRASH
type Crash = { id: string; state: string; phase: string; bet: number; elapsed_ms: number; crash_x100: number | null; cashed_x100: number | null; close: string | null; payout: number | null; replayed: boolean };
const crashDone = (page: Page) => expect(page.getByTestId("crash")).toHaveAttribute("data-phase", "finished", { timeout: 60_000 });

/** Vigila TODAS las respuestas: el punto de caída no puede viajar mientras la curva vuela. */
function watchCrash(page: Page) {
  const seen: Crash[] = [];
  page.on("response", async (res) => {
    if (!res.url().includes("/api/v1/crash/") || !res.ok()) return;
    const body = (await res.json().catch(() => null)) as (Crash & { round?: Crash }) | null;
    const r = body?.round ?? body;
    if (r?.phase) seen.push(r);
  });
  return {
    seen,
    check() {
      for (const r of seen)
        if (r.phase === "countdown" || r.phase === "flying") {
          expect(r.crash_x100, "el punto de caída viajó antes de tiempo").toBeNull();
          expect(r.payout).toBeNull();
        }
    },
    final: (id: string) => seen.filter((r) => r.id === id && r.phase === "finished").at(-1)!,
  };
}

async function placeCrash(page: Page, auto: string): Promise<Crash> {
  await page.getByTestId("auto-input").fill(auto);
  const waiting = post(page, /\/api\/v1\/crash\/rounds$/);
  await page.getByTestId("bet").click();
  const res = await waiting;
  expect(res.status(), await res.text()).toBe(200);
  return (await res.json()) as Crash;
}

test.describe("H10 · Crash", () => {
  test("cuenta atrás, vuelo, cobro manual, caída, auto-cobro y verificación con el reloj del navegador alterado", async ({ page }) => {
    test.setTimeout(240_000);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    // reloj del navegador adelantado un día y con el cronómetro desplazado: no debe afectar a nada del dinero
    await page.addInitScript(() => {
      const realDate = Date.now.bind(Date);
      Date.now = () => realDate() + 86_400_000;
      const realPerf = performance.now.bind(performance);
      performance.now = () => realPerf() + 5_000_000;
    });
    const errors = watchConsole(page);
    await player(page, 4);
    await page.goto("/juegos/crash");
    await expect(page.getByTestId("bet")).toBeInViewport();
    await spyRandom(page);
    const watch = watchCrash(page);
    let manual = false;
    let shot = false;
    for (let i = 0; i < 10 && !manual; i++) {
      const before = await num(page, "balance");
      const r = await placeCrash(page, "3.00");
      expect(r.crash_x100).toBeNull();
      await expect(page.getByTestId("cashout")).toBeDisabled(); // cuenta atrás
      await expect(page.getByTestId("countdown")).toBeVisible();
      if (!shot) await page.getByTestId("crash").screenshot({ path: `${SHOTS}/cr-01-cuenta-atras.png` });
      // esperar a que vuele y cobrar pasando 1.10x (si cae antes, se repite)
      await page
        .waitForFunction(() => {
          const mode = document.querySelector('[data-testid="crash"]')?.getAttribute("data-mode");
          const live = Number(document.querySelector('[data-testid="live-multiplier"]')?.textContent?.replace(/[×,]/g, "") ?? 0);
          const phase = document.querySelector('[data-testid="crash"]')?.getAttribute("data-phase");
          return phase === "finished" || (mode === "flying" && live >= 1.1);
        }, undefined, { timeout: 40_000, polling: 100 });
      if ((await page.getByTestId("crash").getAttribute("data-phase")) !== "finished") {
        if (!shot) {
          await page.getByTestId("crash").screenshot({ path: `${SHOTS}/cr-02-en-vuelo.png` });
          shot = true;
        }
        await page.getByTestId("cashout").click({ timeout: 3_000 }).catch(() => undefined);
      }
      await crashDone(page);
      const done = watch.final(r.id) ?? (await page.evaluate(async (id) => (await (await fetch(`/api/v1/crash/rounds/${id}`)).json()) as Crash, r.id));
      expect(done.payout).toBe(done.cashed_x100 ? (done.bet * done.cashed_x100) / 100 : 0);
      if (done.cashed_x100) expect(done.cashed_x100).toBeLessThanOrEqual(done.crash_x100!);
      await expect(page.getByTestId("prize")).toHaveText(fmt(done.payout!));
      await expect.poll(() => num(page, "balance")).toBe(before - done.bet + done.payout!);
      await expect(page.getByTestId("history-row").first()).toHaveAttribute("data-round", r.id);
      if (done.close === "manual") {
        await page.getByTestId("crash").screenshot({ path: `${SHOTS}/cr-03-cobrado.png` });
        manual = true;
      }
    }
    expect(manual, "no se logró un cobro manual en 10 rondas").toBe(true);
    // auto-cobro bajo: se gana salvo caída casi inmediata
    let auto = false;
    let crashed = false;
    for (let i = 0; i < 14 && !(auto && crashed); i++) {
      const r = await placeCrash(page, auto ? "30" : "1.05");
      await crashDone(page);
      // R-06: la consulta periódica puede no haber visto todavía el estado final; entonces se le pregunta al servidor
      const done = watch.final(r.id) ?? (await page.evaluate(async (id) => (await (await fetch(`/api/v1/crash/rounds/${id}`)).json()) as Crash, r.id));
      if (done.close === "auto") {
        expect(done.cashed_x100).toBe(auto ? 3000 : 105);
        auto = true;
      }
      if (done.close === "crash") {
        expect(done.payout).toBe(0);
        await expect(page.getByTestId("status")).toContainText("Cayó en");
        await expect(page.getByTestId("final-multiplier")).toContainText((done.crash_x100! / 100).toFixed(2));
        await page.getByTestId("crash").screenshot({ path: `${SHOTS}/cr-04-caida.png` });
        crashed = true;
      }
    }
    expect(auto && crashed).toBe(true);
    watch.check();
    expect(watch.seen.some((r) => r.phase === "flying")).toBe(true);
    expect(await randomCalls(page)).toBe(0);
    await expect(page.getByTestId("past").locator("li").first()).toBeVisible();
    await page.getByTestId("reveal-seed").click();
    await page.getByTestId("history").getByRole("button", { name: "verificar" }).first().click();
    await expect(page.getByTestId("proof-box")).toContainText("verify_crash.py");
    await expect(page.getByLabel("Prueba de la ronda")).toHaveValue(/"status": "revealed"/);
    await page.screenshot({ path: `${SHOTS}/cr-05-pagina.png`, fullPage: true });
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("auto-cobro inválido, recarga en pleno vuelo y conexión cortada: la ronda sigue en el servidor", async ({ page }) => {
    test.setTimeout(180_000);
    await player(page, 5);
    await page.goto("/juegos/crash");
    await page.getByTestId("auto-input").fill("1.00");
    await expect(page.getByTestId("bet")).toBeDisabled();
    const before = await num(page, "balance");
    const r = await placeCrash(page, "1.50");
    await page.reload();
    await expect(page.getByTestId("crash")).toHaveAttribute("data-round", r.id);
    // se corta la conexión: sin consultas, el auto-cobro o la caída se aplican igual
    await page.route(/\/api\/v1\/crash\//, (route) => route.abort("connectionfailed"));
    await page.waitForTimeout(14_000);
    await page.unroute(/\/api\/v1\/crash\//);
    await crashDone(page);
    const done = await page.evaluate(async (id) => (await (await fetch(`/api/v1/crash/rounds/${id}`)).json()) as Crash, r.id);
    expect(["auto", "crash"]).toContain(done.close);
    expect(done.payout).toBe(done.close === "auto" ? (r.bet * 150) / 100 : 0);
    await page.reload();
    await expect.poll(() => num(page, "balance")).toBe(before - r.bet + done.payout!);
    await expect(page.getByTestId("history-row").first()).toHaveAttribute("data-round", r.id);
  });
});

// ================================================================================================ DISEÑO
const LAYOUT: [string, string, string][] = [["crash", "curve", "bet"]];

test.describe("H10 · diseño en cada pantalla", () => {
  for (const [width, height] of [[1280, 720], [820, 1000], [390, 740], [360, 740]] as const) {
    test(`Crash a ${width}px: sin desbordar, juego y botón visibles a la vez`, async ({ page }) => {
      test.setTimeout(150_000);
      await page.setViewportSize({ width, height });
      await player(page, width === 390 ? 6 : 7);
      for (const [game, stage, button] of LAYOUT) {
        await page.goto(`/juegos/${game}`);
        await expect(page.getByTestId("balance")).toBeVisible();
        if (await page.getByTestId(button).count()) await expect(page.getByTestId(button), `${game}: botón sin bajar`).toBeInViewport({ ratio: 0.99 });
        await noOverflow(page);
        await page.locator('section[aria-label^="Mesa"]').evaluate((el) => el.scrollIntoView({ block: "start" }));
        await page.waitForTimeout(500);
        await noOverflow(page);
        await stageAndButtonVisible(page, stage, button);
        const box = (await page.getByTestId(stage).boundingBox())!;
        expect(box.width, game).toBeGreaterThanOrEqual(Math.min(300, width - 60));
        expect(box.height).toBeGreaterThanOrEqual(220);
        await page.screenshot({ path: `${SHOTS}/${game}-vista-${width}.png` });
      }
    });
  }

  test("el menú solo ofrece los seis juegos y cabe en una fila a 1280 px", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await player(page, 7);
    await page.goto("/juegos/crash");
    const nav = page.getByRole("navigation", { name: "Principal", exact: true });
    for (const name of ["Dados", "Blackjack", "Ruleta", "Baccarat", "Póker", "Crash", "Billetera", "Clasificación", "Perfil"])
      await expect(nav.getByRole("link", { name })).toBeInViewport();
    for (const name of ["Slots", "Plinko", "Mines"]) await expect(nav.getByRole("link", { name })).toHaveCount(0);
    for (const path of ["/juegos/slots", "/juegos/plinko", "/juegos/mines", "/juegos/poker/mesas"]) expect((await page.request.get(path)).status(), path).toBe(404);
    await noOverflow(page);
    const heights = await nav.getByRole("link").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
    expect(Math.max(...heights)).toBeLessThanOrEqual(40);
    const out = (await page.locator("header").getByRole("button", { name: "Salir" }).boundingBox())!;
    expect(out.x + out.width).toBeLessThanOrEqual(1280);
    const last = (await nav.getByRole("link").last().boundingBox())!;
    expect(last.x + last.width).toBeLessThanOrEqual(out.x + 1);
  });
});
