"use client";

import { useRef, useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Button, Card, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

/** Acciones administrativas sensibles: si el servidor pide un segundo factor reciente, se pide el código y se repite. */
export function useSensitive() {
  const csrf = useCsrf();
  const [pending, setPending] = useState<(() => Promise<void>) | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const lock = useRef(false);

  async function run(fn: () => Promise<void>, ok?: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      if (ok) setNotice(ok);
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_step_up_required") setPending(() => async () => run(fn, ok));
      else setError(err instanceof ApiError ? err.message : "No se pudo completar la acción.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  async function confirm(e: FormEvent) {
    e.preventDefault();
    const again = pending;
    if (!again) return;
    try {
      await api("/api/v1/me/mfa/step-up", { method: "POST", body: { code }, csrf });
      setPending(null);
      setCode("");
      await again();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo confirmar el código.");
    }
  }

  const ui = (
    <>
      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="ok">{notice}</Alert>}
      {pending && (
        <Card className="border-cyan-500/40">
          <form onSubmit={confirm} className="space-y-3">
            <h3 className="font-serif text-xl font-semibold text-frost-50">Confirma tu segundo factor</h3>
            <p className="text-sm text-frost-500">Esta acción necesita un código reciente de tu autenticador.</p>
            <Field
              id="stepup-sens"
              label="Código"
              autoComplete="one-time-code"
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="font-mono tracking-widest"
            />
            <div className="flex gap-3">
              <Button type="submit" disabled={code.trim().length < 6}>
                Confirmar
              </Button>
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setPending(null);
                  setCode("");
                }}
              >
                Cancelar
              </Button>
            </div>
          </form>
        </Card>
      )}
    </>
  );

  return { run, busy, ui, csrf };
}
