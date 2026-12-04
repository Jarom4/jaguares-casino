"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Adjustments } from "@/components/forms/Adjustments";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Field, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { AdminUser, AuditVerify } from "@/lib/types";

const fmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "short" });

export function AdminPanel({ onOpen }: { onOpen?: (userId: string) => void } = {}) {
  const csrf = useCsrf();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditVerify | null>(null);
  const [auditBusy, setAuditBusy] = useState(false);
  const [stepUpFor, setStepUpFor] = useState<AdminUser | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [adjustFor, setAdjustFor] = useState<AdminUser | null>(null);
  const [search, setSearch] = useState("");
  const [applied, setApplied] = useState({ q: "", run: 0 }); // cada búsqueda recarga, aunque repita el texto

  const load = useCallback(async (next: string | null) => {
    setLoading(true);
    try {
      const q = `${next ? `&cursor=${encodeURIComponent(next)}` : ""}${applied.q.length >= 2 ? `&q=${encodeURIComponent(applied.q)}` : ""}`;
      const r = await api<{ users: AdminUser[]; next_cursor: string | null }>(`/api/v1/admin/users?limit=15${q}`);
      setUsers((prev) => (next ? [...prev, ...r.users] : r.users));
      setCursor(r.next_cursor);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar la lista.");
    } finally {
      setLoading(false);
    }
  }, [applied]);

  useEffect(() => {
    void load(null);
  }, [load]);

  async function revoke(user: AdminUser) {
    setNotice(null);
    setError(null);
    try {
      const r = await api<{ message: string }>(`/api/v1/admin/users/${user.id}/sessions/revoke`, { method: "POST", csrf });
      setNotice(`${user.alias ?? user.email}: ${r.message}`);
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_step_up_required") {
        setStepUpFor(user);
        return;
      }
      setError(err instanceof ApiError ? err.message : "No se pudo completar la acción.");
    }
  }

  async function confirmStepUp(e: FormEvent) {
    e.preventDefault();
    if (!stepUpFor) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/me/mfa/step-up", { method: "POST", body: { code }, csrf });
      const target = stepUpFor;
      setStepUpFor(null);
      setCode("");
      await revoke(target);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo confirmar el código.");
    } finally {
      setBusy(false);
    }
  }

  async function verifyAudit() {
    setAuditBusy(true);
    try {
      setAudit(await api<AuditVerify>("/api/v1/admin/audit/verify"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo verificar la auditoría.");
    } finally {
      setAuditBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}

      {stepUpFor && (
        <Card className="border-copper-500/40">
          <form onSubmit={confirmStepUp} className="space-y-3">
            <h2 className="font-serif text-xl font-semibold text-frost-50">Confirma tu segundo factor</h2>
            <p className="text-sm text-frost-500">
              Para revocar las sesiones de <strong className="text-frost-300">{stepUpFor.alias ?? stepUpFor.email}</strong> necesitamos un código reciente.
            </p>
            <Field id="stepup" label="Código" inputMode="text" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} className="font-mono tracking-widest" />
            <div className="flex gap-3">
              <Button type="submit" loading={busy} disabled={code.trim().length < 6}>
                Confirmar
              </Button>
              <Button type="button" variant="ghost" onClick={() => { setStepUpFor(null); setCode(""); }}>
                Cancelar
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Adjustments target={adjustFor} onClose={() => setAdjustFor(null)} />

      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-serif text-xl font-semibold text-frost-50">Usuarios</h2>
          <span className="text-xs text-frost-500">{users.length} cargados</span>
        </div>
        <form
          className="mb-4 flex flex-wrap gap-2"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            setUsers([]);
            setApplied((prev) => ({ q: search.trim(), run: prev.run + 1 }));
          }}
        >
          <input
            type="search"
            aria-label="Buscar usuario por correo o alias"
            placeholder="Buscar por correo o alias (mínimo 2 letras)"
            data-testid="user-search"
            value={search}
            maxLength={80}
            onChange={(e) => setSearch(e.target.value)}
            className="min-h-10 min-w-56 flex-1 rounded-xl border border-ink-600 bg-ink-900 px-3 text-sm text-frost-50"
          />
          <Button type="submit" variant="ghost" className="min-h-10 px-4 text-sm">
            Buscar
          </Button>
        </form>
        <div className="-mx-2 overflow-x-auto px-2">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="text-xs uppercase tracking-wider text-frost-500">
              <tr>
                <th className="pb-2 pr-3 font-medium">Alias</th>
                <th className="pb-2 pr-3 font-medium">Correo</th>
                <th className="pb-2 pr-3 font-medium">Estado</th>
                <th className="pb-2 pr-3 font-medium">Roles</th>
                <th className="pb-2 pr-3 font-medium">Último acceso</th>
                <th className="pb-2 font-medium">
                  <span className="sr-only">Acciones</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-700/60">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="py-2.5 pr-3 text-frost-100">{u.alias ?? "—"}</td>
                  <td className="py-2.5 pr-3 text-frost-300">{u.email}</td>
                  <td className="py-2.5 pr-3">
                    <Badge tone={u.status === "active" ? "ok" : "muted"}>{u.status}</Badge>
                    {u.mfa_enrolled && <span className="ml-1.5"><Badge tone="cyan">2FA</Badge></span>}
                  </td>
                  <td className="py-2.5 pr-3 text-frost-300">{u.roles.join(", ")}</td>
                  <td className="py-2.5 pr-3 text-frost-500">{u.last_login_at ? fmt.format(new Date(u.last_login_at)) : "—"}</td>
                  <td className="whitespace-nowrap py-2.5 text-right">
                    {onOpen && (
                      <Button variant="ghost" className="mr-2 min-h-9 px-3 text-xs" onClick={() => onOpen(u.id)} aria-label={`Ver ficha de ${u.alias ?? u.email}`}>
                        Ficha
                      </Button>
                    )}
                    {!u.roles.includes("admin") && (
                      <Button variant="ghost" className="mr-2 min-h-9 px-3 text-xs" onClick={() => setAdjustFor(u)} aria-label={`Ajustar créditos de ${u.alias ?? u.email}`}>
                        Ajustar
                      </Button>
                    )}
                    <Button variant="danger" className="min-h-9 px-3 text-xs" onClick={() => revoke(u)} aria-label={`Revocar sesiones de ${u.alias ?? u.email}`}>
                      Revocar sesiones
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {loading && (
          <p className="mt-4 flex items-center gap-2 text-sm text-frost-500" role="status">
            <Spinner /> Cargando…
          </p>
        )}
        {cursor && !loading && (
          <Button variant="ghost" className="mt-4" onClick={() => load(cursor)}>
            Cargar más
          </Button>
        )}
      </Card>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-serif text-xl font-semibold text-frost-50">Integridad de la auditoría</h2>
            <p className="mt-1 text-sm text-frost-500">Recalcula las cadenas de hashes de cada flujo y los puntos de control.</p>
          </div>
          <Button variant="copper" loading={auditBusy} onClick={verifyAudit}>
            Verificar ahora
          </Button>
        </div>
        {audit && (
          <div className="mt-4 space-y-3">
            <Alert tone={audit.ok ? "ok" : "error"} title={audit.ok ? "Cadenas íntegras" : "Se detectó una alteración"}>
              {audit.streams.length} flujo(s) verificado(s). Puntos de control: {audit.checkpoints_ok ? "correctos" : audit.checkpoints_reason}.
            </Alert>
            {!audit.ok && (
              <ul className="text-sm text-bad">
                {audit.streams
                  .filter((s) => !s.ok)
                  .map((s) => (
                    <li key={s.stream_id}>
                      {s.stream_id}: {s.reason} (evento {s.first_bad_seq})
                    </li>
                  ))}
              </ul>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
