"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { PlayingCard } from "@/components/blackjack/PlayingCard";
import { Table3D } from "@/components/blackjack/Table3D";
import { ChipStack } from "@/components/cards/Chips";
import { CardShoe, DiscardTray } from "@/components/cards/TableDecor";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import {
  BAC_CHIPS,
  BAC_MAX,
  BAC_MIN,
  SIDES,
  SIDE_LABEL,
  SIDE_PAYS,
  dealScript,
  visibleScore,
  type BacRound,
  type BacSide,
} from "@/lib/baccarat";
import { cardText } from "@/lib/blackjack";
import type { CatalogItem, SeedOut } from "@/lib/dice";
import { credits, signed } from "@/lib/money";
import { chipText } from "@/lib/roulette";
import type { Wallet } from "@/lib/types";
import { useReducedMotion } from "@/lib/useReducedMotion";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
const GAME = "baccarat";
type Stats = { played: number; wins: number; losses: number; pushes: number; total_bet: number; total_paid: number; total_lost: number; net: number };
type Bets = Partial<Record<BacSide, number>>;
type Shown = { dealt: { player: number; banker: number }; up: { player: number; banker: number } };

const ERROR_TEXT: Record<string, string> = {
  insufficient_funds: "No tienes créditos suficientes para esas apuestas.",
  invalid_bet: "Alguna apuesta no es válida.",
  bet_invalid: "El total no coincide con las apuestas.",
  bet_out_of_range: "El total está fuera de los límites del juego.",
  game_unavailable: "Baccarat no está disponible en este momento.",
  service_busy: "El servidor está ocupado. Intenta de nuevo en un instante.",
  fairness_unavailable: "La verificación de resultados no está disponible; reintenta más tarde.",
};
const total = (b: Bets) => Object.values(b).reduce((a, v) => a + (v ?? 0), 0);
const NOTHING: Shown = { dealt: { player: 0, banker: 0 }, up: { player: 0, banker: 0 } };

