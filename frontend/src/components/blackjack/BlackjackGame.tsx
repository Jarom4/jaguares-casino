"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PlayingCard } from "@/components/blackjack/PlayingCard";
import { Table3D } from "@/components/blackjack/Table3D";
import { ChipStack } from "@/components/cards/Chips";
import { CardShoe, DiscardTray, FeltPrint } from "@/components/cards/TableDecor";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import {
  ACTION_LABEL,
  OUTCOME_LABEL,
  QUICK_BETS,
  cardText,
  totalLabel,
  type ActiveHand,
  type BjAction,
  type BjHand,
  type BjHistoryItem,
  type BjStats,
  type HandRound,
} from "@/lib/blackjack";
import type { CatalogItem, SeedOut } from "@/lib/dice";
import { credits, signed } from "@/lib/money";
import type { Wallet } from "@/lib/types";
import { useReducedMotion } from "@/lib/useReducedMotion";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
const GAME = "blackjack";
const DEAL_MS = 2100; // las cuatro cartas iniciales, una por una
const DEALER_CARD_MS = 500;
const ACTIONS: BjAction[] = ["HIT", "STAND", "DOUBLE", "SPLIT"];

const ERROR_TEXT: Record<string, string> = {
  insufficient_funds: "No tienes créditos suficientes para esa apuesta.",
  invalid_bet: "La apuesta no es válida.",
  bet_invalid: "La apuesta debe ser una cantidad par (para que el pago 3:2 sea exacto).",
  bet_out_of_range: "El importe está fuera de los límites del juego.",
  game_unavailable: "Blackjack no está disponible en este momento.",
  service_busy: "El servidor está ocupado. Intenta de nuevo en un instante.",
  illegal_action: "Esa decisión no está permitida ahora.",
  fairness_unavailable: "La verificación de resultados no está disponible; reintenta más tarde.",
};

type Offline = { kind: "deal" } | { kind: "action"; action: BjAction; step: number };

