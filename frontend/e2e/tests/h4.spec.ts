import { createHash, createHmac } from "node:crypto";
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { login, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";
const digits = (s: string) => s.replace(/\D/g, "");
/** Compara los dígitos de un importe mostrado (el separador de miles depende del idioma del navegador). */
const credits = (loc: Locator, n: number) => expect.poll(async () => digits(await loc.innerText())).toBe(String(n));

type RoundJson = {
  id: string;
  state: string;
  bet: number;
  outcome: "win" | "lose";
  payout: number;
  net: number;
  result: { dice: [number, number]; sum: number };
  fairness: { commitment: string; nonce: number; seed_revealed: boolean };
};

const PLAYERS = JSON.parse(process.env.E2E_PLAYERS ?? "[]") as { email: string; password: string }[];

/** Jugadores preparados por ops/scripts/e2e.ps1 (el registro por la interfaz tiene límite por IP y la batería E2E ya lo agota). */
async function newPlayer(page: Page, _request: APIRequestContext, idx: number) {
  const p = PLAYERS[idx];
  expect(p, `falta el jugador de prueba ${idx}`).toBeTruthy();
  await login(page, p.email, p.password);
  await expect(page).toHaveURL(/\/perfil$/);
  return p.email;
}

async function openDice(page: Page) {
  await page.goto("/juegos/dados");
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("die-0")).toBeVisible();
}

/** Lanza una vez y devuelve el JSON que respondió el servidor. */
async function roll(page: Page): Promise<RoundJson> {
  const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/dados/rounds") && r.request().method() === "POST");
  await page.getByTestId("roll").click();
  const res = await waiting;
  expect(res.status()).toBe(200);
  return (await res.json()) as RoundJson;
}

// Réplica independiente (Node) de la especificación `vogel-rng-v1` para comprobar una ronda desde el navegador.
function replayDie(seed: Buffer, nonce: number, trace: number[][]): number[] {
  const prefix = Buffer.concat([Buffer.from("vogel-rng-v1"), Buffer.alloc(8)]);
  prefix.writeBigUInt64BE(BigInt(nonce), 12);
  let counter = 0;
  let buf = Buffer.alloc(0);
  const read = (n: number) => {
    while (buf.length < n) {
      const c = Buffer.alloc(8);
      c.writeBigUInt64BE(BigInt(counter++));
      buf = Buffer.concat([buf, createHmac("sha256", seed).update(Buffer.concat([prefix, c])).digest()]);
    }
    const out = buf.subarray(0, n);
    buf = buf.subarray(n);
    return out;
  };
  return trace.map(([n]) => {
    const bits = (n - 1).toString(2).length;
    const nbytes = Math.ceil(bits / 8);
    for (let i = 0; i < 1000; i++) {
      let v = 0;
      for (const b of read(nbytes)) v = v * 256 + b;
      v = v & ((1 << bits) - 1);
      if (v < n) return v;
    }
    throw new Error("flujo sin valor");
  });
}

