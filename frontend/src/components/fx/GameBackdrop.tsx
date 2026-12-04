"use client";

/**
 * Ambiente de cada sala: el templo jaguar en 3D (pasillo de entrada, puerta de piedra y cámara con pirámide) detrás
 * de la mesa. Sin WebGL o con «reducir movimiento» queda un muro de piedra con luz de antorchas pintado en CSS.
 */
import { usePathname } from "next/navigation";
import { Temple3D } from "@/components/fx/Temple3D";

const GAMES = new Set(["blackjack", "ruleta", "baccarat", "poker", "crash"]);

export function GameBackdrop() {
  const path = usePathname() ?? "";
  const game = path.split("/")[2] ?? "";
  if (!GAMES.has(game)) return null;
  return (
    <div key={game} className="gb" data-scene={game} aria-hidden="true">
      <Temple3D game={game} />
      <div className="gb-vignette" />
    </div>
  );
}
