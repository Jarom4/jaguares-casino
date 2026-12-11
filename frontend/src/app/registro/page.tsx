import type { Metadata } from "next";
import Link from "next/link";
import { AuthShell } from "@/components/AuthShell";
import { RegisterForm } from "@/components/forms/RegisterForm";
import { SignedInNotice } from "@/components/forms/SignedInNotice";
import { getMe } from "@/lib/server";

export const metadata: Metadata = { title: "Crear cuenta" };

export default async function RegisterPage() {
  const me = await getMe();
  return (
    <AuthShell
      title="Crea tu cuenta"
      subtitle="Créditos virtuales. No se cambian por dinero."
      footer={
        me ? undefined : (
        <>
          ¿Ya tienes cuenta?{" "}
          <Link href="/entrar" className="text-cyan-300 underline-offset-4 hover:underline">
            Entrar
          </Link>
        </>
        )
      }
    >
      {me ? <SignedInNotice alias={me.alias} full={me.auth_level === "full"} /> : <RegisterForm />}
    </AuthShell>
  );
}
