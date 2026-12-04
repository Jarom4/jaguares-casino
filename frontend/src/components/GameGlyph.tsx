/** Emblemas del salón: un medallón dorado con el símbolo de cada juego (SVG propio, sin imágenes externas). */
export type GlyphName = "blackjack" | "ruleta" | "baccarat" | "poker" | "dados" | "crash" | "deportes";

const STROKE = { stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", fill: "none" } as const;

function GlyphSymbol({ name }: { name: GlyphName }) {
  switch (name) {
    case "blackjack":
      return (
        <>
          <rect x="17" y="15" width="16" height="22" rx="2.5" transform="rotate(-12 25 26)" {...STROKE} />
          <rect x="24" y="17" width="16" height="22" rx="2.5" transform="rotate(10 32 28)" {...STROKE} />
          <path d="M32 24.5c-1.6-2.4-4.4-.6-3 1.6l3 3 3-3c1.4-2.2-1.4-4-3-1.6Z" fill="currentColor" />
        </>
      );
    case "ruleta":
      return (
        <>
          <circle cx="28" cy="28" r="12" {...STROKE} />
          <circle cx="28" cy="28" r="5" {...STROKE} />
          <path d="M28 16v7M28 33v7M16 28h7M33 28h7M19.5 19.5l5 5M31.5 31.5l5 5M36.5 19.5l-5 5M24.5 31.5l-5 5" {...STROKE} strokeWidth="1.4" />
          <circle cx="36" cy="22" r="1.8" fill="currentColor" />
        </>
      );
    case "baccarat":
      return (
        <>
          <path d="M14 34c4-7 24-7 28 0" {...STROKE} />
          <circle cx="21" cy="26" r="4.5" {...STROKE} />
          <circle cx="35" cy="26" r="4.5" {...STROKE} />
          <path d="M28 18v14" {...STROKE} strokeDasharray="2 3" />
        </>
      );
    case "poker":
      return (
        <>
          <circle cx="28" cy="28" r="12" {...STROKE} />
          <circle cx="28" cy="28" r="7.5" {...STROKE} strokeDasharray="3 2.6" />
          <path d="M28 23.5c-2.5 2.6-4.5 3.8-4.5 5.6a2.2 2.2 0 0 0 4 1.3l-.9 2.6h2.8l-.9-2.6a2.2 2.2 0 0 0 4-1.3c0-1.8-2-3-4.5-5.6Z" fill="currentColor" />
        </>
      );
    case "dados":
      return (
        <>
          <rect x="14" y="20" width="15" height="15" rx="3" transform="rotate(-10 21 27)" {...STROKE} />
          <rect x="27" y="17" width="15" height="15" rx="3" transform="rotate(12 34 24)" {...STROKE} />
          <circle cx="21" cy="27.5" r="1.6" fill="currentColor" />
          <circle cx="31.5" cy="21" r="1.4" fill="currentColor" />
          <circle cx="36.5" cy="27" r="1.4" fill="currentColor" />
        </>
      );
    case "crash":
      return (
        <>
          <path d="M14 39c8-1 15-6 22-20" {...STROKE} />
          <path d="M31 18.5 37 17l1 6" {...STROKE} />
          <path d="M14 41h28M14 41V15" {...STROKE} strokeWidth="1.2" strokeOpacity="0.6" />
        </>
      );
    case "deportes":
      return (
        <>
          <circle cx="28" cy="28" r="12" {...STROKE} />
          <path d="m28 22.5 5 3.6-1.9 5.9h-6.2L23 26.1l5-3.6Z" fill="currentColor" />
          <path d="M28 16v6.5M33 26.1l6.2-2M31.1 32l3.9 5.5M24.9 32 21 37.5M23 26.1l-6.2-2" {...STROKE} strokeWidth="1.4" />
        </>
      );
  }
}

export function GameGlyph({ name, className = "size-12" }: { name: GlyphName; className?: string }) {
  return (
    <svg viewBox="0 0 56 56" className={`${className} text-cyan-300`} aria-hidden="true">
      <defs>
        <radialGradient id={`gg-${name}`} cx="35%" cy="30%" r="75%">
          <stop offset="0" stopColor="#1c4a39" />
          <stop offset="1" stopColor="#0a1712" />
        </radialGradient>
      </defs>
      <circle cx="28" cy="28" r="26" fill={`url(#gg-${name})`} stroke="#d6b266" strokeOpacity="0.55" strokeWidth="1.2" />
      <circle cx="28" cy="28" r="22.5" fill="none" stroke="#d6b266" strokeOpacity="0.2" strokeWidth="0.8" />
      <GlyphSymbol name={name} />
    </svg>
  );
}
