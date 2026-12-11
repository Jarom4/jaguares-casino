"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Spinner, cx } from "@/components/ui";
import { BuyChipsPanel } from "@/components/wallet/BuyChipsPanel";
import { DepositPanel } from "@/components/wallet/DepositPanel";
import { ApiError, api } from "@/lib/api";
import { credits, remaining, signed, typeLabel } from "@/lib/money";
import type { History, Movement, OperationResult, Wallet, WalletStats } from "@/lib/types";

const dateFmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });

/** Cuenta atrás hacia `target` usando la hora del SERVIDOR (offset) solo para mostrarla; el servidor decide siempre. */
function Countdown({ target, offsetMs, onDone }: { target: string; offsetMs: number; onDone: () => void }) {
  const [left, setLeft] = useState(() => Date.parse(target) - (Date.now() + offsetMs));
  const done = useRef(false);
  useEffect(() => {
    const t = setInterval(() => {
      const ms = Date.parse(target) - (Date.now() + offsetMs);
      setLeft(ms);
      if (ms <= 0 && !done.current) {
        done.current = true;
        onDone();
      }
    }, 1000);
    return () => clearInterval(t);
  }, [target, offsetMs, onDone]);
  return (
    <span className="font-mono tabular-nums text-cyan-300" data-testid="countdown">
      {remaining(left)}
    </span>
  );
}

function Balance({ label, value, hint, tone, testId }: { label: string; value: number; hint: string; tone: "cyan" | "copper" | "frost" | "muted"; testId: string }) {
  const tones = {
    cyan: "text-cyan-300",
    copper: "text-copper-300",
    frost: "text-frost-50",
    muted: "text-frost-100",
  } as const;
  return (
    <Card className={cx("p-5", tone === "frost" && "border-cyan-500/40 shadow-glow-cyan")} as="div">
      <p className="text-xs font-semibold uppercase tracking-wider text-frost-500">{label}</p>
      <p className={cx("mt-1 font-display text-2xl font-semibold tabular-nums sm:text-3xl", tones[tone])} data-testid={testId}>
        {credits(value)}
      </p>
      <p className="mt-1 text-xs leading-relaxed text-frost-600">{hint}</p>
    </Card>
  );
}

const RECHARGE_TEXT: Record<string, string> = {
  has_funds: "Disponible solo cuando tu patrimonio total (disponible + reservado + excedente) es 0.",
  open_bets: "No hay recarga mientras tengas apuestas abiertas.",
  cooldown: "Debes esperar entre recargas (12 horas).",
  weekly_limit: "Alcanzaste el máximo de 3 recargas en 7 días.",
};

