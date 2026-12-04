import type { Metadata } from "next";
import { CrashGame } from "@/components/crash/CrashGame";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Crash" };

export default async function Page() {
  await requireFullSession();
  return (
    <div className="space-y-6">
      <h1 className="sr-only">Crash</h1>
      <CrashGame />
    </div>
  );
}
