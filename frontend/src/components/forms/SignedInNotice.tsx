"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMe } from "@/components/SessionContext";
import { Alert, Button } from "@/components/ui";
import { api } from "@/lib/api";

/** En /registro con una sesión abierta: antes se redirigía en silencio a /perfil y parecía que el registro no funcionaba. */
export function SignedInNotice({ alias, full }: { alias: string; full: boolean }) {
  const me = useMe();
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function logout() {
    setBusy(true);
    try {
      await api("/api/v1/auth/logout", { method: "POST", csrf: me?.csrf_token });
    } catch {
      /* si la sesión ya no existe, igualmente se recarga */
    }
    router.refresh();
    setBusy(false);
  }

  return (
    <div className="space-y-5" data-testid="signed-in-notice">
      <Alert tone="info" title={`Ya tienes una sesión abierta como ${alias}`}>
        Para crear otra cuenta primero cierra esta sesión. Cada persona puede tener una sola cuenta.
      </Alert>
      <div className="flex flex-col gap-3">
        <Button onClick={logout} loading={busy} className="w-full">
          Cerrar sesión y crear cuenta
        </Button>
        <Link
          href={full ? "/perfil" : "/mfa"}
          className="inline-flex min-h-11 w-full items-center justify-center rounded-xl border border-ink-600 px-4 text-sm font-semibold text-frost-100 hover:border-cyan-400/60"
        >
          Seguir con mi cuenta
        </Link>
      </div>
    </div>
  );
}
