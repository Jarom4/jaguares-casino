import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { AuthShell } from "@/components/AuthShell";
import { MfaFlow } from "@/components/forms/MfaFlow";
import { getMe } from "@/lib/server";

export const metadata: Metadata = { title: "Verificación en dos pasos" };

export default async function MfaPage() {
  const me = await getMe();
  if (!me) redirect("/entrar");
  if (me.auth_level === "full" && me.mfa.enrolled) redirect("/perfil");
  const mode = me.auth_level === "mfa_pending" ? "verify" : "enroll";
  const subtitle =
    mode === "verify"
      ? "Usa tu llave de seguridad, el código de tu aplicación autenticadora o un código de recuperación."
      : me.mfa.required
        ? "Tu rol exige verificación en dos pasos. Configúrala para continuar."
        : "Protege tu cuenta con una llave de seguridad o una aplicación autenticadora (opcional).";
  return (
    <AuthShell title="Verificación en dos pasos" subtitle={subtitle}>
      <MfaFlow mode={mode} required={me.mfa.required} webauthn={me.mfa.webauthn} />
    </AuthShell>
  );
}
