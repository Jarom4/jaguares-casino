"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert, Badge, Button, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import type { ProviderStatus } from "@/lib/sports";
import { Panel, Stat, Table, when } from "./shared";
import { useSensitive } from "./useSensitive";

type Overview = {
  status: ProviderStatus;
  credits_remaining: number | null;
  pending_requests: number;
  totals: { open_n: number; open_stake: number; settled_n: number; settled_stake: number; settled_paid: number; void_n: number };
  leagues: { sport_key: string; title: string; enabled: boolean; upcoming: number }[];
  exposure: {
    id: string;
    title: string;
    home_team: string;
    away_team: string;
    commence_time: string;
    status: string;
    voided: boolean;
    tickets: number;
    staked: number;
    pay_home: number;
    pay_draw: number;
    pay_away: number;
  }[];
  log: {
    at: string;
    kind: string;
    sport_key: string | null;
    ok: boolean;
    http_status: number | null;
    credits_last: number | null;
    credits_remaining: number | null;
    items: number | null;
    detail: string;
  }[];
};

export function SportsAdmin() {
  const [o, setO] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [voidFor, setVoidFor] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const { run, busy, ui, csrf } = useSensitive();

  const load = useCallback(async () => {
    try {
      setO(await api<Overview>("/api/v1/admin/sports"));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el módulo deportivo.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const league = (key: string, enabled: boolean) =>
    run(async () => {
      await api(`/api/v1/admin/sports/leagues/${key}`, { method: "POST", csrf, body: { enabled } });
      await load();
    }, enabled ? "Liga activada." : "Liga pausada: sus partidos dejan de ofrecerse.");

  const sync = (kind: "events" | "odds" | "scores") =>
    run(async () => {
      await api("/api/v1/admin/sports/sync", { method: "POST", csrf, body: { kind } });
      await load();
    }, "Solicitud enviada al sincronizador. Consume créditos del plan del proveedor.");

  const doVoid = (id: string) =>
    run(async () => {
      await api(`/api/v1/admin/sports/events/${id}/void`, { method: "POST", csrf, body: { reason: reason.trim() } });
      setVoidFor(null);
      setReason("");
      await load();
    },"Partido anulado; los boletos abiertos se reembolsan.");

  if (error) return <Alert tone="error">{error}</Alert>;
  if (!o)
    return (
      <p className="flex items-center gap-2 text-sm text-frost-500" role="status">
        <Spinner /> Cargando…
      </p>
    );

  const t = o.totals;
  return (
    <div className="space-y-6">
      {ui}
      {!o.status.configured && (
        <Alert tone="warn" title="Proveedor sin configurar">
          No hay clave de {o.status.provider}. El módulo no muestra partidos hasta que el responsable registre una cuenta del proveedor y
          guarde la clave en el archivo de secretos local. Último mensaje: {o.status.last_message ?? "ninguno"}.
        </Alert>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Boletos abiertos" value={t.open_n} hint={`${credits(t.open_stake)} créditos en juego`} />
        <Stat label="Liquidados" value={t.settled_n} hint={`Apostado ${credits(t.settled_stake)} · pagado ${credits(t.settled_paid)}`} />
        <Stat label="Anulados" value={t.void_n} />
        <Stat
          label="Créditos del proveedor"
          value={o.credits_remaining ?? "—"}
          tone={o.credits_remaining !== null && o.credits_remaining < 50 ? "warn" : undefined}
          hint={`Última actualización ${when(o.status.last_update)}`}
        />
      </div>

      <Panel
        title="Ligas"
        action={
          <div className="flex flex-wrap gap-2">
            {(["events", "odds", "scores"] as const).map((k) => (
              <Button key={k} variant="ghost" className="min-h-9 px-3 text-xs" loading={busy} onClick={() => void sync(k)}>
                Sincronizar {k === "events" ? "partidos" : k === "odds" ? "cuotas" : "resultados"}
              </Button>
            ))}
          </div>
        }
      >
        {o.pending_requests > 0 && <p className="mb-3 text-xs text-warn">{o.pending_requests} solicitud(es) pendiente(s) en el sincronizador.</p>}
        <ul className="grid gap-3 sm:grid-cols-3">
          {o.leagues.map((l) => (
            <li key={l.sport_key} className="flex items-center justify-between gap-3 rounded-xl border border-ink-700/80 bg-ink-900/60 p-3">
              <div>
                <p className="text-sm text-frost-100">{l.title}</p>
                <p className="text-xs text-frost-600">{l.upcoming} próximos</p>
              </div>
              <Button
                variant={l.enabled ? "ghost" : "copper"}
                className="min-h-9 px-3 text-xs"
                onClick={() => void league(l.sport_key, !l.enabled)}
                aria-label={`${l.enabled ? "Pausar" : "Activar"} ${l.title}`}
              >
                {l.enabled ? "Pausar" : "Activar"}
              </Button>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Exposición por partido">
        {o.exposure.length === 0 ? (
          <p className="text-sm text-frost-500">No hay boletos abiertos.</p>
        ) : (
          <Table head={["Partido", "Inicio", "Boletos", "En juego", "Pago 1", "Pago X", "Pago 2", ""]}>
            {o.exposure.map((e) => (
              <tr key={e.id}>
                <td className="py-2 pr-3 text-frost-100">
                  {e.home_team} vs {e.away_team}
                  <span className="block text-[0.7rem] text-frost-600">{e.title}</span>
                </td>
                <td className="py-2 pr-3 text-frost-500">{when(e.commence_time)}</td>
                <td className="py-2 pr-3">{e.tickets}</td>
                <td className="py-2 pr-3">{credits(e.staked)}</td>
                <td className="py-2 pr-3">{credits(e.pay_home)}</td>
                <td className="py-2 pr-3">{credits(e.pay_draw)}</td>
                <td className="py-2 pr-3">{credits(e.pay_away)}</td>
                <td className="py-2 text-right">
                  {e.voided ? (
                    <Badge tone="muted">anulado</Badge>
                  ) : e.status === "completed" ? (
                    <Badge tone="ok">con resultado</Badge>
                  ) : (
                    <Button variant="danger" className="min-h-9 px-3 text-xs" onClick={() => setVoidFor(e.id)}>
                      Anular
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
        {voidFor && (
          <div className="mt-4 rounded-2xl border border-bad/40 bg-bad/5 p-4">
            <label htmlFor="void-reason" className="block text-sm font-medium text-frost-300">
              Motivo de la anulación (por ejemplo, partido suspendido o aplazado)
            </label>
            <div className="mt-2 flex flex-wrap gap-2">
              <input
                id="void-reason"
                value={reason}
                maxLength={300}
                onChange={(e) => setReason(e.target.value)}
                className="min-h-10 min-w-56 flex-1 rounded-xl border border-ink-600 bg-ink-900 px-3 text-sm text-frost-50"
              />
              <Button variant="danger" loading={busy} disabled={reason.trim().length < 3} onClick={() => void doVoid(voidFor)}>
                Anular y reembolsar
              </Button>
              <Button variant="ghost" onClick={() => setVoidFor(null)}>
                Cancelar
              </Button>
            </div>
            <p className="mt-2 text-xs text-frost-600">Es irreversible y pide tu segundo factor reciente. Un partido con resultado no se anula.</p>
          </div>
        )}
      </Panel>

      <Panel title="Registro del proveedor">
        <Table head={["Fecha", "Tipo", "Liga", "Estado", "Elementos", "Créditos", "Detalle"]}>
          {o.log.map((l, i) => (
            <tr key={i}>
              <td className="whitespace-nowrap py-2 pr-3 text-frost-500">{when(l.at)}</td>
              <td className="py-2 pr-3">{l.kind}</td>
              <td className="py-2 pr-3 text-xs text-frost-500">{l.sport_key ?? "—"}</td>
              <td className={cx("py-2 pr-3 text-xs", l.ok ? "text-ok" : "text-bad")}>{l.ok ? "ok" : `error ${l.http_status ?? ""}`}</td>
              <td className="py-2 pr-3">{l.items ?? "—"}</td>
              <td className="py-2 pr-3">{l.credits_remaining ?? "—"}</td>
              <td className="max-w-xs truncate py-2 pr-3 text-xs text-frost-500" title={l.detail}>
                {l.detail}
              </td>
            </tr>
          ))}
        </Table>
        {o.log.length === 0 && <p className="mt-2 text-xs text-frost-600">Sin actividad registrada.</p>}
      </Panel>
    </div>
  );
}
