"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import type { Deposit, Deposits } from "@/lib/types";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });
const QUICK = [100, 200, 500, 1000];
const STATUS: Record<string, { text: string; tone: "ok" | "muted" | "copper" | "cyan" }> = {
  paid: { text: "Acreditado", tone: "ok" },
  open: { text: "Pendiente de pago", tone: "cyan" },
  created: { text: "Pendiente de pago", tone: "cyan" },
  expired: { text: "Vencido", tone: "muted" },
  failed: { text: "No se pudo iniciar", tone: "copper" },
};

/**
 * Depósito de PRUEBA con Stripe (modo prueba): el pago se hace en la página de Stripe y, al volver, el servidor lo
 * comprueba EN Stripe antes de acreditar. No se cobra dinero real. El navegador nunca ve ni envía datos de tarjeta.
 */
export function DepositPanel({ onChanged }: { onChanged: () => Promise<void> | void }) {
  const csrf = useCsrf();
  const [info, setInfo] = useState<Deposits | null>(null);
  const [amount, setAmount] = useState("200");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "info" | "warn"; text: string } | null>(null);
  const handled = useRef(false);

  const load = useCallback(async () => {
    try {
      setInfo(await api<Deposits>("/api/v1/wallet/deposits"));
    } catch {
      /* la billetera ya muestra su propio error */
    }
  }, []);

  // Regreso desde Stripe: /billetera?deposito=<id>[&cancelado=1]
  useEffect(() => {
    if (handled.current || !csrf) return;
    handled.current = true;
    const params = new URLSearchParams(window.location.search);
    const id = params.get("deposito");
    if (!id || !/^[0-9a-f-]{36}$/.test(id)) {
      void load();
      return;
    }
    window.history.replaceState(null, "", window.location.pathname);
    if (params.get("cancelado")) {
      setNotice({ tone: "info", text: "Cancelaste el pago en Stripe. No se movió nada." });
      void load();
      return;
    }
    void (async () => {
      setNotice({ tone: "info", text: "Comprobando tu pago con Stripe…" });
      for (let i = 0; i < 6; i++) {
        try {
          const d = await api<Deposit>(`/api/v1/wallet/deposits/${id}/confirm`, { method: "POST", csrf });
          if (d.status === "paid") {
            setNotice({ tone: "ok", text: `Depósito acreditado: ${credits(d.credits)} créditos (pagaste $${credits(d.amount_mxn)} MXN de prueba).` });
            break;
          }
          if (d.status !== "open") {
            setNotice({ tone: "warn", text: "El pago no se completó; no se acreditó nada." });
            break;
          }
          if (i === 5) setNotice({ tone: "warn", text: "Stripe aún no confirma el pago. Si pagaste, recarga la página en un momento." });
        } catch (err) {
          setNotice(null);
          setError(err instanceof ApiError ? err.message : "No se pudo comprobar el pago.");
          break;
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
      await Promise.all([load(), onChanged()]);
    })();
  }, [csrf, load, onChanged]);

  const value = Number.parseInt(amount, 10);
  const valid = info !== null && Number.isInteger(value) && value >= info.min_mxn && value <= info.max_mxn;
  const left = info ? Math.max(0, info.daily_max_mxn - info.used_today_mxn) : 0;

  async function start() {
    if (!valid) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await api<{ deposit_id: string; checkout_url: string }>("/api/v1/wallet/deposits", {
        method: "POST",
        csrf,
        body: { amount_mxn: value },
      });
      window.location.assign(r.checkout_url); // página de pago de Stripe (modo prueba)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo iniciar el depósito.");
      setBusy(false);
      void load();
    }
  }

  return (
    <Card as="section" className="p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-serif text-xl font-semibold text-frost-50">Depositar con tarjeta</h2>
        <Badge tone="copper">Modo prueba</Badge>
      </div>
      <p className="mt-1 text-sm text-frost-500">
        Pagas en la página de Stripe y tu saldo sube lo mismo que depositas: $1 MXN = 1 crédito.
      </p>

      <div className="mt-4 space-y-4" data-testid="deposit-panel">
        {notice && <Alert tone={notice.tone}>{notice.text}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}
        <Alert tone="warn" title="Es una prueba: no se cobra dinero real">
          Stripe está en modo prueba. Usa la tarjeta <span className="font-mono">4242 4242 4242 4242</span>, cualquier fecha futura y
          cualquier CVC. Una tarjeta real será rechazada por Stripe.
        </Alert>

        {info && !info.configured ? (
          <Alert tone="info" title="Depósitos aún no activados">
            Falta configurar la clave de prueba de Stripe en el servidor.
          </Alert>
        ) : (
          <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
            <div className="space-y-2">
              <Field
                id="deposit-amount"
                label="Monto en pesos (MXN)"
                inputMode="numeric"
                value={amount}
                onChange={(e) => setAmount(e.target.value.replace(/\D/g, "").slice(0, 5))}
                hint={info ? `De $${credits(info.min_mxn)} a $${credits(info.max_mxn)} · te quedan $${credits(left)} de $${credits(info.daily_max_mxn)} en 24 h` : undefined}
                data-testid="deposit-amount"
              />
              <div className="flex flex-wrap gap-2">
                {QUICK.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setAmount(String(q))}
                    className="rounded-full border border-ink-600 px-3 py-1 text-sm text-frost-300 transition hover:border-cyan-400 hover:text-frost-50"
                  >
                    ${credits(q)}
                  </button>
                ))}
              </div>
            </div>
            <Button onClick={start} loading={busy} disabled={!valid || !info} data-testid="deposit-start">
              Depositar {valid ? `$${credits(value)}` : ""}
            </Button>
          </div>
        )}

        {info && info.items.length > 0 && (
          <ul className="divide-y divide-ink-700 text-sm" aria-label="Depósitos recientes">
            {info.items.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5" data-testid="deposit-item">
                <div>
                  <p className="font-medium text-frost-100">
                    ${credits(d.amount_mxn)} MXN → {credits(d.credits)} créditos
                  </p>
                  <p className="text-xs text-frost-500">{dateFmt.format(new Date(d.created_at))}</p>
                </div>
                <Badge tone={STATUS[d.status]?.tone ?? "muted"}>{STATUS[d.status]?.text ?? d.status}</Badge>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
