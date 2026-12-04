import { rankLabel } from "@/lib/blackjack";

/**
 * Dibujo vectorial de una baraja francesa (cara y reverso). SVG con atributos de presentación (sin estilos en línea, por
 * la CSP) y sin imágenes externas: palos tradicionales, distribución clásica de «pips», figuras a doble cabeza y un
 * reverso propio de VOGEL CASINO. Solo dibuja la carta que se le indica.
 */

const RED = "#b81d2c";
const BLACK = "#14161b";
const inkOf = (suit: string) => (suit === "H" || suit === "D" ? RED : BLACK);

/** Palo dibujado en una caja de 100×100 centrada en (x, y). */
export function Suit({ suit, x, y, size, flip, color }: { suit: string; x: number; y: number; size: number; flip?: boolean; color?: string }) {
  const fill = color ?? inkOf(suit);
  const k = size / 100;
  return (
    <g transform={`translate(${x} ${y}) rotate(${flip ? 180 : 0}) scale(${k}) translate(-50 -50)`} fill={fill}>
      {suit === "H" && <path d="M50 90C22 69 5 52 5 32 5 17 16 8 29 8c10 0 18 6 21 15C53 14 61 8 71 8c13 0 24 9 24 24 0 20-17 37-45 58Z" />}
      {suit === "D" && <path d="M50 3c11 18 24 34 39 47C74 63 61 79 50 97 39 79 26 63 11 50 26 37 39 21 50 3Z" />}
      {suit === "S" && <path d="M50 4c13 22 45 37 45 59 0 13-10 20-21 20-9 0-16-5-20-11 1 11 5 19 13 25H33c8-6 12-14 13-25-4 6-11 11-20 11C15 83 5 76 5 63 5 41 37 26 50 4Z" />}
      {suit === "C" && (
        <>
          <circle cx="50" cy="27" r="21" />
          <circle cx="27" cy="60" r="21" />
          <circle cx="73" cy="60" r="21" />
          <circle cx="50" cy="52" r="12" />
          <path d="M45 56c0 20-4 31-13 40h36c-9-9-13-20-13-40Z" />
        </>
      )}
    </g>
  );
}

type Pos = [number, number];
const L = 82;
const C = 125;
const R = 168;
const FOUR: Pos[] = [[L, 84], [R, 84], [L, 266], [R, 266]];
const SIX: Pos[] = [...FOUR, [L, 175], [R, 175]];
const EIGHT: Pos[] = [[L, 78], [R, 78], [L, 143], [R, 143], [L, 207], [R, 207], [L, 272], [R, 272]];
const PIPS: Record<string, Pos[]> = {
  "2": [[C, 84], [C, 266]],
  "3": [[C, 84], [C, 175], [C, 266]],
  "4": FOUR,
  "5": [...FOUR, [C, 175]],
  "6": SIX,
  "7": [...SIX, [C, 130]],
  "8": [...SIX, [C, 130], [C, 220]],
  "9": [...EIGHT, [C, 175]],
  T: [...EIGHT, [C, 111], [C, 239]],
};

