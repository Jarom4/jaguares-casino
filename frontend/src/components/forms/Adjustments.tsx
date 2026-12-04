"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Field, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits, signed, typeLabel } from "@/lib/money";
import type { AdminUser } from "@/lib/types";

/**
 * Doble aprobación de ajustes. Desde aquí se solicita, se rechaza y se cancela. APROBAR no es posible en la web: el
 * solicitante y otro administrador firman la huella de los datos con sus claves privadas en la tesorería, y solo así la
 * base de datos permite mover créditos.
 */

const fmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "medium" });
type Person = { id: string; alias: string | null; email: string } | null;
export type AdjustmentRequest = {
  id: string;
  kind: "adjust" | "reversal";
  amount: number;
  target_tx: string | null;
  reason: string;
  status: "pending" | "executed" | "rejected" | "failed" | "cancelled";
  created_at: string;
  decided_at: string | null;
  decision_note: string | null;
  failure_reason: string | null;
  executed_tx_id: string | null;
  payload_hash: string;
  target: Person;
  requested_by: Person;
  decided_by: Person;
  signatures: ("request" | "approval")[];
  can_decide: boolean;
  can_cancel: boolean;
  audit?: { action: string; actor_id: string; at: string; data: Record<string, unknown> }[];
};
type Ledger = { available: number; reserved: number; surplus: number; transactions: { id: string; type: string; created_at: string; available: number; surplus: number; reversible: boolean }[] };

const STATUS: Record<AdjustmentRequest["status"], string> = { pending: "Pendiente", executed: "Aprobada y ejecutada", rejected: "Rechazada", failed: "Aprobada, no ejecutada", cancelled: "Cancelada" };
const TABS: [string, AdjustmentRequest["status"] | ""][] = [
  ["Pendientes", "pending"],
  ["Aprobadas", "executed"],
  ["Rechazadas", "rejected"],
  ["Historial completo", ""],
];
const AUDIT_TEXT: Record<string, string> = {
  "admin.adjustment_requested": "Solicitud creada",
  "admin.adjustment_signed": "Firmada en la tesorería",
  "admin.adjustment_executed": "Aprobada y ejecutada",
  "admin.adjustment_rejected": "Rechazada",
  "admin.adjustment_failed": "Aprobada; la billetera la rechazó",
  "admin.adjustment_cancelled": "Cancelada por quien la creó",
};
const who = (p: Person) => (p ? (p.alias ? `${p.alias} (${p.email})` : p.email) : "—");

