"use client";

import type { KeyboardEvent } from "react";
import { cx } from "@/components/ui";
import { SELECTIONS, chipText, colorOf, selectionName } from "@/lib/roulette";
import { credits } from "@/lib/money";

/**
 * Mesa tradicional 0-36 en SVG (sin estilos en línea). Horizontal en pantallas anchas y vertical en el teléfono.
 * Las apuestas internas se colocan tocando las líneas e intersecciones; el panel «Apuestas del número» ofrece lo mismo
 * con botones grandes. La mesa solo expresa INTENCIONES: el servidor valida cada apuesta.
 */

type Rect = { x: number; y: number; w: number; h: number };
type Cell = { key: string; rect: Rect; label: string; tone: "red" | "black" | "green" | "felt"; size: number; vertical?: boolean };
type Spot = { key: string; x: number; y: number };

function layout(vertical: boolean) {
  const cells: Cell[] = [];
  const spots: Spot[] = [];
  // u = fila de la mesa (0..11: 1-3, 4-6…), v = posición dentro de la fila (0..2); número = 3u + v + 1
  const W = vertical ? 100 : 68;
  const H = vertical ? 62 : 76;
  const X0 = vertical ? 112 : 62;
  const Y0 = vertical ? 66 : 4;
  const cell = (u: number, v: number): Rect =>
    vertical ? { x: X0 + v * W, y: Y0 + u * H, w: W, h: H } : { x: X0 + u * W, y: Y0 + (2 - v) * H, w: W, h: H };

  cells.push({
    key: "straight:0",
    rect: vertical ? { x: X0, y: 4, w: 3 * W, h: 62 } : { x: 4, y: Y0, w: 58, h: 3 * H },
    label: "0",
    tone: "green",
    size: 26,
  });
  for (let u = 0; u < 12; u++)
    for (let v = 0; v < 3; v++) {
      const n = 3 * u + v + 1;
      cells.push({ key: `straight:${n}`, rect: cell(u, v), label: String(n), tone: colorOf(n), size: 24 });
    }

  const dozens = ["1.ª 12", "2.ª 12", "3.ª 12"];
  const evens: [string, string, "felt" | "red" | "black"][] = [
    ["low", "1–18", "felt"],
    ["even", "PAR", "felt"],
    ["red", "ROJO", "red"],
    ["black", "NEGRO", "black"],
    ["odd", "IMPAR", "felt"],
    ["high", "19–36", "felt"],
  ];
  if (vertical) {
    dozens.forEach((label, i) => cells.push({ key: `dozen${i + 1}`, rect: { x: 58, y: Y0 + i * 4 * H, w: 54, h: 4 * H }, label, tone: "felt", size: 19, vertical: true }));
    evens.forEach(([key, label, tone], i) => cells.push({ key, rect: { x: 4, y: Y0 + i * 2 * H, w: 54, h: 2 * H }, label, tone, size: 18, vertical: true }));
    [1, 2, 3].forEach((c) => cells.push({ key: `column${c}`, rect: { x: X0 + (c - 1) * W, y: Y0 + 12 * H, w: W, h: 58 }, label: "2:1", tone: "felt", size: 19 }));
  } else {
    [1, 2, 3].forEach((c) => cells.push({ key: `column${c}`, rect: { x: X0 + 12 * W, y: Y0 + (3 - c) * H, w: 62, h: H }, label: "2:1", tone: "felt", size: 18 }));
    dozens.forEach((label, i) => cells.push({ key: `dozen${i + 1}`, rect: { x: X0 + i * 4 * W, y: Y0 + 3 * H, w: 4 * W, h: 54 }, label, tone: "felt", size: 19 }));
    evens.forEach(([key, label, tone], i) => cells.push({ key, rect: { x: X0 + i * 2 * W, y: Y0 + 3 * H + 54, w: 2 * W, h: 54 }, label, tone, size: 18 }));
  }

  const center = (rects: Rect[]) => {
    const x1 = Math.min(...rects.map((r) => r.x));
    const x2 = Math.max(...rects.map((r) => r.x + r.w));
    const y1 = Math.min(...rects.map((r) => r.y));
    const y2 = Math.max(...rects.map((r) => r.y + r.h));
    return { x: (x1 + x2) / 2, y: (y1 + y2) / 2 };
  };
  // borde exterior de la fila (donde se juegan transversales y seisenas): abajo en horizontal, izquierda en vertical
  const edge = (u: number) => {
    const r = cell(u, 0);
    return vertical ? { x: r.x, y: r.y + r.h / 2 } : { x: r.x + r.w / 2, y: r.y + r.h };
  };
  // frontera entre el cero y la primera fila, a la altura de la posición v
  const zeroSide = (v: number) => {
    const r = cell(0, v);
    return vertical ? { x: r.x + r.w / 2, y: r.y } : { x: r.x, y: r.y + r.h / 2 };
  };
  const mid = (a: { x: number; y: number }, b: { x: number; y: number }) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  const zeroCorner = (v: number) => mid(zeroSide(v), zeroSide(v + 1));

  for (const s of SELECTIONS.values()) {
    if (s.kind !== "split" && s.kind !== "street" && s.kind !== "corner" && s.kind !== "line") continue;
    const nums = s.numbers;
    const at = (n: number) => cell(Math.floor((n - 1) / 3), (n - 1) % 3);
    let point: { x: number; y: number };
    if (nums[0] === 0) {
      if (s.kind === "split") point = zeroSide(nums[1] - 1);
      else if (s.kind === "street") point = zeroCorner(nums[2] === 2 ? 0 : 1);
      else {
        const e = edge(0);
        point = vertical ? { x: e.x, y: zeroSide(0).y } : { x: zeroSide(0).x, y: e.y };
      }
    } else if (s.kind === "street") point = edge(Math.floor((nums[0] - 1) / 3));
    else if (s.kind === "line") point = mid(edge(Math.floor((nums[0] - 1) / 3)), edge(Math.floor((nums[0] - 1) / 3) + 1));
    else point = center(nums.map(at));
    spots.push({ key: s.key, ...point });
  }

  const width = vertical ? X0 + 3 * W + 4 : X0 + 12 * W + 66;
  const height = vertical ? Y0 + 12 * H + 62 : Y0 + 3 * H + 112;
  return { cells, spots, width, height };
}

