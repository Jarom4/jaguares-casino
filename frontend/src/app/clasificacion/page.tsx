import type { Metadata } from "next";
import { SectionTitle } from "@/components/ui";
import { Leaderboard } from "@/components/wallet/Leaderboard";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Clasificación" };

export default async function RankingPage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <SectionTitle eyebrow="Patrimonio" title="Clasificación">
        Quién tiene más créditos virtuales en total. El excedente cuenta, así que ganar mucho nunca te oculta de la lista.
      </SectionTitle>
      <Leaderboard />
    </div>
  );
}
