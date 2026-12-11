"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { BettingTable } from "@/components/roulette/BettingTable";
import { RouletteWheel, type Spin } from "@/components/roulette/RouletteWheel";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Select, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { CatalogItem, SeedOut } from "@/lib/dice";
import { credits, signed } from "@/lib/money";
import {
  CHIPS,
  COLOR_LABEL,
  MAX_SELECTION,
  SELECTIONS,
  chipText,
  colorOf,
  selectionName,
  totalOf,
  type RouletteRound,
} from "@/lib/roulette";
import type { Wallet } from "@/lib/types";
import { useMediaQuery } from "@/lib/useMediaQuery";
import { useReducedMotion } from "@/lib/useReducedMotion";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
const GAME = "ruleta";
type Stats = { played: number; wins: number; losses: number; pushes: number; total_bet: number; total_paid: number; total_lost: number; net: number };
type Bets = Record<string, number>;

const ERROR_TEXT: Record<string, string> = {
  insufficient_funds: "No tienes créditos suficientes para esas apuestas.",
  invalid_bet: "Alguna apuesta no es válida.",
  bet_invalid: "El total no coincide con las apuestas.",
  bet_out_of_range: "El total está fuera de los límites del juego.",
  game_unavailable: "La ruleta no está disponible en este momento.",
  service_busy: "El servidor está ocupado. Intenta de nuevo en un instante.",
  fairness_unavailable: "La verificación de resultados no está disponible; reintenta más tarde.",
};

