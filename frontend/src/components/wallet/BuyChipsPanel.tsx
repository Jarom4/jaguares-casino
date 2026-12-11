"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import type { ChipPurchase, ChipPurchases } from "@/lib/types";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });
const STATUS: Record<ChipPurchase["status"], { text: string; tone: "ok" | "muted" | "copper" | "cyan" }> = {
  acreditada: { text: "Acreditada", tone: "ok" },
  pendiente: { text: "Pendiente", tone: "cyan" },
  rechazada: { text: "Rechazada", tone: "muted" },
  devuelta: { text: "Devuelta", tone: "copper" },
};
const TERMS =
  "Entiendo que las fichas no tienen valor en dinero, no se pueden retirar ni cambiar por dinero, los premios no se pagan en dinero y la compra es final. Soy mayor de 18 años.";

/**
 * Compra de fichas con Mercado Pago (Checkout Pro). Solo entra dinero: no hay retiros. El navegador solo elige un
 * paquete y pide «revisa mi compra»; el servidor consulta el pago en Mercado Pago y decide si acredita.
 */
export function BuyChipsPanel({ onChanged }: { onChanged: () => Promise<void> | void }) {
  const csrf = useCsrf();
  const [info, setInfo] = useState<ChipPurchases | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState<number | string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "info" | "warn"; text: string } | null>(null);
  const handled = useRef(false);

  const load = useCallback(async () => {
    try {
      setInfo(await api<ChipPurchases>("/api/pagos/compras"));
    } catch {
      /* la billetera ya muestra su propio error */
    }
  }, []);

  const review = useCallback(
    async (id: string) => {
      setBusy(id);
      setError(null);
      try {
        const c = await api<ChipPurchase>(`/api/pagos/compras/${id}/revisar`, { method: "POST", csrf });
        if (c.status === "acreditada") setNotice({ tone: "ok", text: `Compra acreditada: ${credits(c.chips)} fichas.` });
        else if (c.status === "rechazada") setNotice({ tone: "warn", text: "El pago fue rechazado; no se acreditó nada." });
        else if (c.status === "devuelta") setNotice({ tone: "warn", text: "Ese pago se devolvió; sus fichas se retiraron." });
        else setNotice({ tone: "info", text: "Mercado Pago aún no confirma el pago. Presiona «Revisar» en un momento." });
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "No se pudo revisar la compra.");
      } finally {
        setBusy(null);
        await Promise.all([load(), onChanged()]);
      }
    },
    [csrf, load, onChanged],
  );

  async function refund(c: ChipPurchase) {
    const ok = window.confirm(
      `Se te devolverán $${credits(c.amount_mxn)} MXN a la misma tarjeta y se retirarán las fichas de esta compra. ¿Continuar?`,
    );
    if (!ok) return;
    setBusy(c.id);
    setError(null);
    try {
      const r = await api<ChipPurchase>(`/api/pagos/compras/${c.id}/devolver`, { method: "POST", csrf });
      setNotice(
        r.status === "devuelta"
          ? { tone: "ok", text: `Depósito devuelto: $${credits(r.amount_mxn)} MXN regresan a tu tarjeta. Se retiraron ${credits(r.chips_removed)} fichas.` }
          : { tone: "info", text: "Mercado Pago está procesando la devolución. Presiona «Revisar» en un momento." },
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo devolver la compra.");
    } finally {
      setBusy(null);
      await Promise.all([load(), onChanged()]);
    }
  }

  // Regreso desde Mercado Pago: /billetera?compra=<id>&... (se ignora todo lo demás que agregue Mercado Pago)
  useEffect(() => {
    if (handled.current || !csrf) return;
    handled.current = true;
    const id = new URLSearchParams(window.location.search).get("compra");
    if (!id || !/^[0-9a-f-]{36}$/.test(id)) {
      void load();
      return;
    }
    window.history.replaceState(null, "", window.location.pathname);
    void review(id);
  }, [csrf, load, review]);

  async function buy(amount: number) {
    if (!accepted) return;
    setBusy(amount);
    setError(null);
    setNotice(null);
    try {
      const r = await api<{ purchase_id: string; checkout_url: string }>("/api/pagos/compras", {
        method: "POST",
        csrf,
        body: { amount_mxn: amount, accept_terms: true },
      });
      window.location.assign(r.checkout_url); // página de pago de Mercado Pago
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo iniciar la compra.");
      setBusy(null);
      void load();
    }
  }

  const left = info ? Math.max(0, info.daily_max_mxn - info.used_today_mxn) : 0;

  return (
    <Card as="section" className="p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-serif text-xl font-semibold text-frost-50">Comprar fichas</h2>
        {info?.test_mode && <Badge tone="copper">Modo de prueba</Badge>}
      </div>
      <p className="mt-1 text-sm text-frost-500">
        Pagas en Mercado Pago. {info ? `$1 MXN = ${credits(info.chips_per_mxn)} fichas.` : ""} Las fichas se quedan en el casino.
      </p>

      <div className="mt-4 space-y-4" data-testid="buy-chips-panel">
        {notice && <Alert tone={notice.tone}>{notice.text}</Alert>}
        {error && <Alert tone="error">{error}</Alert>}

        {info && !info.enabled ? (
          <Alert tone="info" title="Compra de fichas aún no activada">
            Falta configurar MP_ACCESS_TOKEN en el servidor.
          </Alert>
        ) : (
          <>
            <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-ink-700 bg-ink-900/60 p-3.5 text-sm leading-relaxed text-frost-300">
              <input
                type="checkbox"
                checked={accepted}
                onChange={(e) => setAccepted(e.target.checked)}
                className="mt-1 size-4 shrink-0 accent-cyan-400"
                data-testid="buy-chips-terms"
              />
              <span>{TERMS}</span>
            </label>
            <div className="grid gap-3 sm:grid-cols-3">
              {info?.packages.map((p) => (
                <Button
                  key={p.amount_mxn}
                  onClick={() => buy(p.amount_mxn)}
                  loading={busy === p.amount_mxn}
                  disabled={!accepted || busy !== null || p.amount_mxn > left}
                  data-testid={`buy-chips-${p.amount_mxn}`}
                >
                  ${credits(p.amount_mxn)} MXN → {credits(p.chips)} fichas
                </Button>
              ))}
            </div>
            {info && (
              <p className="text-xs text-frost-500">
                Te quedan ${credits(left)} de ${credits(info.daily_max_mxn)} MXN en compras de 24 horas.
              </p>
            )}
          </>
        )}

        {info && info.items.length > 0 && (
          <ul className="divide-y divide-ink-700 text-sm" aria-label="Mis compras">
            {info.items.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5" data-testid="chip-purchase-item">
                <div>
                  <p className="font-medium text-frost-100">
                    ${credits(c.amount_mxn)} MXN → {credits(c.chips)} fichas
                    {c.status === "devuelta" && ` (se retiraron ${credits(c.chips_removed)})`}
                  </p>
                  <p className="text-xs text-frost-500">{dateFmt.format(new Date(c.created_at))}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={STATUS[c.status]?.tone ?? "muted"}>{STATUS[c.status]?.text ?? c.status}</Badge>
                  {c.status === "acreditada" && (
                    <Button variant="ghost" onClick={() => refund(c)} loading={busy === c.id} disabled={busy !== null} data-testid="chip-purchase-refund">
                      Devolver
                    </Button>
                  )}
                  {(c.status === "pendiente" || c.status === "rechazada") && (
                    <Button variant="ghost" onClick={() => review(c.id)} loading={busy === c.id} disabled={busy !== null}>
                      Revisar
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
