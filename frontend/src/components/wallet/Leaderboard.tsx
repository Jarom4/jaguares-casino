"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/SessionContext";
import { Alert, Badge, Button, Card, Spinner, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { credits } from "@/lib/money";
import type { Ranking, RankingRow } from "@/lib/types";

const PAGE = 20;

export function Leaderboard() {
  const me = useMe();
  const [rows, setRows] = useState<RankingRow[]>([]);
  const [info, setInfo] = useState<Ranking["me"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);

  const load = useCallback(async (offset: number) => {
    try {
      const r = await api<Ranking>(`/api/v1/wallet/leaderboard?limit=${PAGE}&offset=${offset}`);
      setRows((prev) => (offset === 0 ? r.items : [...prev, ...r.items]));
      setInfo(r.me);
      setMore(r.items.length === PAGE);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar la clasificación.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(0);
  }, [load]);

  if (loading)
    return (
      <p className="flex items-center gap-3 text-sm text-frost-500" role="status">
        <Spinner /> Cargando la clasificación…
      </p>
    );

  return (
    <div className="space-y-5">
      {error && <Alert tone="error">{error}</Alert>}
      {info && (
        <Card as="div" className="p-5">
          {info.net_worth === null ? (
            <p className="text-sm text-frost-300">Tu cuenta no participa en la clasificación (no tiene billetera de jugador).</p>
          ) : info.visible ? (
            <p className="text-sm text-frost-300" data-testid="my-rank">
              Tu posición: <span className="font-display text-xl font-semibold text-cyan-300">#{info.rank}</span> con{" "}
              <span className="font-medium text-frost-50">{credits(info.net_worth)}</span> de patrimonio.
            </p>
          ) : (
            <p className="text-sm text-frost-300">Tu perfil es privado: no apareces en la clasificación. Patrimonio: {credits(info.net_worth)}.</p>
          )}
        </Card>
      )}
      <Card as="section" className="p-0">
        {rows.length === 0 ? (
          <p className="p-5 text-sm text-frost-500">Todavía no hay jugadores en la clasificación.</p>
        ) : (
          <ol aria-label="Clasificación por patrimonio total" className="divide-y divide-ink-700">
            {rows.map((r) => (
              <li
                key={`${r.rank}-${r.alias}`}
                data-testid="leaderboard-row"
                className={cx("flex items-center justify-between gap-3 px-4 py-3 text-sm sm:px-5", me?.alias === r.alias && "bg-cyan-500/5")}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className={cx("w-8 shrink-0 text-right font-display font-semibold tabular-nums", r.rank <= 3 ? "text-copper-300" : "text-frost-500")}>{r.rank}</span>
                  <span className="truncate font-medium text-frost-100">{r.alias}</span>
                  {me?.alias === r.alias && <Badge tone="cyan">tú</Badge>}
                </div>
                <span className="shrink-0 font-mono tabular-nums text-frost-50">{credits(r.net_worth)}</span>
              </li>
            ))}
          </ol>
        )}
      </Card>
      {more && (
        <Button variant="ghost" className="w-full" onClick={() => load(rows.length)}>
          Ver más
        </Button>
      )}
      <p className="text-xs leading-relaxed text-frost-600">
        La clasificación usa el patrimonio total (disponible + reservado + excedente). No incluye cuentas de prueba del sistema, cerradas ni suspendidas, y solo muestra perfiles públicos.
      </p>
    </div>
  );
}
