"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { SecurityKey } from "@/lib/types";
import { useWebauthnSupport } from "@/lib/useWebauthnSupport";
import { createCredential, getAssertion, webauthnMessage } from "@/lib/webauthn";

type Pending = { kind: "add" } | { kind: "revoke"; id: string };

export function SecurityKeys({ hasTotp }: { hasTotp: boolean }) {
  const router = useRouter();
  const csrf = useCsrf();
  const supported = useWebauthnSupport();
  const [keys, setKeys] = useState<SecurityKey[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [adding, setAdding] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null); // acción que espera una reconfirmación
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);

  const fmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });
  const fail = (err: unknown) => setError(err instanceof ApiError ? err.message : err instanceof Error && err.message === "cancelado" ? "La operación se canceló." : webauthnMessage(err));

  const load = useCallback(async () => {
    try {
      setKeys(await api<SecurityKey[]>("/api/v1/me/mfa/webauthn/credentials"));
    } catch (err) {
      fail(err);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function doAdd() {
    const options = await api<Record<string, unknown>>("/api/v1/me/mfa/webauthn/register/options", { method: "POST", csrf });
    const credential = await createCredential(options);
    const r = await api<{ recovery_codes: string[] }>("/api/v1/me/mfa/webauthn/register/verify", {
      method: "POST",
      body: { credential, name: name.trim() },
      csrf,
    });
    setAdding(false);
    setName("");
    setInfo("Llave registrada.");
    if (r.recovery_codes.length > 0) setRecovery(r.recovery_codes);
    await load();
    router.refresh();
  }

  async function doRevoke(id: string) {
    await api(`/api/v1/me/mfa/webauthn/credentials/${id}`, { method: "DELETE", csrf });
    setInfo("Llave revocada.");
    await load();
    router.refresh();
  }

  async function run(action: Pending) {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      if (action.kind === "add") await doAdd();
      else await doRevoke(action.id);
      setPending(null);
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_step_up_required") setPending(action);
      else fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function stepUpCode(e: FormEvent) {
    e.preventDefault();
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/me/mfa/step-up", { method: "POST", body: { code }, csrf });
      setCode("");
      const action = pending;
      setPending(null);
      await run(action);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  async function stepUpKey() {
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      const options = await api<Record<string, unknown>>("/api/v1/auth/mfa/webauthn/options", { method: "POST", csrf });
      const credential = await getAssertion(options);
      await api("/api/v1/auth/mfa/webauthn/verify", { method: "POST", body: { credential }, csrf });
      const action = pending;
      setPending(null);
      await run(action);
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  function submitAdd(e: FormEvent) {
    e.preventDefault();
    void run({ kind: "add" });
  }

  return (
    <div className="space-y-4" data-testid="security-keys">
      {error && <Alert tone="error">{error}</Alert>}
      {info && <Alert tone="ok">{info}</Alert>}

      {recovery && (
        <div className="space-y-2">
          <Alert tone="ok" title="Códigos de recuperación">
            Guárdalos ahora: <strong>no se volverán a mostrar</strong>. Cada uno sirve una sola vez.
          </Alert>
          <ul className="grid grid-cols-2 gap-2 rounded-xl border border-ink-700 bg-ink-900 p-4 font-mono text-sm text-frost-100" aria-label="Códigos de recuperación">
            {recovery.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
          <Button variant="ghost" onClick={() => setRecovery(null)}>
            Ya los guardé
          </Button>
        </div>
      )}

      {keys === null ? (
        <p className="text-sm text-frost-500">Cargando…</p>
      ) : keys.length === 0 ? (
        <p className="text-sm text-frost-500">No tienes llaves de seguridad registradas.</p>
      ) : (
        <ul className="divide-y divide-ink-700 rounded-xl border border-ink-700" aria-label="Llaves de seguridad">
          {keys.map((k) => (
            <li key={k.id} className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm" data-testid="key-row">
              <div>
                <p className="font-medium text-frost-100">{k.name}</p>
                <p className="text-xs text-frost-500">
                  Añadida {fmt.format(new Date(k.created_at))} · {k.last_used_at ? `usada ${fmt.format(new Date(k.last_used_at))}` : "sin usar"}
                </p>
                <p className="mt-1 flex gap-1.5">
                  {k.user_verified && <Badge tone="cyan">verificación de usuario</Badge>}
                  {k.backed_up && <Badge tone="muted">sincronizada</Badge>}
                </p>
              </div>
              <Button variant="ghost" onClick={() => void run({ kind: "revoke", id: k.id })} disabled={busy} data-testid="revoke-key">
                Revocar
              </Button>
            </li>
          ))}
        </ul>
      )}

      {pending && (
        <form onSubmit={stepUpCode} className="space-y-3 rounded-xl border border-ink-600 bg-ink-900 p-4" data-testid="step-up">
          <p className="text-sm text-frost-300">Por seguridad, confirma de nuevo tu segundo factor para continuar.</p>
          {keys && keys.length > 0 && (
            <Button type="button" onClick={stepUpKey} loading={busy} className="w-full" data-testid="stepup-key">
              Confirmar con llave de seguridad
            </Button>
          )}
          <Field
            id="stepup-code"
            label={hasTotp ? "Código de tu aplicación o de recuperación" : "Código de recuperación"}
            autoComplete="one-time-code"
            maxLength={20}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="font-mono tracking-widest"
          />
          <div className="flex gap-2">
            <Button type="submit" loading={busy} disabled={code.trim().length < 6}>
              Confirmar
            </Button>
            <Button type="button" variant="ghost" onClick={() => setPending(null)}>
              Cancelar
            </Button>
          </div>
        </form>
      )}

      {adding ? (
        <form onSubmit={submitAdd} className="space-y-3" noValidate>
          <Field id="new-key-name" label="Nombre de la llave" required maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
          <div className="flex gap-2">
            <Button type="submit" loading={busy} disabled={name.trim().length < 1} data-testid="confirm-add-key">
              Registrar llave
            </Button>
            <Button type="button" variant="ghost" onClick={() => setAdding(false)}>
              Cancelar
            </Button>
          </div>
        </form>
      ) : (
        <Button variant="ghost" onClick={() => setAdding(true)} disabled={supported !== true} data-testid="add-key">
          Añadir llave de seguridad
        </Button>
      )}
    </div>
  );
}
