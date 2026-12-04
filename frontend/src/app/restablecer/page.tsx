import type { Metadata } from "next";
import { AuthShell } from "@/components/AuthShell";
import { ResetForm } from "@/components/forms/ResetForm";

export const metadata: Metadata = { title: "Restablecer contraseña" };

export default function ResetPage() {
  return (
    <AuthShell title="Nueva contraseña" subtitle="Al cambiarla se cerrarán todas tus sesiones.">
      <ResetForm />
    </AuthShell>
  );
}
