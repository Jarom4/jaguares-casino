"use client";

import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import {
  type AnySelection,
  type EventsResponse,
  type GoalSide,
  type Market,
  type Selection,
  type Slip,
  type SportsEvent,
  type Ticket,
  STATUS_LABEL,
  goalLine,
  kickoff,
  odds,
  pickLabel,
  selectionLabel,
  slipPotential,
  totalOdds,
} from "@/lib/sports";
import type { Wallet } from "@/lib/types";

/** Lo que el jugador marcó en un partido: el ganador, los goles o las dos cosas. */
type Goals = { side: GoalSide; point: number };

/** Una selección del boleto: un partido, un mercado y la cuota que se vio. Ganador + goles viaja como UNA selección
 *  `combo` con la cuota 1X2 (`odds_id`) y la línea (`totals_id`); su precio lo pone el servidor. */
type Pick = {
  event: SportsEvent;
  result: Selection | null;
  goals: Goals | null;
  market: Market;
  selection: AnySelection;
  odds_id: string;
  totals_id: string | null;
  odds_x100: number;
  point_x100: number | null;
};

const SELS: Selection[] = ["home", "draw", "away"];

/** Pestañas del panel «Tu boleto»: armar uno nuevo o revisar los que ya hizo, separados por cómo terminaron. */
type View = "armar" | "abiertos" | "ganados" | "perdidos" | "anulados";
const VIEW_STATUS: Record<Exclude<View, "armar">, string> = { abiertos: "open", ganados: "won", perdidos: "lost", anulados: "void" };
const VIEW_EMPTY: Record<Exclude<View, "armar">, string> = {
  abiertos: "No tienes boletos en juego. Toca una cuota para armar uno.",
  ganados: "Todavía no tienes boletos ganados.",
  perdidos: "No tienes boletos perdidos.",
  anulados: "No tienes boletos anulados.",
};
const SEL_SHORT: Record<Selection, string> = { home: "1", draw: "X", away: "2" };
const LEG_LABEL: Record<string, string> = { won: "Acertada", lost: "Fallada", void: "Anulada (1.00)", pending: "Pendiente" };

/** Línea de goles que se muestra de entrada: la que publican las casas (si no, la de en medio). */
function mainLine(ev: SportsEvent): number | null {
  if (ev.totals.length === 0) return null;
  return (ev.totals.find((t) => !t.modeled) ?? ev.totals[Math.floor(ev.totals.length / 2)]).point_x100;
}

/** Arma la selección del partido. `null` si no hay nada marcado o si la línea/combinación ya no se ofrece. */
function pickFor(ev: SportsEvent, result: Selection | null, goals: Goals | null): Pick | null {
  const t = goals ? ev.totals.find((x) => x.point_x100 === goals.point) : undefined;
  if (goals && !t) return null;
  if (result && goals && t) {
    const selection = `${result}_${goals.side}` as const;
    const price = t.combo?.[selection];
    if (!price) return null;
    return { event: ev, result, goals, market: "combo", selection, odds_id: ev.odds.id, totals_id: t.id, odds_x100: price, point_x100: t.point_x100 };
  }
  if (goals && t) {
    return { event: ev, result: null, goals, market: "totals", selection: goals.side, odds_id: t.id, totals_id: null, odds_x100: t[goals.side], point_x100: t.point_x100 };
  }
  if (result) {
    return { event: ev, result, goals: null, market: "h2h", selection: result, odds_id: ev.odds.id, totals_id: null, odds_x100: ev.odds[result], point_x100: null };
  }
  return null;
}

/** Con la lista de partidos recién cargada, cada selección toma su cuota vigente; si su partido cerró se retira. */
function refreshPicks(ev: EventsResponse | null, current: Pick[]): { next: Pick[]; changed: boolean; dropped: boolean } {
  let changed = false;
  let dropped = false;
  const next: Pick[] = [];
  for (const p of current) {
    const fresh = ev?.events.find((e) => e.id === p.event.id);
    const np = fresh ? pickFor(fresh, p.result, p.goals) : null;
    if (!np) {
      dropped = true;
      continue;
    }
    if (np.odds_x100 !== p.odds_x100 || np.odds_id !== p.odds_id || np.totals_id !== p.totals_id || np.point_x100 !== p.point_x100) changed = true;
    next.push(np);
  }
  return { next, changed, dropped };
}

