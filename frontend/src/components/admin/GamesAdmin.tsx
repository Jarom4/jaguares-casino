"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert, Badge, Button, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import { Panel, Table, gameName, when } from "./shared";
import { useSensitive } from "./useSensitive";

type Stats = { rounds: number; wagered: number; paid: number; players: number } | null;
type GameItem = {
  game_id: string;
  variant_id: string;
  name: string;
  version: string;
  min_bet: number;
  max_bet: number;
  enabled: boolean;
  updated_at: string | null;
  kind: "casino" | "sports";
  open_rounds: number;
  last_24h: Stats;
  last_30d: Stats;
};

export function GamesAdmin({ canManage }: { canManage: boolean }) {
  const [items, setItems] = useState<GameItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const { run, busy, ui, csrf } = useSensitive();

  const load = useCallback(async () => {
    try {
      setItems((await api<{ items: GameItem[] }>("/api/v1/admin/games")).items);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el catálogo.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Un juego aparece una vez por variante; el control actúa sobre el juego completo.
  const games = (items ?? []).filter((g, i, all) => all.findIndex((x) => x.game_id === g.game_id) === i);

  function toggle(g: GameItem) {
    void run(
      async () => {
        await api(`/api/v1/admin/games/${g.game_id}/enabled`, { method: "POST", csrf, body: { enabled: !g.enabled, reason: reason.trim() } });
        await load();
      },
      `${gameName(g.game_id)} ${g.enabled ? "pausado" : "reactivado"}.`,
    );
  }

  return (
    <Panel title="Control de juegos">
      <div className="space-y-4">
        <p className="text-sm text-frost-500">
          Pausar un juego lo retira del catálogo y rechaza nuevas apuestas; las rondas abiertas terminan con normalidad. Las reglas y los pagos
          no se cambian desde aquí.
        </p>
        {canManage && (
          <input
            aria-label="Motivo del cambio (opcional)"
            placeholder="Motivo del cambio (opcional, queda en la auditoría)"
            value={reason}
            maxLength={300}
            onChange={(e) => setReason(e.target.value)}
            className="min-h-10 w-full rounded-xl border border-ink-600 bg-ink-900 px-3 text-sm text-frost-50"
          />
        )}
        {ui}
        {error && <Alert tone="error">{error}</Alert>}
        {!items && !error && (
          <p className="flex items-center gap-2 text-sm text-frost-500" role="status">
            <Spinner /> Cargando…
          </p>
        )}
        {items && (
          <Table head={["Juego", "Estado", "Apuesta", "Abiertas", "24 h", "30 días", "Retorno 30 d", ""]}>
            {games.map((g) => {
              const rtp = g.last_30d && g.last_30d.wagered > 0 ? ((g.last_30d.paid / g.last_30d.wagered) * 100).toFixed(1) + " %" : "—";
              return (
                <tr key={g.game_id} data-testid={`game-row-${g.game_id}`}>
                  <td className="py-2.5 pr-3">
                    <span className="text-frost-100">{gameName(g.game_id)}</span>
                    <span className="block text-[0.7rem] text-frost-600">
                      v{g.version} · {g.kind === "sports" ? "deportes" : "casino"}
                    </span>
                  </td>
                  <td className="py-2.5 pr-3">
                    <Badge tone={g.enabled ? "ok" : "muted"}>{g.enabled ? "activo" : "pausado"}</Badge>
                    {g.updated_at && <span className="block text-[0.7rem] text-frost-600">{when(g.updated_at)}</span>}
                  </td>
                  <td className="py-2.5 pr-3 text-frost-300">
                    {credits(g.min_bet)}–{credits(g.max_bet)}
                  </td>
                  <td className="py-2.5 pr-3">{g.open_rounds}</td>
                  <td className="py-2.5 pr-3">{g.last_24h?.rounds ?? 0}</td>
                  <td className="py-2.5 pr-3">{g.last_30d?.rounds ?? 0}</td>
                  <td className="py-2.5 pr-3">{rtp}</td>
                  <td className="py-2.5 text-right">
                    {canManage && (
                      <Button
                        variant={g.enabled ? "danger" : "copper"}
                        className="min-h-9 px-3 text-xs"
                        loading={busy}
                        onClick={() => toggle(g)}
                        aria-label={`${g.enabled ? "Pausar" : "Reactivar"} ${gameName(g.game_id)}`}
                      >
                        {g.enabled ? "Pausar" : "Reactivar"}
                      </Button>
                    )}
                  </td>
                </tr>
              );
            })}
          </Table>
        )}
      </div>
    </Panel>
  );
}
