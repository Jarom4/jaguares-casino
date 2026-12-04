import type { Metadata } from "next";
import { BlackjackGame } from "@/components/blackjack/BlackjackGame";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Blackjack" };

export default async function BlackjackPage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <h1 className="sr-only">Blackjack</h1>
      <BlackjackGame />
    </div>
  );
}
