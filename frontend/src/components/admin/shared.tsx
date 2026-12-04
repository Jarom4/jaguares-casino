import type { ReactNode } from "react";
import { cx } from "@/components/ui";

const dt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "short" });
export const when = (iso: string | null | undefined): string => (iso ? dt.format(new Date(iso)) : "—");

export const GAME_NAMES: Record<string, string> = {
  dados: "Dados",
  blackjack: "Blackjack",
  ruleta: "Ruleta",
  baccarat: "Baccarat",
  casino_holdem: "Póker",
  crash: "Crash",
  futbol_1x2: "Deportes (1X2)",
};
export const gameName = (id: string): string => GAME_NAMES[id] ?? id;

/** Cifra destacada del panel. */
export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: string; tone?: "ok" | "bad" | "warn" }) {
  return (
    <div className="rounded-2xl border border-ink-700/80 bg-ink-900/70 p-4">
      <p className="text-[0.65rem] font-bold uppercase tracking-[0.2em] text-frost-500">{label}</p>
      <p
        className={cx(
          "mt-1.5 font-display text-2xl font-bold tabular-nums",
          tone === "ok" ? "text-ok" : tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn" : "text-frost-50",
        )}
      >
        {value}
      </p>
      {hint && <p className="mt-0.5 text-xs text-frost-600">{hint}</p>}
    </div>
  );
}

export function Panel({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="panel-lux rounded-2xl p-5 sm:p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-serif text-2xl font-semibold text-frost-50">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="-mx-2 overflow-x-auto px-2">
      <table className="w-full min-w-[560px] text-left text-sm">
        <thead className="text-[0.68rem] uppercase tracking-[0.14em] text-frost-500">
          <tr>
            {head.map((h, i) => (
              <th key={i} className="whitespace-nowrap pb-2 pr-3 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-ink-700/60 tabular-nums">{children}</tbody>
      </table>
    </div>
  );
}