export function BaccaratGame() {
  const csrf = useCsrf();
  const reduced = useReducedMotion();
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [history, setHistory] = useState<BacRound[]>([]);
  const [road, setRoad] = useState<BacRound[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const [bets, setBets] = useState<Bets>({});
  const [undo, setUndo] = useState<Bets[]>([]);
  const [lastBets, setLastBets] = useState<Bets | null>(null);
  const [chip, setChip] = useState(100);
  const [removing, setRemoving] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);

  const [phase, setPhase] = useState<"betting" | "sending" | "dealing" | "result">("betting");
  const [round, setRound] = useState<BacRound | null>(null);
  const [shown, setShown] = useState<Shown>(NOTHING);
  const busyRef = useRef(false); // bloqueo SÍNCRONO contra el doble clic
  const intent = useRef<{ key: string; fingerprint: string } | null>(null);
  const timers = useRef<number[]>([]);
  const stageRef = useRef<HTMLElement>(null);

  const [rulesOpen, setRulesOpen] = useState(false);
  const rulesRef = useRef<HTMLDialogElement>(null);
  const [seed, setSeed] = useState<SeedOut | null>(null);
  const [seedBusy, setSeedBusy] = useState(false);
  const [proof, setProof] = useState<{ id: string; text: string } | null>(null);

  const locked = phase === "sending" || phase === "dealing" || offline;
  const onTable = total(bets);
  const canDeal = !!item && !!wallet && !locked && onTable >= BAC_MIN && onTable <= wallet.available;

  const loadWallet = useCallback(async () => {
    try {
      setWallet(await api<Wallet>("/api/v1/wallet"));
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar tu saldo.");
    }
  }, []);
  const loadHistory = useCallback(async (before?: string) => {
    try {
      const r = await api<{ items: BacRound[]; next_before: string | null }>(`/api/v1/games/rounds?game_id=${GAME}&limit=10${before ? `&before=${encodeURIComponent(before)}` : ""}`);
      setHistory((prev) => (before ? [...prev, ...r.items] : r.items));
      setNextBefore(r.next_before);
    } catch {
      /* el error principal ya se muestra */
    }
  }, []);
  const loadRoad = useCallback(async () => {
    try {
      setRoad((await api<{ items: BacRound[] }>(`/api/v1/games/rounds?game_id=${GAME}&limit=50`)).items);
    } catch {
      /* opcional */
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
    await Promise.all([loadWallet(), loadHistory(), loadRoad(), loadStats()]);
  }, [loadWallet, loadHistory, loadRoad, loadStats]);

  useEffect(() => {
    (async () => {
      try {
        const found = (await api<CatalogItem[]>("/api/v1/games")).find((c) => c.game_id === GAME) ?? null;
        setItem(found);
        if (!found) setLoadError("Baccarat no está disponible en este momento.");
      } catch (err) {
        setLoadError(err instanceof ApiError ? err.message : "No se pudo cargar el juego.");
      } finally {
        setReady(true);
      }
    })();
    void refreshAll();
    const pending = timers.current;
    return () => pending.forEach((t) => window.clearTimeout(t));
  }, [refreshAll]);

  useEffect(() => {
    const d = rulesRef.current;
    if (!d) return;
    if (rulesOpen && !d.open) d.showModal();
    if (!rulesOpen && d.open) d.close();
  }, [rulesOpen]);

  function clearTable() {
    setPhase("betting");
    setRound(null);
    setShown(NOTHING);
  }

  /** Pone (o quita) una ficha. Solo intención: el servidor vuelve a validar límites, múltiplos y saldo. */
  function place(side: BacSide) {
    if (locked || !wallet) return;
    setError(null);
    setHint(null);
    if (phase === "result") clearTable();
    const current = bets[side] ?? 0;
    const next: Bets = { ...bets };
    if (removing) {
      if (!current) return;
      if (current - chip >= BAC_MIN) next[side] = current - chip;
      else delete next[side];
    } else {
      if (current + chip > BAC_MAX) {
        setHint(`Máximo ${credits(BAC_MAX)} créditos en ${SIDE_LABEL[side]} (ya tienes ${credits(current)}).`);
        return;
      }
      if (onTable + chip > wallet.available) {
        setHint("No tienes créditos disponibles para otra ficha de ese valor.");
        return;
      }
      next[side] = current + chip;
    }
    setUndo((u) => [...u.slice(-40), bets]);
    setBets(next);
  }

  function replace(next: Bets) {
    if (locked) return;
    setUndo((u) => [...u.slice(-40), bets]);
    setBets(next);
    setHint(null);
    if (phase === "result") clearTable();
  }

  const finishDeal = useCallback(
    (r: BacRound) => {
      busyRef.current = false;
      setShown({ dealt: { player: r.result!.player.length, banker: r.result!.banker.length }, up: { player: r.result!.player.length, banker: r.result!.banker.length } });
      setPhase("result");
      setBets({});
      setUndo([]);
      void refreshAll();
    },
    [refreshAll],
  );

  /** Reparte en pantalla lo que el servidor YA decidió y liquidó. */
  function animate(r: BacRound) {
    const res = r.result!;
    if (reduced) {
      finishDeal(r);
      return;
    }
    const { events, end } = dealScript(res.player.length, res.banker.length);
    timers.current.forEach((t) => window.clearTimeout(t));
    const step = (i: number, elapsed: number) => {
      const e = events[i];
      timers.current = [
        window.setTimeout(
          () => {
            if (!e) return finishDeal(r);
            setShown((s) => {
              const key = e.kind === "deal" ? "dealt" : "up";
              return { ...s, [key]: { ...s[key], [e.side]: Math.max(s[key][e.side], e.index + 1) } };
            });
            step(i + 1, e.at);
          },
          Math.max(0, (e ? e.at : end) - elapsed),
        ),
      ];
    };
    step(0, 0);
  }

  async function deal(retry = false) {
    if (busyRef.current || (!retry && !canDeal) || !item) return;
    busyRef.current = true;
    setError(null);
    setHint(null);
    setOffline(false);
    setRound(null);
    setShown(NOTHING);
    setPhase("sending");
    // solo si la mesa no está a la vista (evita el salto en cada apuesta)
    const sr = stageRef.current?.getBoundingClientRect();
    if (sr && (sr.top < -sr.height * 0.25 || sr.top > window.innerHeight * 0.5)) stageRef.current?.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
    const sent: Bets = { ...bets };
    const fingerprint = JSON.stringify(SIDES.map((s) => sent[s] ?? 0));
    if (!intent.current || intent.current.fingerprint !== fingerprint) intent.current = { key: crypto.randomUUID(), fingerprint };
    try {
      const r = await api<BacRound>(`/api/v1/games/${GAME}/rounds`, {
        method: "POST",
        csrf,
        idempotencyKey: intent.current.key,
        body: { variant_id: item.variant_id, bet: total(sent), params: { bets: sent } },
      });
      intent.current = null;
      if (!r.result) {
        setError("La ronda no se completó y tu apuesta no se perdió. Revisa el historial antes de volver a jugar.");
        setPhase("betting");
        busyRef.current = false;
        await refreshAll();
        return;
      }
      setLastBets(sent);
      setRound(r);
      setPhase("dealing");
      animate(r);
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

  async function seedAction(kind: "commit" | "rotate") {
    setSeedBusy(true);
    try {
      if (kind === "commit") setSeed(await api<SeedOut>("/api/v1/games/fairness/commit", { method: "POST", csrf }));
      else {
        setSeed((await api<{ revealed: SeedOut }>("/api/v1/games/fairness/rotate", { method: "POST", csrf })).revealed);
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
      <Alert tone="error" title="Baccarat no está disponible">
        {loadError}
      </Alert>
    );
  if (!ready || !item || !wallet)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Preparando la mesa…
      </p>
    );

  const result = round?.result ?? null;
  const done = phase === "result";
  const shownBalance = phase === "dealing" && round ? wallet.available - round.bet : wallet.available;
  const tableBets: Bets = phase === "dealing" || done ? (round?.params?.bets ?? {}) : bets;
  const roadShown = [...road].reverse().filter((h) => h.result && !(phase === "dealing" && h.id === round?.id));
  const status = phase === "betting" ? "Hagan sus apuestas" : phase === "sending" ? "No va más…" : phase === "dealing" ? "Repartiendo" : "Ronda terminada";

  return (
    <div className="game-split space-y-6">
      <section ref={stageRef} aria-label="Mesa de Baccarat" className="bj-table relative scroll-mt-20 overflow-hidden rounded-3xl border border-ink-700/80 p-3 shadow-panel sm:p-6">
        <div className="bg-grid pointer-events-none absolute inset-0 opacity-50" aria-hidden="true" />
        <div className="relative flex flex-wrap items-center justify-between gap-3 px-1">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-copper-300">Créditos virtuales · Punto Banco · 8 barajas</p>
            <h2 className="font-serif text-3xl font-semibold text-frost-50 sm:text-4xl">Baccarat</h2>
          </div>
          <div className="flex gap-5 text-right">
            <div>
              <p className="text-xs uppercase tracking-wider text-frost-500">En la mesa</p>
              <p className="font-display text-xl font-semibold tabular-nums text-copper-300 sm:text-2xl" data-testid="total-bet">
                {credits(total(tableBets))}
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

        <div className="bac-rail relative mt-4">
          <div className="casino-felt bac-felt" data-testid="bac-table" data-phase={phase}>
            <Table3D kind="baccarat" />
            <DiscardTray />
            <CardShoe />
            <p className="min-h-10 px-14 text-center text-sm font-semibold uppercase tracking-wider text-frost-100" data-testid="status" role="status">
              {status}
            </p>

            <div className="mx-auto grid max-w-3xl grid-cols-2 gap-2 sm:gap-8">
              {(["player", "banker"] as const).map((side) => {
                const codes = result ? result[side] : [];
                const visible = codes.slice(0, shown.up[side]);
                return (
                  <div key={side} className="bac-side" data-side={side} data-testid={`side-${side}`} data-won={done && result?.winner === side}>
                    <p className="felt-label">{SIDE_LABEL[side]}</p>
                    <p className="bac-score" data-testid={`score-${side}`} aria-label={`Puntos de ${SIDE_LABEL[side]}`}>
                      {visible.length ? (done && result ? (side === "player" ? result.player_total : result.banker_total) : visibleScore(visible)) : "–"}
                    </p>
                    <div className="bac-cards" data-testid={`cards-${side}`}>
                      {codes.slice(0, shown.dealt[side]).map((c, i) => {
                        const up = i < shown.up[side];
                        return <PlayingCard key={`${round?.id}-${side}-${i}`} code={up ? c : null} faceUp={up} fresh={!reduced && phase === "dealing"} sideways={i === 2} testId={`${side}-card-${i}`} />;
                      })}
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="min-h-24 py-2" aria-live="polite" data-testid="result-area">
              {done && round && result && round.net !== null && (
                <div
                  data-testid="result-banner"
                  data-winner={result.winner}
                  data-net={round.net}
                  className={cx("bj-pop mx-auto max-w-xl rounded-2xl border bg-ink-900/75 px-4 py-3 text-center", round.net > 0 ? "result-win" : round.net < 0 ? "result-lose" : "border-ink-500")}
                >
                  <p className="font-display text-xl font-bold tracking-wide text-frost-50" data-testid="winner-text">
                    {result.winner === "tie" ? "EMPATE" : `GANA ${SIDE_LABEL[result.winner]}`} · {result.player_total} a {result.banker_total}
                    {result.natural ? " · Natural" : ""}
                  </p>
                  <p className={cx("mt-1 font-semibold", round.net > 0 ? "text-ok" : round.net < 0 ? "text-bad" : "text-frost-100")} data-testid="result-text">
                    {round.net > 0 ? `¡Ganaste ${credits(round.net)} créditos!` : round.net < 0 ? `Perdiste ${credits(-round.net)} créditos` : "Recuperas exactamente lo apostado"}
                  </p>
                  <p className="mt-1 text-xs text-frost-500" data-testid="result-detail">
                    Apostado {credits(round.bet)} · pago bruto {credits(round.payout ?? 0)} · neto {signed(round.net)}
                    {result.winner === "banker" && round.params?.bets.banker ? ` · comisión ${credits(round.params.bets.banker / 20)}` : ""}
                  </p>
                </div>
              )}
              {offline && (
                <div className="mx-auto max-w-xl" data-testid="offline">
                  <Alert tone="warn" title="Sin conexión con el servidor">
                    No sabemos si la ronda llegó. Reintentar usa la misma operación: si ya se había jugado, verás ese resultado y no se cobra otra vez.
                    <div className="mt-3">
                      <Button variant="ghost" className="min-h-10 px-3 text-xs" onClick={() => void deal(true)} data-testid="retry">
                        Reintentar
                      </Button>
                    </div>
                  </Alert>
                </div>
              )}
              {error && (
                <div className="mx-auto max-w-xl">
                  <Alert tone="error">{error}</Alert>
                </div>
              )}
            </div>

            <div className="bac-bets mx-auto max-w-3xl" role="group" aria-label="Zonas de apuesta">
              {SIDES.map((side) => {
                const amount = tableBets[side] ?? 0;
                const back = done ? (result?.returns[side] ?? 0) : 0;
                const lost = done && amount > 0 && back === 0;
                const profit = done && back > amount ? back - amount : 0;
                return (
                  <button
                    key={side}
                    type="button"
                    className="bac-bet"
                    data-sel={side}
                    data-testid={`bet-${side}`}
                    data-amount={amount}
                    data-won={done && result?.winner === side}
                    data-returned={done ? back : undefined}
                    disabled={locked}
                    onClick={() => place(side)}
                    aria-label={`Apostar a ${SIDE_LABEL[side]}, ${SIDE_PAYS[side]}${amount ? `, ${credits(amount)} créditos apostados` : ""}`}
                  >
                    <span className="bac-bet-name">{SIDE_LABEL[side]}</span>
                    <span className="bac-bet-pays">{SIDE_PAYS[side]}</span>
                    <span className="bac-bet-chips">
                      {amount > 0 && (
                        <span className={cx("chip-in", lost && "chip-lost", done && back === amount && "chip-push")}>
                          <ChipStack key={amount} amount={amount} />
                        </span>
                      )}
                      {profit > 0 && (
                        <span className="chip-paid">
                          <ChipStack amount={profit} />
                        </span>
                      )}
                    </span>
                    <span className="text-xs font-bold tabular-nums">{amount ? credits(amount) : done ? "Sin apuesta" : "Tocar para apostar"}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      <div className="play-dock" data-testid="play-dock">
          <Button variant="copper" onClick={() => void deal()} disabled={!canDeal} loading={phase === "sending"} data-testid="deal" className="min-h-14 w-full text-base">
            Repartir · {credits(onTable)}
          </Button>
      </div>


      <Card className="space-y-4 !p-3 sm:!p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Valor de la ficha">
            {BAC_CHIPS.map((c) => (
              <button key={c} type="button" role="radio" aria-checked={chip === c} data-testid={`chip-${c}`} data-tier={c >= 5000 ? 4 : c >= 1000 ? 3 : c >= 500 ? 2 : 1} onClick={() => setChip(c)} className="rl-chip-btn">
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
        {hint && (
          <p className="text-sm text-warn" role="status" data-testid="hint">
            {hint}
          </p>
        )}
        <div className="grid grid-cols-3 gap-2">
          <Button
            variant="ghost"
            disabled={locked || undo.length === 0}
            data-testid="undo"
            onClick={() => {
              const prev = undo[undo.length - 1];
              if (prev && !locked) {
                setBets(prev);
                setUndo(undo.slice(0, -1));
              }
            }}
          >
            Deshacer
          </Button>
          <Button variant="ghost" onClick={() => replace({})} disabled={locked || onTable === 0} data-testid="clear">
            Quitar todo
          </Button>
          <Button
            variant="ghost"
            disabled={locked || !lastBets}
            data-testid="repeat"
            onClick={() => {
              if (!lastBets) return;
              if (total(lastBets) > wallet.available) setHint("No tienes saldo para repetir la última apuesta.");
              else replace({ ...lastBets });
            }}
          >
            Repetir apuesta
          </Button>
        </div>
        <p className="text-xs text-frost-600">De 100 a 5.000 créditos por apuesta, en múltiplos de 20; el total no puede superar tu saldo disponible. Créditos virtuales sin valor real.</p>
      </Card>

      <Card>
        <h3 className="font-serif text-xl font-semibold text-frost-50">Marcador de resultados</h3>
        <p className="text-xs text-frost-600">Tus últimas 50 rondas, en orden (de arriba abajo y de izquierda a derecha). Cada ronda es independiente: el marcador no predice nada.</p>
        <ol className="bead-road mt-3" data-testid="road" aria-label="Marcador de ganadores">
          {roadShown.map((h) => (
            <li key={h.id} className="bead" data-w={h.result!.winner} title={`${SIDE_LABEL[h.result!.winner]} ${h.result!.player_total}-${h.result!.banker_total}`}>
              {h.result!.winner === "tie" ? "T" : h.result!.winner === "player" ? "P" : "B"}
            </li>
          ))}
        </ol>
      </Card>

      <dialog
        ref={rulesRef}
        onClose={() => setRulesOpen(false)}
        aria-labelledby="reglas-bac-titulo"
        data-testid="rules-dialog"
        className="m-auto max-h-[88vh] w-[min(44rem,94vw)] overflow-y-auto rounded-2xl border border-ink-600 bg-ink-850 p-0 text-frost-100 shadow-panel backdrop:bg-black/70"
      >
        <div className="space-y-4 p-5 text-sm leading-relaxed text-frost-300">
          <div className="flex items-center justify-between gap-3">
            <h2 id="reglas-bac-titulo" className="font-serif text-2xl font-semibold text-frost-50">
              Reglas de Baccarat Punto Banco · v{item.game_version}
            </h2>
            <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={() => setRulesOpen(false)}>
              Cerrar
            </Button>
          </div>
          <p>8 barajas (416 cartas), recién barajadas en cada ronda. As = 1; del 2 al 9 su número; 10, J, Q y K = 0. La mano vale el último dígito de la suma.</p>
          <p>
            Dos cartas para cada lado. Con <strong>8 o 9</strong> (natural) en cualquiera, nadie pide. <strong>Player</strong> pide con 0–5 y se planta con 6–7. Si Player se planta,
            Banker pide con 0–5. Tú no decides las cartas: solo apuestas.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs" data-testid="tableau">
              <caption className="pb-1 text-left text-frost-500">Banker cuando Player pidió una tercera carta</caption>
              <tbody>
                {(
                  [
                    ["0, 1 o 2", "siempre pide"],
                    ["3", "pide salvo que la tercera de Player sea 8"],
                    ["4", "pide si es 2, 3, 4, 5, 6 o 7"],
                    ["5", "pide si es 4, 5, 6 o 7"],
                    ["6", "pide si es 6 o 7"],
                    ["7", "se planta"],
                  ] as const
                ).map(([t, r]) => (
                  <tr key={t}>
                    <th className="pr-3 font-semibold text-frost-100">Banker {t}</th>
                    <td>{r}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <table className="w-full text-left text-xs" data-testid="rules-table">
            <caption className="pb-1 text-left text-frost-500">Pagos (el pago bruto incluye tu apuesta)</caption>
            <thead className="text-frost-500">
              <tr>
                <th>Apuesta</th>
                <th>Paga</th>
                <th>100 cobran</th>
                <th>Si hay empate</th>
                <th>Ventaja de la casa</th>
              </tr>
            </thead>
            <tbody>
              <tr><td>Player</td><td>1:1</td><td>200</td><td>se devuelve</td><td>1,2351 %</td></tr>
              <tr><td>Banker</td><td>0,95:1 (comisión 5 %)</td><td>195</td><td>se devuelve</td><td>1,0579 %</td></tr>
              <tr><td>Tie</td><td>8:1</td><td>900</td><td>gana</td><td>14,3596 %</td></tr>
            </tbody>
          </table>
          <p>Probabilidades exactas con 8 barajas: Banker 45,86 %, Player 44,62 %, empate 9,52 %. Las apuestas son múltiplos de 20 para que la comisión sea exacta.</p>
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
