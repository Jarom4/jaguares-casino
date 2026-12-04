import type { Metadata } from "next";
import { AuthShell } from "@/components/AuthShell";
import { VerifyEmail } from "@/components/forms/VerifyEmail";

export const metadata: Metadata = { title: "Verificar correo" };

export default function VerifyPage() {
  return (
    <AuthShell title="Verificación de correo" subtitle="Confirma que el correo es tuyo para activar la cuenta.">
      <VerifyEmail />
    </AuthShell>
  );
}
