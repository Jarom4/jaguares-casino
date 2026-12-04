/**
 * Utilidades de Ruleta. SOLO presentación: el servidor valida las apuestas, sortea el número con el CSPRNG, calcula los
 * pagos y decide el saldo. Aquí no hay azar (no se usa Math.random) ni lógica que el jugador pueda hacer valer.
 */

export const WHEEL_ORDER = [
  0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26,
];
const RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);
export type PocketColor = "red" | "black" | "green";
export const colorOf = (n: number): PocketColor => (n === 0 ? "green" : RED.has(n) ? "red" : "black");
export const COLOR_LABEL: Record<PocketColor, string> = { red: "rojo", black: "negro", green: "verde" };

export type Selection = { key: string; kind: string; numbers: number[]; label: string; odds: number };

const KIND_LABEL: Record<string, string> = {
  straight: "Pleno",
  split: "Caballo",
  street: "Transversal",
  corner: "Cuadro",
  line: "Seisena",
};

const range = (a: number, b: number, step = 1): number[] => {
  const out: number[] = [];
  for (let n = a; n <= b; n += step) out.push(n);
  return out;
};

function build(): Map<string, Selection> {
  const out = new Map<string, Selection>();
  const inside = (kind: string, numbers: number[]) => {
    const key = `${kind}:${numbers.join("-")}`;
    const text = numbers.length === 6 ? `${numbers[0]}–${numbers[5]}` : numbers.join("-");
    out.set(key, { key, kind, numbers, label: `${KIND_LABEL[kind]} ${text}`, odds: 36 / numbers.length - 1 });
  };
  const outside = (key: string, label: string, numbers: number[]) =>
    out.set(key, { key, kind: key.replace(/\d$/, ""), numbers, label, odds: 36 / numbers.length - 1 });
  range(0, 36).forEach((n) => inside("straight", [n]));
  [1, 2, 3].forEach((n) => inside("split", [0, n]));
  range(1, 36).filter((n) => n % 3 !== 0).forEach((n) => inside("split", [n, n + 1]));
  range(1, 33).forEach((n) => inside("split", [n, n + 3]));
  inside("street", [0, 1, 2]);
  inside("street", [0, 2, 3]);
  range(1, 34, 3).forEach((n) => inside("street", [n, n + 1, n + 2]));
  inside("corner", [0, 1, 2, 3]);
  range(1, 32).filter((n) => n % 3 !== 0).forEach((n) => inside("corner", [n, n + 1, n + 3, n + 4]));
  range(1, 31, 3).forEach((n) => inside("line", range(n, n + 5)));
  outside("dozen1", "1.ª docena (1–12)", range(1, 12));
  outside("dozen2", "2.ª docena (13–24)", range(13, 24));
  outside("dozen3", "3.ª docena (25–36)", range(25, 36));
  outside("column1", "1.ª columna", range(1, 36, 3));
  outside("column2", "2.ª columna", range(2, 36, 3));
  outside("column3", "3.ª columna", range(3, 36, 3));
  outside("red", "Rojo", [...RED]);
  outside("black", "Negro", range(1, 36).filter((n) => !RED.has(n)));
  outside("even", "Par", range(2, 36, 2));
  outside("odd", "Impar", range(1, 35, 2));
  outside("low", "Falta (1–18)", range(1, 18));
  outside("high", "Pasa (19–36)", range(19, 36));
  return out;
}

export const SELECTIONS = build();
export const selectionName = (key: string): string => SELECTIONS.get(key)?.label ?? key;

export const CHIPS = [100, 500, 1000, 5000];
export const MIN_SELECTION = 100;
export const MAX_SELECTION = 5000;

export const totalOf = (bets: Record<string, number>): number => Object.values(bets).reduce((a, b) => a + b, 0);
export const chipText = (n: number): string => (n >= 1000 ? `${Number((n / 1000).toFixed(1))}k` : String(n));

export type RouletteResult = { number: number; color: PocketColor; wins: Record<string, number>; outcome: "win" | "lose" | "push" };

export type RouletteRound = {
  id: string;
  state: string;
  bet: number;
  outcome: "win" | "lose" | "push" | null;
  result: RouletteResult | null;
  payout: number | null;
  net: number | null;
  created_at: string;
  replayed: boolean;
  params: { bets: Record<string, number> } | null;
  fairness: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};