export function WalletDashboard() {
  const csrf = useCsrf();
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [missing, setMissing] = useState(false);
  const [offsetMs, setOffsetMs] = useState(0);
  const [history, setHistory] = useState<Movement[]>([]);
  const [nextBefore, setNextBefore] = useState<number | null>(null);
  const [stats, setStats] = useState<WalletStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const keys = useRef<Record<string, string>>({}); // una clave de idempotencia por intento (se conserva si falla la red)

  const loadWallet = useCallback(async () => {
    try {
      const w = await api<Wallet>("/api/v1/wallet");
      setWallet(w);
      setOffsetMs(Date.parse(w.server_time) - Date.now());
      setMissing(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setMissing(true);
      else setError(err instanceof ApiError ? err.message : "No se pudo cargar la billetera.");
    }
  }, []);

  const loadHistory = useCallback(async (before?: number) => {
    try {
      const h = await api<History>(`/api/v1/wallet/transactions?limit=10${before ? `&before=${before}` : ""}`);
      setHistory((prev) => (before ? [...prev, ...h.items] : h.items));
      setNextBefore(h.next_before);
    } catch {
      /* el error principal ya se muestra al cargar la billetera */
    }
  }, []);

  const loadStats = useCallback(async () => {
    try {
      setStats(await api<WalletStats>("/api/v1/wallet/stats"));
    } catch {
      /* opcional */
    }
  }, []);

  const refresh = useCallback(async () => {
    await Promise.all([loadWallet(), loadHistory(), loadStats()]);
  }, [loadWallet, loadHistory, loadStats]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function run(op: "bonus" | "recharge" | "release", okText: (r: OperationResult) => string) {
    setBusy(op);
    setError(null);
    setNotice(null);
    const key = (keys.current[op] ??= crypto.randomUUID());
    try {
      const r = await api<OperationResult>(`/api/v1/wallet/${op}`, { method: "POST", csrf, idempotencyKey: key });
      delete keys.current[op]; // intento resuelto: el próximo será una operación nueva
      setNotice(r.replayed ? "Esta operación ya se había aplicado; no se repitió." : okText(r));
    } catch (err) {
      if (!(err instanceof ApiError) || err.status !== 0) delete keys.current[op]; // si fue la red, se reintenta con la misma clave
      setError(err instanceof ApiError ? err.message : "Ocurrió un error inesperado.");
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  if (missing)
    return (
      <Alert tone="info" title="Sin billetera de jugador">
        Esta cuenta no tiene billetera de jugador. Las cuentas de administración no reciben créditos de forma automática.
      </Alert>
    );
  if (!wallet)
    return error ? (
      <Alert tone="error">{error}</Alert>
    ) : (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Cargando tu billetera…
      </p>
    );

  const playable = wallet.available + wallet.reserved;
  const pct = Math.min(100, Math.round((playable / wallet.funds_cap) * 100));
  const b = wallet.bonus;
  const r = wallet.recharge;

  return (
    <div className="wallet-split space-y-6">
      {error && <div className="w-row"><Alert tone="error">{error}</Alert></div>}
      {notice && <div className="w-row"><Alert tone="ok">{notice}</Alert></div>}

      <div className="w-row grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Balance label="Disponible" value={wallet.available} hint="Lo que puedes apostar ahora." tone="cyan" testId="balance-available" />
        <Balance label="Reservado" value={wallet.reserved} hint="Comprometido en apuestas abiertas." tone="muted" testId="balance-reserved" />
        <Balance label="Excedente" value={wallet.surplus} hint="Premios que no cabían bajo el límite. No se apuesta directamente." tone="copper" testId="balance-surplus" />
        <Balance label="Patrimonio total" value={wallet.net_worth} hint="Disponible + reservado + excedente. Es lo que cuenta en la clasificación." tone="frost" testId="balance-net-worth" />
      </div>

      <div className="w-a space-y-6">
      <BuyChipsPanel onChanged={refresh} />
      <DepositPanel onChanged={refresh} />

      <Card as="div" className="p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
          <p className="font-medium text-frost-100">Límite de fondos jugables</p>
          <p className="text-frost-500">
            <span data-testid="playable">{credits(playable)}</span> de {credits(wallet.funds_cap)} · espacio libre {credits(wallet.headroom)}
          </p>
        </div>
        <div
          role="progressbar"
          aria-label="Fondos jugables sobre el límite"
          aria-valuemin={0}
          aria-valuemax={wallet.funds_cap}
          aria-valuenow={playable}
          className="mt-3 h-2.5 overflow-hidden rounded-full bg-ink-700"
        >
          <div className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-copper-400" style={{ width: `${pct}%` }} />
        </div>
      </Card>
      </div>

      <div className="w-b space-y-6">
      <div className="w-b-cards grid gap-4 lg:grid-cols-3">
        <Card as="div" className="p-5">
          <h2 className="font-serif text-xl font-semibold text-frost-50">Bono diario</h2>
          <p className="mt-1 text-sm text-frost-500">{credits(b.amount)} créditos cada 24 horas.</p>
          <div className="mt-4 space-y-3" data-testid="bonus-status">
            {b.eligible ? (
              <Button className="w-full" onClick={() => run("bonus", (x) => `Recibiste ${credits(x.amount)} créditos.`)} loading={busy === "bonus"} data-testid="bonus-claim">
                Reclamar {credits(b.amount)}
              </Button>
            ) : b.reason === "cooldown" && b.available_at ? (
              <p className="text-sm text-frost-300">
                Próximo bono en <Countdown target={b.available_at} offsetMs={offsetMs} onDone={loadWallet} />
              </p>
            ) : (
              <p className="text-sm text-frost-300">
                No hay espacio suficiente bajo el límite para el bono. No se gasta tu enfriamiento: podrás reclamarlo en cuanto haya espacio.
              </p>
            )}
          </div>
        </Card>

        <Card as="div" className="p-5">
          <h2 className="font-serif text-xl font-semibold text-frost-50">Recarga de recuperación</h2>
          <p className="mt-1 text-sm text-frost-500">
            {credits(r.amount)} créditos · usadas {r.used_in_window}/{r.max_in_window} en 7 días.
          </p>
          <div className="mt-4 space-y-3" data-testid="recharge-status">
            {r.eligible ? (
              <Button className="w-full" onClick={() => run("recharge", (x) => `Recibiste ${credits(x.amount)} créditos.`)} loading={busy === "recharge"} data-testid="recharge-claim">
                Recargar {credits(r.amount)}
              </Button>
            ) : (
              <>
                <p className="text-sm text-frost-300">{r.reason ? RECHARGE_TEXT[r.reason] : "No disponible."}</p>
                {(r.reason === "cooldown" || r.reason === "weekly_limit") && r.available_at && (
                  <p className="text-sm text-frost-300">
                    Disponible en <Countdown target={r.available_at} offsetMs={offsetMs} onDone={loadWallet} />
                  </p>
                )}
              </>
            )}
          </div>
        </Card>

        <Card as="div" className="p-5">
          <h2 className="font-serif text-xl font-semibold text-frost-50">Liberar excedente</h2>
          <p className="mt-1 text-sm text-frost-500">Pasa créditos del excedente al disponible, hasta donde permita el límite.</p>
          <div className="mt-4 space-y-3" data-testid="release-status">
            {wallet.surplus === 0 ? (
              <p className="text-sm text-frost-300">No tienes excedente.</p>
            ) : wallet.max_release > 0 ? (
              <Button variant="ghost" className="w-full" onClick={() => run("release", (x) => `Liberaste ${credits(x.amount)} créditos al disponible.`)} loading={busy === "release"} data-testid="release-claim">
                Liberar {credits(wallet.max_release)}
              </Button>
            ) : (
              <p className="text-sm text-frost-300">Sin espacio bajo el límite: no se puede liberar ahora.</p>
            )}
          </div>
        </Card>
      </div>

      {stats && stats.transactions > 0 && (
        <Card as="div" className="p-5">
          <h2 className="font-serif text-xl font-semibold text-frost-50">Tus números</h2>
          <dl className="mt-3 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-frost-500">Movimientos</dt>
              <dd className="font-medium text-frost-100">{credits(stats.transactions)}</dd>
            </div>
            <div>
              <dt className="text-frost-500">Bonos reclamados</dt>
              <dd className="font-medium text-frost-100">{credits(stats.bonuses_claimed)}</dd>
            </div>
            <div>
              <dt className="text-frost-500">Recargas usadas</dt>
              <dd className="font-medium text-frost-100">{credits(stats.recharges_used)}</dd>
            </div>
            <div>
              <dt className="text-frost-500">Resultado de apuestas</dt>
              <dd className={cx("font-medium", stats.net_result < 0 ? "text-bad" : "text-ok")}>{signed(stats.net_result)}</dd>
            </div>
          </dl>
        </Card>
      )}
      </div>

      <Card as="section" className="w-c p-5">
        <h2 className="font-serif text-xl font-semibold text-frost-50">Historial de movimientos</h2>
        {history.length === 0 ? (
          <p className="mt-3 text-sm text-frost-500">Todavía no hay movimientos.</p>
        ) : (
          <ul className="mt-3 divide-y divide-ink-700" aria-label="Movimientos">
            {history.map((m) => (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm" data-testid="history-item">
                <div>
                  <p className="font-medium text-frost-100">{typeLabel(m.type)}</p>
                  <p className="text-xs text-frost-500">{dateFmt.format(new Date(m.created_at))}</p>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {m.delta.available !== 0 && <Badge tone={m.delta.available > 0 ? "cyan" : "muted"}>Disp. {signed(m.delta.available)}</Badge>}
                  {m.delta.reserved !== 0 && <Badge tone="muted">Res. {signed(m.delta.reserved)}</Badge>}
                  {m.delta.surplus !== 0 && <Badge tone="copper">Exc. {signed(m.delta.surplus)}</Badge>}
                </div>
              </li>
            ))}
          </ul>
        )}
        {nextBefore && (
          <Button variant="ghost" className="mt-3 w-full" onClick={() => loadHistory(nextBefore)} data-testid="history-more">
            Cargar más
          </Button>
        )}
      </Card>
    </div>
  );
}
