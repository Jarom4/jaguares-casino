import type { Metadata } from "next";
import Link from "next/link";
import { AuthShell } from "@/components/AuthShell";
import { ForgotForm } from "@/components/forms/ForgotForm";

export const metadata: Metadata = { title: "Recuperar acceso" };

export default function ForgotPage() {
  return (
    <AuthShell
      title="Recupera tu acceso"
      subtitle="Te enviaremos un enlace de un solo uso."
      footer={
        <Link href="/entrar" className="text-cyan-300 underline-offset-4 hover:underline">
          Volver a entrar
        </Link>
      }
    >
      <ForgotForm />
    </AuthShell>
  );
}
