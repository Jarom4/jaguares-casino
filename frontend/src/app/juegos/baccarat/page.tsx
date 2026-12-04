import type { Metadata } from "next";
import { BaccaratGame } from "@/components/baccarat/BaccaratGame";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Baccarat" };

export default async function BaccaratPage() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <h1 className="sr-only">Baccarat</h1>
      <BaccaratGame />
    </div>
  );
}
