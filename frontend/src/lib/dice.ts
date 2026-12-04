/**
 * Utilidades del juego de Dados. SOLO presentación: el servidor valida la apuesta, sortea los dados, calcula el pago y decide
 * el saldo. Aquí no hay ningún azar (no se usa Math.random) ni se calcula nada que el jugador pueda hacer valer.
 */

export type DiceMode = "exact" | "range" | "over" | "under";

export type DiceInfo = {
  dice: number;
  sides: number;
  combinations: number;
  ways: Record<string, number>;
  multiplier_cents: Record<string, number>;
  max_favorable: number;
  modes: DiceMode[];
  nominal_rtp: string;
  rounding: string;
};

export type CatalogItem = {
  game_id: string;
  variant_id: string;
  name: string;
  game_version: string;
  rules_version: string;
  paytable_version: string;
  min_bet: number;
  max_bet: number;
  instant: boolean;
  description: string;
  info: Partial<DiceInfo>;
};

export type DiceSelection =
  | { mode: "exact"; value: number }
  | { mode: "range"; low: number; high: number }
  | { mode: "over"; value: number }
  | { mode: "under"; value: number };

export type RoundOut = {
  id: string;
  state: string;
  game_id: string;
  variant_id: string;
  game_version: string;
  rules_version: string;
  paytable_version: string;
  bet: number;
  outcome: "win" | "lose" | null;
  result: { dice: [number, number]; sum: number; outcome: string } | null;
  payout: number | null;
  net: number | null;
  created_at: string;
  resolved_at: string | null;
  replayed: boolean;
  params: { mode: DiceMode; value: number | null; low: number | null; high: number | null } | null;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};

export type RoundsOut = { items: RoundOut[]; next_before: string | null };

export type DiceStats = {
  played: number;
  wins: number;
  losses: number;
  total_bet: number;
  total_paid: number;
  total_lost: number;
  net: number;
  not_played: number;
};

export type SeedOut = {
  scheme: string;
  seed_index: number;
  state: "ACTIVE" | "REVEALED";
  commitment: string;
  next_nonce: number;
  created_at: string;
  revealed_at: string | null;
  revealed_seed: string | null;
};

export const MODE_LABEL: Record<DiceMode, string> = {
  exact: "Suma exacta",
  range: "Rango de sumas",
  over: "Mayor que",
  under: "Menor que",
};

const SUMS = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];

/** Sumas que hacen ganar la selección (para MOSTRARLAS; el servidor es quien evalúa). */
export function winningSums(sel: DiceSelection): number[] {
  switch (sel.mode) {
    case "exact":
      return [sel.value];
    case "range":
      return SUMS.filter((s) => s >= sel.low && s <= sel.high);
    case "over":
      return SUMS.filter((s) => s > sel.value);
    case "under":
      return SUMS.filter((s) => s < sel.value);
  }
}

export function favorable(sel: DiceSelection, ways: Record<string, number>): number {
  return winningSums(sel).reduce((acc, s) => acc + (ways[String(s)] ?? 0), 0);
}

/** ¿La selección es aceptable según las reglas publicadas? (el servidor vuelve a comprobarlo) */
export function selectionError(sel: DiceSelection, info: Partial<DiceInfo>): string | null {
  const ways = info.ways;
  const max = info.max_favorable ?? 30;
  if (!ways) return "Cargando las reglas…";
  if (sel.mode === "range" && !(sel.low < sel.high)) return "En un rango, «desde» debe ser menor que «hasta».";
  const n = favorable(sel, ways);
  if (n < 1) return "Elige una suma posible.";
  if (n > max) return "Esa selección es demasiado probable: pagaría menos de lo apostado.";
  return null;
}

/** Pago bruto estimado (créditos enteros, con suelo), con la misma tabla publicada. Es una VISTA PREVIA. */
export function previewGross(bet: number, n: number, info: Partial<DiceInfo>): number | null {
  const m = info.multiplier_cents?.[String(n)];
  if (!m || !Number.isInteger(bet) || bet <= 0) return null;
  return Math.floor((bet * m) / 100);
}

export function selectionLabel(p: { mode: DiceMode; value?: number | null; low?: number | null; high?: number | null } | null): string {
  if (!p) return "—";
  switch (p.mode) {
    case "exact":
      return `Suma = ${p.value}`;
    case "range":
      return `Suma ${p.low}–${p.high}`;
    case "over":
      return `Suma > ${p.value}`;
    case "under":
      return `Suma < ${p.value}`;
  }
}

export function selectionToBody(sel: DiceSelection): Record<string, number | string> {
  return { ...sel };
}

export const FACE_GLYPH = (n: number): string => String.fromCodePoint(0x267f + n); // ⚀ ⚁ ⚂ ⚃ ⚄ ⚅

export const QUICK_BETS = [100, 250, 500, 1000, 5000];
