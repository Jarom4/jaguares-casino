"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useCsrf } from "@/components/SessionContext";
import { Alert, Button, Field, Select } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

const AVATARS = [
  ["grafito", "Grafito"],
  ["cian", "Cian eléctrico"],
  ["cobre", "Cobre"],
  ["plata", "Plata"],
] as const;

export function ProfileForm({ alias: initialAlias, avatar: initialAvatar }: { alias: string; avatar: string }) {
  const router = useRouter();
  const csrf = useCsrf();
  const [alias, setAlias] = useState(initialAlias);
  const [avatar, setAvatar] = useState(initialAvatar);
  const [msg, setMsg] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await api("/api/v1/me/profile", {
        method: "PATCH",
        body: { alias: alias !== initialAlias ? alias : null, avatar_key: avatar !== initialAvatar ? avatar : null },
        csrf,
      });
      setMsg({ tone: "ok", text: "Perfil actualizado." });
      router.refresh();
    } catch (err) {
      setMsg({ tone: "error", text: err instanceof ApiError ? err.message : "Ocurrió un error inesperado." });
    } finally {
      setBusy(false);
    }
  }

  const changed = alias !== initialAlias || avatar !== initialAvatar;
  return (
    <form onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2" noValidate>
      {msg && (
        <div className="sm:col-span-2">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}
      <Field id="alias" label="Alias" value={alias} maxLength={24} onChange={(e) => setAlias(e.target.value)} />
      <Select id="avatar" label="Color del avatar" value={avatar} onChange={(e) => setAvatar(e.target.value)}>
        {AVATARS.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </Select>
      <div className="sm:col-span-2">
        <Button type="submit" loading={busy} disabled={!changed}>
          Guardar cambios
        </Button>
      </div>
    </form>
  );
}
