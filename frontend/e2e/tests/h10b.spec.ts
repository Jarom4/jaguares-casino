/** Corrección visual de H10: vuelo y cobro de Crash. */
import { expect, test, type Page, type Response } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];
const FIRST = 56; // 48..55 H10
const VIEWPORTS = [
  [320, 640], [360, 740], [375, 667], [390, 844], [414, 896], [430, 932], [768, 1024], [1024, 768], [1280, 720], [1440, 900],
] as const;

async function player(page: Page, idx: number) {
  const p = PLAYERS[FIRST + idx];
  expect(p, `falta el jugador de prueba ${FIRST + idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
}
const post = (page: Page, re: RegExp) => page.waitForResponse((r: Response) => re.test(r.url()) && r.request().method() === "POST");
const noOverflow = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), "desbordamiento horizontal").toBeLessThanOrEqual(0);

type Rects = Record<string, number[]>;
/** Posición (en el documento) y tamaño de los elementos que no deben moverse, más el desplazamiento y el alto de la página. */
async function layout(page: Page, selectors: Record<string, string>): Promise<Rects> {
  await page.mouse.move(1, 1);
  await page.waitForTimeout(700); // terminan las animaciones de volteo y aparición
  return page.evaluate((list) => {
    const out: Record<string, number[]> = { pagina: [Math.round(scrollY), document.documentElement.scrollHeight] };
    for (const [name, selector] of Object.entries(list)) {
      document.querySelectorAll(selector).forEach((e, i) => {
        const r = (e as HTMLElement).getBoundingClientRect();
        out[`${name}${i || ""}`] = [r.x, r.y + scrollY, r.width, r.height].map((v) => Math.round(v * 2) / 2);
      });
    }
    return out;
  }, selectors);
}
function expectSame(a: Rects, b: Rects, state: string) {
  const moved = Object.keys(a).filter((k) => !b[k] || a[k].some((v, i) => Math.abs(v - b[k][i]) > 0.5));
  expect(moved.map((k) => `${k}: ${a[k]} -> ${b[k]}`), `se movió algo en «${state}»`).toEqual([]);
}

// ================================================================================================ CRASH
type Crash = { id: string; state: string; phase: string; bet: number; auto_cashout_x100: number | null; elapsed_ms: number; multiplier_x100: number | null; crash_x100: number | null; cashed_x100: number | null; close: string | null; payout: number | null; net: number | null; replayed: boolean };

const msForTick = (x100: number) => {
  let n = 0;
  while (Math.floor(100 * Math.pow(1.003, n)) < x100) n++;
  return n * 50;
};

type Scene = { state: string; value: number; plane: number[]; scale: number[]; w: number; h: number };
const scene = (page: Page): Promise<Scene> =>
  page.getByTestId("curve").evaluate((c: HTMLCanvasElement) => ({
    state: c.dataset.state ?? "",
    value: Number(c.dataset.value),
    plane: (c.dataset.plane ?? "").split(",").map(Number),
    scale: (c.dataset.scale ?? "").split(",").map(Number),
    w: c.clientWidth,
    h: c.clientHeight,
  }));

/** El avión entero dentro del lienzo, sin chocar con las cifras; y texto de las cifras sin recortes. */
async function planeClean(page: Page, context: string) {
  const s = await scene(page);
  const [x, y, length] = s.plane;
  expect(x - length / 2, `${context}: avión cortado a la izquierda`).toBeGreaterThanOrEqual(-1);
  expect(x + length / 2, `${context}: avión cortado a la derecha`).toBeLessThanOrEqual(s.w + 1);
  expect(y - length * 0.27, `${context}: avión cortado arriba`).toBeGreaterThanOrEqual(-1);
  expect(y + length * 0.27, `${context}: avión cortado abajo`).toBeLessThanOrEqual(s.h + 1);
  const hud = await page.evaluate(() => {
    const canvas = document.querySelector('[data-testid="curve"]')!.getBoundingClientRect();
    const parts = [...document.querySelectorAll('[data-testid="hud"] > *')].map((e) => {
      const range = document.createRange();
      range.selectNodeContents(e);
      const r = range.getBoundingClientRect();
      return { l: r.left - canvas.left, r: r.right - canvas.left, t: r.top - canvas.top, b: r.bottom - canvas.top };
    });
    return parts.filter((p) => p.r > p.l + 4);
  });
  for (const p of hud) {
    expect(p.r, `${context}: cifras fuera del lienzo`).toBeLessThanOrEqual(s.w + 1);
    const overlap = x - length * 0.46 < p.r && x + length * 0.46 > p.l && y - length * 0.2 < p.b && y + length * 0.2 > p.t;
    expect(overlap, `${context}: el avión tapa las cifras (${JSON.stringify(p)} / ${s.plane})`).toBe(false);
  }
}

/** El avión está EXACTAMENTE en el punto (tiempo de la curva, multiplicador) confirmado. */
async function planeAt(page: Page, x100: number) {
  if ((await scene(page)).state === "crashed") await page.waitForTimeout(900);
  const s = await scene(page);
  const [xMax, yMax, left, right, top, bottom] = s.scale;
  const expectedX = left + (msForTick(x100) / xMax) * (right - left);
  const expectedY = bottom - ((x100 / 100 - 1) / (yMax - 1)) * (bottom - top);
  expect(s.value).toBe(x100);
  expect(Math.abs(s.plane[0] - expectedX), `posición horizontal ${s.plane[0]} ≠ ${expectedX}`).toBeLessThanOrEqual(1);
  // en la caída el avión pierde 6 px de altura; en el cobro queda en el punto exacto
  const drop = s.state === "crashed" ? 6 : 0;
  expect(Math.abs(s.plane[1] - drop - expectedY), `posición vertical ${s.plane[1]} ≠ ${expectedY}`).toBeLessThanOrEqual(1);
}

/** Graba cada cuadro del lienzo (estado y valor dibujado). */
async function record(page: Page) {
  await page.evaluate(() => {
    const frames: [string, number, number][] = [];
    (window as unknown as { __frames: typeof frames }).__frames = frames;
    const tick = () => {
      const c = document.querySelector<HTMLCanvasElement>('[data-testid="curve"]');
      const visible = !!c && c.clientHeight > 100 && getComputedStyle(c).visibility !== "hidden";
      frames.push([visible ? (c!.dataset.state ?? "") : "SIN LIENZO", visible ? Number(c!.dataset.value) : -1, performance.now()]);
      if (frames.length < 4_000) requestAnimationFrame(tick);
    };
    tick();
  });
}
const frames = (page: Page) => page.evaluate(() => (window as unknown as { __frames: [string, number, number][] }).__frames);

const base = (over: Partial<Crash>): Crash => ({ id: "00000000-0000-4000-8000-0000000000c1", state: "RESERVED", phase: "flying", bet: 100, auto_cashout_x100: null, elapsed_ms: 0, multiplier_x100: null, crash_x100: null, cashed_x100: null, close: null, payout: null, net: null, replayed: false, ...over });
const cashedAt = (c: number, crash: number, over: Partial<Crash> = {}): Crash => base({ state: "SETTLED", phase: "finished", cashed_x100: c, crash_x100: crash, close: "manual", payout: c, net: c - 100, ...over });
const crashedAt = (x: number, over: Partial<Crash> = {}): Crash => base({ state: "SETTLED", phase: "finished", crash_x100: x, close: "crash", payout: 0, net: -100, ...over });

/**
 * Sustituye SOLO en el navegador las respuestas de Crash para provocar casos exactos (la lógica real se prueba aparte
 * con el servidor real y en el backend). `flight()` es lo que contesta la consulta periódica.
 */
async function mockCrash(page: Page, script: { flight: () => Crash; cashout?: () => { status: number; body: unknown } }) {
  await page.route(/\/api\/v1\/crash\//, async (route) => {
    const url = route.request().url();
    const method = route.request().method();
    if (url.endsWith("/active")) return route.fulfill({ json: { round: null } });
    if (url.endsWith("/cashout")) {
      const r = script.cashout!();
      return route.fulfill({ status: r.status, json: r.body as object });
    }
    if (method === "POST") return route.fulfill({ json: base({ phase: "countdown", elapsed_ms: -900 }) });
    return route.fulfill({ json: script.flight() });
  });
}
const flying = (ms: number, over: Partial<Crash> = {}) => base({ phase: "flying", elapsed_ms: ms, multiplier_x100: 100, ...over });
const arrived = (page: Page) => expect(page.getByTestId("crash")).toHaveAttribute("data-arrived", "true", { timeout: 20_000 });

test.describe("Corrección H10 · Crash", () => {
  test("cobro REAL: el avión no desaparece, recorre hasta el multiplicador del servidor y se queda ahí", async ({ page }) => {
    test.setTimeout(200_000);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    const errors = watchConsole(page);
    await player(page, 4);
    await page.goto("/juegos/crash");
    await expect(page.getByTestId("curve")).toBeVisible();
    await expect(page.getByTestId("hud")).toContainText("ESPERANDO TU APUESTA");
    await page.getByTestId("screen").screenshot({ path: `${SHOTS}/fix-crash-1-espera.png` });
    const parts = { saldo: '[data-testid="balance"]', estado: '[data-testid="status"]', pantalla: '[data-testid="screen"]', recientes: '[data-testid="past"]', barra: '[data-testid="play-dock"]', apuesta: '[data-testid="bet-select"]', auto: '[data-testid="auto-input"]', boton: ".cr-dock .sl-spin", resultado: '[data-testid="result-area"]' };
    const still = await layout(page, parts);
    let done: Crash | null = null;
    let shots = false;
    for (let i = 0; i < 12 && !done; i++) {
      await page.getByTestId("bet").click();
      await expect(page.getByTestId("crash")).toHaveAttribute("data-mode", "countdown");
      if (!shots) await page.getByTestId("screen").screenshot({ path: `${SHOTS}/fix-crash-2-cuenta-atras.png` });
      await page.waitForFunction(
        () => {
          const root = document.querySelector('[data-testid="crash"]')!;
          const value = Number(document.querySelector<HTMLCanvasElement>('[data-testid="curve"]')!.dataset.value);
          return root.getAttribute("data-phase") === "finished" || (root.getAttribute("data-mode") === "flying" && value >= 125);
        },
        undefined,
        { timeout: 45_000, polling: 50 },
      );
      if ((await page.getByTestId("crash").getAttribute("data-phase")) === "finished") continue; // cayó antes: otra ronda
      expectSame(still, await layout(page, parts), "en vuelo");
      if (!shots) {
        await planeClean(page, "vuelo real");
        await page.getByTestId("screen").screenshot({ path: `${SHOTS}/fix-crash-3-vuelo.png` });
        shots = true;
      }
      if ((await page.getByTestId("crash").getAttribute("data-phase")) === "finished") continue;
      await record(page);
      // espera ACOTADA: si el avión cae justo antes del clic no hay petición, y sin límite la prueba se quedaba colgada
      const waiting = page.waitForResponse((r) => /\/crash\/rounds\/[0-9a-f-]+\/cashout$/.test(r.url()) && r.request().method() === "POST", { timeout: 10_000 }).catch(() => null);
      await page.getByTestId("cashout").click({ timeout: 3_000 }).catch(() => undefined);
      const response = await waiting;
      if (!response || !response.ok()) continue;
      const body = (await response.json()) as Crash;
      if (body.close !== "manual") continue;
      done = body;
    }
    expect(done, "no se logró un cobro manual en 12 rondas").not.toBeNull();
    const c = done!.cashed_x100!;
    await expect(page.getByTestId("status")).toContainText(`Cobro confirmado en ${(c / 100).toFixed(2)}×`);
    await arrived(page);
    await planeAt(page, c);
    await expect(page.getByTestId("final-multiplier")).toHaveText(`${(c / 100).toFixed(2)}×`);
    expect((await scene(page)).state).toBe("cashed");
    expect(done!.payout).toBe((done!.bet * c) / 100);
    expect(c).toBeLessThanOrEqual(done!.crash_x100!);
    // cuadro por cuadro: el lienzo nunca desaparece; tras confirmarse el cobro avanza sin retroceder y sin pasarse
    const seen = await frames(page);
    expect(seen.filter((f) => f[0] === "SIN LIENZO")).toEqual([]);
    const start = seen.findIndex((f) => f[0] === "landing" || f[0] === "cashed");
    expect(start).toBeGreaterThanOrEqual(0);
    const after = seen.slice(start);
    expect(after.every((f) => f[0] === "landing" || f[0] === "cashed")).toBe(true);
    const before = seen[Math.max(0, start - 1)][1];
    for (const [, value] of after) expect(value).toBeLessThanOrEqual(Math.max(c, before));
    for (let i = 1; i < after.length; i++) if (before <= c) expect(after[i][1]).toBeGreaterThanOrEqual(after[i - 1][1]);
    // el resultado permanece a la vista
    await page.waitForTimeout(2_500);
    await planeAt(page, c);
    await planeClean(page, "cobrado");
    expectSame(still, await layout(page, parts), "cobrado");
    await page.getByTestId("screen").screenshot({ path: `${SHOTS}/fix-crash-4-cobrado.png` });
    // la siguiente ronda no borra de golpe el resultado anterior
    await page.getByTestId("bet").click();
    await expect(page.getByTestId("previous")).toContainText(`cobraste en ${(c / 100).toFixed(2)}×`);
    expectSame(still, await layout(page, parts), "preparando la siguiente");
    expect(errors, errors.join("\n")).toEqual([]);
  });

  test("manda el servidor: si el dibujo iba adelantado, el avión retrocede al multiplicador confirmado", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 5);
    // el vuelo se dibuja ya cerca de 3.00×, pero el servidor confirma el cobro en 1.50×
    await mockCrash(page, { flight: () => flying(msForTick(300)), cashout: () => ({ status: 200, body: cashedAt(150, 600) }) });
    await page.goto("/juegos/crash");
    await page.getByTestId("bet").click();
    await expect.poll(async () => (await scene(page)).value, { timeout: 15_000 }).toBeGreaterThan(250);
    await page.getByTestId("cashout").click();
    await arrived(page);
    await planeAt(page, 150);
    await expect(page.getByTestId("final-multiplier")).toHaveText("1.50×");
    await expect(page.getByTestId("result-banner")).toContainText("la curva cayó en 6.00×");
  });

  test("manda el servidor: cobra en 2.35× aunque la caída posterior sea 6.00×", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 5);
    await mockCrash(page, { flight: () => flying(msForTick(180)), cashout: () => ({ status: 200, body: cashedAt(235, 600) }) });
    await page.goto("/juegos/crash");
    await page.getByTestId("bet").click();
    await expect.poll(async () => (await scene(page)).value, { timeout: 15_000 }).toBeGreaterThan(150);
    await record(page);
    await page.getByTestId("cashout").click();
    await arrived(page);
    await planeAt(page, 235);
    const seen = await frames(page);
    const landing = seen.filter((f) => f[0] === "landing");
    expect(landing.length, "no hubo recorrido hasta el punto de cobro").toBeGreaterThan(3);
    expect(Math.max(...seen.map((f) => f[1]))).toBe(235);
  });

  test("cobro tardío: se muestra la caída, nunca un cobro", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 5);
    let late = false;
    await mockCrash(page, {
      flight: () => (late ? crashedAt(180) : flying(msForTick(165))),
      cashout: () => {
        late = true;
        return { status: 409, body: { error: { code: "too_late", message: "Tu cobro llegó después de la caída." } } };
      },
    });
    await page.goto("/juegos/crash");
    await page.getByTestId("bet").click();
    await expect.poll(async () => (await scene(page)).value, { timeout: 15_000 }).toBeGreaterThan(150);
    await record(page);
    await page.getByTestId("cashout").click();
    await arrived(page);
    await planeAt(page, 180);
    expect((await scene(page)).state).toBe("crashed");
    expect((await frames(page)).filter((f) => f[0] === "cashed" || f[0] === "SIN LIENZO")).toEqual([]);
    await expect(page.getByTestId("status")).toContainText("Cayó en 1.80×");
    await expect(page.getByTestId("late")).toBeVisible(); // aviso fuera del vuelo
    await expect(page.getByTestId("hud")).not.toContainText("COBRADO");
    await page.getByTestId("screen").screenshot({ path: `${SHOTS}/fix-crash-5-caida.png` });
  });

  test("auto-cobro: no se da por cobrado hasta que el servidor lo confirma", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await player(page, 5);
    let stage = 0;
    await mockCrash(page, {
      flight: () =>
        stage === 0 ? flying(msForTick(170), { auto_cashout_x100: 200 }) : stage === 1 ? base({ phase: "closing", auto_cashout_x100: 200, elapsed_ms: msForTick(200) + 500 }) : cashedAt(200, 450, { close: "auto", auto_cashout_x100: 200 }),
    });
    await page.goto("/juegos/crash");
    await page.getByTestId("auto-input").fill("2.00");
    await page.getByTestId("bet").click();
    await expect.poll(async () => (await scene(page)).value, { timeout: 15_000 }).toBeGreaterThan(150);
    stage = 1;
    await expect(page.getByTestId("hud")).toContainText("CONFIRMANDO");
    await expect.poll(async () => (await scene(page)).value).toBe(200);
    // R-06: al alcanzar el valor el dibujo puede estar terminando el recorrido («landing») antes de quedarse esperando
    await expect.poll(async () => (await scene(page)).state).toBe("holding");
    await expect(page.getByTestId("hud")).not.toContainText("COBRADO");
    await expect(page.getByTestId("result-banner")).toHaveCount(0);
    stage = 2;
    await expect(page.getByTestId("hud")).toContainText("COBRADO");
    await arrived(page);
    await planeAt(page, 200);
  });

  test("doble y triple clic en cobrar: una sola solicitud", async ({ page }) => {
    await player(page, 5);
    let count = 0;
    await mockCrash(page, { flight: () => flying(msForTick(140)), cashout: () => (count++, { status: 200, body: cashedAt(141, 300) }) });
    await page.goto("/juegos/crash");
    await page.getByTestId("bet").click();
    await expect(page.getByTestId("cashout")).toBeEnabled({ timeout: 15_000 });
    await page.getByTestId("cashout").evaluate((b: HTMLButtonElement) => {
      b.click();
      b.click();
      b.click();
    });
    await arrived(page);
    expect(count).toBe(1);
  });

  for (const [width, height] of VIEWPORTS) {
    test(`avión, trayectoria y cifras sin cortes ni encimes · ${width}px`, async ({ page }) => {
      test.setTimeout(150_000);
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ reducedMotion: "no-preference" });
      const errors = watchConsole(page);
      await player(page, 6);
      let ms = msForTick(101);
      let finish: Crash | null = null;
      await mockCrash(page, { flight: () => finish ?? flying(ms) });
      await page.goto("/juegos/crash");
      await expect(page.getByTestId("bet")).toBeInViewport({ ratio: 0.99 });
      await noOverflow(page);
      await planeClean(page, "en espera");
      await page.getByTestId("bet").click();
      await expect(page.getByTestId("crash")).toHaveAttribute("data-mode", "flying", { timeout: 15_000 });
      for (const target of [112, 200, 735, 4_800, 99_000]) {
        ms = msForTick(target);
        await expect.poll(async () => (await scene(page)).value, { timeout: 15_000 }).toBeGreaterThanOrEqual(Math.floor(target * 0.93));
        await planeClean(page, `volando hacia ${target / 100}×`);
        await noOverflow(page);
      }
      await expect(page.getByTestId("screen")).toBeInViewport({ ratio: 0.99 });
      const dock = (await page.getByTestId("play-dock").boundingBox())!;
      const box = (await page.getByTestId("screen").boundingBox())!;
      expect(box.y + box.height, "la barra tapa el vuelo").toBeLessThanOrEqual(dock.y + 1);
      await expect(page.getByTestId("cashout")).toBeInViewport({ ratio: 0.99 });
      finish = cashedAt(99_000, 100_000, { bet: 100, payout: 99_000, net: 98_900 });
      await arrived(page);
      await planeAt(page, 99_000);
      const spill = await page.getByTestId("result-area").evaluate((e) => e.scrollHeight - e.clientHeight);
      expect(spill, "el resultado no cabe en su hueco").toBeLessThanOrEqual(0);
      await planeClean(page, "cobro de 990×");
      await noOverflow(page);
      await page.screenshot({ path: `${SHOTS}/fix-crash-${width}.png` });
      expect(errors, errors.join("\n")).toEqual([]);
    });
  }

  test("con movimiento reducido el punto confirmado aparece directo y con el avión", async ({ page }) => {
    await player(page, 7);
    await mockCrash(page, { flight: () => crashedAt(342) });
    await page.goto("/juegos/crash");
    await page.getByTestId("bet").click();
    await arrived(page);
    await planeAt(page, 342);
    await expect(page.getByTestId("final-multiplier")).toHaveText("3.42×");
  });
});
