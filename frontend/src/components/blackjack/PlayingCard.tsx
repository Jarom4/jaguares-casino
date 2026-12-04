"use client";

import { useState } from "react";
import { CardBack, CardFace } from "@/components/cards/CardArt";
import { cardName, cardText } from "@/lib/blackjack";

/**
 * Carta de casino (SVG) con volteo. `code` es una carta que el SERVIDOR ya repartió; si es `null` está BOCABAJO y el
 * navegador no conoce su valor. La animación (reparto y volteo) es solo visual. Compartida por Blackjack y Baccarat.
 */
export function PlayingCard({
  code,
  faceUp,
  fresh,
  slot,
  testId,
  sideways,
}: {
  code: string | null;
  faceUp: boolean;
  fresh?: boolean;
  slot?: number;
  testId?: string;
  sideways?: boolean; // tercera carta de Baccarat: se coloca atravesada, como en la mesa real
}) {
  const label = code && faceUp ? cardName(code) : "Carta boca abajo";
  // «Recién repartida» y su turno se fijan cuando la carta APARECE: si se leyeran en cada redibujo (p. ej. al llegar el
  // saldo unos milisegundos después) la animación se cortaría y la carta saltaría de golpe a su sitio.
  const [dealt] = useState(() => ({ isNew: !!fresh, slot }));
  return (
    <div
      className="pcard"
      data-testid={testId}
      data-card={code && faceUp ? code : "hidden"}
      data-up={faceUp ? "true" : "false"}
      data-new={dealt.isNew ? "true" : "false"}
      data-slot={dealt.slot}
      data-sideways={sideways ? "true" : undefined}
      role="img"
      aria-label={label}
    >
      <div className="pcard-inner">
        <div className="pcard-face">{code ? <CardFace code={code} /> : null}</div>
        <div className="pcard-back">
          <CardBack />
        </div>
      </div>
      <span className="sr-only">{code && faceUp ? cardText(code) : ""}</span>
    </div>
  );
}