/** Media figura (cabeza y busto) de J, Q o K; la carta la repite girada 180°. */
function Court({ rank, suit }: { rank: string; suit: string }) {
  const ink = inkOf(suit);
  const robe = ink === RED ? "#a8202e" : "#1f3a63";
  const trim = ink === RED ? "#1f3a63" : "#a8202e";
  const gold = "#d9a441";
  return (
    <g stroke="#2a1b10" strokeWidth="1.4" strokeLinejoin="round">
      {/* busto y manto */}
      <path d="M62 176c2-30 20-46 44-52h38c24 6 42 22 44 52Z" fill={robe} />
      <path d="M106 124l19 52 19-52Z" fill="#f3ead7" />
      <path d="M114 128l11 48 11-48Z" fill={gold} />
      <path d="M72 176c4-22 14-36 30-45l12 45Z" fill={trim} />
      <path d="M178 176c-4-22-14-36-30-45l-12 45Z" fill={trim} />
      {[84, 96, 154, 166].map((x) => (
        <circle key={x} cx={x} cy={164} r="4.2" fill={gold} />
      ))}
      <path d="M100 133c8 10 16 15 25 15s17-5 25-15" fill="none" stroke={gold} strokeWidth="5" />
      {/* cabello */}
      <path d={rank === "Q" ? "M95 108c-10-34 6-56 30-56s40 22 30 56c-2 14-10 22-12 24h-36c-2-2-10-10-12-24Z" : "M99 104c-6-30 7-48 26-48s32 18 26 48l-6 14h-40Z"} fill={rank === "J" ? "#8a4b1f" : rank === "Q" ? "#c98a2c" : "#6b4a2a"} />
      {/* rostro */}
      <path d="M106 82c0-14 8-20 19-20s19 6 19 20v14c0 17-10 29-19 29s-19-12-19-29Z" fill="#f2cfa8" />
      <path d="M112 90q5-4 9 0M129 90q5-4 9 0" fill="none" strokeWidth="1.8" />
      <circle cx="117" cy="95" r="2" fill="#2a1b10" stroke="none" />
      <circle cx="133" cy="95" r="2" fill="#2a1b10" stroke="none" />
      <path d="M126 94v12h-5" fill="none" />
      <path d="M118 113q7 5 14 0" fill="none" stroke={RED} strokeWidth="2.4" />
      {rank === "K" && <path d="M106 103c1 22 9 33 19 33s18-11 19-33c-6 9-10 8-19 8s-13 1-19-8Z" fill="#6b4a2a" />}
      {/* tocado */}
      {rank === "K" && (
        <g fill={gold}>
          <path d="M101 70l-5-30 15 14 14-24 14 24 15-14-5 30Z" />
          <rect x="101" y="66" width="48" height="10" rx="2" />
          <circle cx="125" cy="71" r="3.4" fill={ink} />
        </g>
      )}
      {rank === "Q" && (
        <g fill={gold}>
          <path d="M104 68c4-14 8-20 11-11 3-12 7-17 10-18 3 1 7 6 10 18 3-9 7-3 11 11Z" />
          <circle cx="125" cy="38" r="3.6" fill="#f3ead7" />
          <circle cx="125" cy="62" r="3.2" fill={ink} />
        </g>
      )}
      {rank === "J" && (
        <g>
          <path d="M100 74c0-18 11-27 26-27s27 10 26 25c-16-7-36-7-52 2Z" fill={trim} />
          <path d="M146 55c10-20 24-22 32-17-12 2-20 9-26 22Z" fill="#f3ead7" />
          <rect x="102" y="68" width="48" height="7" rx="3" fill={gold} />
        </g>
      )}
      {/* atributo en la mano */}
      {rank === "K" && (
        <g>
          <rect x="168" y="48" width="7" height="96" rx="2" fill="#cfd8df" />
          <rect x="157" y="136" width="29" height="7" rx="2" fill={gold} />
          <rect x="168" y="143" width="7" height="22" rx="2" fill="#6b4a2a" />
        </g>
      )}
      {rank === "Q" && (
        <g>
          <path d="M80 166c0-30 2-44 6-58" fill="none" stroke="#2f6b3a" strokeWidth="4" />
          {[0, 72, 144, 216, 288].map((a) => (
            <ellipse key={a} cx="86" cy="96" rx="5.4" ry="11" transform={`rotate(${a} 86 105)`} fill={ink === RED ? "#d94f5c" : "#e8edf2"} />
          ))}
          <circle cx="86" cy="105" r="5" fill={gold} />
        </g>
      )}
      {rank === "J" && (
        <g>
          <rect x="77" y="56" width="6" height="112" rx="2" fill="#6b4a2a" />
          <path d="M80 34l9 22-9 8-9-8Z" fill="#cfd8df" />
          <path d="M83 62c14 2 18 12 13 24-4-8-8-10-13-10Z" fill="#cfd8df" />
        </g>
      )}
    </g>
  );
}

