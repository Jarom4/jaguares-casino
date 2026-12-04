"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

export function RegisterForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [alias, setAlias] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [age, setAge] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const len = [...password.normalize("NFKC")].length;
  const lenOk = len >= 15;
  const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
  const aliasOk = /^[A-Za-z0-9_-]{3,24}$/.test(alias);
  const [tried, setTried] = useState(false);
  // Lo que falta se dice con palabras: antes el botón quedaba gris sin explicar por qué.
  const missing = [
    !emailOk && "un correo válido",
    !aliasOk && "un alias de 3 a 24 caracteres (letras, números, guion o guion bajo)",
    !lenOk && `una contraseña de al menos 15 caracteres (llevas ${len})`,
    !age && "marcar la casilla de mayoría de edad",
  ].filter(Boolean) as string[];

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setTried(true);
    if (missing.length > 0) return;
    setBusy(true);
    try {
      const res = await api<{ state?: string }>("/api/v1/auth/register", {
        method: "POST",
        body: { email, alias, password, age_confirmed: age },
      });
      if (res?.state === "ok") {
        // Registro inmediato: la cuenta ya está creada, con sus créditos y la sesión iniciada.
        router.push("/");
        router.refresh();
        return;
      }
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "error", "Ocurrió un error inesperado."));
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="space-y-4">
        <Alert tone="ok" title="Revisa tu correo">
          Si los datos son válidos, te enviamos un mensaje para verificar tu cuenta. El enlace caduca en 1 hora y solo sirve una vez.
        </Alert>
        <p className="text-sm text-frost-500">
          En este entorno local los correos llegan al buzón de pruebas (Mailpit):{" "}
          <a href="/mailpit/" className="text-cyan-300 underline-offset-4 hover:underline">
            abrir buzón
          </a>{" "}
          (usuario <code className="font-mono text-frost-300">dev</code>, contraseña en <code className="font-mono text-frost-300">secrets/mailpit_ui_password.txt</code>).
        </p>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      {error && (
        <Alert tone="error">
          {error.message}
          {error.code === "rate_limited" && error.retryAfter ? ` Vuelve a intentarlo en ${error.retryAfter} s.` : ""}
        </Alert>
      )}
      <Field id="email" label="Correo electrónico" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Field
        id="alias"
        label="Alias público"
        autoComplete="nickname"
        required
        maxLength={24}
        hint="3 a 24 caracteres: letras, números, guion o guion bajo."
        value={alias}
        onChange={(e) => setAlias(e.target.value)}
      />
      <div className="space-y-1.5">
        <Field
          id="password"
          label="Contraseña"
          type={show ? "text" : "password"}
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint="Usa una frase larga y propia (mínimo 15 caracteres). No hacen falta símbolos ni mayúsculas."
        />
        <div className="flex items-center justify-between text-xs">
          <span className={lenOk ? "text-ok" : "text-frost-500"} aria-live="polite">
            {len} / 15 caracteres {lenOk ? "✓" : ""}
          </span>
          <label className="flex cursor-pointer items-center gap-2 text-frost-500">
            <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} className="size-4 accent-cyan-400" />
            Mostrar
          </label>
        </div>
      </div>

      <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-ink-700 bg-ink-900/60 p-3.5 text-sm leading-relaxed text-frost-300">
        <input type="checkbox" checked={age} onChange={(e) => setAge(e.target.checked)} className="mt-1 size-4 shrink-0 accent-cyan-400" />
        <span>
          Declaro que soy mayor de 18 años y entiendo que Jaguares usa <strong className="text-frost-50">créditos virtuales sin valor real</strong>.
          <span className="mt-1 block text-xs text-frost-500">Es una declaración, no una verificación de edad.</span>
        </span>
      </label>

      {tried && missing.length > 0 && (
        <Alert tone="warn" title="Para crear tu cuenta falta:">
          <ul className="list-disc space-y-0.5 pl-5">
            {missing.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </Alert>
      )}

      <Button type="submit" loading={busy} className="w-full">
        {busy ? "Creando cuenta…" : "Crear cuenta"}
      </Button>
    </form>
  );
}
