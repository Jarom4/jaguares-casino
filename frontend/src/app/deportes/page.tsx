import type { Metadata } from "next";
import { SportsBook } from "@/components/sports/SportsBook";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Deportes" };

export default async function SportsPage() {
  await requireFullSession();
  return (
    <SportsBook />
  );
}
