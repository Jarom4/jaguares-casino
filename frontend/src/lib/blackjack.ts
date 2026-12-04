/**
 * Utilidades de Blackjack. SOLO presentación: el servidor baraja con el CSPRNG, reparte, valida cada decisión, calcula los
 * totales y los pagos y decide el saldo. Aquí no hay azar (no se usa Math.random) ni lógica que el jugador pueda hacer valer.
 */

export type BjAction = "HIT" | "STAND" | "DOUBLE" | "SPLIT";

export type BjHand = {
  cards: string[]; // "AS", "TD", "9H"… rango (A,2-9,T,J,Q,K) + palo (C,D,H,S)
  total: number;
  soft: boolean;
  stake: number;
  doubled: boolean;
  from_split: boolean;
  outcome?: "blackjack" | "win" | "push" | "lose" | "bust";
  payout?: number;
  natural?: boolean;
};

export type BjDealer = { cards: string[]; total: number; soft: boolean; hole_hidden?: boolean; blackjack?: boolean };

export type BjView = {
  variant: string;
  phase: "player_turn" | "finished" | "cancelled";
  bet: number;
  actions: string[];
  active?: number;
  hands: BjHand[];
  dealer: BjDealer;
  wagered: number;
  payout?: number;
  cards_dealt?: number;
};

export type HandRound = {
  id: string;
  game_id: string;
  variant_id: string;
  state: string;
  phase: "player_turn" | "finished" | "cancelled";
  step: number;
  bet: number;
  wagered: number;
  legal: BjAction[];
  view: BjView;
  payout: number | null;
  net: number | null;
  created_at: string;
  resolved_at: string | null;
  replayed: boolean;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
  game_version: string;
  rules_version: string;
  paytable_version: string;
};

export type ActiveHand = { round: HandRound | null };

export type BjHistoryItem = {
  id: string;
  variant_id: string;
  rules_version: string;
  state: string;
  bet: number;
  wagered: number | null;
  outcome: "win" | "lose" | "push" | null;
  result: (BjView & { outcome?: string }) | null;
  payout: number | null;
  net: number | null;
  created_at: string;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};

export type BjStats = {
  played: number;
  wins: number;
  losses: number;
  pushes: number;
  total_bet: number;
  total_paid: number;
  total_lost: number;
  net: number;
  not_played: number;
};

const SUIT_GLYPH: Record<string, string> = { C: "♣", D: "♦", H: "♥", S: "♠" };

export const rankLabel = (code: string): string => (code[0] === "T" ? "10" : code[0]);
export const suitGlyph = (code: string): string => SUIT_GLYPH[code[1]] ?? "?";
export const isRed = (code: string): boolean => code[1] === "D" || code[1] === "H";
export const cardText = (code: string): string => `${rankLabel(code)}${suitGlyph(code)}`;

const RANK_NAME: Record<string, string> = { A: "As", T: "10", J: "J", Q: "Q", K: "K" };
const SUIT_NAME: Record<string, string> = { C: "tréboles", D: "diamantes", H: "corazones", S: "picas" };
export const cardName = (code: string): string => `${RANK_NAME[code[0]] ?? code[0]} de ${SUIT_NAME[code[1]] ?? "?"}`;

export const ACTION_LABEL: Record<BjAction, string> = { HIT: "Pedir", STAND: "Plantarse", DOUBLE: "Doblar", SPLIT: "Dividir" };

export const OUTCOME_LABEL: Record<string, string> = {
  blackjack: "¡Blackjack!",
  win: "Ganó",
  push: "Empate",
  lose: "Perdió",
  bust: "Se pasó",
};

export const QUICK_BETS = [100, 250, 500, 1000, 5000];

/** Total mostrado de una mano: "17" o "soft 17". */
export const totalLabel = (h: { total: number; soft: boolean }): string => (h.soft && h.total <= 21 ? `${h.total - 10} / ${h.total}` : String(h.total));