test.describe("H4 · Dados (animaciones activas)", () => {
  test.use({ reducedMotion: "no-preference" });

  test("jugar de punta a punta: se agitan sin valor, ruedan al llegar el resultado del servidor y todo coincide", async ({ page, request }) => {
    const problems = watchConsole(page);
    await page.addInitScript(() => {
      // El navegador NUNCA debe generar azar para el juego: se cuenta cualquier uso de Math.random durante la tirada.
      (window as unknown as { __rnd: number }).__rnd = 0;
      const original = Math.random.bind(Math);
      Math.random = () => {
        (window as unknown as { __rnd: number }).__rnd += 1;
        return original();
      };
    });
    await newPlayer(page, request, 0);
    await page.getByRole("navigation", { name: "Principal" }).getByRole("link", { name: "Dados" }).click();
    await expect(page).toHaveURL(/\/juegos\/dados$/);
    await credits(page.getByTestId("balance"), 10000);
    await expect(page.getByTestId("history-empty")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/12-dados-escritorio.png`, fullPage: true });

    // vista previa de la selección (7 exacto: 6/36, ×5,82, pago 582, neto +482)
    await page.getByTestId("exact-7").click();
    await page.getByTestId("amount").fill("100");
    await expect(page.getByTestId("fact-prob")).toContainText("6/36");
    await expect(page.getByTestId("fact-mult")).toContainText("5.82");
    await credits(page.getByTestId("fact-gross"), 582);
    await credits(page.getByTestId("fact-net"), 482);

    // Se retrasa la respuesta del servidor para observar el estado «esperando» (sin ningún valor visible)
    await page.route("**/api/v1/games/dados/rounds", async (route) => {
      await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    const waiting = page.waitForResponse((r) => r.url().endsWith("/api/v1/games/dados/rounds"));
    const rndBefore = await page.evaluate(() => (window as unknown as { __rnd: number }).__rnd);
    await page.getByTestId("roll").click();
    await expect(page.getByTestId("dice-table")).toHaveAttribute("data-phase", "pending");
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-state", "pending");
    await expect(page.getByTestId("result-banner")).toHaveCount(0); // todavía NO existe ningún resultado
    await expect(page.getByTestId("roll")).toBeDisabled();
    const res = await waiting;
    const round = (await res.json()) as RoundJson;

    // Llega el resultado del servidor: ruedan (landing) y se detienen EXACTAMENTE en sus caras
    await expect(page.getByTestId("dice-table")).toHaveAttribute("data-phase", /landing|result/);
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-face", String(round.result.dice[0]));
    await expect(page.getByTestId("die-1")).toHaveAttribute("data-face", String(round.result.dice[1]));
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 8000 });
    await expect(page.getByTestId("dice-table")).toHaveAttribute("data-phase", "result");
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-state", "resting");
    await expect(page.getByTestId("result-banner")).toHaveAttribute("data-outcome", round.outcome);
    await expect(page.getByTestId("result-sum")).toHaveText(String(round.result.sum));
    expect(round.result.sum).toBe(round.result.dice[0] + round.result.dice[1]);
    await expect(page.getByTestId("result-text")).toContainText(round.outcome === "win" ? "Ganaste" : "Perdiste");
    // pagos y saldo: exactamente lo que dice el servidor y la tabla (7 exacto → ×5,82)
    expect(round.payout).toBe(round.outcome === "win" ? 582 : 0);
    expect(round.net).toBe(round.payout - 100);
    await credits(page.getByTestId("balance"), 10000 - 100 + round.payout);
    const rndAfter = await page.evaluate(() => (window as unknown as { __rnd: number }).__rnd);
    expect(rndAfter - rndBefore, "el navegador no debe usar Math.random en la tirada").toBe(0);

    // historial y estadísticas se actualizan con registros reales
    await expect(page.getByTestId("history-row")).toHaveCount(1);
    const row = page.getByTestId("history-row").first();
    await expect(row).toHaveAttribute("data-outcome", round.outcome);
    await expect(row).toContainText(`suma ${round.result.sum}`);
    await expect(row).toContainText("Suma = 7");
    await expect(row).toContainText(round.id.slice(0, 8));
    await expect(row).toContainText("Comprometida");
    await expect(page.getByTestId("stat-played")).toHaveText("1");
    await credits(page.getByTestId("stat-bet"), 100);
    await credits(page.getByTestId("stat-paid"), round.payout);
    await page.screenshot({ path: `${SHOTS}/13-dados-resultado.png`, fullPage: true });
    await page.unroute("**/api/v1/games/dados/rounds");

    // la billetera muestra los mismos movimientos
    await page.goto("/billetera");
    await credits(page.getByTestId("balance-available"), 10000 - 100 + round.payout);
    await expect(page.getByTestId("history-item").first()).toContainText(/Apuesta liquidada/);
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("el compromiso se ve ANTES de jugar y al revelar la semilla la ronda se verifica de forma independiente", async ({ page, request }) => {
    await newPlayer(page, request, 1);
    await openDice(page);
    await page.getByTestId("show-commitment").click();
    const commitmentText = await page.getByTestId("seed-commitment").innerText();
    const commitment = /([0-9a-f]{64})/.exec(commitmentText)?.[1] ?? "";
    expect(commitment).toHaveLength(64);
    await page.getByTestId("amount").fill("100");
    const r1 = await roll(page);
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 8000 });
    expect(r1.fairness.commitment).toBe(commitment); // el compromiso que el jugador ya conocía
    const r2Promise = (async () => {
      await expect(page.getByTestId("roll")).toBeEnabled();
      return roll(page);
    })();
    const r2 = await r2Promise;
    await expect(page.getByTestId("history-row")).toHaveCount(2, { timeout: 10000 });
    expect([r1.fairness.nonce, r2.fairness.nonce]).toEqual([0, 1]);

    await page.getByTestId("reveal-seed").click();
    await expect(page.getByTestId("seed-revealed")).toBeVisible();
    const seedHex = /([0-9a-f]{64})/.exec(await page.getByTestId("seed-revealed").innerText())?.[1] ?? "";
    expect(createHash("sha256").update(Buffer.from(seedHex, "hex")).digest("hex")).toBe(commitment);
    await expect(page.getByTestId("history-row").first()).toContainText("Verificable");
    // prueba de una ronda desde la interfaz y repetición independiente de los dados
    await page.getByTestId("history-row").last().getByRole("button", { name: "prueba" }).click();
    const proof = JSON.parse(await page.getByRole("textbox", { name: "Prueba de la ronda" }).inputValue()) as {
      seed: string; commitment: string; nonce: number; rng_trace: number[][]; result: { dice: number[] };
    };
    expect(proof.seed).toBe(seedHex);
    expect(proof.commitment).toBe(commitment);
    const rolled = replayDie(Buffer.from(proof.seed, "hex"), proof.nonce, proof.rng_trace).map((v) => v + 1);
    expect(rolled).toEqual(proof.result.dice);
    expect(rolled).toEqual(r1.result.dice); // la ronda más antigua es la primera
  });
});

test.describe("H4 · Dados (movimiento reducido del sistema)", () => {
  test("con movimiento reducido el resultado aparece de inmediato y coincide con el servidor", async ({ page, request }) => {
    expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
    await newPlayer(page, request, 2);
    await openDice(page);
    await page.getByTestId("mode-over").click();
    await page.getByTestId("over-9").click();
    await page.getByTestId("chip-500").click();
    await expect(page.getByTestId("fact-prob")).toContainText("6/36");
    const round = await roll(page);
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 3000 });
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-face", String(round.result.dice[0]));
    await expect(page.getByTestId("die-1")).toHaveAttribute("data-face", String(round.result.dice[1]));
    expect(round.outcome === "win").toBe(round.result.sum > 9);
    expect(round.payout).toBe(round.outcome === "win" ? Math.floor((500 * 582) / 100) : 0);
    await credits(page.getByTestId("balance"), 10000 - 500 + round.payout);
  });
});

test.describe("H4 · Dados (validaciones, doble clic y seguridad)", () => {
  test("selecciones y montos inválidos no se pueden lanzar; el doble clic es UNA sola apuesta", async ({ page, request }) => {
    await newPlayer(page, request, 3);
    await openDice(page);
    // rango contradictorio
    await page.getByTestId("mode-range").click();
    await page.getByTestId("range-low").selectOption("9");
    await page.getByTestId("range-high").selectOption("5");
    await expect(page.getByTestId("selection-error")).toContainText("menor");
    await expect(page.getByTestId("roll")).toBeDisabled();
    // rango demasiado probable (3–12 = 35/36)
    await page.getByTestId("range-low").selectOption("3");
    await page.getByTestId("range-high").selectOption("12");
    await expect(page.getByTestId("selection-error")).toContainText("demasiado probable");
    await expect(page.getByTestId("roll")).toBeDisabled();
    // «mayor que 2» y «menor que 12» no están permitidos
    await page.getByTestId("mode-over").click();
    await expect(page.getByTestId("over-2")).toBeDisabled();
    await expect(page.getByTestId("over-3")).toBeDisabled();
    await page.getByTestId("mode-under").click();
    await expect(page.getByTestId("under-12")).toBeDisabled();
    // montos
    await page.getByTestId("mode-exact").click();
    for (const bad of ["50", "99", "5001", "20000", ""]) {
      await page.getByTestId("amount").fill(bad);
      await expect(page.getByTestId("roll")).toBeDisabled();
      await expect(page.getByTestId("amount-help")).not.toHaveText(/Créditos virtuales/);
    }
    await page.getByTestId("amount").fill("12abc"); // solo dígitos
    await expect(page.getByTestId("amount")).toHaveValue("12");
    // doble clic rápido: una sola ronda en el servidor
    await page.getByTestId("amount").fill("100");
    await page.getByTestId("roll").dblclick();
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 10000 });
    await page.waitForTimeout(500);
    await expect(page.getByTestId("history-row")).toHaveCount(1);
    await expect(page.getByTestId("stat-played")).toHaveText("1");
  });

  test("las reglas se abren con tablas, y el navegador no puede forzar resultados ni pagos", async ({ page, request }) => {
    await newPlayer(page, request, 4);
    await openDice(page);
    await page.getByTestId("open-rules").click();
    const dlg = page.getByTestId("rules-dialog");
    await expect(dlg).toBeVisible();
    await expect(dlg).toContainText("dos dados de seis caras");
    await expect(dlg.getByTestId("rules-table")).toContainText("Formas");
    await dlg.getByRole("button", { name: "Cerrar" }).click();
    await expect(dlg).not.toBeVisible();

    const out = await page.evaluate(async () => {
      const me = (await (await fetch("/api/v1/me")).json()) as { csrf_token: string };
      const post = async (body: unknown, key: string) => {
        const r = await fetch("/api/v1/games/dados/rounds", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf_token, "Idempotency-Key": key },
          body: JSON.stringify(body),
        });
        return { status: r.status, text: await r.text() };
      };
      const base = { variant_id: "suma_2d6", bet: 100, params: { mode: "exact", value: 7 } };
      return {
        forcedResult: await post({ ...base, result: { dice: [3, 4] } }, "e2e-forzar-resultado-1"),
        forcedPayout: await post({ ...base, payout: 999999 }, "e2e-forzar-pago-000001"),
        clientSeed: await post({ ...base, seed: "00".repeat(32) }, "e2e-semilla-cliente-01"),
        lowBet: await post({ ...base, bet: 99 }, "e2e-apuesta-baja-00001"),
        weirdMode: await post({ ...base, params: { mode: "pares", value: 7 } }, "e2e-modo-raro-0000001"),
        noCsrf: await (async () => {
          const r = await fetch("/api/v1/games/dados/rounds", { method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": "e2e-sin-csrf-00000001" }, body: JSON.stringify(base) });
          return { status: r.status, text: "" };
        })(),
      };
    });
    for (const [name, r] of Object.entries(out)) {
      expect([403, 422], `${name}: ${r.status} ${r.text}`).toContain(r.status);
      expect(r.text).not.toMatch(/Traceback|asyncpg|sqlalchemy|result_digest/);
    }
    await expect(page.getByTestId("stat-played")).toHaveText("0"); // ninguna ronda se creó
    // sin sesión la API de juegos exige autenticación
    const anon = await request.get("/api/v1/games");
    expect(anon.status()).toBe(401);
    const anonBet = await request.post("/api/v1/games/dados/rounds", { data: { variant_id: "suma_2d6", bet: 100, params: { mode: "exact", value: 7 } }, headers: { "Idempotency-Key": "e2e-anonimo-0000000001" } });
    expect([401, 403]).toContain(anonBet.status());
  });

  test("saldo insuficiente (50 créditos): la interfaz lo impide y el servidor también", async ({ page, request }) => {
    await newPlayer(page, request, 5);
    await openDice(page);
    await credits(page.getByTestId("balance"), 50);
    await page.getByTestId("amount").fill("100");
    await expect(page.getByTestId("roll")).toBeDisabled();
    await expect(page.getByTestId("amount-help")).toContainText("No tienes tantos créditos");
    // aunque se salte la interfaz, el servidor rechaza la apuesta y no crea ninguna ronda
    const r = await page.evaluate(async () => {
      const me = (await (await fetch("/api/v1/me")).json()) as { csrf_token: string };
      const res = await fetch("/api/v1/games/dados/rounds", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf_token, "Idempotency-Key": "e2e-sin-saldo-00000001" },
        body: JSON.stringify({ variant_id: "suma_2d6", bet: 100, params: { mode: "exact", value: 7 } }),
      });
      return { status: res.status, body: await res.json() };
    });
    expect(r.status).toBe(409);
    expect(r.body.error.code).toBe("insufficient_funds");
    await page.reload();
    await credits(page.getByTestId("balance"), 50);
    await expect(page.getByTestId("history-empty")).toBeVisible();
  });
});

test.describe("H4 · Dados en teléfono", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, reducedMotion: "no-preference" });

  test("la mesa cabe en la pantalla, se puede apostar y no hay desbordamiento", async ({ page, request }) => {
    const problems = watchConsole(page);
    await newPlayer(page, request, 6);
    await openDice(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    for (const id of ["die-0", "die-1"]) {
      const box = await page.getByTestId(id).boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(390);
    }
    await page.screenshot({ path: `${SHOTS}/movil-dados.png`, fullPage: true });
    await page.getByTestId("mode-range").tap();
    await page.getByTestId("range-low").selectOption("6");
    await page.getByTestId("range-high").selectOption("8");
    await page.getByTestId("chip-250").tap();
    const round = await roll(page);
    await expect(page.getByTestId("result-banner")).toBeVisible({ timeout: 8000 });
    await expect(page.getByTestId("die-0")).toHaveAttribute("data-face", String(round.result.dice[0]));
    expect(round.outcome === "win").toBe(round.result.sum >= 6 && round.result.sum <= 8);
    await page.getByTestId("history-row").first().scrollIntoViewIfNeeded();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: `${SHOTS}/movil-dados-resultado.png`, fullPage: true });
    expect(problems, problems.join("\n")).toEqual([]);
  });
});
