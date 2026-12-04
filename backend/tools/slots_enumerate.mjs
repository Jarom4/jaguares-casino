// Contraste INDEPENDIENTE de VOGEL SLOTS: recorre UNA POR UNA las 40^5 = 102 400 000 combinaciones de paradas.
// No usa nada del código Python: solo lee los DATOS públicos (tiras, líneas y premios) y evalúa con su propia lógica.
// Uso (Node 20+):  node slots_enumerate.mjs modelo.json  > resultado.json
import { readFileSync } from "node:fs";

const model = JSON.parse(readFileSync(process.argv[2], "utf8"));
const { strips, paylines, paytable } = model;
const names = Object.keys(paytable).concat(["bono"]);
const S = names.length; // 9
const WILD = names.indexOf("vogel");
const BONUS = names.indexOf("bono");
const L = strips[0].length;

// Tabla de valores de una línea para las 9^5 secuencias, con un algoritmo distinto al del juego: para CADA símbolo que
// puede pagar se cuenta cuántas posiciones seguidas lo cumplen y se toma el máximo.
const value = new Int32Array(S ** 5);
for (let code = 0; code < value.length; code++) {
  const line = [];
  for (let c = code, i = 0; i < 5; i++, c = Math.floor(c / S)) line.push(c % S);
  let best = 0;
  for (let target = 0; target < S; target++) {
    if (target === BONUS) continue;
    let run = 0;
    let real = target === WILD;
    for (const x of line) {
      if (x === target) {
        run++;
        real = true;
      } else if (x === WILD) run++;
      else break;
    }
    if (run >= 3 && real) best = Math.max(best, paytable[names[target]][run - 3]);
  }
  value[code] = best;
}

// Ventana de cada rodillo y parada.
const win = strips.map((strip) => {
  const t = [];
  for (let stop = 0; stop < L; stop++) t.push([0, 1, 2].map((row) => names.indexOf(strip[(stop + row) % L])));
  return t;
});
const hasBonus = win.map((reel) => reel.map((w) => (w.includes(BONUS) ? 1 : 0)));
const part = win.map((reel, r) => reel.map((w) => Int32Array.from(paylines, (rows) => w[rows[r]] * S ** r)));

const MAXU = 65536;
const hist = Array.from({ length: 6 }, () => new Float64Array(MAXU)); // hist[bonos][unidades de líneas] = combinaciones
const acc = [1, 2, 3, 4].map(() => new Int32Array(paylines.length));
let maxUnits = 0;
for (let a = 0; a < L; a++) {
  acc[0].set(part[0][a]);
  for (let b = 0; b < L; b++) {
    for (let i = 0; i < 20; i++) acc[1][i] = acc[0][i] + part[1][b][i];
    for (let c = 0; c < L; c++) {
      for (let i = 0; i < 20; i++) acc[2][i] = acc[1][i] + part[2][c][i];
      for (let d = 0; d < L; d++) {
        for (let i = 0; i < 20; i++) acc[3][i] = acc[2][i] + part[3][d][i];
        const k4 = hasBonus[0][a] + hasBonus[1][b] + hasBonus[2][c] + hasBonus[3][d];
        for (let e = 0; e < L; e++) {
          const p5 = part[4][e];
          let units = 0;
          for (let i = 0; i < 20; i++) units += value[acc[3][i] + p5[i]];
          hist[k4 + hasBonus[4][e]][units]++;
          if (units > maxUnits) maxUnits = units;
        }
      }
    }
  }
}

// ---------------------------------------------------------------- momentos exactos con enteros grandes
const gcd = (x, y) => (y === 0n ? (x < 0n ? -x : x) : gcd(y, x % y));
const frac = (n, d) => {
  const g = gcd(n, d) || 1n;
  return [n / g, d / g];
};
const add = ([a, b], [c, d]) => frac(a * d + c * b, b * d);
const mul = ([a, b], [c, d]) => frac(a * c, b * d);
const sub = (x, [c, d]) => add(x, [-c, d]);
const int = (n) => [BigInt(n), 1n];
const str = ([n, d]) => `${n}/${d}`;

const total = BigInt(L) ** 5n;
const sc = (k) => (model.scatter_multiplier[k] ?? 0) * 20;
const fs = (k) => model.free_spins[k] ?? 0;
const m = model.free_multiplier;

let wk = [0n, 0n, 0n, 0n, 0n, 0n];
let eB = 0n, eB2 = 0n, eS = 0n, eS2 = 0n, eN = 0n, eNN = 0n, eBS = 0n, eBN = 0n, eSN = 0n;
let hit = 0n, atLeastBet = 0n, aboveBet = 0n;
const buckets = { "0": 0n, "<1x": 0n, "1x": 0n, "1x-2x": 0n, "2x-5x": 0n, "5x-10x": 0n, "10x-50x": 0n, ">=50x": 0n };
const bucket = (x) => (x === 0 ? "0" : x < 20 ? "<1x" : x === 20 ? "1x" : x < 40 ? "1x-2x" : x < 100 ? "2x-5x" : x < 200 ? "5x-10x" : x < 1000 ? "10x-50x" : ">=50x");
const maxByK = [0, 0, 0, 0, 0, 0];
for (let k = 0; k <= 5; k++) {
  for (let u = 0; u <= maxUnits; u++) {
    if (!hist[k][u]) continue;
    const w = BigInt(hist[k][u]);
    const B = BigInt(u), s = BigInt(sc(k)), n = BigInt(fs(k));
    wk[k] += w;
    eB += w * B; eB2 += w * B * B; eS += w * s; eS2 += w * s * s; eN += w * n; eNN += w * n * (n - 1n);
    eBS += w * B * s; eBN += w * B * n; eSN += w * s * n;
    maxByK[k] = Math.max(maxByK[k], u);
    const direct = u + sc(k);
    if (direct > 0 || fs(k) > 0) hit += w;
    // una ronda con bono paga como mínimo 2 veces la apuesta (premio del bono), así que siempre supera la apuesta
    if (fs(k) > 0 || direct >= 20) atLeastBet += w;
    if (fs(k) > 0 || direct > 20) aboveBet += w;
    if (fs(k) === 0) buckets[bucket(u)] += w;
  }
}
const E = (x) => frac(x, total);
const mean = add(add(E(eB), E(eS)), mul(mul(int(m), E(eN)), E(eB)));
const second = add(
  add(add(E(eB2), mul(int(2), E(eBS))), E(eS2)),
  add(
    mul(mul(int(2 * m), add(E(eBN), E(eSN))), E(eB)),
    mul(int(m * m), add(mul(E(eN), E(eB2)), mul(E(eNN), mul(E(eB), E(eB))))),
  ),
);
const variance = sub(second, mul(mean, mean));
let maxRound = 0;
for (let k = 0; k <= 5; k++) if (wk[k] > 0n) maxRound = Math.max(maxRound, maxByK[k] + sc(k) + fs(k) * m * maxUnits);

console.log(JSON.stringify({
  combinations: total.toString(),
  mean_units: str(mean),
  rtp: str(mul(mean, [1n, 20n])),
  variance_units: str(variance),
  rtp_lines: str(mul(E(eB), [1n, 20n])),
  bonus_counts: wk.map(String),
  hit_combinations: hit.toString(),
  hit_frequency: str(frac(hit, total)),
  at_least_bet: str(frac(atLeastBet, total)),
  above_bet: str(frac(aboveBet, total)),
  buckets_without_bonus: Object.fromEntries(Object.entries(buckets).map(([k, v]) => [k, v.toString()])),
  max_line_units_one_spin: maxUnits,
  max_round_units_bound: maxRound,
}, null, 2));
