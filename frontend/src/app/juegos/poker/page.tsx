import type { Metadata } from "next";
import { HoldemGame } from "@/components/poker/HoldemGame";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Póker" };

export default async function PokerPage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <h1 className="sr-only">Póker</h1>
      <HoldemGame />
    </div>
  );
}
