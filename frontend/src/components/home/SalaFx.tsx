import type { GlyphName } from "@/components/GameGlyph";

/**
 * Animación propia de cada sala en la portada (solo decoración, CSS puro: `.fx-*` en globals.css).
 * Con ratón se reproduce al pasar por encima o al enfocar; en pantallas táctiles, una vez al aparecer la tarjeta.
 *  - Blackjack: dos cartas se abren en abanico.   - Ruleta: la rueda gira y la bola da vueltas.
 *  - Baccarat: dos cartas salen boca abajo y se voltean.   - Póker: caen dos pilas de fichas.
 *  - Crash: se dibuja la curva del multiplicador.   - Deportes: un balón entra rodando.
 */
export function SalaFx({ name }: { name: GlyphName }) {
  switch (name) {
    case "blackjack":
      return (
        <span className="fx fx-bj" aria-hidden="true">
          <i className="fx-card fx-c1" />
          <i className="fx-card fx-c2" />
        </span>
      );
    case "baccarat":
      return (
        <span className="fx fx-bc" aria-hidden="true">
          <i className="fx-card fx-c1" />
          <i className="fx-card fx-c2" />
        </span>
      );
    case "ruleta":
      return (
        <span className="fx fx-rl" aria-hidden="true">
          <i className="fx-ball" />
        </span>
      );
    case "poker":
      return (
        <span className="fx fx-pk" aria-hidden="true">
          {[1, 2, 3, 4, 5, 6].map((n) => (
            <i key={n} className={`fx-chip fx-chip${n}`} />
          ))}
        </span>
      );
    case "crash":
      return (
        <svg className="fx fx-cr" viewBox="0 0 100 63" aria-hidden="true">
          <path className="fx-cr-area" d="M8 58 C 36 56, 58 46, 76 20 L 76 58 Z" />
          <path className="fx-cr-line" d="M8 58 C 36 56, 58 46, 76 20" pathLength={100} />
          <circle className="fx-cr-dot" cx="76" cy="20" r="2.6" />
        </svg>
      );
    case "deportes":
      return (
        <span className="fx fx-dp" aria-hidden="true">
          <svg className="fx-soccer" viewBox="0 0 24 24">
            <circle cx="12" cy="12" r="11" fill="#fbf8f1" stroke="#1a1206" strokeWidth="1" />
            <path d="M12 7.2l4.1 3-1.6 4.8h-5L7.9 10.2z" fill="#1a1206" />
            <path d="M12 7.2V2M16.1 10.2l4.6-1.6M14.5 15l2.9 4.1M9.5 15l-2.9 4.1M7.9 10.2L3.3 8.6" stroke="#1a1206" strokeWidth="1" />
          </svg>
        </span>
      );
    default:
      return null;
  }
}
