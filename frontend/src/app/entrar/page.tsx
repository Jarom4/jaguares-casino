import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AuthShell } from "@/components/AuthShell";
import { LoginForm } from "@/components/forms/LoginForm";
import { getMe } from "@/lib/server";

export const metadata: Metadata = { title: "Entrar" };

export default async function LoginPage() {
  const me = await getMe();
  if (me) redirect(me.auth_level === "full" ? "/perfil" : "/mfa");
  return (
    <AuthShell
      title="Entrar a Jaguares"
      subtitle="Entra con tu usuario y contraseña."
      footer={
        <>
          ¿No tienes cuenta?{" "}
          <Link href="/registro" className="text-cyan-300 underline-offset-4 hover:underline">
            Regístrate
          </Link>
        </>
      }
    >
      <LoginForm />
    </AuthShell>
  );
}