export function RouletteGame() {
  const csrf = useCsrf();
  const reduced = useReducedMotion();
  const vertical = useMediaQuery("(max-width: 767px)");
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [history, setHistory] = useState<RouletteRound[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const [bets, setBets] = useState<Bets>({});
  const [undo, setUndo] = useState<Bets[]>([]);
  const [lastBets, setLastBets] = useState<Bets | null>(null);
  const [chip, setChip] = useState(100);
  const [removing, setRemoving] = useState(false);
  const [helperNumber, setHelperNumber] = useState(17);
  const [hint, setHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);

  const [phase, setPhase] = useState<"betting" | "sending" | "spinning" | "result">("betting");
  const [spin, setSpin] = useState<Spin>(null);
  const [round, setRound] = useState<RouletteRound | null>(null);
  const pending = useRef<RouletteRound | null>(null);
  const busyRef = useRef(false); // bloqueo SÍNCRONO contra el doble clic
  const stageRef = useRef<HTMLElement>(null);
  const intent = useRef<{ key: string; fingerprint: string } | null>(null); // una clave de idempotencia por intención de giro

  const [rulesOpen, setRulesOpen] = useState(false);
  const rulesRef = useRef<HTMLDialogElement>(null);
  const [seed, setSeed] = useState<SeedOut | null>(null);
  const [seedBusy, setSeedBusy] = useState(false);
  const [proof, setProof] = useState<{ id: string; text: string } | null>(null);

  const locked = phase === "sending" || phase === "spinning" || offline;
  const total = totalOf(bets);
  const minTotal = item?.min_bet ?? 100;
  const canSpin = !!item && !!wallet && !locked && total >= minTotal && total <= wallet.available;

  const loadWallet = useCallback(async () => {
    try {
      setWallet(await api<Wallet>("/api/v1/wallet"));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar tu saldo.");
    }
  }, []);
  const loadHistory = useCallback(async (before?: string) => {
    try {
      const r = await api<{ items: RouletteRound[]; next_before: string | null }>(
        `/api/v1/games/rounds?game_id=${GAME}&limit=14${before ? `&before=${encodeURIComponent(before)}` : ""}`,
      );
      setHistory((prev) => (before ? [...prev, ...r.items] : r.items));
      setNextBefore(r.next_before);
    } catch {
      /* el error principal ya se muestra */
    }
  }, []);
  const loadStats = useCallback(async () => {
    try {
      setStats(await api<Stats>(`/api/v1/games/${GAME}/stats`));
    } catch {
      /* opcional */
    }
  }, []);
  const refreshAll = useCallback(async () => {
    await Promise.all([loadWallet(), loadHistory(), loadStats()]);
  }, [loadWallet, loadHistory, loadStats]);

  useEffect(() => {
    (async () => {
      try {
        const cat = await api<CatalogItem[]>("/api/v1/games");
        const found = cat.find((c) => c.game_id === GAME) ?? null;
        setItem(found);
        if (!found) setLoadError("La ruleta no está disponible en este momento.");
      } catch (err) {
        setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar el juego.");
      } finally {
        setReady(true);
      }
    })();
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    const d = rulesRef.current;
    if (!d) return;
    if (rulesOpen && !d.open) d.showModal();
    if (!rulesOpen && d.open) d.close();
  }, [rulesOpen]);

  /** Coloca (o quita) una ficha. Solo intención: el servidor vuelve a validar límites y saldo. */
  function place(key: string) {
    if (locked) return;
    setError(null);
    setHint(null);
    if (phase === "result") {
      setPhase("betting");
      setRound(null);
    }
    const current = bets[key] ?? 0;
    const next = { ...bets };
    if (removing) {
      if (!current) return;
      const left = current - chip;
      if (left >= 100) next[key] = left;
      else delete next[key];
    } else {
      if (current + chip > MAX_SELECTION) {
        setHint(`Máximo ${credits(MAX_SELECTION)} créditos por selección (${selectionName(key)} tiene ${credits(current)}).`);
        return;
      }
      if (wallet && total + chip > wallet.available) {
        setHint("No tienes créditos disponibles para otra ficha de ese valor.");
        return;
      }
      next[key] = current + chip;
    }
    setUndo((u) => [...u.slice(-60), bets]);
    setBets(next);
  }

  function replace(next: Bets) {
    if (locked) return;
    setUndo((u) => [...u.slice(-60), bets]);
    setBets(next);
    setHint(null);
    if (phase === "result") {
      setPhase("betting");
      setRound(null);
    }
  }

  async function doSpin(retry = false) {
    if (busyRef.current || (!retry && !canSpin) || !item) return;
    busyRef.current = true;
    setError(null);
    setHint(null);
    setOffline(false);
    setRound(null);
    setPhase("sending");
    // solo si la mesa no está a la vista (evita el salto en cada apuesta)
    const sr = stageRef.current?.getBoundingClientRect();
    if (sr && (sr.top < -sr.height * 0.25 || sr.top > window.innerHeight * 0.5)) stageRef.current?.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
    const sent = { ...bets };
    const fingerprint = JSON.stringify(Object.entries(sent).sort());
    if (!intent.current || intent.current.fingerprint !== fingerprint) intent.current = { key: crypto.randomUUID(), fingerprint };
    try {
      const r = await api<RouletteRound>(`/api/v1/games/${GAME}/rounds`, {
        method: "POST",
        csrf,
        idempotencyKey: intent.current.key,
        body: { variant_id: item.variant_id, bet: totalOf(sent), params: { bets: sent } },
      });
      intent.current = null;
      if (!r.result) {
        setError("El giro no se completó y tu apuesta no se perdió. Revisa el historial antes de volver a girar.");
        setPhase("betting");
        busyRef.current = false;
        await refreshAll();
        return;
      }
      pending.current = r;
      setLastBets(sent);
      setPhase("spinning");
      setSpin({ id: r.id, number: r.result.number });
    } catch (err) {
      busyRef.current = false;
      setPhase("betting");
      if (err instanceof ApiError && err.status === 0) setOffline(true); // se reintenta con la MISMA clave: nunca cobra dos veces
      else {
        intent.current = null;
        setError(err instanceof ApiError ? (ERROR_TEXT[err.code] ?? err.message) : "Ocurrió un error inesperado.");
        void refreshAll();
      }
    }
  }

  // El resultado, el saldo y el historial solo se muestran cuando la bola ya cayó (la animación no decide nada).
  const settled = useCallback(
    (id: string) => {
      const r = pending.current;
      if (!r || r.id !== id) return;
      pending.current = null;
      busyRef.current = false;
      setRound(r);
      setPhase("result");
      setBets({});
      setUndo([]);
      void refreshAll();
    },
    [refreshAll],
  );

  async function seedAction(kind: "commit" | "rotate") {
    setSeedBusy(true);
    try {
      if (kind === "commit") setSeed(await api<SeedOut>("/api/v1/games/fairness/commit", { method: "POST", csrf }));
      else {
        const r = await api<{ revealed: SeedOut }>("/api/v1/games/fairness/rotate", { method: "POST", csrf });
        setSeed(r.revealed);
        await loadHistory();
      }
    } catch (err) {
      setError(err instanceof ApiError ? (err.code === "seed_has_open_rounds" ? "Tienes una partida abierta (p. ej. Blackjack): termínala antes de revelar la semilla." : err.message) : "No se pudo completar.");
    } finally {
      setSeedBusy(false);
    }
  }
  async function openProof(id: string) {
    try {
      setProof({ id, text: JSON.stringify(await api<unknown>(`/api/v1/games/fairness/rounds/${id}`), null, 2) });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo obtener la prueba.");
    }
  }

  if (loadError && !item)
    return (
      <Alert tone="error" title="La ruleta no está disponible">
        {loadError}
      </Alert>
    );
  if (!ready || !item || !wallet)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Preparando la mesa…
      </p>
    );

  const result = phase === "result" ? (round?.result ?? null) : null;
  const shownBalance = phase === "spinning" && pending.current ? wallet.available - pending.current.bet : wallet.available;
  const recent = history.filter((h) => h.result && h.id !== spin?.id).slice(0, 12);
  const recentShown = phase === "result" && round ? [round, ...recent].slice(0, 12) : recent;
  const helperList = [...SELECTIONS.values()].filter((s) => ["straight", "split", "street", "corner", "line"].includes(s.kind) && s.numbers.includes(helperNumber));

  return (
    <div className="game-split game-split--side space-y-6">
      <section ref={stageRef} aria-label="Mesa de ruleta" className="rl-stage relative scroll-mt-20 overflow-hidden rounded-3xl border border-ink-700/80 p-3 shadow-panel sm:p-6">
        <div className="bg-grid pointer-events-none absolute inset-0 opacity-50" aria-hidden="true" />
        <div className="relative flex flex-wrap items-center justify-between gap-3 px-1">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-copper-300">Créditos virtuales · europea · un solo cero</p>
            <h2 className="font-serif text-3xl font-semibold text-frost-50 sm:text-4xl">Ruleta</h2>
          </div>
          <div className="flex gap-5 text-right">
            <div>
              <p className="text-xs uppercase tracking-wider text-frost-500">En la mesa</p>
              <p className="font-display text-xl font-semibold tabular-nums text-copper-300 sm:text-2xl" data-testid="total-bet">
                {credits(phase === "spinning" && pending.current ? pending.current.bet : total)}
              </p>
            </div>
            <div>
              <p className="text-xs uppercase tracking-wider text-frost-500">Saldo disponible</p>
              <p className="font-display text-xl font-semibold tabular-nums text-cyan-300 sm:text-2xl" data-testid="balance">
                {credits(shownBalance)}
              </p>
              {wallet.surplus > 0 && <p className="text-xs text-frost-500">Excedente {credits(wallet.surplus)}</p>}
            </div>
          </div>
        </div>

        <div className="rl-split relative mt-3 grid items-center gap-3 lg:grid-cols-[1.4fr_1fr]">
          <div className="mx-auto w-full max-w-2xl">
            <RouletteWheel spin={spin} reduced={reduced} onDone={settled} />
          </div>
          <div className="space-y-3">
            <div className="min-h-32" aria-live="polite" data-testid="result-area">
              {(phase === "sending" || phase === "spinning") && (
                <p className="flex items-center justify-center gap-2 py-10 text-sm font-semibold uppercase tracking-wider text-frost-300" role="status">
                  <Spinner /> No va más… la bola está girando
                </p>
              )}
              {result && round && round.net !== null && (
                <div
                  data-testid="result-banner"
                  data-number={result.number}
                  data-net={round.net}
                  className={cx("bj-pop rounded-2xl border bg-ink-900/70 px-4 py-4 text-center", round.net > 0 ? "result-win" : round.net < 0 ? "result-lose" : "border-ink-500")}
                >
                  <p className="rl-number mx-auto" data-color={result.color} data-testid="winning-number">
                    {result.number}
                  </p>
                  <p className="mt-1 text-xs uppercase tracking-wider text-frost-500">{COLOR_LABEL[result.color]}</p>
                  <p className={cx("mt-2 font-display text-lg font-semibold", round.net > 0 ? "text-ok" : round.net < 0 ? "text-bad" : "text-frost-100")} data-testid="result-text">
                    {round.net > 0 ? `¡Ganaste ${credits(round.net)} créditos!` : round.net < 0 ? `Perdiste ${credits(-round.net)} créditos` : "Recuperas exactamente lo apostado"}
                  </p>
                  <p className="mt-1 text-xs text-frost-500" data-testid="result-detail">
                    Apostado {credits(round.bet)} · pago bruto {credits(round.payout ?? 0)} · neto {signed(round.net)}
                  </p>
                  {Object.keys(result.wins).length > 0 && (
                    <ul className="mt-2 flex flex-wrap justify-center gap-1.5">
                      {Object.entries(result.wins).map(([k, v]) => (
                        <li key={k}>
                          <Badge tone="ok">
                            {selectionName(k)} → {credits(v)}
                          </Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              {phase === "betting" && !offline && <p className="py-10 text-center text-sm text-frost-500">Elige una ficha, toca la mesa y pulsa «Girar».</p>}
              {offline && (
                <div data-testid="offline">
                  <Alert tone="warn" title="Sin conexión con el servidor">
                    No sabemos si el giro llegó. Reintentar usa la misma operación: si ya se había jugado, verás ese resultado y no se cobra otra vez.
                    <div className="mt-3">
                      <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => void doSpin(true)} data-testid="retry">
                        Reintentar
                      </Button>
                    </div>
                  </Alert>
                </div>
              )}
              {error && (
                <div className="mt-2">
                  <Alert tone="error">{error}</Alert>
                </div>
              )}
            </div>
            <div>
              <p className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-frost-500">Últimos números</p>
              <ol className="flex flex-wrap gap-1.5" data-testid="recent">
                {recentShown.length === 0 && <li className="text-xs text-frost-600">Aún no hay giros.</li>}
                {recentShown.map((h, i) => (
                  <li key={`${h.id}-${i}`} className="rl-pill" data-color={h.result?.color}>
                    {h.result?.number}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      </section>

      <div className="play-dock" data-testid="play-dock">
          <Button variant="copper" onClick={() => void doSpin()} disabled={!canSpin} loading={phase === "sending"} data-testid="spin" className="min-h-14 w-full text-base">
            Girar · {credits(total)}
          </Button>
      </div>


      <Card className="space-y-4 !p-3 sm:!p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Valor de la ficha">
            {CHIPS.map((c) => (
              <button
                key={c}
                type="button"
                role="radio"
                aria-checked={chip === c}
                data-testid={`chip-${c}`}
                data-tier={c >= 5000 ? 4 : c >= 1000 ? 3 : c >= 500 ? 2 : 1}
                onClick={() => setChip(c)}
                className="rl-chip-btn"
              >
                {chipText(c)}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" className="min-h-11 px-3 text-xs" aria-pressed={removing} onClick={() => setRemoving((v) => !v)} data-testid="mode-remove">
              {removing ? "Modo: quitar fichas" : "Modo: poner fichas"}
            </Button>
            <Button variant="ghost" className="min-h-11 px-3 text-xs" onClick={() => setRulesOpen(true)} data-testid="open-rules">
              Reglas y pagos
            </Button>
          </div>
        </div>

        <BettingTable vertical={vertical} bets={bets} disabled={locked} winner={result?.number ?? null} onPick={place} />
        {hint && (
          <p className="text-sm text-warn" role="status" data-testid="hint">
            {hint}
          </p>
        )}

        <div className="grid grid-cols-3 gap-2">
          <Button
            variant="ghost"
            onClick={() => {
              const prev = undo[undo.length - 1];
              if (prev && !locked) {
                setBets(prev);
                setUndo(undo.slice(0, -1));
              }
            }}
            disabled={locked || undo.length === 0}
            data-testid="undo"
          >
            Deshacer
          </Button>
          <Button variant="ghost" onClick={() => replace({})} disabled={locked || total === 0} data-testid="clear">
            Quitar todo
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              if (!lastBets) return;
              if (totalOf(lastBets) > wallet.available) setHint("No tienes saldo para repetir la última apuesta.");
              else replace({ ...lastBets });
            }}
            disabled={locked || !lastBets}
            data-testid="repeat"
          >
            Repetir apuesta
          </Button>
        </div>

        {total > 0 && (
          <ul className="flex flex-wrap gap-2" data-testid="bet-list" aria-label="Apuestas colocadas">
            {Object.entries(bets).map(([key, amount]) => (
              <li key={key}>
                <button
                  type="button"
                  disabled={locked}
                  onClick={() => {
                    const next = { ...bets };
                    delete next[key];
                    replace(next);
                  }}
                  className="min-h-10 rounded-full bg-ink-800 px-3 text-xs text-frost-100 ring-1 ring-ink-600 hover:ring-bad/60 disabled:opacity-50"
                  aria-label={`Retirar ${selectionName(key)}, ${credits(amount)} créditos`}
                >
                  {selectionName(key)} · <b className="tabular-nums">{credits(amount)}</b> <span aria-hidden="true">✕</span>
                </button>
              </li>
            ))}
          </ul>
        )}

        <details className="rounded-xl bg-ink-900/60 p-3 ring-1 ring-ink-700" data-testid="helper">
          <summary className="min-h-8 cursor-pointer text-sm font-semibold text-frost-300">Apuestas internas con botones grandes (cómodo en el teléfono)</summary>
          <div className="mt-3 space-y-3">
            <div className="max-w-xs">
              <Select id="helper-number" label="Número" value={helperNumber} onChange={(e) => setHelperNumber(Number(e.target.value))}>
                {Array.from({ length: 37 }, (_, n) => (
                  <option key={n} value={n}>
                    {n} ({COLOR_LABEL[colorOf(n)]})
                  </option>
                ))}
              </Select>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
              {helperList.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  disabled={locked}
                  data-testid={`helper-${s.key}`}
                  onClick={() => place(s.key)}
                  className="min-h-12 rounded-xl bg-ink-800 px-2 py-1 text-left text-xs text-frost-100 ring-1 ring-ink-600 hover:ring-cyan-400/60 disabled:opacity-50"
                >
                  <span className="block font-semibold">{s.label}</span>
                  <span className="text-frost-500">
                    {s.odds}:1{bets[s.key] ? ` · ${credits(bets[s.key])}` : ""}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </details>
        <p className="text-xs text-frost-600">
          De 100 a 5.000 créditos por selección; el total no puede superar tu saldo disponible. Créditos virtuales sin valor real.
        </p>
      </Card>

      <dialog
        ref={rulesRef}
        onClose={() => setRulesOpen(false)}
        aria-labelledby="reglas-rl-titulo"
        data-testid="rules-dialog"
        className="m-auto max-h-[88vh] w-[min(44rem,94vw)] overflow-y-auto rounded-2xl border border-ink-600 bg-ink-850 p-0 text-frost-100 shadow-panel backdrop:bg-black/70"
      >
        <div className="space-y-4 p-5 text-sm leading-relaxed text-frost-300">
          <div className="flex items-center justify-between gap-3">
            <h2 id="reglas-rl-titulo" className="font-serif text-2xl font-semibold text-frost-50">
              Reglas de la ruleta europea · v{item.game_version}
            </h2>
            <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={() => setRulesOpen(false)}>
              Cerrar
            </Button>
          </div>
          <p>37 casillas (0–36), un solo cero, todas con la misma probabilidad (1/37). 18 números rojos, 18 negros y el 0 verde.</p>
          <p>El 0 no pertenece a rojo, negro, par, impar, falta, pasa, docenas ni columnas: esas apuestas se pierden cuando sale.</p>
          <table className="w-full text-left text-xs" data-testid="rules-table">
            <caption className="pb-2 text-left text-frost-500">El pago bruto incluye la devolución de la apuesta ganadora.</caption>
            <thead className="text-frost-500">
              <tr>
                <th className="pr-3">Apuesta</th>
                <th className="pr-3">Números</th>
                <th className="pr-3">Pago neto</th>
                <th>100 créditos cobran</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["Pleno", 1], ["Caballo", 2], ["Transversal", 3], ["Cuadro", 4], ["Seisena", 6], ["Docena / Columna", 12], ["Rojo · Negro · Par · Impar · Falta · Pasa", 18],
                ] as const
              ).map(([name, k]) => (
                <tr key={name}>
                  <td className="pr-3">{name}</td>
                  <td className="pr-3">{k}</td>
                  <td className="pr-3">{36 / k - 1}:1</td>
                  <td>{credits((100 * 36) / k)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            Ventaja de la casa: <strong>1/37 ≈ 2,7027 %</strong> en todas las apuestas (RTP 36/37 ≈ 97,2973 %), también en cualquier combinación. También se admiten los tríos
            0-1-2 y 0-2-3 (11:1) y el cuadro 0-1-2-3 (8:1).
          </p>
        </div>
      </dialog>
    </div>
  );
}

function Fact({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <div>
      <dt className="text-xs text-frost-500">{label}</dt>
      <dd className="font-semibold tabular-nums text-frost-50" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}
