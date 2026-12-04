"use client";

/** Piezas de la pantalla de Crash. SOLO presentación: saldo, historial y pruebas vienen del servidor. */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Badge, Button, Card, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { CatalogItem, SeedOut } from "@/lib/dice";
import { credits, signed } from "@/lib/money";
import type { Wallet } from "@/lib/types";

export const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
export const times = (x100: number): string => `${(x100 / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}×`;

export type HistoryRound = {
  id: string;
  state: string;
  bet: number;
  payout: number | null;
  net: number | null;
  result: Record<string, unknown> | null;
  params: Record<string, unknown> | null;
  created_at: string;
  fairness?: { commitment: string; nonce: number; seed_revealed: boolean } | null;
};
export type Stats = { played: number; wins: number; losses: number; total_bet: number; total_paid: number; net: number };

export const ERROR_TEXT: Record<string, string> = {
  insufficient_funds: "No tienes créditos suficientes para esa apuesta.",
  bet_invalid: "El importe no es válido para este juego (revisa el múltiplo permitido).",
  bet_out_of_range: "La apuesta está fuera de los límites del juego.",
  invalid_bet: "La apuesta no es válida.",
  game_unavailable: "El juego no está disponible en este momento.",
  open_round_exists: "Ya tienes una partida abierta: la recuperamos.",
  service_busy: "El servidor está ocupado. Intenta de nuevo en un instante.",
  fairness_unavailable: "La verificación de resultados no está disponible; reintenta más tarde.",
  rate_limited: "Vas demasiado rápido. Espera unos segundos.",
  too_early: "Todavía no se puede cobrar.",
  too_late: "Tu cobro llegó después de la caída.",
};
export const errorText = (err: unknown): string => (err instanceof ApiError ? (ERROR_TEXT[err.code] ?? err.message) : "Ocurrió un error inesperado.");
/** Fallo del que no se sabe si la solicitud llegó. */
export const isLost = (err: unknown): boolean => err instanceof ApiError && (err.status === 0 || err.status >= 500);