export function BlackjackGame() {
  const csrf = useCsrf();
  const reduced = useReducedMotion();
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [stats, setStats] = useState<BjStats | null>(null);
  const [history, setHistory] = useState<BjHistoryItem[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const [round, setRound] = useState<HandRound | null>(null);
  const [holeRevealed, setHoleRevealed] = useState(false);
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
    : amount % 2 !== 0
      ? "La apuesta debe ser una cantidad par."
      : amount < minBet || amount > maxBet
        ? `La apuesta debe estar entre ${credits(minBet)} y ${credits(maxBet)}.`
        : wallet && amount > wallet.available
          ? "No tienes tantos créditos disponibles."
          : null;
  const canPlay = !busy && !inPlay && !dealing && (!finished || resultShown) && !!item && !!wallet && !offline;
  const canDeal = canPlay && !amountError;
  const [lastBet, setLastBet] = useState<number | null>(null); // «Repetir apuesta»: la última que el servidor aceptó
  const canRepeat = canPlay && lastBet !== null && !!wallet && lastBet <= wallet.available;

  const loadWallet = useCallback(async () => {
    try {
      setWallet(await api<Wallet>("/api/v1/wallet"));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar tu saldo.");
    }
  }, []);
  const loadHistory = useCallback(async (before?: string) => {
    try {
      const r = await api<{ items: BjHistoryItem[]; next_before: string | null }>(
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
      setStats(await api<BjStats>(`/api/v1/games/${GAME}/stats`));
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
        const active = await api<ActiveHand>(`/api/v1/games/${GAME}/hands/active`);
        if (active.round) {
          setRound(active.round);
          setHoleRevealed(false);
          if (announce) setNotice("Recuperamos tu partida en curso: sigues exactamente donde estabas.");
        } else if (round && round.phase === "player_turn") {
          const last = await api<HandRound>(`/api/v1/games/hands/${round.id}`); // se terminó (p. ej. se jugó por ti al abandonar)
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
        if (!found) setLoadError("Blackjack no está disponible en este momento.");
        const active = await api<ActiveHand>(`/api/v1/games/${GAME}/hands/active`);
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

  // Al terminar (y ya repartidas las cartas): se voltea la oculta, el crupier saca sus cartas una por una y solo
  // entonces se muestra el resultado y se actualiza el saldo. Todo es decorativo: el servidor ya lo decidió.
  const dealerCards = round?.view.dealer.cards.length ?? 0;
  useEffect(() => {
    if (!finished) {
      setHoleRevealed(false);
      setResultShown(false);
      return;
    }
    if (dealing) return;
    const flipAt = reduced ? 0 : 600;
    const showAt = reduced ? 0 : flipAt + 600 + Math.max(0, dealerCards - 2) * DEALER_CARD_MS;
    const t1 = window.setTimeout(() => setHoleRevealed(true), flipAt);
    const t2 = window.setTimeout(() => {
      setResultShown(true);
      void refreshAll();
    }, showAt);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [finished, dealing, dealerCards, round?.id, reduced, refreshAll]);

  useEffect(() => {
    const keys = new Set<string>();
    if (round) {
      round.view.hands.forEach((h, hi) => h.cards.forEach((c, ci) => keys.add(`${round.id}:p${hi}:${ci}:${c}`)));
      round.view.dealer.cards.forEach((c, ci) => keys.add(`${round.id}:d${ci}:${c}`));
    }
    keys.forEach((k) => seen.current.add(k));
  });
  const fresh = (k: string) => !seen.current.has(k);

  async function deal(bet: number = amount) {
    if (busyRef.current || !(bet === amount ? canDeal : canRepeat)) return;
    busyRef.current = true;
    setBusy("deal");
    setError(null);
    setNotice(null);
    setOffline(null);
    // se ve la mesa al empezar, pero SOLO si no está a la vista (antes la página daba un salto en cada apuesta)
    const sr = stageRef.current?.getBoundingClientRect();
    if (sr && (sr.top < -sr.height * 0.25 || sr.top > window.innerHeight * 0.5)) stageRef.current?.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
    if (!dealKey.current || dealKey.current.bet !== bet) dealKey.current = { key: crypto.randomUUID(), bet };
    try {
      const r = await api<HandRound>(`/api/v1/games/${GAME}/hands`, {
        method: "POST",
        csrf,
        idempotencyKey: dealKey.current.key,
        body: { variant_id: item?.variant_id, bet },
      });
      setLastBet(bet);
      dealKey.current = null; // intento resuelto: el próximo reparto es una operación nueva
      setHoleRevealed(false);
      setResultShown(false);
      setDealing(!reduced);
      setRound(r);
      if (r.phase === "player_turn") void loadWallet();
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

  async function act(action: BjAction, stepOverride?: number) {
    if (busyRef.current || !round) return;
    busyRef.current = true;
    setBusy("action");
    setError(null);
    setNotice(null);
    const step = stepOverride ?? round.step;
    try {
      const r = await api<HandRound>(`/api/v1/games/hands/${round.id}/actions`, { method: "POST", csrf, body: { action, step } });
      setRound(r);
      setOffline(null);
      void loadWallet();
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
    else await act(offline.action, offline.step); // mismo paso: si ya se había aplicado, el servidor devuelve la misma partida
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

  const dealer = round?.view.dealer;
  const statusText = useMemo(() => {
    if (!round) return "Esperando apuesta";
    if (dealing) return "Repartiendo…";
    if (round.phase === "player_turn") return "Tu turno";
    if (round.phase === "finished") return resultShown ? "Partida finalizada" : "Turno del crupier";
    return "Partida cancelada";
  }, [round, resultShown, dealing]);
  const net = round?.net ?? null;

  if (loadError && !item)
    return (
      <Alert tone="error" title="Blackjack no está disponible">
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
      <section ref={stageRef} aria-label="Mesa de Blackjack" className="bj-table relative scroll-mt-20 overflow-hidden rounded-3xl border border-ink-700/80 p-4 shadow-panel sm:p-8">
        <div className="bg-grid pointer-events-none absolute inset-0 opacity-50" aria-hidden="true" />
        <div className="relative flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-copper-300">Créditos virtuales · 6 barajas · S17 · Blackjack paga 3:2 · divide por valor</p>
            <h2 className="font-serif text-3xl font-semibold text-frost-50 sm:text-4xl">Blackjack</h2>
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
          <div className="casino-felt px-2 pb-5 pt-3 sm:px-8 sm:pb-9" data-testid="bj-table" data-phase={round?.phase ?? "idle"} data-state={round?.state ?? ""}>
            <Table3D />
            <DiscardTray />
            <CardShoe />

            <div className="flex min-h-12 flex-col items-center justify-center px-12 text-center sm:px-20">
              <span className="text-sm font-semibold uppercase tracking-wider text-frost-100" data-testid="status" data-phase={round?.phase ?? "idle"}>
                {statusText}
              </span>
              {round && (
                <span className="text-xs text-frost-300" data-testid="bet-info">
                  Apuesta {credits(round.bet)}
                  {round.wagered > round.bet ? ` + adicional ${credits(round.wagered - round.bet)}` : ""} · total {credits(round.wagered)}
                </span>
              )}
            </div>

            {/* crupier */}
            <div className="mt-2 flex flex-col items-center gap-1.5">
              <p className="felt-label flex items-center gap-2">
                Crupier
                {dealer && (
                  <Badge tone="muted">
                    <span data-testid="dealer-total">{finished && !resultShown ? "…" : dealer.total}</span>
                    {resultShown && dealer.blackjack ? " · Blackjack" : ""}
                  </Badge>
                )}
              </p>
              <div className="bj-hand" data-testid="dealer-hand">
                {!round && <span className="felt-zone px-6 py-5 text-sm text-frost-300">Reparte para empezar.</span>}
                {round && dealer && (
                  <>
                    <PlayingCard key={`${round.id}-d0`} code={dealer.cards[0] ?? null} faceUp slot={1} fresh={fresh(`${round.id}:d0:${dealer.cards[0]}`)} testId="dealer-card-0" />
                    <PlayingCard
                      key={`${round.id}-d1`}
                      code={dealer.cards[1] ?? null}
                      faceUp={finished ? holeRevealed : false}
                      slot={3}
                      fresh={fresh(`${round.id}:d1:${dealer.cards[1] ?? "hole"}`)}
                      testId="dealer-card-1"
                    />
                    {holeRevealed &&
                      dealer.cards.slice(2).map((c, i) => <PlayingCard key={`${round.id}-d${i + 2}`} code={c} faceUp slot={Math.min(4, i + 1)} fresh={fresh(`${round.id}:d${i + 2}:${c}`)} testId={`dealer-card-${i + 2}`} />)}
                  </>
                )}
              </div>
            </div>

            <div className="felt-print my-1 sm:my-2">
              <FeltPrint />
            </div>

            {/* manos del jugador */}
            <div className="flex flex-col items-center gap-2">
              <p className="felt-label">{round && round.view.hands.length > 1 ? `Tus manos (${round.view.hands.length})` : "Tu mano"}</p>
              <div className="flex flex-wrap items-start justify-center gap-2 sm:gap-5" data-testid="player-hands" data-hands={round?.view.hands.length ?? 0}>
                {!round && (
                  <div className="hand-spot">
                    <div className="bj-hand" />
                    <div className="bet-circle">
                      <span className="bet-circle-empty">Apuesta</span>
                    </div>
                  </div>
                )}
                {(round?.view.hands ?? []).map((h, hi) => (
                  <HandPanel key={`${round?.id}-${hi}`} hand={h} index={hi} active={inPlay && round?.view.active === hi} revealed={resultShown} roundId={round?.id ?? ""} fresh={fresh} slotted={hi === 0} />
                ))}
              </div>
            </div>

            {/* resultado */}
          <div className="mt-3 min-h-16" aria-live="polite" data-testid="result-area">
            {busy === "deal" && (
              <p className="flex items-center justify-center gap-2 text-sm text-frost-300" role="status">
                <Spinner /> Barajando y repartiendo…
              </p>
            )}
            {finished && resultShown && round && net !== null && (
              <div
                data-testid="result-banner"
                data-outcome={net > 0 ? "win" : net < 0 ? "lose" : "push"}
                data-net={net}
                className={cx("bj-pop mx-auto max-w-xl rounded-2xl border bg-ink-900/70 px-5 py-4 text-center", net > 0 ? "result-win" : net < 0 ? "result-lose" : "border-ink-500")}
              >
                <p className={cx("font-display text-xl font-semibold", net > 0 ? "text-ok" : net < 0 ? "text-bad" : "text-frost-100")} data-testid="result-text">
                  {net > 0 ? `¡Ganaste ${credits(net)} créditos!` : net < 0 ? `Perdiste ${credits(-net)} créditos` : "Empate: se devuelve tu apuesta"}
                </p>
                <p className="mt-1 text-xs text-frost-500" data-testid="result-detail">
                  Apostado {credits(round.wagered)} · pago bruto {credits(round.payout ?? 0)} · neto {signed(net)} · ronda {round.id.slice(0, 8)}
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
          <div className={cx("grid grid-cols-4 gap-1.5 sm:gap-3", !inPlay && "hidden")} role="group" aria-label="Decisiones" data-testid="actions">
            {ACTIONS.map((a) => {
              const enabled = inPlay && !busy && !dealing && !offline && (round?.legal ?? []).includes(a);
              return (
                <button
                  key={a}
                  type="button"
                  data-testid={`act-${a.toLowerCase()}`}
                  disabled={!enabled}
                  onClick={() => void act(a)}
                  className={cx(
                    "min-h-14 rounded-xl px-1 text-sm sm:px-3 font-semibold ring-1 transition disabled:cursor-not-allowed disabled:opacity-35",
                    a === "HIT" && "bg-cyan-400/15 text-cyan-300 ring-cyan-400/50 hover:bg-cyan-400/25",
                    a === "STAND" && "bg-ink-800 text-frost-100 ring-ink-500 hover:bg-ink-700",
                    a === "DOUBLE" && "bg-copper-500/15 text-copper-300 ring-copper-400/50 hover:bg-copper-500/25",
                    a === "SPLIT" && "bg-ink-800 text-frost-100 ring-copper-400/40 hover:bg-ink-700",
                  )}
                >
                  {ACTION_LABEL[a]}
                  {(a === "DOUBLE" || a === "SPLIT") && round && <span className="block text-[10px] font-normal text-frost-500">+{credits(round.bet)}</span>}
                </button>
              );
            })}
          </div>

          <Button data-testid="deal" onClick={() => void deal()} disabled={!canDeal} loading={busy === "deal"} variant="copper" className={cx("min-h-14 w-full text-base", inPlay && "!hidden")}>
            {busy === "deal" ? "Repartiendo…" : round && !inPlay ? `Nueva mano · apostar ${Number.isFinite(amount) ? credits(amount) : "—"}` : `Repartir · apostar ${Number.isFinite(amount) ? credits(amount) : "—"}`}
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
              Créditos a apostar ({credits(minBet)} – {credits(maxBet)}, cantidades pares)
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
              {QUICK_BETS.filter((q) => q >= minBet && q <= maxBet).map((q) => (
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
                onClick={() => {
                  const m = Math.max(minBet, Math.min(maxBet, wallet.available));
                  setAmountText(String(m - (m % 2)));
                }}
                className="min-h-12 rounded-xl bg-ink-800 px-3 text-sm font-medium text-frost-300 ring-1 ring-ink-600 hover:bg-ink-700 disabled:opacity-50"
              >
                Máx.
              </button>
            </div>
            <p id="monto-ayuda" className={cx("mt-2 text-xs", amountError && !inPlay ? "text-warn" : "text-frost-600")} data-testid="amount-help">
              {inPlay ? "Hay una partida en curso: termínala para apostar de nuevo." : (amountError ?? "Créditos virtuales: no tienen valor real. Doblar o dividir reserva una apuesta adicional igual.")}
            </p>
          </div>

        </Card>

      </div>

      <RulesDialog dialogRef={rulesRef} onClose={() => setRulesOpen(false)} item={item} />
    </div>
  );
}

function HandPanel({
  hand,
  index,
  active,
  revealed,
  roundId,
  fresh,
  slotted,
}: {
  hand: BjHand;
  index: number;
  active: boolean;
  revealed: boolean;
  roundId: string;
  fresh: (k: string) => boolean;
  slotted: boolean;
}) {
  const showResult = !!hand.outcome && revealed;
  const outcome = showResult ? (hand.outcome ?? "") : "";
  const won = outcome === "win" || outcome === "blackjack";
  const lost = outcome === "lose" || outcome === "bust";
  const profit = showResult && typeof hand.payout === "number" ? hand.payout - hand.stake : 0;
  return (
    <div className={cx("hand-spot", active && "bj-hand-active")} data-testid={`hand-${index}`} data-active={active} data-outcome={outcome}>
      <div className="bj-hand" data-testid={`hand-${index}-cards`}>
        {hand.cards.map((c, ci) => (
          <PlayingCard key={`${index}-${ci}-${c}`} code={c} faceUp slot={slotted ? (ci === 0 ? 0 : ci === 1 ? 2 : undefined) : undefined} fresh={fresh(`${roundId}:p${index}:${ci}:${c}`)} testId={`hand-${index}-card-${ci}`} />
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-center gap-1.5 text-xs">
        <Badge tone={hand.total > 21 ? "copper" : "cyan"}>
          <span data-testid={`hand-${index}-total`}>{totalLabel(hand)}</span>
          {hand.soft && hand.total <= 21 ? " · suave" : ""}
        </Badge>
        {hand.doubled && <Badge tone="copper">doblada</Badge>}
        {showResult && (
          <Badge tone={won ? "ok" : "muted"}>
            <span data-testid={`hand-${index}-outcome`}>{OUTCOME_LABEL[outcome]}</span>
          </Badge>
        )}
      </div>
      {/* las fichas representan lo ya decidido por el servidor: apuesta, cobro o pérdida */}
      <div className="bet-circle" data-testid={`hand-${index}-chips`} data-stake={hand.stake}>
        <span className={cx("chip-in", lost && "chip-lost", outcome === "push" && "chip-push")}>
          <ChipStack key={hand.stake} amount={hand.stake} />
        </span>
        {won && profit > 0 && (
          <span className="chip-paid chip-stack--pay">
            <ChipStack amount={profit} />
          </span>
        )}
      </div>
      <p className="text-center text-xs text-frost-300">
        apuesta {credits(hand.stake)}
        {showResult && typeof hand.payout === "number" ? ` · paga ${credits(hand.payout)}` : ""}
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
  return (
    <dialog
      ref={dialogRef}
      onClose={onClose}
      aria-labelledby="reglas-bj-titulo"
      data-testid="rules-dialog"
      className="m-auto max-h-[88vh] w-[min(46rem,94vw)] overflow-y-auto rounded-2xl border border-ink-600 bg-ink-850 p-0 text-frost-100 shadow-panel backdrop:bg-black/70"
    >
      <div className="space-y-4 p-6 text-sm leading-relaxed text-frost-300">
        <div className="flex items-center justify-between gap-3">
          <h2 id="reglas-bj-titulo" className="font-serif text-2xl font-semibold text-frost-50">
            Reglas de Blackjack · v{item.game_version} (reglas {item.rules_version}, pagos {item.paytable_version})
          </h2>
          <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={onClose}>
            Cerrar
          </Button>
        </div>
        <p>
          Te acercas a 21 sin pasarte. Se juega con <strong>6 barajas (312 cartas)</strong> que el servidor baraja con un generador criptográfico. 2–10 valen su número; J, Q y K valen 10;
          el As vale 1 u 11.
        </p>
        <ul className="list-disc space-y-1 pl-5" data-testid="rules-list">
          <li><strong>Reparto:</strong> dos cartas para ti y dos para el crupier (una oculta). Con As o carta de valor 10 visible, el crupier comprueba si tiene Blackjack.</li>
          <li><strong>Pedir (HIT)</strong> otra carta; <strong>Plantarse (STAND)</strong>; con 21 te plantas automáticamente.</li>
          <li><strong>Doblar (DOUBLE):</strong> con tus dos primeras cartas, apuesta adicional igual, UNA carta más y se acaba la mano. También tras dividir (menos ases).</li>
          <li><strong>Dividir (SPLIT):</strong> dos cartas del <strong>mismo valor</strong>, aunque sean de distinto rango: 10, J, Q y K se dividen entre sí (p. ej. 10–K o Q–J); del 2 al 9, solo con el mismo número; As con As. Apuesta adicional igual; hasta 4 manos y puedes volver a dividir. Con ases: una carta por mano, sin volver a dividir ni doblar. Las partidas anteriores se jugaron dividiendo solo el mismo rango.</li>
          <li>El crupier se planta en <strong>todo 17 (S17)</strong>, también en 17 suave. No hay rendición ni seguro.</li>
          <li>Un 21 tras dividir o con tres o más cartas <strong>no es Blackjack natural</strong>: paga 1:1.</li>
          <li>Apuesta de {credits(item.min_bet)} a {credits(item.max_bet)} créditos, <strong>cantidades pares</strong> (para que 3:2 sea exacto).</li>
        </ul>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs" data-testid="rules-table">
            <caption className="pb-2 text-left text-frost-500">Pagos (A = apuesta de la mano; una mano doblada tiene apuesta 2A)</caption>
            <thead className="text-frost-500">
              <tr>
                <th className="pr-3">Resultado</th>
                <th className="pr-3">Pago bruto</th>
                <th>Ganancia neta</th>
              </tr>
            </thead>
            <tbody>
              <tr><td className="pr-3">Blackjack natural (sin dividir)</td><td className="pr-3">5A/2 (apuesta + 1,5 A)</td><td>+1,5 A</td></tr>
              <tr><td className="pr-3">Victoria</td><td className="pr-3">2A</td><td>+A</td></tr>
              <tr><td className="pr-3">Empate (también Blackjack contra Blackjack)</td><td className="pr-3">A</td><td>0</td></tr>
              <tr><td className="pr-3">Derrota o pasarse de 21</td><td className="pr-3">0</td><td>−A</td></tr>
            </tbody>
          </table>
        </div>
        <p>
          La ventaja de la casa <strong>depende de tus decisiones</strong>: no existe un RTP único. Jugando la estrategia básica, una simulación independiente de 2.000 millones de rondas de este proyecto mide
          una ventaja de la casa de <strong>0,41 %</strong> de la apuesta inicial (IC 95 %: 0,40 a 0,41). Es una simulación, no un cálculo exacto; el detalle está en <code>docs/33</code>. Si dejas la partida abierta mucho
          tiempo, el servidor la juega por ti (te planta) y la liquida: un abandono nunca se reembolsa.
        </p>
      </div>
    </dialog>
  );
}
