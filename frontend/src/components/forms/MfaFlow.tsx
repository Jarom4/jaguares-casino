"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useWebauthnSupport } from "@/lib/useWebauthnSupport";
import { createCredential, getAssertion, webauthnMessage } from "@/lib/webauthn";

function groups(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

type Method = "choose" | "key" | "totp";

export function MfaFlow({
  mode,
  required,
  webauthn = 0,
}: {
  mode: "verify" | "enroll";
  required: boolean;
  webauthn?: number;
}) {
  const router = useRouter();
  const csrf = useCsrf();
  const supported = useWebauthnSupport();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [method, setMethod] = useState<Method>("choose");
  const [keyName, setKeyName] = useState("Mi llave de seguridad");
  const [enroll, setEnroll] = useState<{ secret: string; qr: string } | null>(null);
  const [showSecret, setShowSecret] = useState(false);
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [saved, setSaved] = useState(false);

  const fail = (err: unknown) => {
    if (err instanceof ApiError) setError(err.message);
    else if (err instanceof Error && err.message === "cancelado") setError("La operación se canceló.");
    else setError(webauthnMessage(err));
  };
  const done = () => {
    router.push("/perfil");
    router.refresh();
  };

  async function verify(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/api/v1/auth/mfa/verify", { method: "POST", body: { code }, csrf });
      done();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  async function verifyWithKey() {
    setBusy(true);
    setError(null);
    try {
      const options = await api<Record<string, unknown>>("/api/v1/auth/mfa/webauthn/options", { method: "POST", csrf });
      const credential = await getAssertion(options);
      await api("/api/v1/auth/mfa/webauthn/verify", { method: "POST", body: { credential }, csrf });
      done();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  }

  async function registerKey(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const options = await api<Record<string, unknown>>("/api/v1/me/mfa/webauthn/register/options", { method: "POST", csrf });
      const credential = await createCredential(options);
      const r = await api<{ recovery_codes: string[] }>("/api/v1/me/mfa/webauthn/register/verify", {
        method: "POST",
        body: { credential, name: keyName.trim() },
        csrf,
      });
      if (r.recovery_codes.length > 0) setRecovery(r.recovery_codes);
      else done();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function begin() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ secret: string; qr_data_uri: string }>("/api/v1/me/mfa/totp/enroll", { method: "POST", csrf });
      setEnroll({ secret: r.secret, qr: r.qr_data_uri });
      setShowSecret(false);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function confirm(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ recovery_codes: string[] }>("/api/v1/me/mfa/totp/confirm", { method: "POST", body: { code }, csrf });
      if (r.recovery_codes.length > 0) setRecovery(r.recovery_codes);
      else done();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function download() {
    if (!recovery) return;
    const blob = new Blob([`Jaguares Casino - códigos de recuperación (un solo uso cada uno)\n\n${recovery.join("\n")}\n`], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "vogel-casino-codigos-de-recuperacion.txt";
    a.click();
    URL.revokeObjectURL(a.href);
  }

  if (recovery)
    return (
      <div className="space-y-4">
        <Alert tone="ok" title="Segundo factor activado">
          Guarda estos códigos de recuperación en un lugar seguro. <strong>No se volverán a mostrar</strong> y cada uno sirve una sola vez.
        </Alert>
        <ul className="grid grid-cols-2 gap-2 rounded-xl border border-ink-700 bg-ink-900 p-4 font-mono text-sm text-frost-100" aria-label="Códigos de recuperación">
          {recovery.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
        <Button variant="ghost" onClick={download} className="w-full">
          Descargar como archivo
        </Button>
        <label className="flex cursor-pointer items-start gap-3 text-sm text-frost-300">
          <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="mt-1 size-4 accent-cyan-400" />
          Ya guardé mis códigos de recuperación.
        </label>
        <Button className="w-full" disabled={!saved} onClick={done}>
          Continuar
        </Button>
      </div>
    );

  if (mode === "verify")
    return (
      <div className="space-y-5">
        {error && <Alert tone="error">{error}</Alert>}
        {webauthn > 0 && (
          <div className="space-y-2">
            <Button onClick={verifyWithKey} loading={busy} className="w-full" data-testid="use-key">
              Usar llave de seguridad
            </Button>
            <p className="text-center text-xs text-frost-500">o escribe un código:</p>
          </div>
        )}
        <form onSubmit={verify} className="space-y-4" noValidate>
          <Field
            id="code"
            label="Código"
            inputMode="text"
            autoComplete="one-time-code"
            autoFocus={webauthn === 0}
            required
            maxLength={20}
            placeholder="123456"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            hint="6 dígitos de tu aplicación, o un código de recuperación (xxxxxx-xxxxxx-xxxx)."
            className="font-mono tracking-widest"
          />
          <Button type="submit" variant={webauthn > 0 ? "ghost" : "primary"} loading={busy} className="w-full" disabled={code.trim().length < 6}>
            Verificar código
          </Button>
        </form>
      </div>
    );

  if (method === "choose")
    return (
      <div className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <p className="text-sm leading-relaxed text-frost-300">Elige cómo quieres confirmar tu identidad al iniciar sesión:</p>
        <Button onClick={() => setMethod("key")} className="w-full" disabled={supported !== true} data-testid="choose-key">
          Llave de seguridad o passkey
        </Button>
        {supported === false && <p className="text-xs text-frost-500">Este navegador no admite llaves de seguridad.</p>}
        <Button variant="ghost" onClick={() => setMethod("totp")} className="w-full" data-testid="choose-totp">
          Aplicación autenticadora (código de 6 dígitos)
        </Button>
        {!required && (
          <Button variant="ghost" className="w-full" onClick={() => router.push("/perfil")}>
            Ahora no
          </Button>
        )}
      </div>
    );

  if (method === "key")
    return (
      <form onSubmit={registerKey} className="space-y-4" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <p className="text-sm leading-relaxed text-frost-300">
          Ponle un nombre para reconocerla (por ejemplo «Llave USB» o «Mi laptop») y sigue las indicaciones del navegador. Solo se guarda la
          clave pública: la privada nunca sale de tu llave.
        </p>
        <Field id="key-name" label="Nombre de la llave" required maxLength={40} value={keyName} onChange={(e) => setKeyName(e.target.value)} />
        <Button type="submit" loading={busy} className="w-full" disabled={keyName.trim().length < 1} data-testid="register-key">
          Registrar llave
        </Button>
        <Button type="button" variant="ghost" className="w-full" onClick={() => setMethod("choose")}>
          Elegir otro método
        </Button>
      </form>
    );

  if (!enroll)
    return (
      <div className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <ol className="list-decimal space-y-2 pl-5 text-sm leading-relaxed text-frost-300">
          <li>Abre una aplicación autenticadora (Google Authenticator, Authy, 1Password, Aegis…).</li>
          <li>Escanea el código QR que te mostraremos (se genera en este equipo, sin servicios externos).</li>
          <li>Escribe aquí el código de 6 dígitos para confirmar.</li>
        </ol>
        <Button onClick={begin} loading={busy} className="w-full" data-testid="begin-totp">
          Comenzar configuración
        </Button>
        <Button variant="ghost" className="w-full" onClick={() => setMethod("choose")}>
          Elegir otro método
        </Button>
      </div>
    );

  return (
    <form onSubmit={confirm} className="space-y-4" noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      <div className="flex flex-col items-center gap-3 rounded-xl border border-ink-700 bg-ink-900 p-4">
        {/* QR como imagen (data URI local): no hay petición de red ni se escribe el secreto en la página. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={enroll.qr} alt="Código QR para tu aplicación autenticadora" width={200} height={200} className="rounded-lg bg-white" data-testid="totp-qr" />
        <p className="text-xs text-frost-500">Tipo: basado en tiempo (TOTP) · 6 dígitos · 30 s.</p>
        {showSecret ? (
          <p className="break-all text-center font-mono text-lg tracking-wider text-cyan-300" data-testid="totp-secret">
            {groups(enroll.secret)}
          </p>
        ) : (
          <button type="button" onClick={() => setShowSecret(true)} className="text-sm text-cyan-300 underline-offset-4 hover:underline" data-testid="show-secret">
            ¿No puedes escanearlo? Mostrar la clave manual
          </button>
        )}
      </div>
      <Field
        id="code"
        label="Código de 6 dígitos"
        inputMode="numeric"
        autoComplete="one-time-code"
        autoFocus
        required
        maxLength={6}
        placeholder="123456"
        value={code}
        onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        className="font-mono tracking-[0.4em]"
      />
      <Button type="submit" loading={busy} className="w-full" disabled={code.length !== 6}>
        Confirmar y activar
      </Button>
    </form>
  );
}
