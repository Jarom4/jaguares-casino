import { chipText } from "@/lib/roulette";
import { credits } from "@/lib/money";

/** Pila de fichas de casino en SVG (perspectiva, canto y marcas). Solo representa un importe que ya existe. */

const DENOMS = [5000, 1000, 500, 100, 20] as const;
const FILL: Record<number, [string, string]> = {
  5000: ["#262b34", "#12151a"],
  1000: ["#7a49c4", "#4a2a7e"],
  500: ["#c0702f", "#7d451a"],
  100: ["#0e93ac", "#075767"],
  20: ["#3b8f57", "#215634"],
};

export function splitChips(amount: number, max = 9): number[] {
  const out: number[] = [];
  let left = amount;
  for (const d of DENOMS) {
    while (left >= d && out.length < max) {
      out.push(d);
      left -= d;
    }
  }
  return out.length ? out : [DENOMS[DENOMS.length - 1]];
}

export function ChipStack({ amount, label, className }: { amount: number; label?: boolean; className?: string }) {
  const chips = splitChips(amount);
  const height = 40 + chips.length * 6;
  return (
    <span className={`chip-stack ${className ?? ""}`} role="img" aria-label={`Fichas por ${credits(amount)} créditos`}>
      <svg viewBox={`0 0 64 ${height}`} width="46" height={(46 * height) / 64} aria-hidden="true">
        <ellipse cx="32" cy={height - 10} rx="29" ry="9" fill="#000" opacity="0.35" />
        {chips.map((d, i) => {
          const y = height - 20 - i * 6;
          const [top, edge] = FILL[d];
          return (
            <g key={i}>
              <path d={`M4 ${y}v6c0 6 12.5 11 28 11s28-5 28-11v-6Z`} fill={edge} />
              <path d={`M10 ${y + 9}v5M22 ${y + 12}v5M42 ${y + 12}v5M54 ${y + 9}v5`} stroke="#fbf8f1" strokeWidth="4" />
              <ellipse cx="32" cy={y} rx="28" ry="11" fill={top} stroke="#fbf8f1" strokeWidth="0.8" />
              <ellipse cx="32" cy={y} rx="22" ry="8.6" fill="none" stroke="#fbf8f1" strokeWidth="2.6" strokeDasharray="7 6" />
              <ellipse cx="32" cy={y} rx="15" ry="5.8" fill={top} stroke="#e6c88a" strokeWidth="1" />
            </g>
          );
        })}
        <text x="32" y={height - 20 - (chips.length - 1) * 6 + 3.5} textAnchor="middle" fontSize="10" fontWeight="800" fill="#fff">
          {chipText(amount)}
        </text>
      </svg>
      {label && <span className="chip-stack-label">{credits(amount)}</span>}
    </span>
  );
}
