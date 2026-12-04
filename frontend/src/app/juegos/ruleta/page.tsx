import type { Metadata } from "next";
import { RouletteGame } from "@/components/roulette/RouletteGame";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Ruleta" };

export default async function RoulettePage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <h1 className="sr-only">Ruleta</h1>
      <RouletteGame />
    </div>
  );
}
