"use client";

import { useCallback, useEffect, useState } from "react";
import { GameGlyph, type GlyphName } from "@/components/GameGlyph";
import { Button, cx } from "@/components/ui";
import { api } from "@/lib/api";
import { credits, signed } from "@/lib/money";
import type { Wallet } from "@/lib/types";

/** Saldo en vivo para la tarjeta de socio. */
export function MemberBalance() {
  const [w, setW] = useState<Wallet | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    api<Wallet>("/api/v1/wallet").then(setW, () => setErr(true));
  }, []);
  return (
    <div>
      <p className="text-[0.68rem] font-bold uppercase tracking-[0.3em] text-frost-500">Saldo disponible</p>
      <p className="text-gold mt-1 font-serif text-4xl font-bold tabular-nums sm:text-5xl" data-testid="member-balance">
        {w ? credits(w.available) : err ? "—" : "…"}
      </p>
      {w && w.reserved > 0 && <p className="mt-1 text-xs text-frost-500">En juego: {credits(w.reserved)}</p>}
    </div>
  );
}

// ------------------------------------------------------------------ historial de juego (como en la cuenta de un casino)
type Round = { id: string; game_id: string; bet: number; payout: number | null; net: number | null; outcome: string | null; state: string; created_at: string };
type Rounds = { items: Round[]; next_before: string | null };

const GAMES: { id: string | null; label: string }[] = [
  { id: null, label: "Todos" },
  { id: "blackjack", label: "Blackjack" },
  { id: "ruleta", label: "Ruleta" },
  { id: "baccarat", label: "Baccarat" },
  { id: "casino_holdem", label: "Póker" },
  { id: "crash", label: "Crash" },
];
const NAME: Record<string, string> = { blackjack: "Blackjack", ruleta: "Ruleta", baccarat: "Baccarat", casino_holdem: "Póker", crash: "Crash", dados: "Dados", futbol_1x2: "Deportes" };
const GLYPH: Record<string, GlyphName> = { blackjack: "blackjack", ruleta: "ruleta", baccarat: "baccarat", casino_holdem: "poker", crash: "crash", dados: "dados", futbol_1x2: "deportes" };
const fmt = new Intl.DateTimeFormat("es-MX", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

export function GameHistory() {
  const [game, setGame] = useState<string | null>(null);
  const [rows, setRows] = useState<Round[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async (g: string | null, before: string | null) => {
    setBusy(true);
    setErr(null);
    try {
      const q = new URLSearchParams({ limit: "20" });
      if (g) q.set("game_id", g);
      if (before) q.set("before", before);
      const r = await api<Rounds>(`/api/v1/games/rounds?${q}`);
      setRows((prev) => (before && prev ? [...prev, ...r.items] : r.items));
      setNext(r.next_before);
    } catch {
      setErr("No pudimos cargar tu historial. Intenta de nuevo.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load(game, null);
  }, [game, load]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Filtrar por juego">
        {GAMES.map((g) => (
          <button key={g.label} type="button" className="chip-filter" aria-pressed={game === g.id} onClick={() => setGame(g.id)}>
            {g.label}
          </button>
        ))}
      </div>
      {err && <p className="text-sm text-bad">{err}</p>}
      {rows && rows.length === 0 && <p className="rounded-xl border border-ink-700 p-6 text-center text-sm text-frost-500" data-testid="history-empty">Todavía no hay jugadas aquí. ¡Elige una sala y empieza!</p>}
      {rows && rows.length > 0 && (
        <ul className="divide-y divide-ink-700/70 overflow-hidden rounded-2xl border border-ink-700/80 bg-ink-900/70" data-testid="account-history">
          {rows.map((r) => {
            const net = r.net ?? 0;
            const open = r.net === null;
            return (
              <li key={r.id} className="flex items-center gap-3 px-4 py-3">
                <GameGlyph name={GLYPH[r.game_id] ?? "blackjack"} className="size-10 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="font-semibold text-frost-50">{NAME[r.game_id] ?? r.game_id}</p>
                  <p className="text-xs text-frost-500">{fmt.format(new Date(r.created_at))} · apuesta {credits(r.bet)}</p>
                </div>
                <p className={cx("text-right font-display text-lg font-bold tabular-nums", open ? "text-frost-500" : net > 0 ? "text-ok" : net < 0 ? "text-bad" : "text-frost-100")}>
                  {open ? "En juego" : net === 0 ? "±0" : signed(net)}
                </p>
              </li>
            );
          })}
        </ul>
      )}
      {next && (
        <div className="text-center">
          <Button variant="ghost" onClick={() => void load(game, next)} loading={busy}>
            Ver más
          </Button>
        </div>
      )}
      {!rows && <p className="text-sm text-frost-500">Cargando…</p>}
    </div>
  );
}
