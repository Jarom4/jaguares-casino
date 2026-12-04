"use client";

import { useCallback, useEffect, useState } from "react";
import { AdminPanel } from "@/components/forms/AdminPanel";
import { useMe } from "@/components/SessionContext";
import { Alert, Badge, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { ProviderStatus } from "@/lib/sports";
import { GamesAdmin } from "./GamesAdmin";
import { ReportsAdmin } from "./ReportsAdmin";
import { Panel, Stat, Table, gameName, when } from "./shared";
import { SportsAdmin } from "./SportsAdmin";
import { UserDetail } from "./UserDetail";

type Monitor = {
  server_time: string;
  database: { ok: boolean; revision: string | null };
  redis: { ok: boolean };
  open_rounds: { game_id: string; n: number; old: number }[];
  counts: { sessions: number; pending_adjustments: number; rounds_1h: number; failed_logins_1h: number; admins: number };
  sports: ProviderStatus;
  admin_events: { action: string; actor_id: string; entity_type: string; entity_id: string; created_at: string }[];
};

const ACTIONS: Record<string, string> = {
  "admin.user_suspended": "Cuenta suspendida",
  "admin.user_reactivated": "Cuenta reactivada",
  "admin.game_paused": "Juego pausado",
  "admin.game_enabled": "Juego reactivado",
  "admin.sports_event_voided": "Partido anulado",
  "admin.sports_league_paused": "Liga pausada",
  "admin.sports_league_enabled": "Liga activada",
  "admin.sports_sync_requested": "Sincronización solicitada",
};

function MonitorView() {
  const [m, setM] = useState<Monitor | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setM(await api<Monitor>("/api/v1/admin/monitor"));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el monitoreo.");
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(t);
  }, [load]);

  if (error) return <Alert tone="error">{error}</Alert>;
  if (!m)
    return (
      <p className="flex items-center gap-2 text-sm text-frost-500" role="status">
        <Spinner /> Cargando…
      </p>
    );
  const stuck = m.open_rounds.reduce((s, r) => s + r.old, 0);
  return (
    <div className="space-y-6" data-testid="monitor">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Base de datos" value={m.database.ok ? "En línea" : "Caída"} tone={m.database.ok ? "ok" : "bad"} hint={m.database.revision ?? ""} />
        <Stat label="Redis" value={m.redis.ok ? "En línea" : "Caído"} tone={m.redis.ok ? "ok" : "bad"} />
        <Stat label="Sesiones activas" value={m.counts.sessions} />
        <Stat label="Rondas (1 h)" value={m.counts.rounds_1h} />
        <Stat label="Accesos fallidos (1 h)" value={m.counts.failed_logins_1h} tone={m.counts.failed_logins_1h > 10 ? "warn" : undefined} />
        <Stat label="Ajustes pendientes" value={m.counts.pending_adjustments} tone={m.counts.pending_adjustments > 0 ? "warn" : undefined} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Rondas abiertas">
          {m.open_rounds.length === 0 ? (
            <p className="text-sm text-frost-500">No hay rondas abiertas.</p>
          ) : (
            <Table head={["Juego", "Abiertas", "Más de 15 min"]}>
              {m.open_rounds.map((r) => (
                <tr key={r.game_id}>
                  <td className="py-2 pr-3 text-frost-100">{gameName(r.game_id)}</td>
                  <td className="py-2 pr-3">{r.n}</td>
                  <td className="py-2 pr-3">{r.old}</td>
                </tr>
              ))}
            </Table>
          )}
          {stuck > 0 && (
            <p className="mt-3 text-xs text-frost-500">
              Los boletos deportivos permanecen abiertos hasta el resultado del partido; es normal que superen 15 minutos.
            </p>
          )}
        </Panel>
        <Panel title="Acciones administrativas recientes">
          <ul className="max-h-80 space-y-1.5 overflow-y-auto text-sm">
            {m.admin_events.map((e, i) => (
              <li key={i} className="flex justify-between gap-3 rounded-lg bg-ink-900/70 px-3 py-2">
                <span className="text-frost-300">
                  {ACTIONS[e.action] ?? e.action}
                  <span className="ml-2 text-xs text-frost-600">{e.entity_id}</span>
                </span>
                <span className="whitespace-nowrap text-xs text-frost-600">{when(e.created_at)}</span>
              </li>
            ))}
            {m.admin_events.length === 0 && <li className="text-frost-500">Sin acciones registradas.</li>}
          </ul>
        </Panel>
      </div>
      <p className="text-xs text-frost-600">
        Proveedor deportivo: {m.sports.provider} · {m.sports.configured ? `datos al ${when(m.sports.last_update)}` : "sin configurar"} · hora del
        servidor {when(m.server_time)}
      </p>
    </div>
  );
}

type Tab = "resumen" | "usuarios" | "juegos" | "reportes" | "deportes";

export function AdminConsole() {
  const me = useMe();
  const perms = new Set(me?.permissions ?? []);
  const [tab, setTab] = useState<Tab>("usuarios");
  const [detail, setDetail] = useState<string | null>(null);

  const tabs: { id: Tab; label: string; show: boolean }[] = [
    { id: "usuarios", label: "Usuarios", show: perms.has("admin.users.read") },
    { id: "resumen", label: "Monitoreo", show: perms.has("admin.reports.read") },
    { id: "juegos", label: "Juegos", show: perms.has("admin.reports.read") },
    { id: "reportes", label: "Reportes", show: perms.has("admin.reports.read") },
    { id: "deportes", label: "Deportes", show: perms.has("admin.sports.manage") },
  ];

  return (
    <div className="space-y-6">
      <div role="tablist" aria-label="Secciones de administración" className="flex flex-wrap gap-2 rounded-2xl border border-ink-700/80 bg-ink-900/60 p-1.5">
        {tabs
          .filter((t) => t.show)
          .map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-selected={tab === t.id}
              aria-controls={`panel-${t.id}`}
              onClick={() => setTab(t.id)}
              className="tab-btn rounded-xl px-4 py-2 text-sm font-semibold text-frost-300 hover:text-frost-50"
            >
              {t.label}
            </button>
          ))}
        <span className="ml-auto hidden items-center pr-2 sm:flex">
          <Badge tone="cyan">{me?.alias ?? "admin"}</Badge>
        </span>
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-6">
        {tab === "usuarios" && (
          <>
            {detail && <UserDetail userId={detail} onClose={() => setDetail(null)} canSuspend={perms.has("admin.users.suspend")} />}
            <AdminPanel onOpen={(id) => setDetail(id)} />
          </>
        )}
        {tab === "resumen" && <MonitorView />}
        {tab === "juegos" && <GamesAdmin canManage={perms.has("admin.games.manage")} />}
        {tab === "reportes" && <ReportsAdmin />}
        {tab === "deportes" && <SportsAdmin />}
      </div>
    </div>
  );
}
