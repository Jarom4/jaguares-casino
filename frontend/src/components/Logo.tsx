/** Marca Jaguares: monograma «J» grabado en una ficha octogonal de oro champán sobre esmeralda profundo. */
export function LogoMark({ className = "size-9" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="vc-au" x1="6" y1="4" x2="42" y2="46" gradientUnits="userSpaceOnUse">
          <stop stopColor="#f6e6b8" />
          <stop offset="0.45" stopColor="#d6b266" />
          <stop offset="0.75" stopColor="#9c772c" />
          <stop offset="1" stopColor="#e9cf8f" />
        </linearGradient>
        <linearGradient id="vc-em" x1="24" y1="8" x2="24" y2="40" gradientUnits="userSpaceOnUse">
          <stop stopColor="#123b2d" />
          <stop offset="1" stopColor="#07140f" />
        </linearGradient>
      </defs>
      <path d="M17 2.5h14L45.5 17v14L31 45.5H17L2.5 31V17L17 2.5Z" fill="url(#vc-em)" stroke="url(#vc-au)" strokeWidth="2" />
      <path d="M18 6.8h12L41.2 18v12L30 41.2H18L6.8 30V18L18 6.8Z" stroke="url(#vc-au)" strokeOpacity="0.45" strokeWidth="0.8" />
      <path d="M28.5 15v13.5q0 6.5-6.2 6.5-5.6 0-6.3-5.6" stroke="url(#vc-au)" strokeWidth="4.2" strokeLinecap="square" />
      <path d="M22 14h13" stroke="url(#vc-au)" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark />
      <span className="flex flex-col leading-none">
        <span className="font-serif text-[1.35rem] font-semibold tracking-[0.12em] text-frost-50">JAGUARES</span>
        <span className="text-metal mt-0.5 text-[0.58rem] font-bold tracking-[0.62em]">CASINO</span>
      </span>
    </span>
  );
}
