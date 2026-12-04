"use client";

import { useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

export function PasswordForm() {
  const csrf = useCsrf();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const len = [...next.normalize("NFKC")].length;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const r = await api<{ message: string }>("/api/v1/me/password", {
        method: "POST",
        body: { current_password: current, new_password: next },
        csrf,
      });
      setMsg({ tone: "ok", text: r.message });
      setCurrent("");
      setNext("");
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Ocurrió un error inesperado." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2" noValidate>
      {msg && (
        <div className="sm:col-span-2">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}
      <Field id="current" label="Contraseña actual" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      <Field
        id="next"
        label="Nueva contraseña"
        type="password"
        autoComplete="new-password"
        value={next}
        onChange={(e) => setNext(e.target.value)}
        hint={`${len} / 15 caracteres como mínimo`}
      />
      <div className="sm:col-span-2">
        <Button type="submit" loading={busy} disabled={!current || len < 15}>
          Cambiar contraseña
        </Button>
      </div>
    </form>
  );
}
