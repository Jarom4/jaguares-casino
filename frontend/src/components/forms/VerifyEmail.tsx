"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Alert, Button, Field, LinkButton, Spinner } from "@/components/ui";
import { ApiError, api, takeTokenFromHash } from "@/lib/api";

type State = "idle" | "checking" | "ok" | "error";

export function VerifyEmail() {
  const [state, setState] = useState<State>("idle");
  const [message, setMessage] = useState("");
  const started = useRef(false);
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const token = takeTokenFromHash(); // el token viaja en el fragmento: no llega a registros del servidor
    if (!token) return;
    setState("checking");
    api<{ message: string }>("/api/v1/auth/verify-email", { method: "POST", body: { token } })
      .then((r) => {
        setMessage(r.message);
        setState("ok");
      })
      .catch((err) => {
        setMessage(err instanceof ApiError ? err.message : "No se pudo verificar el correo.");
        setState("error");
      });
  }, []);

  async function resend(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/api/v1/auth/resend-verification", { method: "POST", body: { email } });
      setSent(true);
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : "No se pudo reenviar.");
      setState("error");
    } finally {
      setBusy(false);
    }
  }

  if (state === "checking")
    return (
      <p className="flex items-center justify-center gap-3 py-6 text-sm text-frost-300" role="status">
        <Spinner /> Verificando tu enlace…
      </p>
    );

  if (state === "ok")
    return (
      <div className="space-y-4">
        <Alert tone="ok" title="¡Listo!">
          {message}
        </Alert>
        <LinkButton href="/entrar" className="w-full">
          Entrar
        </LinkButton>
      </div>
    );

  return (
    <div className="space-y-4">
      {state === "error" && <Alert tone="error">{message}</Alert>}
      {state === "idle" && <Alert tone="info">Abre el enlace que te enviamos por correo para verificar tu cuenta.</Alert>}
      <form onSubmit={resend} className="space-y-3 border-t border-ink-700 pt-4">
        <p className="text-sm text-frost-500">¿No llegó o caducó? Pide uno nuevo:</p>
        <Field id="email" label="Correo electrónico" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        {sent && <Alert tone="ok">Si el correo es válido, te enviamos un mensaje con las instrucciones.</Alert>}
        <Button type="submit" variant="ghost" loading={busy} className="w-full" disabled={!email}>
          Reenviar verificación
        </Button>
      </form>
      <p className="text-center text-sm text-frost-500">
        <Link href="/entrar" className="text-cyan-300 underline-offset-4 hover:underline">
          Volver a entrar
        </Link>
      </p>
    </div>
  );
}
