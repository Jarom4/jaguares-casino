/** Elementos decorativos de las mesas (SVG, sin estilos en línea): sabot, bandeja de descartes y serigrafía del paño. */

export function CardShoe() {
  return (
    <svg viewBox="0 0 68 86" className="card-shoe" aria-hidden="true">
      <path d="M8 18 52 4l12 56-44 22Z" fill="#12151a" stroke="#b8913f" strokeWidth="2" />
      <path d="M13 23 49 11l9 45-36 17Z" fill="#1d2229" />
      {[0, 1, 2, 3, 4].map((i) => (
        <path key={i} d={`M${17 + i * 2} ${62 - i * 3}l30-13`} stroke="#fdfcf8" strokeWidth="1.6" opacity="0.75" />
      ))}
      <path d="M14 64l8 14 38-18-6-9Z" fill="#0f3326" stroke="#d6b266" strokeWidth="1" />
    </svg>
  );
}

export function DiscardTray() {
  return (
    <svg viewBox="0 0 68 86" className="discard-tray" aria-hidden="true">
      <path d="M10 14h46l6 62H4Z" fill="rgb(255 255 255 / 0.05)" stroke="#b8913f" strokeWidth="1.6" opacity="0.85" />
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <rect key={i} x={14 - i * 0.4} y={66 - i * 3.4} width={40 + i * 0.8} height="3" rx="1" fill="#0f3326" stroke="#fdfcf8" strokeWidth="0.6" />
      ))}
    </svg>
  );
}

export function FeltPrint() {
  return (
    <svg viewBox="0 0 600 96" className="mx-auto block w-full max-w-2xl" aria-hidden="true">
      <path id="felt-arc-1" d="M40 12 Q300 92 560 12" fill="none" />
      <path id="felt-arc-2" d="M92 52 Q300 118 508 52" fill="none" />
      <path d="M22 18 Q300 110 578 18" fill="none" stroke="#c9a25a" strokeWidth="1.6" opacity="0.55" />
      <path d="M30 6 Q300 80 570 6" fill="none" stroke="#c9a25a" strokeWidth="1.6" opacity="0.55" />
      <text fontSize="21" fontWeight="700" letterSpacing="3" fill="#f0c9a6" opacity="0.88">
        <textPath href="#felt-arc-1" startOffset="50%" textAnchor="middle">
          BLACKJACK PAGA 3 A 2
        </textPath>
      </text>
      <text fontSize="12.5" fontWeight="600" letterSpacing="2.4" fill="#d6efe8" opacity="0.66">
        <textPath href="#felt-arc-2" startOffset="50%" textAnchor="middle">
          EL CRUPIER SE PLANTA EN TODO 17
        </textPath>
      </text>
    </svg>
  );
}