export function Adjustments({ target, onClose }: { target: AdminUser | null; onClose: () => void }) {
  const csrf = useCsrf();
  const [tab, setTab] = useState<AdjustmentRequest["status"] | "">("pending");
  const [items, setItems] = useState<AdjustmentRequest[] | null>(null);
  const [selected, setSelected] = useState<AdjustmentRequest | null>(null);
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [kind, setKind] = useState<"adjust" | "reversal">("adjust");
  const [amount, setAmount] = useState("");
  const [txId, setTxId] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [stepUp, setStepUp] = useState<(() => Promise<void>) | null>(null);
  const [code, setCode] = useState("");
  const busyRef = useRef(false);
  const requestKey = useRef<{ key: string; sig: string } | null>(null);
  const formRef = useRef<HTMLDivElement>(null);
  const loadSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeq.current; // solo cuenta la consulta más reciente
    try {
      const r = await api<{ items: AdjustmentRequest[] }>(`/api/v1/admin/adjustments${tab ? `?status=${tab}` : ""}`);
      if (seq === loadSeq.current) setItems(r.items);
    } catch (err) {
      if (seq === loadSeq.current) setError(err instanceof ApiError ? err.message : "No se pudieron cargar las solicitudes.");
    }
  }, [tab]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setLedger(null);
    setError(null);
    setAmount("");
    setTxId("");
    setReason("");
    setKind("adjust");
    if (!target) return;
    formRef.current?.scrollIntoView({ block: "start", behavior: "auto" });
    api<Ledger>(`/api/v1/admin/users/${target.id}/wallet`)
      .then(setLedger)
      .catch((err) => setError(err instanceof ApiError ? err.message : "No se pudo consultar su billetera."));
  }, [target]);

  /** Ejecuta una acción sensible; si el segundo factor no es reciente, lo pide y la repite. */
  async function sensitive(run: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await run();
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_step_up_required") setStepUp(() => run);
      else {
        setError(err instanceof ApiError ? err.message : "No se pudo completar la acción.");
        await load();
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function confirmStepUp(e: FormEvent) {
    e.preventDefault();
    const run = stepUp;
    if (!run) return;
    try {
      await api("/api/v1/me/mfa/step-up", { method: "POST", body: { code }, csrf });
      setStepUp(null);
      setCode("");
      await sensitive(run);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo confirmar el código.");
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!target) return;
    const body = { kind, target_user: target.id, amount: kind === "adjust" ? Number(amount) : null, target_tx: kind === "reversal" ? txId : null, reason };
    const sig = JSON.stringify(body);
    if (!requestKey.current || requestKey.current.sig !== sig) requestKey.current = { key: crypto.randomUUID(), sig };
    void sensitive(async () => {
      await api("/api/v1/admin/adjustments", { method: "POST", csrf, body, idempotencyKey: requestKey.current!.key });
      requestKey.current = null;
      setNotice("Solicitud creada. Queda pendiente de tu firma y la de OTRO administrador.");
      setTab("pending");
      onClose();
      await load();
    });
  }

  async function open(id: string) {
    setNote("");
    setError(null);
    try {
      setSelected(await api<AdjustmentRequest>(`/api/v1/admin/adjustments/${id}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo abrir la solicitud.");
    }
  }

  function decide(verb: "reject" | "cancel") {
    if (!selected) return;
    const body = verb === "reject" ? { payload_hash: selected.payload_hash, note } : undefined;
    void sensitive(async () => {
      const r = await api<AdjustmentRequest>(`/api/v1/admin/adjustments/${selected.id}/${verb}`, { method: "POST", csrf, body });
      setSelected(r);
      setNotice(`Solicitud: ${STATUS[r.status].toLowerCase()}.`);
      await load();
    });
  }

  const value = Number(amount);
  const formOk = !!ledger && reason.trim().length >= 10 && (kind === "adjust" ? Number.isInteger(value) && value !== 0 && Math.abs(value) <= 1_000_000 : !!txId);

  return (
    <div className="space-y-6" data-testid="adjustments">
      {error && (
        <div data-testid="adj-error">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      {notice && (
        <div data-testid="adj-notice">
          <Alert tone="ok">{notice}</Alert>
        </div>
      )}
      {stepUp && (
        <Card className="border-copper-500/40">
          <form onSubmit={confirmStepUp} className="space-y-3" data-testid="adj-stepup">
            <h2 className="font-serif text-xl font-semibold text-frost-50">Confirma tu segundo factor</h2>
            <Field id="adj-code" label="Código" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} className="font-mono tracking-widest" />
            <div className="flex gap-3">
              <Button type="submit" disabled={code.trim().length < 6}>
                Confirmar
              </Button>
              <Button type="button" variant="ghost" onClick={() => setStepUp(null)}>
                Cancelar
              </Button>
            </div>
          </form>
        </Card>
      )}

      <div ref={formRef} />
      {target && (
        <Card className="border-copper-500/40">
          <form onSubmit={submit} className="space-y-4" data-testid="adj-form">
            <h2 className="font-serif text-xl font-semibold text-frost-50">Nueva solicitud para {target.alias ?? target.email}</h2>
            {!ledger && !error && (
              <p className="flex items-center gap-2 text-sm text-frost-500">
                <Spinner /> Consultando su billetera…
              </p>
            )}
            {ledger && (
              <p className="text-sm text-frost-300" data-testid="adj-balance">
                Disponible <b>{credits(ledger.available)}</b> · Reservado {credits(ledger.reserved)} · Excedente {credits(ledger.surplus)}
              </p>
            )}
            <div className="flex flex-wrap gap-4 text-sm text-frost-100" role="radiogroup" aria-label="Tipo de solicitud">
              <label className="flex min-h-9 items-center gap-2">
                <input type="radio" name="adj-kind" checked={kind === "adjust"} onChange={() => setKind("adjust")} /> Ajuste de créditos disponibles
              </label>
              <label className="flex min-h-9 items-center gap-2">
                <input type="radio" name="adj-kind" checked={kind === "reversal"} onChange={() => setKind("reversal")} /> Revertir un movimiento
              </label>
            </div>
            {kind === "adjust" ? (
              <Field id="adj-amount" label="Importe (positivo agrega, negativo quita)" inputMode="numeric" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d-]/g, "").slice(0, 9))} data-testid="adj-amount" />
            ) : (
              <div>
                <label htmlFor="adj-tx" className="block text-sm font-medium text-frost-300">
                  Movimiento a revertir
                </label>
                <select id="adj-tx" data-testid="adj-tx" value={txId} onChange={(e) => setTxId(e.target.value)} className="mt-1 min-h-11 w-full rounded-xl border border-ink-600 bg-ink-900 px-3 text-sm text-frost-50">
                  <option value="">Elige un movimiento…</option>
                  {ledger?.transactions
                    .filter((t) => t.reversible)
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {fmt.format(new Date(t.created_at))} · {typeLabel(t.type)} · {signed(t.available + t.surplus)}
                      </option>
                    ))}
                </select>
              </div>
            )}
            <div>
              <label htmlFor="adj-reason" className="block text-sm font-medium text-frost-300">
                Motivo (obligatorio, 10 a 500 caracteres)
              </label>
              <textarea id="adj-reason" data-testid="adj-reason" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} className="mt-1 h-20 w-full rounded-xl border border-ink-600 bg-ink-900 p-3 text-sm text-frost-50" />
            </div>
            <div className="flex flex-wrap gap-3">
              <Button type="submit" variant="copper" disabled={!formOk || busy} loading={busy} data-testid="adj-submit">
                Enviar a firma
              </Button>
              <Button type="button" variant="ghost" onClick={onClose}>
                Cerrar
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card>
        <h2 className="font-serif text-xl font-semibold text-frost-50">Ajustes con doble aprobación</h2>
        <p className="mt-1 text-sm text-frost-500">Quien crea una solicitud no puede aprobarla. Para crear una, usa «Ajustar» en la lista de usuarios.</p>
        <div className="mt-3 flex flex-wrap gap-2" role="tablist">
          {TABS.map(([label, status]) => (
            <button
              key={label}
              type="button"
              role="tab"
              aria-selected={tab === status}
              onClick={() => {
                if (status !== tab) setItems(null);
                setTab(status);
                setSelected(null);
              }}
              className={cx("min-h-10 rounded-xl px-3 text-sm font-medium ring-1", tab === status ? "bg-cyan-400/15 text-cyan-300 ring-cyan-400/50" : "bg-ink-800 text-frost-300 ring-ink-600")}
            >
              {label}
            </button>
          ))}
        </div>
        {items === null ? (
          <p className="mt-3 flex items-center gap-2 text-sm text-frost-500">
            <Spinner /> Cargando…
          </p>
        ) : items.length === 0 ? (
          <p className="mt-3 text-sm text-frost-500" data-testid="adj-empty">
            No hay solicitudes en esta lista.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-ink-700/60" data-testid="adj-list">
            {items.map((q) => (
              <li key={q.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3 text-sm" data-testid="adj-row" data-status={q.status}>
                <span className="text-frost-500">{fmt.format(new Date(q.created_at))}</span>
                <span className="text-frost-100">{who(q.target)}</span>
                <span className={cx("font-semibold tabular-nums", q.amount > 0 ? "text-ok" : "text-bad")}>
                  {q.kind === "reversal" ? "Reversión " : ""}
                  {signed(q.amount)}
                </span>
                <span className="text-xs text-frost-500">por {q.requested_by?.alias ?? q.requested_by?.email}</span>
                <Badge tone={q.status === "executed" ? "ok" : q.status === "pending" ? "copper" : "muted"}>{STATUS[q.status]}</Badge>
                <Button variant="ghost" className="ml-auto min-h-9 px-3 text-xs" onClick={() => void open(q.id)} data-testid="adj-open">
                  Revisar
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {selected && (
        <Card className="border-cyan-500/30">
          <div data-testid="adj-detail" data-status={selected.status}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-serif text-xl font-semibold text-frost-50">Revisión de la solicitud {selected.id.slice(0, 8)}</h2>
              <Button variant="ghost" className="min-h-9 px-3 text-xs" onClick={() => setSelected(null)}>
                Cerrar
              </Button>
            </div>
            <dl className="mt-3 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              <Item label="Tipo" value={selected.kind === "adjust" ? "Ajuste de créditos disponibles" : `Reversión del movimiento ${selected.target_tx?.slice(0, 8)}`} />
              <Item label="Importe" value={signed(selected.amount)} />
              <Item label="Usuario afectado" value={who(selected.target)} />
              <Item label="Solicitante" value={who(selected.requested_by)} />
              <Item label="Motivo" value={selected.reason} wide />
              <Item label="Creada" value={fmt.format(new Date(selected.created_at))} />
              <Item label="Estado de ejecución" value={STATUS[selected.status] + (selected.executed_tx_id ? ` · asiento ${selected.executed_tx_id.slice(0, 8)}` : "")} />
              <Item label="Decidida por" value={who(selected.decided_by)} />
              <Item label="Fecha de decisión" value={selected.decided_at ? fmt.format(new Date(selected.decided_at)) : "—"} />
              {selected.decision_note && <Item label="Nota del rechazo" value={selected.decision_note} wide />}
              {selected.failure_reason && <Item label="Por qué no se ejecutó" value={selected.failure_reason} wide />}
              <Item label="Huella de los datos revisados (SHA-256)" value={selected.payload_hash} wide mono />
            </dl>
            <h3 className="mt-4 text-sm font-semibold text-frost-300">Historial de auditoría</h3>
            <ol className="mt-1 space-y-1 text-xs text-frost-500" data-testid="adj-audit">
              {selected.audit?.map((e, i) => (
                <li key={i}>
                  {fmt.format(new Date(e.at))} · {AUDIT_TEXT[e.action] ?? e.action} · actor {e.actor_id.slice(0, 8)}
                </li>
              ))}
            </ol>
            {selected.status === "pending" && (
              <div className="mt-4 space-y-2 rounded-xl bg-ink-900/60 p-3 text-sm ring-1 ring-ink-600" data-testid="adj-sign">
                <h3 className="font-semibold text-frost-100">Aprobación con firma (fuera de la web)</h3>
                <p className="text-frost-300">
                  Se ejecuta solo con dos firmas: la de quien la solicitó y la de otro administrador. Cada quien revisa los datos y firma con su propia clave en la computadora del casino.
                </p>
                <ul className="text-frost-300">
                  <li data-testid="adj-sig-request">Firma del solicitante: {selected.signatures.includes("request") ? "hecha" : "pendiente"}</li>
                  <li data-testid="adj-sig-approval">Firma del segundo administrador: {selected.signatures.includes("approval") ? "hecha" : "pendiente"}</li>
                </ul>
                <code className="block break-all rounded-lg bg-ink-950 p-2 font-mono text-xs text-cyan-300" data-testid="adj-command">
                  docker compose --profile tools run --rm treasury sign --request {selected.id} --key TU_CLAVE
                </code>
              </div>
            )}
            {selected.status === "pending" && selected.can_decide && (
              <div className="mt-4 space-y-3 rounded-xl bg-ink-900/60 p-3 ring-1 ring-ink-600">
                <textarea aria-label="Motivo del rechazo" placeholder="Si la rechazas, explica por qué (mínimo 10 caracteres)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className="h-16 w-full rounded-xl border border-ink-600 bg-ink-900 p-3 text-sm text-frost-50" data-testid="adj-note" />
                <Button variant="danger" disabled={note.trim().length < 10 || busy} onClick={() => decide("reject")} data-testid="adj-reject">
                  Rechazar
                </Button>
              </div>
            )}
            {selected.status === "pending" && selected.can_cancel && (
              <div className="mt-4" data-testid="adj-own">
                <Alert tone="info">La creaste tú: tu firma no basta. Debe firmarla también otro administrador.</Alert>
                <Button variant="ghost" className="mt-3" disabled={busy} onClick={() => decide("cancel")} data-testid="adj-cancel">
                  Cancelar mi solicitud
                </Button>
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

function Item({ label, value, wide, mono }: { label: string; value: string; wide?: boolean; mono?: boolean }) {
  return (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <dt className="text-xs uppercase tracking-wider text-frost-500">{label}</dt>
      <dd className={cx("text-frost-100", mono && "break-all font-mono text-xs")}>{value}</dd>
    </div>
  );
}
