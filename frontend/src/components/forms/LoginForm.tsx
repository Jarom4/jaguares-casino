"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

export function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await api<{ state: string }>("/api/v1/auth/login", { method: "POST", body: { email, password } });
      router.push(res.state === "ok" ? "/perfil" : "/mfa");
      router.refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "error", "Ocurrió un error inesperado."));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      {error && (
        <Alert tone={error.status === 403 ? "warn" : "error"} title={error.status === 429 ? "Demasiados intentos" : undefined}>
          {error.message}
          {error.code === "rate_limited" && error.retryAfter ? ` Vuelve a intentarlo en ${error.retryAfter} s.` : ""}
          {error.code === "email_not_verified" && (
            <>
              {" "}
              <Link href="/verificar-correo" className="underline">
                Reenviar verificación
              </Link>
            </>
          )}
        </Alert>
      )}
      <Field
        id="email"
        label="Usuario o correo"
        type="text"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        hint="Tu alias o el correo con el que te registraste."
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <div className="space-y-1.5">
        <Field
          id="password"
          label="Contraseña"
          type={show ? "text" : "password"}
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <div className="flex items-center justify-between text-xs">
          <label className="flex cursor-pointer items-center gap-2 text-frost-500">
            <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} className="size-4 accent-cyan-400" />
            Mostrar contraseña
          </label>
          <Link href="/recuperar" className="text-cyan-300 underline-offset-4 hover:underline">
            ¿Olvidaste tu contraseña?
          </Link>
        </div>
      </div>
      <Button type="submit" loading={busy} className="w-full" disabled={!email || !password}>
        {busy ? "Entrando…" : "Entrar"}
      </Button>
    </form>
  );
}
