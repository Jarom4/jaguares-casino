"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Alert, Button, Field, LinkButton } from "@/components/ui";
import { ApiError, api, takeTokenFromHash } from "@/lib/api";

export function ResetForm() {
  const [token, setToken] = useState<string | null>(null);
  const [checked, setChecked] = useState(false);
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    setToken(takeTokenFromHash());
    setChecked(true);
  }, []);

  const len = [...password.normalize("NFKC")].length;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/reset-password", { method: "POST", body: { token, new_password: password } });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Ocurrió un error inesperado.");
    } finally {
      setBusy(false);
    }
  }

  if (!checked) return null;
  if (done)
    return (
      <div className="space-y-4">
        <Alert tone="ok" title="Contraseña actualizada">
          Ya puedes entrar con tu nueva contraseña.
        </Alert>
        <LinkButton href="/entrar" className="w-full">
          Entrar
        </LinkButton>
      </div>
    );
  if (!token)
    return (
      <div className="space-y-4">
        <Alert tone="warn">Este enlace no es válido. Pide uno nuevo.</Alert>
        <Link href="/recuperar" className="block text-center text-sm text-cyan-300 underline-offset-4 hover:underline">
          Solicitar nuevo enlace
        </Link>
      </div>
    );

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      <Field
        id="password"
        label="Nueva contraseña"
        type={show ? "text" : "password"}
        autoComplete="new-password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        hint="Mínimo 15 caracteres. Una frase larga y propia es mejor que símbolos."
      />
      <div className="flex items-center justify-between text-xs">
        <span className={len >= 15 ? "text-ok" : "text-frost-500"}>{len} / 15 caracteres</span>
        <label className="flex cursor-pointer items-center gap-2 text-frost-500">
          <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} className="size-4 accent-cyan-400" />
          Mostrar
        </label>
      </div>
      <Button type="submit" loading={busy} className="w-full" disabled={len < 15}>
        Cambiar contraseña
      </Button>
    </form>
  );
}
