"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { BETS, BetBox, Header, History, MathTable, RulesButton, Verification, errorText, isLost, revealIfHidden, times, useGameData, useProof, verdict, type HistoryRound } from "@/components/arcade/shared";
import { Alert, Card, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits, signed } from "@/lib/money";
import { useReducedMotion } from "@/lib/useReducedMotion";
import { FlightScene, curveAt, type SceneMode } from "./FlightScene";

type Target = { target_x100: number; win_percent: number; rtp_percent: number; std_dev: number };
type Info = { min_cashout_x100: number; max_x100: number; countdown_ms: number; instant_crash_percent: number; targets: Target[] };
type Round = {
  id: string;
  state: string;
  phase: "countdown" | "flying" | "closing" | "finished" | "cancelled";
  bet: number;
  auto_cashout_x100: number | null;
  elapsed_ms: number;
  multiplier_x100: number | null;
  crash_x100: number | null;
  cashed_x100: number | null;
  close: "manual" | "auto" | "max" | "crash" | null;
  payout: number | null;
  net: number | null;
  replayed: boolean;
};
type Intent = { key: string; bet: number; auto: number | null };

const POLL_MS = 220;
const DRAW_LAG_MS = 200; // el dibujo va un poco por detrás del servidor para no adelantarse a la caída
type Past = { crash_x100: number; cashed_x100: number | null };

