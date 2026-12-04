"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import { Panel, Stat, Table, gameName } from "./shared";

type Row = { game_id: string; rounds: number; wagered: number; paid: number; players?: number };
type Report = {
  days: number;
  daily: (Row & { day: string })[];
  by_game: Row[];
  users: { total: number; new: number; suspended: number; active: number; players: number };
  top_players: { alias: string | null; rounds: number; wagered: number; net: number }[];
};

const RANGES = [7, 30, 90] as const;

/** Barras diarias de lo apostado (oro) y lo pagado (esmeralda). SVG con atributos: nada de estilos en línea (CSP). */
function DailyChart({ daily }: { daily: Report["daily"] }) {
  const days = useMemo(() => {
    const m = new Map<string, { wagered: number; paid: number }>();
    for (const r of daily) {
      const cur = m.get(r.day) ?? { wagered: 0, paid: 0 };
      cur.wagered += r.wagered;
      cur.paid += r.paid;
      m.set(r.day, cur);
    }
    return [...m.entries()];
  }, [daily]);
  if (days.length === 0) return <p className="text-sm text-frost-500">Sin rondas liquidadas en el periodo.</p>;
  const max = Math.max(...days.map(([, v]) => Math.max(v.wagered, v.paid)), 1);
  const W = 720;
  const H = 180;
  const slot = W / days.length;
  const bw = Math.max(2, Math.min(14, slot / 2 - 2));
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H + 20}`} className="h-auto w-full" role="img" aria-label="Apostado y pagado por día">
        <line x1="0" y1={H} x2={W} y2={H} stroke="#30332c" />
        {days.map(([day, v], i) => {
          const x = i * slot + slot / 2;
          const hw = (v.wagered / max) * (H - 8);
          const hp = (v.paid / max) * (H - 8);
          return (
            <g key={day}>
              <title>{`${day}: apostado ${credits(v.wagered)}, pagado ${credits(v.paid)}`}</title>
              <rect x={x - bw - 1} y={H - hw} width={bw} height={hw} rx="2" fill="#d6b266" />
              <rect x={x + 1} y={H - hp} width={bw} height={hp} rx="2" fill="#1f9d6e" />
              {(days.length <= 10 || i % Math.ceil(days.length / 10) === 0) && (
                <text x={x} y={H + 15} textAnchor="middle" fontSize="10" fill="#968f80">
                  {day.slice(5)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <figcaption className="mt-2 flex gap-4 text-xs text-frost-500">
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm bg-cyan-400" /> Apostado
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm bg-copper-500" /> Pagado
        </span>
      </figcaption>
    </figure>
  );
}

export function ReportsAdmin() {
  const [days, setDays] = useState<number>(30);
  const [r, setR] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setR(null);
    api<Report>(`/api/v1/admin/reports?days=${days}`)
      .then((x) => {
        if (!live) return;
        setR(x);
        setError(null);
      })
      .catch((err) => {
        if (live) setError(err instanceof ApiError ? err.message : "No se pudo cargar el reporte.");
      });
    return () => {
      live = false;
    };
  }, [days]);

  const tot = r?.by_game.reduce((a, g) => ({ w: a.w + g.wagered, p: a.p + g.paid, n: a.n + g.rounds }), { w: 0, p: 0, n: 0 });

  return (
    <Panel
      title="Reportes"
      action={
        <div role="tablist" aria-label="Periodo" className="flex gap-1.5">
          {RANGES.map((d) => (
            <button
              key={d}
              type="button"
              role="tab"
              aria-selected={days === d}
              onClick={() => setDays(d)}
              className={cx("tab-btn rounded-full border border-cyan-500/30 px-3 py-1 text-xs font-semibold text-frost-300")}
            >
              {d} días
            </button>
          ))}
        </div>
      }
    >
      {error && <Alert tone="error">{error}</Alert>}
      {!r && !error && (
        <p className="flex items-center gap-2 text-sm text-frost-500" role="status">
          <Spinner /> Cargando…
        </p>
      )}
      {r && tot && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Apostado" value={credits(tot.w)} hint={`${tot.n} rondas`} />
            <Stat label="Pagado" value={credits(tot.p)} />
            <Stat label="Resultado de la casa" value={credits(tot.w - tot.p)} tone={tot.w - tot.p < 0 ? "bad" : "ok"} hint="Créditos virtuales" />
            <Stat label="Jugadores" value={r.users.players} hint={`${r.users.total} cuentas · ${r.users.new} nuevas · ${r.users.suspended} suspendidas`} />
          </div>
          <DailyChart daily={r.daily} />
          <div className="grid gap-6 lg:grid-cols-2">
            <div>
              <h3 className="mb-2 text-sm font-semibold text-frost-300">Por juego</h3>
              <Table head={["Juego", "Rondas", "Jugadores", "Apostado", "Retorno"]}>
                {r.by_game.map((g) => (
                  <tr key={g.game_id}>
                    <td className="py-2 pr-3 text-frost-100">{gameName(g.game_id)}</td>
                    <td className="py-2 pr-3">{g.rounds}</td>
                    <td className="py-2 pr-3">{g.players ?? "—"}</td>
                    <td className="py-2 pr-3">{credits(g.wagered)}</td>
                    <td className="py-2 pr-3">{g.wagered > 0 ? `${((g.paid / g.wagered) * 100).toFixed(1)} %` : "—"}</td>
                  </tr>
                ))}
              </Table>
            </div>
            <div>
              <h3 className="mb-2 text-sm font-semibold text-frost-300">Jugadores con más volumen</h3>
              <Table head={["Alias", "Rondas", "Apostado", "Neto del jugador"]}>
                {r.top_players.map((p, i) => (
                  <tr key={`${p.alias}-${i}`}>
                    <td className="py-2 pr-3 text-frost-100">{p.alias ?? "—"}</td>
                    <td className="py-2 pr-3">{p.rounds}</td>
                    <td className="py-2 pr-3">{credits(p.wagered)}</td>
                    <td className={cx("py-2 pr-3", p.net > 0 ? "text-warn" : "text-frost-300")}>{credits(p.net)}</td>
                  </tr>
                ))}
              </Table>
            </div>
          </div>
        </div>
      )}
    </Panel>
  );
}
