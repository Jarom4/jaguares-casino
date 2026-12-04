"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert, Badge, Button, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import { Panel, Stat, Table, gameName, when } from "./shared";
import { useSensitive } from "./useSensitive";

type Detail = {
  id: string;
  email: string;
  alias: string | null;
  status: string;
  roles: string[];
  email_verified: boolean;
  mfa_enrolled: boolean;
  created_at: string;
  last_login_at: string | null;
  failed_login_count: number;
  active_sessions: number;
  wallet: { available: number; reserved: number; surplus: number; net_worth: number; open_reservations: number } | null;
  games: { game_id: string; rounds: number; wagered: number; paid: number; last_at: string }[];
  recent_rounds: { id: string; game_id: string; state: string; bet: number; wagered: number; payout: number | null; created_at: string }[];
  events: { action: string; actor_type: string; created_at: string; ip: string | null }[];
};

export function UserDetail({ userId, onClose, canSuspend }: { userId: string; onClose: () => void; canSuspend: boolean }) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const { run, busy, ui, csrf } = useSensitive();

  const load = useCallback(async () => {
    try {
      setD(await api<Detail>(`/api/v1/admin/users/${userId}`));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar la ficha.");
    }
  }, [userId]);

  useEffect(() => {
    void load();
  }, [load]);

  function toggle() {
    if (!d) return;
    const op = d.status === "active" ? "suspend" : "reactivate";
    void run(
      async () => {
        await api(`/api/v1/admin/users/${d.id}/${op}`, { method: "POST", csrf, body: { reason: reason.trim() } });
        setReason("");
        await load();
      },
      op === "suspend" ? "Cuenta suspendida y sesiones cerradas." : "Cuenta reactivada.",
    );
  }

  const isAdmin = d?.roles.includes("admin");
  const net = d ? d.games.reduce((s, g) => s + g.paid - g.wagered, 0) : 0;

  return (
    <Panel
      title={d ? `Ficha: ${d.alias ?? d.email}` : "Ficha de usuario"}
      action={
        <Button variant="ghost" className="min-h-9 px-4 text-xs" onClick={onClose}>
          Cerrar ficha
        </Button>
      }
    >
      <div className="space-y-5" data-testid="user-detail">
        {error && <Alert tone="error">{error}</Alert>}
        {!d && !error && (
          <p className="flex items-center gap-2 text-sm text-frost-500" role="status">
            <Spinner /> Cargando…
          </p>
        )}
        {d && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-sm text-frost-300">
              <span>{d.email}</span>
              <Badge tone={d.status === "active" ? "ok" : "muted"}>{d.status === "active" ? "activa" : d.status === "suspended" ? "suspendida" : d.status}</Badge>
              {d.roles.map((r) => (
                <Badge key={r} tone="cyan">
                  {r}
                </Badge>
              ))}
              {d.mfa_enrolled && <Badge tone="copper">2FA</Badge>}
              {!d.email_verified && <Badge tone="muted">correo sin verificar</Badge>}
            </div>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="Disponible" value={d.wallet ? credits(d.wallet.available) : "—"} hint={d.wallet ? `Reservado ${credits(d.wallet.reserved)}` : "Sin billetera"} />
              <Stat label="Resultado neto" value={credits(net)} tone={net > 0 ? "warn" : undefined} hint="Pagado menos apostado" />
              <Stat label="Sesiones activas" value={d.active_sessions} />
              <Stat label="Intentos fallidos" value={d.failed_login_count} tone={d.failed_login_count > 0 ? "warn" : undefined} hint={`Último acceso ${when(d.last_login_at)}`} />
            </div>

            {canSuspend && !isAdmin && (d.status === "active" || d.status === "suspended") && (
              <div className="rounded-2xl border border-ink-700/80 bg-ink-900/60 p-4">
                <label htmlFor="susp-reason" className="block text-sm font-medium text-frost-300">
                  {d.status === "active" ? "Motivo de la suspensión" : "Motivo de la reactivación"}
                </label>
                <div className="mt-2 flex flex-wrap gap-2">
                  <input
                    id="susp-reason"
                    value={reason}
                    maxLength={300}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Queda registrado en la auditoría"
                    className="min-h-10 min-w-56 flex-1 rounded-xl border border-ink-600 bg-ink-900 px-3 text-sm text-frost-50"
                  />
                  <Button variant={d.status === "active" ? "danger" : "copper"} loading={busy} disabled={reason.trim().length < 3} onClick={toggle}>
                    {d.status === "active" ? "Suspender cuenta" : "Reactivar cuenta"}
                  </Button>
                </div>
                <p className="mt-2 text-xs text-frost-600">
                  Suspender cierra todas sus sesiones y le impide entrar. Pide tu segundo factor reciente.
                </p>
              </div>
            )}
            {isAdmin && <p className="text-xs text-frost-500">Las cuentas de administración no se suspenden desde el panel.</p>}
            {ui}

            <div className="grid gap-5 lg:grid-cols-2">
              <div>
                <h3 className="mb-2 text-sm font-semibold text-frost-300">Por juego</h3>
                <Table head={["Juego", "Rondas", "Apostado", "Pagado"]}>
                  {d.games.map((g) => (
                    <tr key={g.game_id}>
                      <td className="py-2 pr-3 text-frost-100">{gameName(g.game_id)}</td>
                      <td className="py-2 pr-3">{g.rounds}</td>
                      <td className="py-2 pr-3">{credits(g.wagered)}</td>
                      <td className="py-2 pr-3">{credits(g.paid)}</td>
                    </tr>
                  ))}
                </Table>
                {d.games.length === 0 && <p className="mt-2 text-xs text-frost-600">Sin rondas liquidadas.</p>}
              </div>
              <div>
                <h3 className="mb-2 text-sm font-semibold text-frost-300">Eventos de su cuenta</h3>
                <ul className="max-h-72 space-y-1.5 overflow-y-auto text-xs">
                  {d.events.map((e, i) => (
                    <li key={i} className="flex justify-between gap-3 rounded-lg bg-ink-900/70 px-3 py-2">
                      <span className="font-mono text-frost-300">{e.action}</span>
                      <span className="whitespace-nowrap text-frost-600">{when(e.created_at)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div>
              <h3 className="mb-2 text-sm font-semibold text-frost-300">Últimas rondas</h3>
              <Table head={["Fecha", "Juego", "Estado", "Apuesta", "Pago"]}>
                {d.recent_rounds.map((r) => (
                  <tr key={r.id}>
                    <td className="py-2 pr-3 text-frost-500">{when(r.created_at)}</td>
                    <td className="py-2 pr-3 text-frost-100">{gameName(r.game_id)}</td>
                    <td className="py-2 pr-3 text-xs">{r.state}</td>
                    <td className="py-2 pr-3">{credits(r.wagered)}</td>
                    <td className="py-2 pr-3">{r.payout === null ? "—" : credits(r.payout)}</td>
                  </tr>
                ))}
              </Table>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
