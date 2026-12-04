/**
 * Tipos y textos del Póker contra la casa (Casino Hold'em). SOLO presentación: el servidor baraja con el CSPRNG, reparte,
 * valida la decisión, compara las manos, calcula los pagos y decide el saldo. Aquí no hay azar ni lógica de juego.
 */

export type HoldemAction = "CALL" | "FOLD";

export type HoldemResult = "fold" | "dealer_not_qualified" | "win" | "tie" | "lose";

export type HoldemView = {
  phase: "player_turn" | "finished" | "cancelled";
  player: string[];
  board: string[];
  player_hand: string;
  player_best: string[];
  ante: number;
  call_cost?: number;
  // solo con la partida terminada
  dealer?: string[];
  dealer_hand?: string;
  dealer_best?: string[];
  dealer_qualifies?: boolean | null;
  decision?: HoldemAction;
  result?: HoldemResult;
  call?: number;
  ante_odds?: number;
  ante_return?: number;
  call_return?: number;
};

export type HoldemRound = {
  id: string;
  game_id: string;
  variant_id: string;
  state: string;
  phase: "player_turn" | "finished" | "cancelled";
  step: number;
  bet: number;
  wagered: number;
  legal: HoldemAction[];
  view: HoldemView;
  payout: number | null;
  net: number | null;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};

export type HoldemHistoryItem = {
  id: string;
  state: string;
  bet: number;
  wagered: number | null;
  result: HoldemView | null;
  payout: number | null;
  net: number | null;
  created_at: string;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};

export const RESULT_LABEL: Record<HoldemResult, string> = {
  fold: "Te retiraste",
  dealer_not_qualified: "El crupier no califica",
  win: "Ganaste la mano",
  tie: "Empate",
  lose: "Ganó el crupier",
};

export const PAYTABLE_LABEL: Record<string, string> = {
  "escalera real": "Escalera real",
  "escalera de color": "Escalera de color",
  "póker": "Póker (cuatro iguales)",
  "full house": "Full house",
  color: "Color",
  "escalera o menos": "Escalera o cualquier mano menor",
};

export const QUICK_ANTES = [100, 250, 500, 1000, 5000];

export const capital = (text: string): string => (text ? text[0].toUpperCase() + text.slice(1) : "");
