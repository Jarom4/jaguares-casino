import type { ReactNode } from "react";
import { GameBackdrop } from "@/components/fx/GameBackdrop";
import { FitToScreen } from "@/components/fx/FitToScreen";
import { GameFx } from "@/components/fx/GameFx";
import { SoundControl } from "@/components/fx/SoundControl";

/** Todas las mesas comparten el ambiente (foto del salón, humo, luces) y el motor de efectos (monedas, confeti). */
export default function GamesLayout({ children }: { children: ReactNode }) {
  return (
    <div className="games-stage" data-entering="pending">
      <GameBackdrop />
      <FitToScreen>{children}</FitToScreen>
      <GameFx />
      <SoundControl />
    </div>
  );
}