export function CrashGame() {
  const csrf = useCsrf();
  const reduced = useReducedMotion();
  const data = useGameData("crash");
  const [bet, setBet] = useState(100);
  const [auto, setAuto] = useState("");
  const [round, setRound] = useState<Round | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cashing, setCashing] = useState(false);
  const [offline, setOffline] = useState(false);
  const [lost, setLost] = useState<Intent | null>(null);
  const [last, setLast] = useState<{ bet: number; auto: Intent["auto"] } | null>(null); // «Repetir apuesta»
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [late, setLate] = useState(""); // ronda cuyo cobro llegó después de la caída
  const [takeoff, setTakeoff] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [arrived, setArrived] = useState(""); // ronda cuyo avión ya llegó al punto confirmado
  const [previous, setPrevious] = useState<string | null>(null); // resultado anterior, visible al preparar la siguiente
  const countdownMs = useRef(3_000);
  const shownValue = useRef(100);
  const origin = useRef(0); // instante local (performance.now) que corresponde al despegue según el servidor
  const lock = useRef(false);
  const cashLock = useRef(false);
  const settled = useRef("");
  const stage = useRef<HTMLElement>(null);
  const big = useRef<HTMLSpanElement>(null);
  const live = useRef<HTMLSpanElement>(null);
  const { proof, open } = useProof(setError);

  const clock = useCallback(() => performance.now() - origin.current - DRAW_LAG_MS, []);

  const apply = useCallback(
    (r: Round, sentAt: number) => {
      // el reloj del navegador solo interpola: el origen se recalibra con cada respuesta del servidor
      const rtt = performance.now() - sentAt;
      origin.current = performance.now() - r.elapsed_ms - rtt / 2;
      setRound((prev) => (prev && prev.id === r.id && prev.phase === "finished" && r.phase !== "finished" ? prev : r));
      if (r.phase === "flying" || r.phase === "closing") setTakeoff(true);
      setOffline(false);
      if (r.phase === "finished" && settled.current !== r.id) {
        settled.current = r.id;
        void data.refresh();
      }
    },
    [data.refresh], // eslint-disable-line react-hooks/exhaustive-deps
  );

  useEffect(() => {
    (async () => {
      try {
        const sent = performance.now();
        const r = (await api<{ round: Round | null }>("/api/v1/crash/active")).round;
        if (r) {
          apply(r, sent);
          setBet(r.bet);
          setNotice("Recuperamos tu ronda en curso.");
        }
      } catch (err) {
        setError(errorText(err));
      } finally {
        setReady(true);
      }
    })();
  }, [apply]);

  const active = !!round && round.phase !== "finished" && round.phase !== "cancelled";
  const roundId = round?.id;

  // consulta periódica mientras la ronda está viva: el servidor manda
  useEffect(() => {
    if (!active || !roundId) return;
    let stop = false;
    let timer = 0;
    const poll = async () => {
      const sent = performance.now();
      try {
        const r = await api<Round>(`/api/v1/crash/rounds/${roundId}`);
        if (!stop) apply(r, sent);
      } catch (err) {
        if (!stop) {
          if (isLost(err)) setOffline(true);
          else setError(errorText(err));
        }
      }
      if (!stop) timer = window.setTimeout(poll, POLL_MS);
    };
    timer = window.setTimeout(poll, POLL_MS);
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [active, roundId, apply]);

  useEffect(() => {
    if (round?.phase !== "countdown") return;
    const id = window.setInterval(() => {
      const left = -(performance.now() - origin.current);
      setSeconds(Math.max(0, Math.ceil(left / 1000)));
      if (left <= 0) setTakeoff(true);
    }, 100);
    return () => window.clearInterval(id);
  }, [round?.phase, roundId]);

  /** Cifra grande y botón se escriben directo en el texto para no redibujar React 60 veces por segundo. */
  const onValue = useCallback((x100: number) => {
    shownValue.current = x100;
    if (big.current) big.current.textContent = times(x100);
    if (live.current && live.current.dataset.bet) live.current.textContent = credits(Math.floor((Number(live.current.dataset.bet) * x100) / 100));
  }, []);
  const progress = useCallback(() => Math.max(0, Math.min(1, 1 + (performance.now() - origin.current) / countdownMs.current)), []);

  async function start(intent: Intent) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    setLost(null);
    if (round?.phase === "finished")
      setPrevious((round.payout ?? 0) > 0 ? `Ronda anterior: cobraste en ${times(round.cashed_x100!)} (${credits(round.payout!)})` : `Ronda anterior: cayó en ${times(round.crash_x100!)}`);
    setRound(null);
    setTakeoff(false);
    revealIfHidden(stage.current, stage.current?.querySelector('[data-testid="screen"]') ?? null, !reduced);
    const sent = performance.now();
    try {
      const r = await api<Round>("/api/v1/crash/rounds", { method: "POST", csrf, idempotencyKey: intent.key, body: { bet: intent.bet, auto_cashout_x100: intent.auto } });
      settled.current = "";
      setLast({ bet: intent.bet, auto: intent.auto });
      apply(r, sent);
      void data.loadWallet();
    } catch (err) {
      if (isLost(err)) setLost(intent);
      else setError(errorText(err));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  async function cashout() {
    if (!round || cashLock.current) return;
    cashLock.current = true;
    setCashing(true);
    setError(null);
    const sent = performance.now();
    try {
      // sin cuerpo: la hora y el multiplicador los pone el servidor
      apply(await api<Round>(`/api/v1/crash/rounds/${round.id}/cashout`, { method: "POST", csrf }), sent);
    } catch (err) {
      if (isLost(err)) setOffline(true);
      else if (err instanceof ApiError && err.code === "too_late") setLate(round.id);
      else if (!(err instanceof ApiError && err.code === "round_finished")) setError(errorText(err));
    } finally {
      cashLock.current = false;
      setCashing(false);
    }
  }

  if (data.loadError && !data.item) return <Alert tone="error">{data.loadError}</Alert>;
  const info = data.item?.info as unknown as Info | undefined;
  if (!info || !data.wallet || !ready)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Preparando la pista…
      </p>
    );

  const finished = round?.phase === "finished";
  const crashedNow = !!round && round.phase === "closing" && round.crash_x100 !== null;
  // cierre determinado sin caída = auto-cobro (o tope): se espera la confirmación del servidor antes de darlo por cobrado
  const holding = !!round && round.phase === "closing" && round.crash_x100 === null;
  const won = finished && (round.payout ?? 0) > 0;
  const mode: SceneMode = !round
    ? "parked"
    : finished
      ? won
        ? "cashed"
        : "crashed"
      : crashedNow
        ? "crashed"
        : holding
          ? "holding"
          : takeoff
            ? "flying"
            : "countdown";
  // SIEMPRE un valor confirmado por el servidor (en «holding», el objetivo elegido al apostar)
  const target = !round ? null : finished ? (won ? round.cashed_x100 : round.crash_x100) : crashedNow ? round.crash_x100 : holding ? (round.auto_cashout_x100 ?? info.max_x100) : null;
  const sceneKey = round?.id ?? "";
  const landed = !!round && arrived === round.id;
  const closed = mode === "cashed" || mode === "crashed";
  const summary = finished ? verdict(round.bet, round.payout ?? 0) : null;
  const status = !round
    ? busy
      ? "Abriendo la ronda…"
      : "Haz tu apuesta para abrir una ronda"
    : finished
      ? won
        ? `Cobro confirmado en ${times(round.cashed_x100!)} · ${summary!.title}`
        : `Cayó en ${times(round.crash_x100!)} · Sin premio en esta ronda`
      : crashedNow
        ? `Cayó en ${times(round.crash_x100!)}`
        : holding
          ? "Tu auto-cobro llegó: confirmando con el servidor…"
          : mode === "countdown"
            ? "Preparando el despegue…"
            : cashing
              ? "Cobro enviado: esperando al servidor…"
              : "Vuelo en progreso";
  const caption =
    mode === "parked" ? "ESPERANDO TU APUESTA" : mode === "countdown" ? "DESPEGUE EN" : mode === "flying" ? "EN VUELO" : mode === "holding" ? "CONFIRMANDO" : mode === "cashed" ? (landed ? "COBRADO" : "COBRO CONFIRMADO") : "CAÍDA";
  const canCash = !!round && !finished && mode === "flying" && !offline;
  const autoValue = auto.trim() === "" ? null : Math.round(Number(auto.replace(",", ".")) * 100);
  const autoOk = autoValue === null || (Number.isInteger(autoValue) && autoValue >= info.min_cashout_x100 && autoValue <= info.max_x100);
  const history = data.history.filter((h) => h.state === "SETTLED");
  const past = history.slice(0, 12).map((h) => ({ id: h.id, ...(h.result as unknown as Past) }));
  const describe = (h: HistoryRound) => {
    const r = h.result as unknown as Past;
    return `cayó en ${times(r.crash_x100)}${r.cashed_x100 ? ` · cobraste en ${times(r.cashed_x100)}` : ""}`;
  };

  return (
    <div className="game-split space-y-4">
      <section ref={stage} aria-label="Mesa de Crash" className="sl-stage scroll-mt-16 rounded-3xl border border-ink-700/80 p-2 shadow-panel sm:scroll-mt-20 sm:p-4">
        <div className="cr-cabinet" data-testid="crash" data-phase={round?.phase ?? "idle"} data-mode={mode === "parked" ? "idle" : mode === "holding" ? "flying" : mode} data-arrived={landed} data-round={round?.id ?? ""}>
          <Header eyebrow="Créditos virtuales" title="Crash" balance={data.wallet.available} surplus={data.wallet.surplus} />
          <ol className="cr-past" aria-label="Caídas recientes" data-testid="past">
            {past.map((p) => (
              <li key={p.id} data-high={p.crash_x100 >= 200}>
                {times(p.crash_x100)}
              </li>
            ))}
          </ol>
          <p className="sl-status arc-status" role="status" data-testid="status" data-tone={finished ? (won ? summary!.tone : "lose") : undefined}>
            {status}
          </p>
          <div className="arc-field">
            <div className="cr-screen" data-mode={mode} data-testid="screen">
              <FlightScene roundKey={sceneKey} mode={mode} clock={clock} targetX100={target} countdown={progress} reduced={reduced} onValue={onValue} onArrive={setArrived} />
              <div className="cr-hud" data-testid="hud">
                <small>{caption}</small>
                {mode === "countdown" ? (
                  <span className="cr-value cr-count" data-testid="countdown">
                    {seconds > 0 ? seconds : "…"}
                  </span>
                ) : mode === "parked" ? (
                  <span className="cr-value" data-testid="final-multiplier">
                    1.00×
                  </span>
                ) : closed && landed ? (
                  <span key="end" className="cr-value cr-value--final" data-testid="final-multiplier">
                    {times(target ?? 100)}
                  </span>
                ) : (
                  <span key="live" ref={big} className="cr-value" data-testid="live-multiplier">
                    {times(shownValue.current)}
                  </span>
                )}
                <em>
                  {finished && won
                    ? `Premio ${credits(round.payout ?? 0)}`
                    : round && !finished && round.auto_cashout_x100
                      ? `Auto-cobro en ${times(round.auto_cashout_x100)}`
                      : "\u00a0"}
                </em>
              </div>
              {previous && (mode === "parked" || mode === "countdown") && (
                <p className="cr-previous bj-pop" data-testid="previous">
                  {previous}
                </p>
              )}
            </div>
            {(error || offline || (lost && !busy)) && (
              <div className="arc-overlay">
                {error && <Alert tone="error">{error}</Alert>}
                {offline && (
                  <div data-testid="offline">
                    <Alert tone="warn" title="Sin conexión con el servidor">
                      La ronda sigue en el servidor: se cierra sola con sus reglas (auto-cobro o caída). Reconectando…
                    </Alert>
                  </div>
                )}
                {lost && !busy && (
                  <div data-testid="pending">
                    <Alert tone="warn" title="Sin respuesta del servidor">
                      No sabemos si la apuesta llegó. Al recuperarla no se cobra dos veces; si no había llegado, empieza ahora.
                      <button type="button" className="ml-2 underline" onClick={() => void start(lost)} data-testid="recover">
                        Recuperar mi apuesta
                      </button>
                    </Alert>
                  </div>
                )}
              </div>
            )}
          </div>
          <div className="arc-below" aria-live="polite" data-testid="result-area">
            {late !== "" && late === round?.id && (
              <p className="cr-late" data-testid="late">
                Tu cobro llegó después de la caída.
              </p>
            )}
            {finished ? (
              <p className="bj-pop text-xs text-frost-300" data-testid="result-banner" data-tone={won ? summary!.tone : "lose"}>
                <span className="cr-id">
                  Ronda <code>{round.id.slice(0, 8)}</code> ·{" "}
                </span>
                apuesta {credits(round.bet)} · premio <b data-testid="prize">{credits(round.payout ?? 0)}</b> · neto {signed(round.net ?? 0)}
                {won && round.crash_x100 ? ` · la curva cayó en ${times(round.crash_x100)}` : ""}
              </p>
            ) : (
              notice && (
                <p className="text-xs text-cyan-300" data-testid="notice">
                  {notice}
                </p>
              )
            )}
          </div>
        </div>
      </section>

      <div className="play-dock arc-dock cr-dock" data-testid="play-dock">
        <label className="cr-auto">
          <span>Auto-cobro × (opcional)</span>
          <input inputMode="decimal" placeholder="ej. 2.00" value={auto} onChange={(e) => setAuto(e.target.value.replace(/[^\d.,]/g, "").slice(0, 7))} disabled={active || busy} data-testid="auto-input" aria-invalid={!autoOk} />
        </label>
        <BetBox bets={BETS} value={active ? round.bet : bet} onChange={setBet} disabled={busy || active} />
        {active ? (
          <button type="button" className={cx("sl-spin arc-cash")} data-testid="cashout" disabled={!canCash || cashing} onClick={() => void cashout()}>
            {cashing ? "COBRANDO…" : mode === "countdown" ? "ESPERA…" : crashedNow ? "CAYÓ" : holding ? "AUTO-COBRO" : (
              <>
                COBRAR ≈ <span ref={live} data-bet={round.bet}>{credits(Math.floor((round.bet * curveAt(clock())) / 100))}</span>
              </>
            )}
          </button>
        ) : (
          <button type="button" className="sl-spin" data-testid="bet" disabled={busy || !!lost || !autoOk || bet > data.wallet.available} onClick={() => void start({ key: crypto.randomUUID(), bet, auto: autoValue })}>
            {busy ? "Un momento…" : "APOSTAR"}
          </button>
        )}
        {!active && last && (
          <button
            type="button"
            className="sl-spin cr-repeat"
            data-testid="repeat"
            disabled={busy || !!lost || last.bet > data.wallet.available}
            onClick={() => {
              setBet(last.bet);
              void start({ key: crypto.randomUUID(), bet: last.bet, auto: last.auto });
            }}
          >
            REPETIR · {credits(last.bet)}
          </button>
        )}
        {!autoOk && <p className="sl-dock-note">El auto-cobro va de 1.01× a 1,000×.</p>}
      </div>

      <RulesButton title="Reglas de Crash">
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-frost-300">
          <li>El punto de caída se decide con la semilla comprometida antes de despegar. No depende de tu apuesta, tu cobro ni tu historial.</li>
          <li>Apuestas, esperas 3 segundos de cuenta atrás y la curva crece: M = ⌊100 × 1.003^(ms ÷ 50)⌋ ÷ 100.</li>
          <li>Cobrar vale si el servidor RECIBE tu solicitud antes de la caída; usa la hora de su base de datos, nunca la de tu equipo.</li>
          <li>El multiplicador pagado es el del servidor al recibirla: puede diferir un poco del que ves, porque el dibujo va ligeramente retrasado.</li>
          <li>Con auto-cobro, cobras exactamente en tu objetivo si la curva llega a él, aunque pierdas la conexión.</li>
          <li>Si la curva llega a 1,000×, se cobra sola. Pago = apuesta × multiplicador (apuesta en múltiplos de 100).</li>
          <li>Perder la conexión no cancela la ronda ni devuelve la apuesta. Esta versión es individual: no hay otros jugadores.</li>
        </ul>
        <h4 className="mt-4 text-sm font-semibold text-frost-100">Matemática</h4>
        <MathTable
          rows={[
            ["Probabilidad de llegar a c×", "⌊99·2^52 ÷ (100c)⌋ ÷ 2^52 ≈ 0.99 ÷ c"],
            ["Retorno teórico de cualquier objetivo", "99 % (menos un error < 2⁻⁴⁰)"],
            ["Ventaja de la casa", "1 %"],
            ["Rondas que caen sin poder cobrar", `${info.instant_crash_percent} %`],
          ]}
        />
      </RulesButton>

    </div>
  );
}