export function CardFace({ code }: { code: string }) {
  const rank = code[0];
  const suit = code[1];
  const ink = inkOf(suit);
  const label = rankLabel(code);
  const court = rank === "J" || rank === "Q" || rank === "K";
  return (
    <svg viewBox="0 0 250 350" className="card-svg" aria-hidden="true">
      <rect x="0" y="0" width="250" height="350" rx="16" fill="#fdfcf8" />
      <rect x="1.5" y="1.5" width="247" height="347" rx="15" fill="none" stroke="#c9c4b8" strokeWidth="3" />
      {[false, true].map((turned) => (
        <g key={String(turned)} transform={turned ? "rotate(180 125 175)" : undefined}>
          <text x="28" y="52" textAnchor="middle" fontFamily="Georgia, 'Times New Roman', serif" fontWeight="700" fontSize={label.length > 1 ? 40 : 48} letterSpacing={label.length > 1 ? -4 : 0} fill={ink}>
            {label}
          </text>
          <Suit suit={suit} x={28} y={78} size={30} />
        </g>
      ))}
      {court ? (
        <g>
          <rect x="56" y="38" width="138" height="274" rx="6" fill="#f6e7bd" stroke={ink} strokeWidth="2.5" />
          <rect x="61" y="43" width="128" height="264" rx="3" fill="none" stroke="#d9a441" strokeWidth="2" />
          <g transform="translate(0 -1)">
            <Court rank={rank} suit={suit} />
          </g>
          <g transform="rotate(180 125 175) translate(0 -1)">
            <Court rank={rank} suit={suit} />
          </g>
          <path d="M61 175h128" stroke="#d9a441" strokeWidth="2.5" />
          <Suit suit={suit} x={79} y={60} size={22} />
          <Suit suit={suit} x={171} y={290} size={22} flip />
        </g>
      ) : rank === "A" ? (
        <g>
          {suit === "S" && (
            <>
              <circle cx="125" cy="175" r="74" fill="none" stroke="#b8913f" strokeWidth="2.5" strokeDasharray="3 6" />
              <circle cx="125" cy="175" r="65" fill="none" stroke="#0a6f82" strokeWidth="1.5" />
            </>
          )}
          <Suit suit={suit} x={125} y={175} size={suit === "S" ? 98 : 108} />
        </g>
      ) : (
        PIPS[rank]?.map(([x, y], i) => <Suit key={i} suit={suit} x={x} y={y} size={46} flip={y > 176} />)
      )}
    </svg>
  );
}

const RAYS = Array.from({ length: 36 }, (_, i) => i * 10);

export function CardBack() {
  return (
    <svg viewBox="0 0 250 350" className="card-svg" aria-hidden="true">
      <rect width="250" height="350" rx="16" fill="#fdfcf8" />
      <rect x="12" y="12" width="226" height="326" rx="10" fill="#0f3326" />
      <rect x="20" y="20" width="210" height="310" rx="7" fill="none" stroke="#b8913f" strokeWidth="3" />
      <rect x="27" y="27" width="196" height="296" rx="5" fill="none" stroke="#d6b266" strokeWidth="1" opacity="0.7" />
      <g stroke="#d6b266" strokeWidth="0.8" opacity="0.38">
        {Array.from({ length: 22 }, (_, i) => (
          <g key={i}>
            <path d={`M${-200 + i * 30} 30L${90 + i * 30} 320`} />
            <path d={`M${450 - i * 30} 30L${160 - i * 30} 320`} />
          </g>
        ))}
      </g>
      <rect x="27" y="27" width="196" height="296" rx="5" fill="none" stroke="#0f3326" strokeWidth="0" />
      <circle cx="125" cy="175" r="66" fill="#0f3326" stroke="#b8913f" strokeWidth="3" />
      <g stroke="#e6c88a" strokeWidth="1.2" opacity="0.8">
        {RAYS.map((a) => (
          <path key={a} d="M125 119v10" transform={`rotate(${a} 125 175)`} />
        ))}
      </g>
      <circle cx="125" cy="175" r="42" fill="none" stroke="#d6b266" strokeWidth="1.5" />
      <path d="M102 156l23 46 23-46h-12l-11 24-11-24Z" fill="#e6c88a" />
    </svg>
  );
}
