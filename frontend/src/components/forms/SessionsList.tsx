"use client";

import { useCallback, useEffect, useState } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Badge, Button, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { SessionInfo } from "@/lib/types";

const fmt = new Intl.DateTimeFormat("es-MX", { dateStyle: "short", timeStyle: "short" });

function device(ua: string | null): string {
  if (!ua) return "Dispositivo desconocido";
  const os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Mac OS/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : "Otro";
  const br = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Navegador";
  return `${br} en ${os}`;
}

export function SessionsList() {
  const csrf = useCsrf();
  const [items, setItems] = useState<SessionInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await api<SessionInfo[]>("/api/v1/me/sessions"));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar las sesiones.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(id: string) {
    setBusy(id);
    try {
      await api(`/api/v1/me/sessions/${id}`, { method: "DELETE", csrf });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cerrar la sesión.");
    } finally {
      setBusy(null);
    }
  }

  async function revokeOthers() {
    setBusy("others");
    try {
      await api("/api/v1/me/sessions/revoke-others", { method: "POST", csrf });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cerrar las sesiones.");
    } finally {
      setBusy(null);
    }
  }

  if (!items && !error)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Cargando sesiones…
      </p>
    );

  return (
    <div className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <ul className="divide-y divide-ink-700/70" aria-label="Sesiones activas">
        {items?.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
            <div>
              <p className="flex items-center gap-2 text-frost-100">
                {device(s.user_agent)}
                {s.current && <Badge tone="ok">esta sesión</Badge>}
              </p>
              <p className="mt-0.5 text-xs text-frost-500">
                {s.ip ?? "IP desconocida"} · iniciada {fmt.format(new Date(s.created_at))} · caduca {fmt.format(new Date(s.expires_at))}
              </p>
            </div>
            {!s.current && (
              <Button variant="danger" className="min-h-10 px-4" loading={busy === s.id} onClick={() => revoke(s.id)}>
                Cerrar
              </Button>
            )}
          </li>
        ))}
      </ul>
      {(items?.length ?? 0) > 1 && (
        <Button variant="ghost" loading={busy === "others"} onClick={revokeOthers}>
          Cerrar todas las demás sesiones
        </Button>
      )}
    </div>
  );
}
