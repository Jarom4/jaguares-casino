"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { PlayingCard } from "@/components/blackjack/PlayingCard";
import { ChipStack } from "@/components/cards/Chips";
import { CardShoe, DiscardTray } from "@/components/cards/TableDecor";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { cardText, type BjStats as HoldemStats } from "@/lib/blackjack";
import type { CatalogItem, SeedOut } from "@/lib/dice";
import {
  PAYTABLE_LABEL,
  QUICK_ANTES,
  RESULT_LABEL,
  capital,
  type HoldemAction,
  type HoldemHistoryItem,
  type HoldemRound,
} from "@/lib/holdem";
import { credits, signed } from "@/lib/money";
import type { Wallet } from "@/lib/types";
import { useReducedMotion } from "@/lib/useReducedMotion";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
const GAME = "casino_holdem";
const DEAL_MS = 2600; // tus cartas, las del crupier (boca abajo) y el flop
const FLIP_MS = 900; // turn y river llegan antes de voltear las cartas del crupier
const RESULT_MS = 1700;

type ActiveHoldem = { round: HoldemRound | null };

const ERROR_TEXT: Record<string, string> = {
  insufficient_funds: "Necesitas créditos disponibles para el ante y para igualar (3 veces el ante).",
  invalid_bet: "La apuesta no es válida.",
  bet_out_of_range: "El importe está fuera de los límites del juego.",
  game_unavailable: "El Póker no está disponible en este momento.",
  service_busy: "El servidor está ocupado. Intenta de nuevo en un instante.",
  illegal_action: "Esa decisión no está permitida ahora.",
  fairness_unavailable: "La verificación de resultados no está disponible; reintenta más tarde.",
};

type Offline = { kind: "deal" } | { kind: "action"; action: HoldemAction; step: number };