export function useGameData(gameId: string) {
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [history, setHistory] = useState<HistoryRound[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadWallet = useCallback(async () => {
    try {
      setWallet(await api<Wallet>("/api/v1/wallet"));
    } catch (err) {
      setLoadError(errorText(err));
    }
  }, []);
  const loadHistory = useCallback(
    async (before?: string) => {
      try {
        const r = await api<{ items: HistoryRound[]; next_before: string | null }>(
          `/api/v1/games/rounds?game_id=${gameId}&limit=12${before ? `&before=${encodeURIComponent(before)}` : ""}`,
        );
        setHistory((prev) => (before ? [...prev, ...r.items] : r.items));
        setNextBefore(r.next_before);
      } catch {
        /* el error principal ya se muestra */
      }
    },
    [gameId],
  );
  const loadStats = useCallback(async () => {
    try {
      setStats(await api<Stats>(`/api/v1/games/${gameId}/stats`));
    } catch {
      /* opcional */
    }
  }, [gameId]);
  const refresh = useCallback(async () => {
    await Promise.all([loadWallet(), loadHistory(), loadStats()]);
  }, [loadWallet, loadHistory, loadStats]);

  useEffect(() => {
    (async () => {
      try {
        const found = (await api<CatalogItem[]>("/api/v1/games")).find((c) => c.game_id === gameId) ?? null;
        setItem(found);
        if (!found) setLoadError("El juego no está disponible en este momento.");
      } catch (err) {
        setLoadError(errorText(err));
      }
    })();
    void refresh();
  }, [gameId, refresh]);

  return { item, wallet, stats, history, nextBefore, loadError, loadWallet, loadHistory, refresh };
}

export function Header({ eyebrow, title, balance, surplus, children }: { eyebrow: string; title: string; balance: number; surplus: number; children?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2 px-1">
      <div className="min-w-0">
        <p className="truncate text-[10px] font-semibold uppercase tracking-wider text-copper-300 sm:text-xs">{eyebrow}</p>
        <h2 className="font-serif text-2xl font-semibold text-frost-50 sm:text-3xl">{title}</h2>
      </div>
      <div className="flex flex-none gap-4 text-right">
        {children}
        <div className="arc-balance">
          <p className="whitespace-nowrap text-[11px] uppercase tracking-wider text-frost-500">{surplus > 0 ? `Saldo · exc. ${credits(surplus)}` : "Saldo"}</p>
          <p className="font-display text-lg font-semibold tabular-nums text-cyan-300 sm:text-2xl" data-testid="balance">
            {credits(balance)}
          </p>
        </div>
      </div>
    </div>
  );
}

export function BetBox({ bets, value, onChange, disabled, label = "Apuesta" }: { bets: number[]; value: number; onChange: (v: number) => void; disabled: boolean; label?: string }) {
  const i = bets.indexOf(value);
  return (
    <div className="sl-bet" role="group" aria-label={label}>
      <button type="button" className="sl-step" onClick={() => onChange(bets[i - 1])} disabled={disabled || i <= 0} aria-label="Bajar apuesta" data-testid="bet-down">
        −
      </button>
      <label className="sl-betbox">
        <span>{label}</span>
        <select value={value} onChange={(e) => onChange(Number(e.target.value))} disabled={disabled} data-testid="bet-select" aria-label={label}>
          {bets.map((b) => (
            <option key={b} value={b}>
              {credits(b)}
            </option>
          ))}
        </select>
      </label>
      <button type="button" className="sl-step" onClick={() => onChange(bets[i + 1])} disabled={disabled || i >= bets.length - 1} aria-label="Subir apuesta" data-testid="bet-up">
        +
      </button>
    </div>
  );
}

export const BETS = [100, 200, 300, 500, 1000, 1500, 2000, 3000, 5000];

/**
 * Lleva la zona de juego a la vista SOLO si hace falta (si ya se ve entera entre el encabezado y la barra de juego, la
 * página no se mueve).
 */
export function revealIfHidden(stage: HTMLElement | null, focus: Element | null, smooth: boolean): void {
  if (!stage || !focus) return;
  const box = focus.getBoundingClientRect();
  const dock = document.querySelector('[data-testid="play-dock"]')?.getBoundingClientRect();
  const header = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0;
  const bottom = Math.min(window.innerHeight, dock ? dock.top : window.innerHeight);
  if (box.top >= header - 1 && box.bottom <= bottom + 1) return;
  stage.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" });
}

type HistoryProps = {
  history: HistoryRound[];
  stats: Stats | null;
  nextBefore: string | null;
  more: (before: string) => void;
  describe: (r: HistoryRound) => string;
  multiplier: (r: HistoryRound) => string;
  onProof: (id: string) => void;
};

export function History({ history, stats, nextBefore, more, describe, multiplier, onProof }: HistoryProps) {
  const STATE: Record<string, string> = { SETTLED: "Liquidada", REFUNDED: "Devuelta", FAILED: "No completada", RESERVED: "En curso", RUNNING: "Liquidando" };
  return (
    <Card>
      <h3 className="font-serif text-xl font-semibold text-frost-50">Historial</h3>
      <div className="mt-1 h-8 overflow-hidden">
        {stats && (
          <p className="text-xs text-frost-500" data-testid="stats">
            Rondas: {stats.played} · pagaron más que la apuesta: {stats.wins} · neto {signed(stats.net)}
          </p>
        )}
      </div>
      {/* alto fijo: el historial no cambia la altura de la página al crecer */}
      {history.length === 0 ? (
        <p className="mt-2 h-80 text-sm text-frost-500">Todavía no has jugado.</p>
      ) : (
        <ul className="mt-2 h-80 content-start divide-y divide-ink-700/60 overflow-y-auto" data-testid="history">
          {history.map((h) => (
            <li key={h.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm" data-testid="history-row" data-round={h.id}>
              <span className="text-xs text-frost-500">{dateFmt.format(new Date(h.created_at))}</span>
              <span className="text-frost-300">apuesta {credits(h.bet)}</span>
              <span className={cx("font-semibold tabular-nums", (h.net ?? 0) > 0 ? "text-ok" : "text-frost-100")}>premio {h.payout === null ? "—" : credits(h.payout)}</span>
              <span className="tabular-nums text-copper-300" data-testid="history-multiplier">
                {h.result ? multiplier(h) : "—"}
              </span>
              <Badge tone={h.state === "SETTLED" ? "muted" : "copper"}>{STATE[h.state] ?? h.state}</Badge>
              <span className="w-full text-xs text-frost-600">
                ronda <code>{h.id.slice(0, 8)}</code>
                {h.result && <> · {describe(h)}</>}
              </span>
              <button type="button" className="text-xs text-cyan-300 underline-offset-2 hover:underline" onClick={() => onProof(h.id)}>
                {h.fairness?.seed_revealed ? "verificar" : "prueba"}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2 h-10">
        {nextBefore && (
          <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => more(nextBefore)}>
            Ver más
          </Button>
        )}
      </div>
    </Card>
  );
}

export function useProof(onError: (m: string) => void) {
  const [proof, setProof] = useState<string | null>(null);
  const open = useCallback(
    async (id: string) => {
      try {
        setProof(JSON.stringify(await api<unknown>(`/api/v1/games/fairness/rounds/${id}`), null, 2));
      } catch (err) {
        onError(errorText(err));
      }
    },
    [onError],
  );
  return { proof, open };
}

export function Verification({ tool, proof, busy, onRevealed, onError }: { tool: string; proof: string | null; busy: boolean; onRevealed: () => void; onError: (m: string) => void }) {
  const csrf = useCsrf();
  const [seed, setSeed] = useState<SeedOut | null>(null);
  const [working, setWorking] = useState(false);
  async function act(kind: "commit" | "rotate") {
    setWorking(true);
    try {
      if (kind === "commit") setSeed(await api<SeedOut>("/api/v1/games/fairness/commit", { method: "POST", csrf }));
      else {
        setSeed((await api<{ revealed: SeedOut }>("/api/v1/games/fairness/rotate", { method: "POST", csrf })).revealed);
        onRevealed();
      }
    } catch (err) {
      onError(err instanceof ApiError && err.code === "seed_has_open_rounds" ? "Tienes una partida abierta: termínala antes de revelar la semilla." : errorText(err));
    } finally {
      setWorking(false);
    }
  }
  return (
    <Card>
      <h3 className="font-serif text-xl font-semibold text-frost-50">Verificación</h3>
      <p className="mt-1 text-sm text-frost-500">Cada resultado sale de una semilla del servidor comprometida antes de apostar. Al revelarla puedes comprobarlo.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => void act("commit")} disabled={working} data-testid="commit-seed">
          Ver mi compromiso
        </Button>
        <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => void act("rotate")} disabled={working || busy} data-testid="reveal-seed">
          Revelar semilla
        </Button>
      </div>
      {seed && (
        <div className="mt-2 break-all font-mono text-xs text-frost-500" data-testid="seed-box">
          <p>Compromiso: {seed.commitment}</p>
          {seed.revealed_seed && <p>Semilla revelada: {seed.revealed_seed}</p>}
        </div>
      )}
      {proof && (
        <div className="mt-3" data-testid="proof-box">
          <p className="text-xs text-frost-500">
            Guarda este texto como <code>prueba.json</code> y ejecuta <code>python backend/tools/{tool} prueba.json</code>. Sin la semilla revelada solo hay compromiso.
          </p>
          <textarea readOnly value={proof} className="mt-1 h-40 w-full rounded-xl border border-ink-600 bg-ink-950 p-2 font-mono text-[11px] text-frost-300" aria-label="Prueba de la ronda" />
        </div>
      )}
    </Card>
  );
}

export function RulesButton({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <>
      <div className="flex justify-end">
        <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => setOpen(true)} data-testid="open-rules">
          Reglas y matemática
        </Button>
      </div>
      <dialog ref={ref} className="sl-dialog" onClose={() => setOpen(false)} aria-label={title}>
        <div data-testid="rules-body">
          <h3 className="font-serif text-2xl font-semibold text-frost-50">{title}</h3>
          {children}
        </div>
        <Button variant="copper" className="mt-4 w-full" onClick={() => setOpen(false)}>
          Cerrar
        </Button>
      </dialog>
    </>
  );
}

export function MathTable({ rows }: { rows: [string, string][] }) {
  return (
    <table className="mt-2 w-full text-sm" data-testid="rules-math">
      <tbody>
        {rows.map(([label, value]) => (
          <tr key={label} className="border-t border-ink-700/60">
            <th scope="row" className="py-1 pr-3 text-left font-normal text-frost-300">
              {label}
            </th>
            <td className="py-1 text-right tabular-nums text-frost-50">{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Veredicto honesto: un premio menor que la apuesta nunca se anuncia como victoria. */
export function verdict(bet: number, payout: number): { tone: "big" | "win" | "push" | "partial" | "lose"; title: string } {
  if (payout >= bet * 10) return { tone: "big", title: `¡Premio grande! Ganas ${credits(payout)}` };
  if (payout > bet) return { tone: "win", title: `Ganas ${credits(payout)}` };
  if (payout === bet) return { tone: "push", title: `Recuperas tu apuesta (${credits(payout)})` };
  if (payout > 0) return { tone: "partial", title: `Recuperas ${credits(payout)} de ${credits(bet)}: menos de lo apostado` };
  return { tone: "lose", title: "Sin premio en esta ronda" };
}
