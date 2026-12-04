import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { AdminConsole } from "@/components/admin/AdminConsole";
import { SectionTitle } from "@/components/ui";
import { requireFullSession } from "@/lib/server";

export const metadata: Metadata = { title: "Administración" };

export default async function AdminPage() {
  const me = await requireFullSession();
  // La decisión real está en el backend (cada endpoint exige su permiso); esto solo evita mostrar una pantalla vacía.
  if (!me.permissions.includes("admin.users.read")) redirect("/perfil");
  return (
    <div className="space-y-8">
      <SectionTitle eyebrow="Administración" title="Panel de administración">
        Usuarios, suspensiones, control de juegos, reportes, monitoreo y apuestas deportivas. Las acciones sensibles piden tu segundo factor
        reciente.
      </SectionTitle>
      <AdminConsole />
    </div>
  );
}
