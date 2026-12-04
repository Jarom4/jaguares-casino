/** Apuestas deportivas (Fase 2). Solo presentación: el servidor y la base validan cuota, horario, saldo y liquidación. */

export type Selection = "home" | "draw" | "away";

export type SportsOdds = { id: string; home: number; draw: number; away: number; bookmakers: number; fetched_at: string };

export type GoalSide = "over" | "under";

/** Ganador Y goles del mismo partido (p. ej. `home_over`): una sola selección con cuota propia que calcula el servidor. */
export type ComboSelection = `${Selection}_${GoalSide}`;

/** Una línea de más/menos goles. `modeled`: calculada a partir de la línea que publican las casas.
 *  `combo`: cuota de cada combinación ganador + goles con esta línea; si falta una, no se ofrece (imposible o sin valor). */
export type SportsTotals = {
  id: string;
  point_x100: number;
  over: number;
  under: number;
  bookmakers: number;
  modeled: boolean;
  combo: Partial<Record<ComboSelection, number>>;
};

export type Market = "h2h" | "totals" | "combo";
export type AnySelection = Selection | GoalSide | ComboSelection;

export type SportsEvent = {
  id: string;
  sport_key: string;
  league: string;
  home_team: string;
  away_team: string;
  commence_time: string;
  odds: SportsOdds;
  totals: SportsTotals[]; // varias líneas (0.5 a 6.5), de menor a mayor
};

export type SportsResult = {
  id: string;
  league: string;
  home_team: string;
  away_team: string;
  commence_time: string;
  home_score: number | null;
  away_score: number | null;
  result: Selection | null;
};

export type ProviderStatus = {
  provider: string;
  provider_url: string;
  configured: boolean;
  last_update: string | null;
  last_message: string | null;
};

export type SportsRules = {
  min_stake: number;
  max_stake: number;
  close_before_kickoff_seconds: number;
  void_after_hours: number;
  max_open_tickets: number;
  max_legs: number;
  max_total_odds_x100: number;
};

export type EventsResponse = {
  status: ProviderStatus;
  rules: SportsRules;
  events: SportsEvent[];
  results: SportsResult[];
  server_time: string;
};

export type Ticket = {
  id: string;
  status: "open" | "won" | "lost" | "void" | string;
  state: string;
  stake: number;
  selection: Selection;
  odds_x100: number;
  potential_payout: number;
  payout: number | null;
  created_at: string;
  resolved_at: string | null;
  event: {
    id: string;
    league: string;
    home_team: string;
    away_team: string;
    commence_time: string;
    home_score: number | null;
    away_score: number | null;
    result: Selection | null;
    voided: boolean;
  };
};

export type SlipLeg = {
  market: Market;
  selection: AnySelection;
  point_x100: number | null;
  odds_x100: number;
  status: "won" | "lost" | "void" | "pending";
  event: { id: string; league: string; home_team: string; away_team: string; commence_time: string; home_score: number | null; away_score: number | null };
};

export type Slip = {
  id: string;
  status: "open" | "won" | "lost" | "void";
  stake: number;
  payout: number | null;
  total_odds_x100: number;
  potential_payout: number;
  created_at: string;
  resolved_at: string | null;
  legs: SlipLeg[];
};

/** Producto exacto de cuotas ×100 (BigInt: con 8 selecciones no cabe en un número normal). */
function product(x100s: number[]): [bigint, bigint] {
  let num = BigInt(1);
  let den = BigInt(1);
  for (const o of x100s) {
    num *= BigInt(o);
    den *= BigInt(100);
  }
  return [num, den];
}

/** Momio combinado ×100, hacia abajo (como el servidor). */
export function totalOdds(x100s: number[]): number {
  const [num, den] = product(x100s);
  return Number((num * BigInt(100)) / den);
}

/** Pago posible: apuesta × producto exacto de cuotas, hacia abajo (como el servidor). */
export function slipPotential(stake: number, x100s: number[]): number {
  const [num, den] = product(x100s);
  return Number((BigInt(stake) * num) / den);
}

/** Texto de una selección: equipo, empate, «Más/Menos de 2.5 goles» o las dos cosas juntas. */
export function pickLabel(sel: AnySelection, point: number | null, ev: { home_team: string; away_team: string }): string {
  if (sel === "over") return `Más de ${goalLine(point ?? 0)} goles`;
  if (sel === "under") return `Menos de ${goalLine(point ?? 0)} goles`;
  if (sel.includes("_")) {
    const [res, side] = sel.split("_") as [Selection, GoalSide];
    const who = res === "draw" ? "Empate" : `Gana ${selectionLabel(res, ev)}`;
    return `${who} y ${side === "over" ? "más" : "menos"} de ${goalLine(point ?? 0)} goles`;
  }
  return selectionLabel(sel as Selection, ev);
}

/** Línea de goles para mostrar (250 -> "2.5"). */
export const goalLine = (x100: number): string => String(x100 / 100);

/** Cuota en centésimas -> texto decimal (215 -> "2.15"). */
export const odds = (x100: number): string => (x100 / 100).toFixed(2);

/** Mismo cálculo que el servidor (hacia abajo); solo informativo. */
export const potential = (stake: number, x100: number): number => Math.floor((stake * x100) / 100);

export function selectionLabel(sel: Selection, ev: { home_team: string; away_team: string }): string {
  return sel === "home" ? ev.home_team : sel === "away" ? ev.away_team : "Empate";
}

export const STATUS_LABEL: Record<string, string> = { open: "Abierto", won: "Ganado", lost: "Perdido", void: "Anulado (reembolsado)" };

const df = new Intl.DateTimeFormat("es-MX", { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
export const kickoff = (iso: string): string => df.format(new Date(iso));