export function SportsBook() {
  const csrf = useCsrf();
  const [data, setData] = useState<EventsResponse | null>(null);
  const [slips, setSlips] = useState<Slip[]>([]);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [league, setLeague] = useState<string>("all");
  const [shown, setShown] = useState(10);
  const [picks, setPicks] = useState<Pick[]>([]);
  const [lineOf, setLineOf] = useState<Record<string, number>>({}); // línea de goles que se ve en cada partido
  // El importe empieza VACÍO: el jugador escribe la cantidad que quiera (sin un 0 delante).
  const [stakeText, setStakeText] = useState("");
  const stake = stakeText === "" ? Number.NaN : Number(stakeText);
  const [view, setView] = useState<View | null>(null); // null: automático (armar si hay selecciones, si no, en juego)
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "error" | "warn"; text: string } | null>(null);
  const attempt = useRef<{ key: string; sig: string } | null>(null);
  const slipRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const [ev, sl, tk, wl] = await Promise.all([
        api<EventsResponse>("/api/v1/sports/events"),
        api<{ items: Slip[] }>("/api/v1/sports/slips"),
        api<{ items: Ticket[] }>("/api/v1/sports/tickets"),
        api<Wallet>("/api/v1/wallet"),
      ]);
      setData(ev);
      setSlips(sl.items);
      setTickets(tk.items);
      setWallet(wl);
      setLoadError(null);
      setPicks((cur) => {
        if (cur.length === 0) return cur;
        const r = refreshPicks(ev, cur);
        return r.changed || r.dropped ? r.next : cur;
      });
      return ev;
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "No se pudieron cargar los partidos.");
      return null;
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 60_000);
    return () => window.clearInterval(t);
  }, [load]);

  const visible = useMemo(() => (data?.events ?? []).filter((e) => league === "all" || e.sport_key === league), [data, league]);
  const rules = data?.rules;
  const maxLegs = rules?.max_legs ?? 8;
  const legOdds = picks.map((p) => p.odds_x100);
  const total = picks.length ? totalOdds(legOdds) : 0;
  const tooHigh = !!rules && total > rules.max_total_odds_x100;
  const stakeOk = !!rules && Number.isInteger(stake) && stake >= rules.min_stake && stake <= rules.max_stake;
  const fundsOk = !wallet || stake <= wallet.available;
  const openCount = slips.filter((t) => t.status === "open").length + tickets.filter((t) => t.status === "open").length;

  /** Marca o desmarca el ganador (1X2) o los goles de un partido. Se pueden tener los dos a la vez: ganador + goles. */
  function choose(ev: SportsEvent, selection: Selection | GoalSide, point: number | null = null) {
    setNotice(null);
    setView("armar");
    const same = picks.find((p) => p.event.id === ev.id);
    let result = same?.result ?? null;
    let goals = same?.goals ?? null;
    if (selection === "over" || selection === "under") {
      // tocar otra vez la misma cuota la quita; otra línea u otro lado la reemplaza
      goals = goals && goals.side === selection && goals.point === point ? null : { side: selection, point: point ?? 0 };
    } else {
      result = result === selection ? null : selection;
    }
    if (!result && !goals) {
      setPicks(picks.filter((p) => p.event.id !== ev.id));
      return;
    }
    const np = pickFor(ev, result, goals);
    if (!np) {
      setNotice({ tone: "warn", text: "Esa combinación de ganador y goles no se ofrece en este partido (es imposible o pagaría muy poco)." });
      return;
    }
    if (same) {
      setPicks(picks.map((p) => (p.event.id === ev.id ? np : p))); // un partido = una selección del boleto
      return;
    }
    if (picks.length >= maxLegs) {
      setNotice({ tone: "warn", text: `Un boleto admite hasta ${maxLegs} partidos.` });
      return;
    }
    setPicks([...picks, np]);
  }

  const remove = (eventId: string) => setPicks((cur) => cur.filter((p) => p.event.id !== eventId));

  async function confirm() {
    if (picks.length === 0 || !stakeOk || tooHigh) return;
    const body = {
      legs: picks.map((p) => ({
        event_id: p.event.id,
        market: p.market,
        selection: p.selection,
        odds_id: p.odds_id,
        odds_x100: p.odds_x100,
        point_x100: p.point_x100,
        ...(p.market === "combo" ? { totals_id: p.totals_id } : {}),
      })),
      stake,
    };
    const sig = JSON.stringify(body);
    if (!attempt.current || attempt.current.sig !== sig) attempt.current = { key: crypto.randomUUID(), sig };
    const n = picks.length;
    const shownOdds = total;
    setBusy(true);
    setNotice(null);
    try {
      await api<{ slip: Slip; replayed: boolean }>("/api/v1/sports/slips", { method: "POST", csrf, idempotencyKey: attempt.current.key, body });
      attempt.current = null;
      setPicks([]);
      setView("abiertos"); // que vea enseguida el boleto que acaba de hacer
      setNotice({ tone: "ok", text: n > 1 ? `Parlay de ${n} partidos confirmado a momio ${odds(shownOdds)}.` : `Boleto confirmado a momio ${odds(shownOdds)}.` });
      await load();
    } catch (e) {
      if (e instanceof ApiError && (e.code === "odds_changed" || e.code === "event_closed")) {
        attempt.current = null;
        const before = picks;
        const ev = await load();
        const { dropped } = refreshPicks(ev, before);
        setNotice({
          tone: "warn",
          text: dropped ? "Un partido de tu boleto ya no admite apuestas y se quitó. Revisa y confirma de nuevo." : "Una cuota cambió. Revisa tu boleto y confirma de nuevo.",
        });
      } else {
        setNotice({ tone: "error", text: e instanceof ApiError ? e.message : "No se pudo confirmar el boleto." });
      }
    } finally {
      setBusy(false);
    }
  }

  if (!data && !loadError) {
    return (
      <div className="space-y-10">
        <Hero />
        <div className="flex items-center gap-3 text-frost-500" role="status">
          <Spinner /> Cargando partidos…
        </div>
      </div>
    );
  }

  const activeView: View = view ?? (picks.length > 0 ? "armar" : "abiertos");
  const countBy = (st: string) => slips.filter((x) => x.status === st).length + tickets.filter((x) => x.status === st).length;
  const voids = countBy("void");
  const tabs: { id: View; label: string; count: number }[] = [
    { id: "armar", label: "Armar", count: picks.length },
    { id: "abiertos", label: "En juego", count: countBy("open") },
    { id: "ganados", label: "Ganados", count: countBy("won") },
    { id: "perdidos", label: "Perdidos", count: countBy("lost") },
    ...(voids > 0 || activeView === "anulados" ? [{ id: "anulados" as const, label: "Anulados", count: voids }] : []),
  ];

  const configured = !!data?.status.configured;
  const counts = new Map<string, number>();
  for (const e of data?.events ?? []) counts.set(e.sport_key, (counts.get(e.sport_key) ?? 0) + 1);
  const picked = new Map(picks.map((p) => [p.event.id, p]));

  return (
    <div className="space-y-10">
      <Hero />

      <section aria-labelledby="ligas-t">
        <div className="mb-3 flex items-end justify-between gap-3">
          <h2 id="ligas-t" className="font-serif text-2xl font-semibold text-frost-50">
            Ligas
          </h2>
          {league !== "all" && (
            <button
              type="button"
              onClick={() => {
                setLeague("all");
                setShown(10);
              }}
              className="text-sm text-cyan-300 underline-offset-4 hover:underline"
            >
              Ver todas
            </button>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          {LEAGUES.map((l) => {
            const n = counts.get(l.key) ?? 0;
            const on = league === l.key;
            return (
              <button
                key={l.key}
                type="button"
                aria-pressed={on}
                disabled={n === 0}
                onClick={() => {
                  setLeague(on ? "all" : l.key);
                  setShown(10);
                }}
                className={cx("game-tile panel-lux flex items-center gap-4 rounded-2xl p-4 text-left disabled:cursor-default", on && "border-cyan-400/70")}
              >
                <span className="grid h-12 w-12 shrink-0 place-items-center rounded-full border border-cyan-500/40 bg-ink-900 font-serif text-lg font-semibold text-cyan-300">
                  {l.mark}
                </span>
                <span className="min-w-0">
                  <span className="block font-semibold text-frost-50">{l.title}</span>
                  <span className="block text-xs text-frost-500">
                    {l.country} · {n > 0 ? `${n} ${n === 1 ? "partido" : "partidos"}` : "sin partidos por ahora"}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <div className="grid gap-8 lg:grid-cols-[1fr_23rem]">
        <div className="min-w-0 space-y-10">
          {loadError && <Alert tone="error">{loadError}</Alert>}

          <section aria-labelledby="partidos-t">
            <SectionHead id="partidos-t" title="Próximos partidos" note={configured ? `${visible.length} disponibles` : undefined} />
            {configured && (data?.events.length ?? 0) > 0 && (
              <div className="league-filter mb-4" role="group" aria-label="Filtrar partidos por liga" data-testid="league-filter">
                {[{ key: "all", title: "Todas", n: data?.events.length ?? 0 }, ...LEAGUES.map((l) => ({ key: l.key, title: l.title, n: counts.get(l.key) ?? 0 }))].map(
                  (f) => (
                    <button
                      key={f.key}
                      type="button"
                      className="chip-filter"
                      aria-pressed={league === f.key}
                      disabled={f.n === 0}
                      onClick={() => {
                        setLeague(f.key);
                        setShown(10);
                      }}
                      data-testid={`filter-${f.key}`}
                    >
                      {f.title} <span className="chip-count">{f.n}</span>
                    </button>
                  ),
                )}
              </div>
            )}
            {visible.length === 0 ? (
              <NoEvents configured={configured} />
            ) : (
              <ul className="space-y-3" data-testid="events">
                {visible.slice(0, shown).map((ev) => {
                  const pk = picked.get(ev.id);
                  const shownLine =
                    ev.totals.find((x) => x.point_x100 === lineOf[ev.id])?.point_x100 ?? pk?.goals?.point ?? mainLine(ev);
                  const t = ev.totals.find((x) => x.point_x100 === shownLine);
                  return (
                    <li key={ev.id} className={cx("panel-lux match-card rounded-2xl p-4 sm:p-5", pk && "is-picked")} data-testid="event">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-frost-500">
                        <span className="font-semibold uppercase tracking-[0.16em] text-cyan-400">{LEAGUES.find((l) => l.key === ev.sport_key)?.title ?? ev.league}</span>
                        <time dateTime={ev.commence_time}>{kickoff(ev.commence_time)}</time>
                      </div>
                      <p className="mt-2 font-serif text-xl font-semibold text-frost-50">
                        {ev.home_team} <span className="text-frost-600">vs</span> {ev.away_team}
                      </p>
                      <p className="market-label mt-3">Resultado final</p>
                      <div className="mt-1.5 grid grid-cols-3 gap-2">
                        {SELS.map((s) => (
                          <OddsButton
                            key={s}
                            on={pk?.result === s}
                            label={`${SEL_SHORT[s]} · ${selectionLabel(s, ev)}`}
                            aria={`${selectionLabel(s, ev)} a ${odds(ev.odds[s])}`}
                            price={ev.odds[s]}
                            onClick={() => choose(ev, s)}
                            testId={`pick-${s}`}
                          />
                        ))}
                      </div>
                      {t && (
                        <>
                          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                            <p className="market-label">
                              Goles en el partido <span className="normal-case tracking-normal text-frost-600">· puedes sumarlo al ganador</span>
                            </p>
                            <div className="goal-lines" role="group" aria-label={`Línea de goles de ${ev.home_team} vs ${ev.away_team}`}>
                              {ev.totals.map((x) => (
                                <button
                                  key={x.point_x100}
                                  type="button"
                                  className="goal-line"
                                  aria-pressed={x.point_x100 === t.point_x100}
                                  onClick={() => setLineOf((cur) => ({ ...cur, [ev.id]: x.point_x100 }))}
                                  data-testid={`line-${x.point_x100}`}
                                >
                                  {goalLine(x.point_x100)}
                                  {pk?.goals?.point === x.point_x100 && <span className="goal-line-dot" aria-label="(en tu boleto)" />}
                                </button>
                              ))}
                            </div>
                          </div>
                          <div className="mt-1.5 grid grid-cols-2 gap-2">
                            {(["over", "under"] as const).map((s) => (
                              <OddsButton
                                key={s}
                                on={pk?.goals?.side === s && pk.goals.point === t.point_x100}
                                label={s === "over" ? `Más de ${goalLine(t.point_x100)}` : `Menos de ${goalLine(t.point_x100)}`}
                                aria={`${pickLabel(s, t.point_x100, ev)} a ${odds(t[s])}`}
                                price={t[s]}
                                onClick={() => choose(ev, s, t.point_x100)}
                                testId={`pick-${s}`}
                              />
                            ))}
                          </div>
                        </>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {visible.length > shown && (
              <div className="mt-4 text-center">
                <button type="button" className="chip-filter" onClick={() => setShown((n) => n + 10)} data-testid="more-events">
                  Ver más partidos ({visible.length - shown})
                </button>
              </div>
            )}
          </section>

          <div>
            <section aria-labelledby="resultados-t">
              <SectionHead id="resultados-t" title="Resultados recientes" />
              {!data || data.results.length === 0 ? (
                <EmptyCard icon="score" title="Sin resultados todavía">
                  Aquí aparecen los marcadores finales con los que se pagan los boletos.
                </EmptyCard>
              ) : (
                <ul className="divide-y divide-ink-700/70 rounded-2xl border border-ink-700/80 bg-ink-900/60">
                  {data.results.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                      <span className="text-frost-300">
                        {r.home_team}{" "}
                        <strong className="mx-1 font-display text-frost-50">
                          {r.home_score} – {r.away_score}
                        </strong>{" "}
                        {r.away_team}
                      </span>
                      <span className="text-xs text-frost-600">{r.league}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>

        <aside className="space-y-4 lg:sticky lg:top-24 lg:self-start" aria-labelledby="boleto-t">
          <div ref={slipRef} className="panel-lux scroll-mt-24 overflow-hidden rounded-2xl" data-testid="slip">
            <div className="flex items-center justify-between border-b border-cyan-500/20 bg-ink-900/60 px-5 py-4">
              <h2 id="boleto-t" className="font-serif text-2xl font-semibold text-frost-50">
                Tu boleto
              </h2>
              {wallet && (
                <span className="rounded-full border border-cyan-500/30 px-3 py-1 text-xs text-frost-300">
                  Saldo <span className="font-semibold text-cyan-300">{credits(wallet.available)}</span>
                </span>
              )}
            </div>
            <div className="slip-tabs" role="tablist" aria-label="Tu boleto y tus apuestas">
              {tabs.map((tb) => (
                <button
                  key={tb.id}
                  type="button"
                  role="tab"
                  aria-selected={activeView === tb.id}
                  className={cx("slip-tab", `slip-tab-${tb.id}`)}
                  onClick={() => setView(tb.id)}
                  data-testid={`tab-${tb.id}`}
                >
                  {tb.label}
                  {tb.count > 0 && <span className="slip-tab-count">{tb.count}</span>}
                </button>
              ))}
            </div>
            <div className="p-5" role="tabpanel">
              {activeView !== "armar" ? (
                <MyBets view={activeView} slips={slips} tickets={tickets} />
              ) : picks.length === 0 ? (
                <div className="space-y-3 text-sm text-frost-300">
                  <p>Toca una cuota para agregar un partido.</p>
                  <p className="text-frost-500">
                    Agrega varios partidos para armar un <strong className="text-frost-100">parlay</strong>: sus cuotas se multiplican y el premio crece. Para
                    ganar tienes que acertarlos todos.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <span className="slip-kind" data-testid="slip-kind">
                      {picks.length > 1 ? `Parlay · ${picks.length} partidos` : "Sencilla"}
                    </span>
                    <button
                      type="button"
                      className="text-xs text-frost-500 underline-offset-4 hover:text-frost-100 hover:underline"
                      onClick={() => setPicks([])}
                      disabled={busy}
                    >
                      Vaciar
                    </button>
                  </div>
                  <ul className="space-y-2" data-testid="slip-legs">
                    {picks.map((p) => (
                      <li key={p.event.id} className="slip-leg">
                        <div className="min-w-0">
                          <p className="truncate text-xs text-frost-500">
                            {p.event.home_team} vs {p.event.away_team}
                          </p>
                          <p className="font-semibold leading-snug text-frost-50">{pickLabel(p.selection, p.point_x100, p.event)}</p>
                          {p.market === "combo" && (
                            <p className="text-[11px] text-frost-500" data-testid="slip-combo-note">
                              Ganador + goles: tienes que acertar las dos.
                            </p>
                          )}
                        </div>
                        <span className="font-display text-lg font-bold text-cyan-300">{odds(p.odds_x100)}</span>
                        <button
                          type="button"
                          className="slip-x"
                          aria-label={`Quitar ${p.event.home_team} vs ${p.event.away_team}`}
                          onClick={() => remove(p.event.id)}
                          disabled={busy}
                        >
                          ×
                        </button>
                      </li>
                    ))}
                  </ul>
                  <p className="flex items-baseline justify-between rounded-xl bg-ink-900 px-4 py-3 text-sm">
                    <span className="text-frost-500">Momio total</span>
                    <span className={cx("font-display text-2xl font-bold", tooHigh ? "text-bad" : "text-cyan-300")} data-testid="slip-odds">
                      {odds(total)}
                    </span>
                  </p>
                  {tooHigh && rules && <p className="text-xs text-bad">El momio total no puede pasar de {odds(rules.max_total_odds_x100)}. Quita un partido.</p>}
                  <div className="space-y-1.5">
                    <label htmlFor="stake" className="block text-sm font-medium text-frost-300">
                      Importe (créditos)
                    </label>
                    <input
                      id="stake"
                      type="text"
                      inputMode="numeric"
                      autoComplete="off"
                      placeholder={rules ? `Escribe cuánto apostar (${credits(rules.min_stake)} a ${credits(rules.max_stake)})` : "Escribe cuánto apostar"}
                      value={stakeText}
                      onChange={(e) => setStakeText(e.target.value.replace(/\D/g, "").replace(/^0+/, "").slice(0, 7))}
                      className="min-h-11 w-full rounded-xl border border-ink-600 bg-ink-900 px-3.5 text-base text-frost-50 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/30"
                      data-testid="slip-stake"
                    />
                    <div className="flex gap-1.5">
                      {[50, 100, 250, 500].map((v) => (
                        <button
                          key={v}
                          type="button"
                          onClick={() => setStakeText(String(v))}
                          className="flex-1 rounded-lg bg-ink-800 py-1.5 text-xs font-semibold text-frost-300 ring-1 ring-ink-600 hover:text-frost-50"
                        >
                          {v}
                        </button>
                      ))}
                    </div>
                    {rules && stakeText !== "" && !stakeOk && (
                      <p className="text-xs text-bad">
                        Mínimo {credits(rules.min_stake)} · máximo {credits(rules.max_stake)} créditos, en números enteros.
                      </p>
                    )}
                    {!fundsOk && <p className="text-xs text-bad">No tienes saldo disponible suficiente.</p>}
                  </div>
                  <p className="flex items-baseline justify-between rounded-xl bg-ink-900 px-4 py-3 text-sm">
                    <span className="text-frost-500">Pago posible</span>
                    <span className="font-display text-xl font-bold text-frost-50" data-testid="slip-potential">
                      {stakeOk && !tooHigh ? credits(slipPotential(stake, legOdds)) : "—"}
                    </span>
                  </p>
                  <Button className="w-full" onClick={confirm} loading={busy} disabled={!stakeOk || !fundsOk || tooHigh} data-testid="slip-confirm">
                    {picks.length > 1 ? "Confirmar parlay" : "Confirmar boleto"}
                  </Button>
                </div>
              )}
              {notice && (
                <div className="mt-4">
                  <Alert tone={notice.tone}>{notice.text}</Alert>
                </div>
              )}
              {rules && (
                <p className="mt-4 text-xs text-frost-600">
                  Boletos abiertos: {openCount} de {rules.max_open_tickets} · hasta {rules.max_legs} partidos por boleto.
                </p>
              )}
            </div>
          </div>
        </aside>
      </div>

      {picks.length > 0 ? (
        <button
          type="button"
          className="slip-bar lg:hidden"
          onClick={() => {
            setView("armar");
            slipRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
          }}
          data-testid="slip-bar"
        >
          <span>
            {picks.length > 1 ? `Parlay · ${picks.length}` : "1 selección"} · momio <strong>{odds(total)}</strong>
          </span>
          <span className="slip-bar-cta">Ver boleto</span>
        </button>
      ) : (
        slips.length + tickets.length > 0 && (
          <button
            type="button"
            className="slip-bar lg:hidden"
            onClick={() => {
              if (activeView === "armar") setView("abiertos");
              slipRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
            data-testid="slip-bar"
          >
            <span>
              Mis boletos · <strong>{openCount}</strong> en juego
            </span>
            <span className="slip-bar-cta">Ver</span>
          </button>
        )
      )}
    </div>
  );
}

/** Boletos ya hechos con un estado (en juego, ganados, perdidos o anulados), con lo que apostó en cada partido. */
function MyBets({ view, slips, tickets }: { view: Exclude<View, "armar">; slips: Slip[]; tickets: Ticket[] }) {
  const st = VIEW_STATUS[view];
  const mineSlips = slips.filter((x) => x.status === st);
  const mineTickets = tickets.filter((x) => x.status === st);
  if (mineSlips.length + mineTickets.length === 0) {
    return (
      <p className="text-sm text-frost-500" data-testid="bets-empty">
        {VIEW_EMPTY[view]}
      </p>
    );
  }
  const totalPaid = [...mineSlips.map((x) => x.payout ?? 0), ...mineTickets.map((x) => x.payout ?? 0)].reduce((a, b) => a + b, 0);
  const totalStake = [...mineSlips.map((x) => x.stake), ...mineTickets.map((x) => x.stake)].reduce((a, b) => a + b, 0);
  return (
    <div className="space-y-3">
      {view === "ganados" && (
        <p className="bets-summary bets-summary-won">
          Cobraste <strong>{credits(totalPaid)}</strong> créditos en {mineSlips.length + mineTickets.length} boleto(s).
        </p>
      )}
      {view === "perdidos" && (
        <p className="bets-summary bets-summary-lost">
          Apostaste <strong>{credits(totalStake)}</strong> créditos en {mineSlips.length + mineTickets.length} boleto(s) sin premio.
        </p>
      )}
      <ul className="bets-list space-y-2" data-testid="tickets">
        {mineSlips.map((t) => (
          <SlipCard key={t.id} t={t} />
        ))}
        {mineTickets.map((t) => (
          <TicketCard key={t.id} t={t} />
        ))}
      </ul>
    </div>
  );
}

function SlipCard({ t }: { t: Slip }) {
  return (
    <li className={cx("bet-card", `bet-${t.status}`)} data-testid="my-slip">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold text-frost-50">
          {t.legs.length > 1 ? `Parlay · ${t.legs.length} partidos` : "Sencilla"}
          <span className="ml-2 font-display text-cyan-300">momio {odds(t.total_odds_x100)}</span>
        </p>
        <Badge tone={t.status === "won" ? "ok" : t.status === "open" ? "cyan" : "muted"}>{STATUS_LABEL[t.status] ?? t.status}</Badge>
      </div>
      <ul className="mt-2 space-y-1.5">
        {t.legs.map((l, i) => (
          <li key={i} className="text-xs">
            <div className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 text-frost-300">
                <span className={cx("leg-dot", `leg-${l.status}`)} aria-hidden="true" />
                {l.event.home_team} vs {l.event.away_team}
                {l.event.home_score !== null && (
                  <strong className="ml-1 font-display text-frost-50">
                    ({l.event.home_score}–{l.event.away_score})
                  </strong>
                )}
              </span>
              <span className="shrink-0 text-frost-500">{LEG_LABEL[l.status]}</span>
            </div>
            <p className="pl-3.5 text-frost-500">
              Apostaste: <span className="text-frost-100">{pickLabel(l.selection, l.point_x100, l.event)}</span> · {odds(l.odds_x100)}
            </p>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-frost-500">
        Apuesta {credits(t.stake)} ·{" "}
        {t.status === "open"
          ? `posible ${credits(t.potential_payout)}`
          : t.status === "won"
            ? `cobrado ${credits(t.payout ?? 0)}`
            : t.status === "void"
              ? "reembolsado"
              : "sin premio"}
        {" · "}
        {kickoff(t.created_at)}
      </p>
    </li>
  );
}

function TicketCard({ t }: { t: Ticket }) {
  return (
    <li className={cx("bet-card flex flex-wrap items-center justify-between gap-3", `bet-${t.status}`)}>
      <div className="min-w-0">
        <p className="text-frost-100">
          {t.event.home_team} vs {t.event.away_team}
          {t.event.home_score !== null && (
            <span className="ml-2 font-display text-frost-50">
              ({t.event.home_score} – {t.event.away_score})
            </span>
          )}
        </p>
        <p className="text-xs text-frost-500">
          Apostaste: <span className="text-frost-100">{selectionLabel(t.selection, t.event)}</span> · cuota {odds(t.odds_x100)} · {credits(t.stake)} créditos
        </p>
      </div>
      <div className="text-right">
        <Badge tone={t.status === "won" ? "ok" : t.status === "open" ? "cyan" : "muted"}>{STATUS_LABEL[t.status] ?? t.status}</Badge>
        <p className="mt-1 text-xs text-frost-500">
          {t.status === "open" ? `Posible: ${credits(t.potential_payout)}` : t.status === "won" ? `Cobrado: ${credits(t.payout ?? 0)}` : ""}
        </p>
      </div>
    </li>
  );
}

function OddsButton({ on, label, aria, price, onClick, testId }: { on: boolean; label: string; aria: string; price: number; onClick: () => void; testId: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={aria}
      onClick={onClick}
      data-testid={testId}
      className="odds-btn flex min-h-14 flex-col items-center justify-center rounded-xl bg-ink-800 px-2 ring-1 ring-ink-600 hover:ring-cyan-500/60"
    >
      <span className="max-w-full truncate text-[0.7rem] opacity-80">{label}</span>
      <span className="font-display text-lg font-bold">{odds(price)}</span>
    </button>
  );
}

const LEAGUES = [
  { key: "soccer_mexico_ligamx", title: "Liga MX", country: "México", mark: "MX" },
  { key: "soccer_epl", title: "Premier League", country: "Inglaterra", mark: "PL" },
  { key: "soccer_spain_la_liga", title: "LaLiga", country: "España", mark: "LL" },
];

function SectionHead({ id, title, note }: { id: string; title: string; note?: string }) {
  return (
    <div className="mb-4">
      <div className="flex items-end justify-between gap-3">
        <h2 id={id} className="font-serif text-2xl font-semibold text-frost-50">
          {title}
        </h2>
        {note && <span className="text-xs uppercase tracking-[0.16em] text-frost-500">{note}</span>}
      </div>
      <div className="gold-rule mt-2" aria-hidden="true" />
    </div>
  );
}

function Hero() {
  return (
    <section className="panel-lux relative overflow-hidden rounded-3xl">
      <div className="grid items-center gap-6 p-6 sm:p-8 lg:grid-cols-[1.25fr_1fr] lg:p-10">
        <div className="relative z-10">
          <p className="mb-1.5 text-[0.7rem] font-bold uppercase tracking-[0.32em] text-cyan-400">Apuestas deportivas</p>
          <h1 className="font-serif text-3xl font-semibold tracking-tight text-frost-50 sm:text-[2.8rem] sm:leading-[1.05]">Arma tu parlay</h1>
          <div className="gold-rule mt-3 max-w-xs" aria-hidden="true" />
          <p className="mt-3 max-w-xl text-sm leading-relaxed text-frost-300">
            Partidos reales de Liga MX, Premier League y LaLiga. Apuesta al ganador o a los goles, junta varios partidos en un mismo boleto y
            multiplica el momio. Solo créditos virtuales.
          </p>
          <div className="mt-5 flex flex-wrap gap-2 text-xs">
            {["1 · X · 2", "Más / menos goles", "Parlay hasta 8 partidos", "Momio fijo al confirmar"].map((t) => (
              <span key={t} className="rounded-full border border-cyan-500/25 bg-ink-900/60 px-3 py-1.5 text-frost-300">
                {t}
              </span>
            ))}
          </div>
        </div>
        <PitchArt />
      </div>
    </section>
  );
}

/** Ilustración de la cancha (SVG con atributos: la CSP no permite estilos en línea). */
function PitchArt() {
  return (
    <div className="relative mx-auto w-full max-w-md" aria-hidden="true">
      <svg viewBox="0 0 400 250" className="w-full" fill="none">
        <defs>
          <linearGradient id="pitch-g" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#157a55" stopOpacity="0.55" />
            <stop offset="1" stopColor="#0c0d0c" stopOpacity="0.2" />
          </linearGradient>
        </defs>
        <rect x="10" y="10" width="380" height="230" rx="14" fill="url(#pitch-g)" stroke="#d6b266" strokeOpacity="0.55" />
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <rect key={i} x={10 + i * 63.3} y="10" width="31.6" height="230" fill="#ffffff" fillOpacity="0.025" />
        ))}
        <g stroke="#f0d696" strokeOpacity="0.6" strokeWidth="1.5">
          <line x1="200" y1="10" x2="200" y2="240" />
          <circle cx="200" cy="125" r="34" />
          <rect x="10" y="70" width="56" height="110" />
          <rect x="10" y="98" width="20" height="54" />
          <rect x="334" y="70" width="56" height="110" />
          <rect x="370" y="98" width="20" height="54" />
          <path d="M66 103 A28 28 0 0 1 66 147" />
          <path d="M334 103 A28 28 0 0 0 334 147" />
        </g>
        <circle cx="200" cy="125" r="3" fill="#f0d696" />
        <g fontFamily="Georgia, serif" fontWeight="600" textAnchor="middle">
          <text x="105" y="134" fontSize="30" fill="#f0d696" fillOpacity="0.9">
            1
          </text>
          <text x="200" y="88" fontSize="30" fill="#fbf8f1" fillOpacity="0.85">
            X
          </text>
          <text x="295" y="134" fontSize="30" fill="#f0d696" fillOpacity="0.9">
            2
          </text>
        </g>
      </svg>
    </div>
  );
}

function NoEvents({ configured }: { configured: boolean }) {
  return (
    <div className="panel-lux rounded-2xl p-5 sm:p-6" data-testid="no-events">
      <p className="text-sm text-frost-300">
        {configured ? "No hay partidos con cuota disponible en este momento. Vuelve más tarde." : "Los partidos todavía no están disponibles. Vuelve más tarde."}
      </p>
    </div>
  );
}

function EmptyCard({ icon, title, children }: { icon: "ticket" | "score"; title: string; children: ReactNode }) {
  return (
    <div className="flex gap-4 rounded-2xl border border-ink-700/80 bg-ink-900/60 p-5">
      <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-cyan-500/30 bg-ink-850 text-cyan-300" aria-hidden="true">
        {icon === "ticket" ? (
          <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6">
            <path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4z" />
            <path d="M14 5v12" strokeDasharray="2 2" />
          </svg>
        ) : (
          <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6">
            <rect x="3" y="5" width="18" height="14" rx="2" />
            <path d="M12 5v14M7 10v4M17 10v4" />
          </svg>
        )}
      </span>
      <div>
        <p className="font-semibold text-frost-50">{title}</p>
        <p className="mt-1 text-sm leading-relaxed text-frost-500">{children}</p>
      </div>
    </div>
  );
}