const HORIZONTAL = layout(false);
const VERTICAL = layout(true);

const onKey = (fn: () => void) => (e: KeyboardEvent) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    fn();
  }
};

function Chip({ x, y, amount }: { x: number; y: number; amount: number }) {
  return (
    <g className="rl-chip" data-tier={amount >= 5000 ? 4 : amount >= 1000 ? 3 : amount >= 500 ? 2 : 1} aria-hidden="true">
      <circle cx={x} cy={y + 2.5} r={17} className="rl-chip-shadow" />
      <circle cx={x} cy={y} r={17} className="rl-chip-body" />
      <circle cx={x} cy={y} r={13.5} className="rl-chip-ring" />
      <circle cx={x} cy={y} r={10.5} className="rl-chip-center" />
      <text x={x} y={y + 4} textAnchor="middle" className="rl-chip-text">
        {chipText(amount)}
      </text>
    </g>
  );
}

export function BettingTable({
  vertical,
  bets,
  disabled,
  winner,
  onPick,
}: {
  vertical: boolean;
  bets: Record<string, number>;
  disabled: boolean;
  winner: number | null;
  onPick: (key: string) => void;
}) {
  const { cells, spots, width, height } = vertical ? VERTICAL : HORIZONTAL;
  const pick = (key: string) => () => {
    if (!disabled) onPick(key);
  };
  const label = (key: string) => `${selectionName(key)}${bets[key] ? `: ${credits(bets[key])} créditos apostados` : ""}`;
  const anchor = new Map<string, { x: number; y: number }>();
  // en las apuestas externas la ficha va hacia una esquina para no tapar el texto; en los números, al centro
  cells.forEach((c) =>
    anchor.set(
      c.key,
      c.key.startsWith("straight:") ? { x: c.rect.x + c.rect.w / 2, y: c.rect.y + c.rect.h / 2 } : { x: c.rect.x + c.rect.w - 21, y: c.rect.y + c.rect.h - 21 },
    ),
  );
  spots.forEach((s) => anchor.set(s.key, s));

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className={cx("rl-table", vertical ? "rl-table--v" : "rl-table--h")}
      data-testid="betting-table"
      data-layout={vertical ? "vertical" : "horizontal"}
      aria-label="Mesa de apuestas de ruleta europea"
      role="group"
    >
      {cells.map((c) => {
        const won = winner !== null && !!SELECTIONS.get(c.key)?.numbers.includes(winner);
        const cxm = c.rect.x + c.rect.w / 2;
        const cym = c.rect.y + c.rect.h / 2;
        return (
          <g
            key={c.key}
            role="button"
            tabIndex={disabled ? -1 : 0}
            aria-label={label(c.key)}
            aria-disabled={disabled}
            data-sel={c.key}
            data-amount={bets[c.key] ?? 0}
            data-won={won}
            className="rl-cell"
            data-tone={c.tone}
            onClick={pick(c.key)}
            onKeyDown={onKey(pick(c.key))}
          >
            <rect x={c.rect.x} y={c.rect.y} width={c.rect.w} height={c.rect.h} rx={3} />
            <text x={cxm} y={cym + c.size * 0.36} textAnchor="middle" fontSize={c.size} transform={c.vertical ? `rotate(-90 ${cxm} ${cym})` : undefined}>
              {c.label}
            </text>
          </g>
        );
      })}
      {spots.map((s) => (
        <g
          key={s.key}
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-label={label(s.key)}
          aria-disabled={disabled}
          data-sel={s.key}
          data-amount={bets[s.key] ?? 0}
          className="rl-spot"
          onClick={pick(s.key)}
          onKeyDown={onKey(pick(s.key))}
        >
          <circle cx={s.x} cy={s.y} r={11} className="rl-spot-hit" />
          <circle cx={s.x} cy={s.y} r={5} className="rl-spot-dot" />
          <title>{selectionName(s.key)}</title>
        </g>
      ))}
      {Object.entries(bets).map(([key, amount]) => {
        const a = anchor.get(key);
        return a ? <Chip key={key} x={a.x} y={a.y} amount={amount} /> : null;
      })}
    </svg>
  );
}
