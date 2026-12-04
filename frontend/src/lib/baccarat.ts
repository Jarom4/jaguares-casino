/**
 * Utilidades de Baccarat. SOLO presentación: el servidor baraja con el CSPRNG, decide las terceras cartas, puntúa, elige
 * ganador y paga. Aquí no hay azar (sin Math.random) ni reglas que el jugador pueda hacer valer.
 */

export type BacSide = "player" | "banker" | "tie";

export type BacResult = {
  player: string[];
  banker: string[];
  player_total: number;
  banker_total: number;
  natural: boolean;
  winner: BacSide;
  returns: Partial<Record<BacSide, number>>;
  outcome: "win" | "lose" | "push";
};

export type BacRound = {
  id: string;
  state: string;
  bet: number;
  result: BacResult | null;
  payout: number | null;
  net: number | null;
  created_at: string;
  replayed: boolean;
  params: { bets: Partial<Record<BacSide, number>> } | null;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};

export const SIDES: BacSide[] = ["player", "tie", "banker"];
export const SIDE_LABEL: Record<BacSide, string> = { player: "PLAYER", banker: "BANKER", tie: "TIE" };
export const SIDE_PAYS: Record<BacSide, string> = { player: "paga 1:1", banker: "paga 0,95:1", tie: "paga 8:1" };
export const BAC_CHIPS = [100, 500, 1000, 5000];
export const BAC_MIN = 100;
export const BAC_MAX = 5000;

/** Puntos de las cartas YA visibles (solo para el marcador durante el revelado; el total oficial lo manda el servidor). */
export function visibleScore(codes: string[]): number {
  return codes.reduce((acc, c) => acc + (c[0] === "A" ? 1 : /[2-9]/.test(c[0]) ? Number(c[0]) : 0), 0) % 10;
}

export type DealEvent = { at: number; side: "player" | "banker"; index: number; kind: "deal" | "flip" };

/** Guion del reparto: Player, Banker, Player, Banker boca abajo; se revelan Player y luego Banker; después las terceras. */
export function dealScript(playerCards: number, bankerCards: number): { events: DealEvent[]; end: number } {
  const events: DealEvent[] = [];
  const push = (at: number, kind: DealEvent["kind"], side: DealEvent["side"], index: number) => events.push({ at, kind, side, index });
  push(0, "deal", "player", 0);
  push(260, "deal", "banker", 0);
  push(520, "deal", "player", 1);
  push(780, "deal", "banker", 1);
  push(1400, "flip", "player", 0);
  push(1600, "flip", "player", 1);
  push(2150, "flip", "banker", 0);
  push(2350, "flip", "banker", 1);
  let t = 2350;
  if (playerCards === 3) {
    push(t + 700, "deal", "player", 2);
    push(t + 1200, "flip", "player", 2);
    t += 1200;
  }
  if (bankerCards === 3) {
    push(t + 700, "deal", "banker", 2);
    push(t + 1200, "flip", "banker", 2);
    t += 1200;
  }
  return { events, end: t + 750 };
}