export function HoldemGame() {
  const csrf = useCsrf();
  const reduced = useReducedMotion();
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [stats, setStats] = useState<HoldemStats | null>(null);
  const [history, setHistory] = useState<HoldemHistoryItem[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const [round, setRound] = useState<HoldemRound | null>(null);
  const [revealed, setRevealed] = useState(false);
  const [resultShown, setResultShown] = useState(false);
  const [dealing, setDealing] = useState(false);
  const stageRef = useRef<HTMLElement>(null);
  const [amountText, setAmountText] = useState("100");
  const [busy, setBusy] = useState<"deal" | "action" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [offline, setOffline] = useState<Offline | null>(null);
  const busyRef = useRef(false); // bloqueo SÍNCRONO contra el doble clic
  const dealKey = useRef<{ key: string; bet: number } | null>(null); // una clave de idempotencia por intención de repartir
  const seen = useRef(new Set<string>());

  const [rulesOpen, setRulesOpen] = useState(false);
  const rulesRef = useRef<HTMLDialogElement>(null);
  const [seed, setSeed] = useState<SeedOut | null>(null);
  const [seedBusy, setSeedBusy] = useState(false);
  const [proof, setProof] = useState<{ id: string; text: string } | null>(null);

  const minBet = item?.min_bet ?? 100;
  const maxBet = item?.max_bet ?? 5000;
  const amount = /^\d{1,7}$/.test(amountText) ? Number(amountText) : NaN;
  const inPlay = round?.phase === "player_turn";
  const finished = round?.phase === "finished";
  const amountError = !Number.isFinite(amount)
    ? "Escribe un número entero de créditos."
    : amount < minBet || amount > maxBet
      ? `El ante debe estar entre ${credits(minBet)} y ${credits(maxBet)}.`
      : wallet && amount * 3 > wallet.available
        ? `Para repartir necesitas ${credits(amount * 3)} disponibles (ante más lo que cuesta igualar).`
        : null;
  const canPlay = !busy && !inPlay && !dealing && (!finished || resultShown) && !!item && !!wallet && !offline;
  const canDeal = canPlay && !amountError;
  const [lastBet, setLastBet] = useState<number | null>(null); // «Repetir apuesta»: la última que el servidor aceptó
  const canRepeat = canPlay && lastBet !== null && !!wallet && lastBet * 3 <= wallet.available;

  const loadWallet = useCallback(async () => {
    try {
      setWallet(await api<Wallet>("/api/v1/wallet"));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar tu saldo.");
    }
  }, []);
  const loadHistory = useCallback(async (before?: string) => {
    try {
      const r = await api<{ items: HoldemHistoryItem[]; next_before: string | null }>(
        `/api/v1/games/rounds?game_id=${GAME}&limit=10${before ? `&before=${encodeURIComponent(before)}` : ""}`,
      );
      setHistory((prev) => (before ? [...prev, ...r.items] : r.items));
      setNextBefore(r.next_before);
    } catch {
      /* el error principal ya se muestra */
    }
  }, []);
  const loadStats = useCallback(async () => {
    try {
      setStats(await api<HoldemStats>(`/api/v1/games/${GAME}/stats`));
    } catch {
      /* opcional */
    }
  }, []);
  const refreshAll = useCallback(async () => {
    await Promise.all([loadWallet(), loadHistory(), loadStats()]);
  }, [loadWallet, loadHistory, loadStats]);

  /** Recupera la partida abierta (tras cerrar el navegador o perder la conexión). Nunca duplica apuestas ni pagos. */
  const resync = useCallback(
    async (announce: boolean) => {
      try {
        const active = await api<ActiveHoldem>(`/api/v1/games/${GAME}/hands/active`);
        if (active.round) {
          setRound(active.round);
          setRevealed(false);
          if (announce) setNotice("Recuperamos tu partida en curso: sigues exactamente donde estabas.");
        } else if (round && round.phase === "player_turn") {
          const last = await api<HoldemRound>(`/api/v1/games/hands/${round.id}`); // se terminó (p. ej. se jugó por ti al abandonar)
          setRound(last);
          if (announce) setNotice("Tu partida ya había terminado; este es su resultado.");
        }
        setOffline(null);
        setError(null);
        await refreshAll();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "No se pudo recuperar la partida.");
      }
    },
    [round, refreshAll],
  );

  useEffect(() => {
    (async () => {
      try {
        const cat = await api<CatalogItem[]>("/api/v1/games");
        const found = cat.find((c) => c.game_id === GAME) ?? null;
        setItem(found);
        if (!found) setLoadError("El Póker no está disponible en este momento.");
        const active = await api<ActiveHoldem>(`/api/v1/games/${GAME}/hands/active`);
        if (active.round) {
          setRound(active.round);
          setNotice("Recuperamos tu partida en curso: sigues exactamente donde estabas.");
        }
      } catch (err) {
        setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar el juego.");
      } finally {
        setReady(true);
      }
    })();
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const onOnline = () => void resync(true);
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [resync]);

  useEffect(() => {
    const d = rulesRef.current;
    if (!d) return;
    if (rulesOpen && !d.open) d.showModal();
    if (!rulesOpen && d.open) d.close();
  }, [rulesOpen]);

  useEffect(() => {
    if (!dealing) return;
    const t = window.setTimeout(() => setDealing(false), DEAL_MS);
    return () => window.clearTimeout(t);
  }, [dealing]);

  // Al terminar: llegan turn y river, se voltean las cartas del crupier y solo entonces se muestra el resultado y se
  // actualiza el saldo. Todo es decorativo: el servidor ya lo decidió.
  useEffect(() => {
    if (!finished) {
      setRevealed(false);
      setResultShown(false);
      return;
    }
    if (dealing) return;
    const t1 = window.setTimeout(() => setRevealed(true), reduced ? 0 : FLIP_MS);
    const t2 = window.setTimeout(() => {
      setResultShown(true);
      void refreshAll();
    }, reduced ? 0 : RESULT_MS);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [finished, dealing, round?.id, reduced, refreshAll]);

  useEffect(() => {
    if (!round) return;
    round.view.player.forEach((c, i) => seen.current.add(`${round.id}:p${i}:${c}`));
    round.view.board.forEach((c, i) => seen.current.add(`${round.id}:b${i}:${c}`));
    seen.current.add(`${round.id}:d`);
  });
  const fresh = (k: string) => !seen.current.has(k);

  async function deal(bet: number = amount) {
    if (busyRef.current || !(bet === amount ? canDeal : canRepeat)) return;
    busyRef.current = true;
    setBusy("deal");
    setError(null);
    setNotice(null);
    setOffline(null);
    // solo si la mesa no está a la vista (evita el salto en cada apuesta)
    const sr = stageRef.current?.getBoundingClientRect();
    if (sr && (sr.top < -sr.height * 0.25 || sr.top > window.innerHeight * 0.5)) stageRef.current?.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
    if (!dealKey.current || dealKey.current.bet !== bet) dealKey.current = { key: crypto.randomUUID(), bet };
    try {
      const r = await api<HoldemRound>(`/api/v1/games/${GAME}/hands`, {
        method: "POST",
        csrf,
        idempotencyKey: dealKey.current.key,
        body: { variant_id: item?.variant_id, bet },
      });
      setLastBet(bet);
      dealKey.current = null;
      setRevealed(false);
      setResultShown(false);
      setDealing(!reduced);
      setRound(r);
      void loadWallet();
    } catch (err) {
      if (err instanceof ApiError && err.status === 0) {
        setOffline({ kind: "deal" }); // se reintenta con la MISMA clave: nunca cobra dos veces
      } else {
        dealKey.current = null;
        if (err instanceof ApiError && err.code === "open_round_exists") await resync(true);
        else setError(err instanceof ApiError ? (ERROR_TEXT[err.code] ?? err.message) : "Ocurrió un error inesperado.");
      }
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  }

  async function act(action: HoldemAction, stepOverride?: number) {
    if (busyRef.current || !round) return;
    busyRef.current = true;
    setBusy("action");
    setError(null);
    setNotice(null);
    const step = stepOverride ?? round.step;
    try {
      const r = await api<HoldemRound>(`/api/v1/games/hands/${round.id}/actions`, { method: "POST", csrf, body: { action, step } });
      setRound(r);
      setOffline(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 0) setOffline({ kind: "action", action, step });
      else if (err instanceof ApiError && ["step_mismatch", "action_conflict", "round_finished"].includes(err.code)) await resync(true);
      else setError(err instanceof ApiError ? (ERROR_TEXT[err.code] ?? err.message) : "Ocurrió un error inesperado.");
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  }

  async function retry() {
    if (!offline) return;
    if (offline.kind === "deal") await deal();
    else await act(offline.action, offline.step);
  }

  async function showCommitment() {
    setSeedBusy(true);
    try {
      setSeed(await api<SeedOut>("/api/v1/games/fairness/commit", { method: "POST", csrf }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo obtener el compromiso.");
    } finally {
      setSeedBusy(false);
    }
  }
  async function reveal() {
    setSeedBusy(true);
    try {
      const r = await api<{ revealed: SeedOut; active: SeedOut }>("/api/v1/games/fairness/rotate", { method: "POST", csrf });
      setSeed(r.revealed);
      await loadHistory();
    } catch (err) {
      setError(err instanceof ApiError ? (err.code === "seed_has_open_rounds" ? "Termina tu partida abierta antes de revelar la semilla." : err.message) : "No se pudo revelar la semilla.");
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

  const view = round?.view;
  const statusText = !round
    ? "Esperando apuesta"
    : dealing
      ? "Repartiendo…"
      : round.phase === "player_turn"
        ? "Tu decisión"
        : round.phase === "finished"
          ? resultShown
            ? "Partida finalizada"
            : "Mostrando las cartas"
          : "Partida cancelada";
  const net = round?.net ?? null;
  const callCost = round ? round.bet * 2 : 0;

  if (loadError && !item)
    return (
      <Alert tone="error" title="El Póker no está disponible">
        {loadError}
      </Alert>
    );
  if (!ready || !item || !wallet)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Preparando la mesa…
      </p>
    );

  return (
    <div className="game-split space-y-6">
      {/* ------------------------------------------------------------------ mesa */}
      <section ref={stageRef} aria-label="Mesa de Póker" className="bj-table holdem relative scroll-mt-20 overflow-hidden rounded-3xl border border-ink-700/80 p-4 shadow-panel sm:p-8">
        <div className="bg-grid pointer-events-none absolute inset-0 opacity-50" aria-hidden="true" />
        <div className="relative flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="holdem-eyebrow text-xs font-semibold uppercase tracking-wider text-copper-300">Créditos virtuales · Tú contra la casa · 1 baraja · sin bots</p>
            <h2 className="font-serif text-3xl font-semibold text-frost-50 sm:text-4xl">Póker · Casino Hold&apos;em</h2>
          </div>
          <div className="text-right">
            <p className="text-xs uppercase tracking-wider text-frost-500">Saldo disponible</p>
            <p className="font-display text-2xl font-semibold tabular-nums text-cyan-300 sm:text-3xl" data-testid="balance">
              {credits(wallet.available)}
            </p>
            {wallet.surplus > 0 || wallet.reserved > 0 ? (
              <p className="text-xs text-frost-500" data-testid="balance-detail">
                Reservado {credits(wallet.reserved)} · Excedente {credits(wallet.surplus)}
              </p>
            ) : null}
          </div>
        </div>

        <div className="casino-rail relative mt-4">
          <div className="casino-felt px-2 pb-5 pt-3 sm:px-8 sm:pb-9" data-testid="holdem-table" data-phase={round?.phase ?? "idle"} data-state={round?.state ?? ""}>
            <DiscardTray />
            <CardShoe />

            <div className="flex min-h-12 flex-col items-center justify-center px-12 text-center sm:px-20">
              <span className="text-sm font-semibold uppercase tracking-wider text-frost-100" data-testid="status" data-phase={round?.phase ?? "idle"}>
                {statusText}
              </span>
              {round && (
                <span className="text-xs text-frost-300" data-testid="bet-info">
                  Ante {credits(round.bet)}
                  {round.wagered > round.bet ? ` + igualar ${credits(round.wagered - round.bet)}` : ""} · total {credits(round.wagered)}
                </span>
              )}
            </div>

            {/* crupier */}
            <div className="mt-2 flex flex-col items-center gap-1.5">
              <p className="felt-label flex items-center gap-2">
                Crupier
                {resultShown && view?.dealer_hand && (
                  <Badge tone="muted">
                    <span data-testid="dealer-hand-name">
                      {capital(view.dealer_hand)}
                      {view.dealer_qualifies === false ? " · no califica" : ""}
                    </span>
                  </Badge>
                )}
              </p>
              <div className="bj-hand" data-testid="dealer-hand">
                {!round && <span className="felt-zone px-6 py-5 text-sm text-frost-300">Reparte para empezar.</span>}
                {round &&
                  [0, 1].map((i) => (
                    <PlayingCard
                      key={`${round.id}-d${i}`}
                      code={view?.dealer?.[i] ?? null}
                      faceUp={finished && revealed}
                      slot={i === 0 ? 1 : 3}
                      fresh={fresh(`${round.id}:d`)}
                      testId={`dealer-card-${i}`}
                    />
                  ))}
              </div>
            </div>

            {/* cartas comunes */}
            <div className="mt-3 flex flex-col items-center gap-1.5">
              <p className="felt-label">Mesa</p>
              <div className="holdem-board" data-testid="board" data-cards={view?.board.length ?? 0}>
                {(view?.board ?? []).map((c, i) => (
                  <PlayingCard
                    key={`${round?.id}-b${i}-${c}`}
                    code={c}
                    faceUp
                    slot={i < 3 ? 4 : i - 3}
                    fresh={fresh(`${round?.id}:b${i}:${c}`)}
                    testId={`board-card-${i}`}
                  />
                ))}
                {Array.from({ length: 5 - (view?.board.length ?? 0) }, (_, i) => (
                  <span key={i} className="holdem-slot" aria-hidden="true" />
                ))}
              </div>
            </div>

            {/* tu mano */}
            <div className="mt-3 flex flex-col items-center gap-2">
              <p className="felt-label">Tu mano</p>
              <div className="hand-spot" data-testid="player-spot" data-outcome={resultShown && net !== null ? (net > 0 ? "win" : net < 0 ? "lose" : "push") : ""}>
                <div className="bj-hand" data-testid="player-hand">
                  {(view?.player ?? []).map((c, i) => (
                    <PlayingCard key={`${round?.id}-p${i}-${c}`} code={c} faceUp slot={i === 0 ? 0 : 2} fresh={fresh(`${round?.id}:p${i}:${c}`)} testId={`player-card-${i}`} />
                  ))}
                </div>
                {view && !dealing && (!finished || resultShown) && (
                  <Badge tone="cyan">
                    <span data-testid="player-hand-name">{capital(view.player_hand)}</span>
                  </Badge>
                )}
                <div className="flex items-start justify-center gap-4">
                  <BetSpot label="Ante" amount={round?.bet ?? null} testId="spot-ante" />
                  <BetSpot label="Igualar" amount={round && round.wagered > round.bet ? round.wagered - round.bet : null} testId="spot-call" />
                </div>
              </div>
            </div>

            {/* resultado */}
            <div className="mt-3 min-h-16" aria-live="polite" data-testid="result-area">
              {busy === "deal" && (
                <p className="flex items-center justify-center gap-2 text-sm text-frost-300" role="status">
                  <Spinner /> Barajando y repartiendo…
                </p>
              )}
              {finished && resultShown && round && net !== null && view?.result && (
                <div
                  data-testid="result-banner"
                  data-outcome={net > 0 ? "win" : net < 0 ? "lose" : "push"}
                  data-result={view.result}
                  data-net={net}
                  className={cx("bj-pop mx-auto max-w-xl rounded-2xl border bg-ink-900/70 px-5 py-4 text-center", net > 0 ? "result-win" : net < 0 ? "result-lose" : "border-ink-500")}
                >
                  <p className={cx("font-display text-xl font-semibold", net > 0 ? "text-ok" : net < 0 ? "text-bad" : "text-frost-100")} data-testid="result-text">
                    {RESULT_LABEL[view.result]} · {net > 0 ? `ganas ${credits(net)} créditos` : net < 0 ? `pierdes ${credits(-net)} créditos` : "se devuelve lo apostado"}
                  </p>
                  <p className="mt-1 text-xs text-frost-500" data-testid="result-detail">
                    Ante: cobra {credits(view.ante_return ?? 0)} · Igualar: cobra {credits(view.call_return ?? 0)} · apostado {credits(round.wagered)} · neto {signed(net)} · ronda {round.id.slice(0, 8)}
                  </p>
                </div>
              )}
              {error && (
                <div className="mx-auto max-w-xl">
                  <Alert tone="error">{error}</Alert>
                </div>
              )}
              {notice && !error && (
                <div className="mx-auto max-w-xl" data-testid="notice">
                  <Alert tone="info">{notice}</Alert>
                </div>
              )}
              {offline && (
                <div className="mx-auto max-w-xl" data-testid="offline">
                  <Alert tone="warn" title="Sin conexión con el servidor">
                    Tu partida está a salvo en el servidor. Reintenta: si la decisión ya se había aplicado no se repite nada (ni cobros ni pagos).
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={retry} data-testid="retry">
                        Reintentar
                      </Button>
                      <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => void resync(true)} data-testid="resync">
                        Recuperar mi partida
                      </Button>
                    </div>
                  </Alert>
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      <div className="play-dock" data-testid="play-dock">
        <div className={cx("grid grid-cols-2 gap-1.5 sm:gap-3", !inPlay && "hidden")} role="group" aria-label="Decisiones" data-testid="actions">
          {(["FOLD", "CALL"] as const).map((a) => {
            const enabled = inPlay && !busy && !dealing && !offline && (round?.legal ?? []).includes(a);
            return (
              <button
                key={a}
                type="button"
                data-testid={`act-${a.toLowerCase()}`}
                disabled={!enabled}
                onClick={() => void act(a)}
                className={cx(
                  "min-h-14 rounded-xl px-1 text-sm font-semibold ring-1 transition disabled:cursor-not-allowed disabled:opacity-35 sm:px-3",
                  a === "CALL" ? "bg-cyan-400/15 text-cyan-300 ring-cyan-400/50 hover:bg-cyan-400/25" : "bg-ink-800 text-frost-100 ring-ink-500 hover:bg-ink-700",
                )}
              >
                {a === "CALL" ? "Igualar" : "Retirarse"}
                <span className="block text-[10px] font-normal text-frost-500">{a === "CALL" ? `+${credits(callCost)}` : "pierdes el ante"}</span>
              </button>
            );
          })}
        </div>

        <Button data-testid="deal" onClick={() => void deal()} disabled={!canDeal} loading={busy === "deal"} variant="copper" className={cx("min-h-14 w-full text-base", inPlay && "!hidden")}>
          {busy === "deal" ? "Repartiendo…" : round && !inPlay ? `Nueva mano · ante ${Number.isFinite(amount) ? credits(amount) : "—"}` : `Repartir · ante ${Number.isFinite(amount) ? credits(amount) : "—"}`}
        </Button>
        {lastBet !== null && !inPlay && (
          <Button data-testid="repeat" variant="ghost" className="min-h-11 w-full text-sm" disabled={!canRepeat} onClick={() => { setAmountText(String(lastBet)); void deal(lastBet); }}>
            Repetir apuesta · {credits(lastBet)}
          </Button>
        )}
      </div>

      <div className="mx-auto w-full max-w-3xl">
        {/* ------------------------------------------------------------------ controles */}
        <Card className="space-y-5">
          <div className="flex items-center justify-between gap-3">
            <h3 className="font-serif text-xl font-semibold text-frost-50">{inPlay ? "Tu decisión" : "Tu apuesta"}</h3>
            <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={() => setRulesOpen(true)} data-testid="open-rules">
              Reglas y pagos
            </Button>
          </div>

          <div>
            <label htmlFor="monto" className="text-sm font-medium text-frost-300">
              Ante ({credits(minBet)} – {credits(maxBet)} créditos)
            </label>
            <div className="mt-1 flex flex-wrap gap-2">
              <input
                id="monto"
                data-testid="amount"
                inputMode="numeric"
                autoComplete="off"
                value={amountText}
                disabled={!!busy || inPlay}
                onChange={(e) => setAmountText(e.target.value.replace(/[^\d]/g, "").slice(0, 7))}
                aria-invalid={!!amountError}
                aria-describedby="monto-ayuda"
                className="min-h-12 w-40 rounded-xl bg-ink-800 px-4 text-lg font-semibold tabular-nums text-frost-50 ring-1 ring-ink-600 focus:ring-cyan-400 disabled:opacity-50"
              />
              {QUICK_ANTES.filter((q) => q >= minBet && q <= maxBet).map((q) => (
                <button
                  key={q}
                  type="button"
                  data-testid={`chip-${q}`}
                  disabled={!!busy || inPlay}
                  onClick={() => setAmountText(String(q))}
                  className={cx("min-h-12 rounded-xl px-3 text-sm font-medium ring-1 transition disabled:opacity-50", amount === q ? "bg-copper-500/20 text-copper-300 ring-copper-400/70" : "bg-ink-800 text-frost-300 ring-ink-600 hover:bg-ink-700")}
                >
                  {credits(q)}
                </button>
              ))}
              <button
                type="button"
                data-testid="chip-max"
                disabled={!!busy || inPlay}
                onClick={() => setAmountText(String(Math.max(minBet, Math.min(maxBet, Math.floor(wallet.available / 3)))))}
                className="min-h-12 rounded-xl bg-ink-800 px-3 text-sm font-medium text-frost-300 ring-1 ring-ink-600 hover:bg-ink-700 disabled:opacity-50"
              >
                Máx.
              </button>
            </div>
            <p id="monto-ayuda" className={cx("mt-2 text-xs", amountError && !inPlay ? "text-warn" : "text-frost-600")} data-testid="amount-help">
              {inPlay ? "Hay una partida en curso: termínala para apostar de nuevo." : (amountError ?? "Créditos virtuales: no tienen valor real. Igualar reserva una apuesta adicional de 2 veces el ante.")}
            </p>
          </div>
        </Card>

      </div>

      <RulesDialog dialogRef={rulesRef} onClose={() => setRulesOpen(false)} item={item} />
    </div>
  );
}

function BetSpot({ label, amount, testId }: { label: string; amount: number | null; testId: string }) {
  return (
    <div className="flex flex-col items-center gap-1">
      <div className="bet-circle" data-testid={testId} data-stake={amount ?? 0}>
        {amount === null ? (
          <span className="bet-circle-empty">{label}</span>
        ) : (
          <span className="chip-in">
            <ChipStack key={amount} amount={amount} />
          </span>
        )}
      </div>
      <p className="text-xs text-frost-300">
        {label.toLowerCase()} {amount === null ? "—" : credits(amount)}
      </p>
    </div>
  );
}

function Fact({ label, value, testId, tone }: { label: string; value: string; testId: string; tone?: "ok" | "bad" }) {
  return (
    <div>
      <dt className="text-xs text-frost-500">{label}</dt>
      <dd className={cx("font-semibold tabular-nums text-frost-50", tone === "ok" && "text-ok", tone === "bad" && "text-bad")} data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}

function RulesDialog({ dialogRef, onClose, item }: { dialogRef: React.RefObject<HTMLDialogElement | null>; onClose: () => void; item: CatalogItem }) {
  const odds = (item.info as { ante_odds?: Record<string, number> } | undefined)?.ante_odds ?? {};
  return (
    <dialog
      ref={dialogRef}
      onClose={onClose}
      aria-labelledby="reglas-poker-titulo"
      data-testid="rules-dialog"
      className="m-auto max-h-[88vh] w-[min(46rem,94vw)] overflow-y-auto rounded-2xl border border-ink-600 bg-ink-850 p-0 text-frost-100 shadow-panel backdrop:bg-black/70"
    >
      <div className="space-y-4 p-6 text-sm leading-relaxed text-frost-300">
        <div className="flex items-center justify-between gap-3">
          <h2 id="reglas-poker-titulo" className="font-serif text-2xl font-semibold text-frost-50">
            Reglas de Póker (Casino Hold&apos;em) · v{item.game_version} (reglas {item.rules_version}, pagos {item.paytable_version})
          </h2>
          <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={onClose}>
            Cerrar
          </Button>
        </div>
        <p>
          Juegas <strong>tú contra la casa</strong>. No hay bots ni otros jugadores: el crupier no decide nada, sigue una regla fija. Se usa una baraja de 52 cartas que el servidor baraja completa en cada
          partida con un generador criptográfico.
        </p>
        <ul className="list-disc space-y-1 pl-5" data-testid="rules-list">
          <li><strong>Ante:</strong> tu apuesta inicial, de {credits(item.min_bet)} a {credits(item.max_bet)} créditos. Recibes 2 cartas, el crupier 2 (ocultas) y se abren 3 cartas comunes (flop).</li>
          <li><strong>Retirarse:</strong> pierdes el ante y la mano termina.</li>
          <li><strong>Igualar:</strong> apuestas 2 veces el ante. Se abren turn y river, y cada quien forma su mejor mano de 5 cartas.</li>
          <li>El crupier <strong>califica con pareja de 4 o mejor</strong>.</li>
          <li><strong>No califica:</strong> el ante paga según la tabla y la apuesta de igualar se devuelve.</li>
          <li><strong>Califica y ganas:</strong> el ante paga según la tabla y la de igualar paga 1 a 1. <strong>Empate:</strong> se devuelven las dos. <strong>Gana el crupier:</strong> pierdes las dos.</li>
          <li>Para repartir necesitas 3 veces el ante disponible. No hay apuestas laterales ni comisión. Si dejas la partida abierta mucho tiempo, el servidor <strong>te retira</strong>.</li>
        </ul>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs" data-testid="rules-table">
            <caption className="pb-2 text-left text-frost-500">Pago del ante cuando gana (según TU mano)</caption>
            <thead className="text-frost-500">
              <tr>
                <th className="pr-3">Tu mano</th>
                <th>Ganancia del ante</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(PAYTABLE_LABEL).map((k) => (
                <tr key={k}>
                  <td className="pr-3">{PAYTABLE_LABEL[k]}</td>
                  <td>{odds[k] ?? "—"} a 1</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p data-testid="rules-edge">
          La ventaja de la casa depende de tus decisiones. Con la estrategia óptima, el cálculo exacto de este proyecto (todas las combinaciones, sin simulación) da una ventaja de
          <strong> 2,16 % del ante</strong>, igualando en el 82 % de las manos. Jugar peor aumenta la ventaja.
        </p>
      </div>
    </dialog>
  );
}
