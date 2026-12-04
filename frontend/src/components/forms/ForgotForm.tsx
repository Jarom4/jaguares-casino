"use client";

import { useState, type FormEvent } from "react";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

export function ForgotForm() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/forgot-password", { method: "POST", body: { email } });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Ocurrió un error inesperado.");
    } finally {
      setBusy(false);
    }
  }

  if (done)
    return (
      <Alert tone="ok" title="Revisa tu correo">
        Si el correo corresponde a una cuenta activa, te enviamos un enlace para restablecer la contraseña. Caduca en 30 minutos y solo sirve una vez.
      </Alert>
    );

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      <Field id="email" label="Correo electrónico" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Button type="submit" loading={busy} className="w-full" disabled={!email}>
        Enviar enlace
      </Button>
    </form>
  );
}
