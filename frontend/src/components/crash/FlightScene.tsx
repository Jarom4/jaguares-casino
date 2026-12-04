"use client";

/**
 * Escena de vuelo de Crash. NO es fuente de verdad ni decide nada.
 *
 * En vuelo dibuja M(t) = 1.003^(t / 50 ms) con la hora estimada a partir del reloj del SERVIDOR (un poco retrasada para
 * no adelantarse). Cuando el servidor CONFIRMA un cierre (cobro o caída), el avión no salta ni desaparece: recorre desde
 * donde se ve hasta el multiplicador confirmado y se detiene exactamente ahí. Si el dibujo se hubiera adelantado,
 * retrocede hasta el valor confirmado: manda el servidor.
 *
 * El lienzo publica en `data-*` el estado, el valor representado y la posición del avión (para poder probarlo).
 */

import { useEffect, useRef } from "react";
import { PLANE_RATIO, planeSprite, type PlaneTone } from "./plane";

export const curveAt = (ms: number): number => Math.floor(100 * Math.pow(1.003, Math.floor(Math.max(0, ms) / 50)));
/** Primer instante en que la curva (en pasos de 50 ms, como en el servidor) muestra al menos `x100`. */
export const msFor = (x100: number): number => {
  if (x100 <= 100) return 0;
  let n = Math.max(0, Math.floor(Math.log(x100 / 100) / Math.log(1.003)) - 2);
  while (Math.floor(100 * Math.pow(1.003, n)) < x100) n++;
  return n * 50;
};

/** parked: sin ronda · countdown · flying · cashed/crashed: cierre CONFIRMADO · holding: auto-cobro por confirmar */
export type SceneMode = "parked" | "countdown" | "flying" | "cashed" | "crashed" | "holding";

type Props = {
  roundKey: string;
  mode: SceneMode;
  clock: () => number; // ms desde el despegue (estimado)
  targetX100: number | null; // multiplicador confirmado por el servidor (o el objetivo del auto-cobro en espera)
  countdown: () => number; // 0..1: avance de la cuenta atrás
  reduced: boolean;
  onValue: (x100: number) => void;
  onArrive: (roundKey: string) => void;
};

const PLOT = { left: 46, right: 20, top: 22, topNarrow: 38, bottom: 26 };
const HEAD_X = 0.8; // el avión nunca pasa del 80 % del ancho útil…
const HEAD_Y = 0.72; // …ni del 72 % del alto útil: queda sitio para dibujarlo entero y para las cifras

type Flight = {
  key: string;
  ms: number; // posición dibujada
  tween: { from: number; to: number; start: number; duration: number; target: number; mode: SceneMode } | null;
  arrivedAt: number | null;
};

const ease = (t: number) => 1 - Math.pow(1 - t, 3);

export function FlightScene({ roundKey, mode, clock, targetX100, countdown, reduced, onValue, onArrive }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const flight = useRef<Flight>({ key: "", ms: 0, tween: null, arrivedAt: null });
  const ghost = useRef<{ image: HTMLCanvasElement; start: number } | null>(null); // la ronda anterior, desvaneciéndose
  const sky = useRef<{ key: string; image: HTMLCanvasElement; stars: HTMLCanvasElement } | null>(null);
  const live = useRef({ clock, countdown, onValue, onArrive });
  live.current = { clock, countdown, onValue, onArrive };

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const f = flight.current;
    const now0 = performance.now();

    if (f.key !== roundKey) {
      // ronda nueva: la anterior no se borra de golpe, se desvanece
      if (f.key && el.width && !reduced) {
        const copy = document.createElement("canvas");
        copy.width = el.width;
        copy.height = el.height;
        copy.getContext("2d")?.drawImage(el, 0, 0);
        ghost.current = { image: copy, start: now0 };
      }
      f.key = roundKey;
      f.ms = 0;
      f.tween = null;
      f.arrivedAt = null;
    }

    const closing = mode === "cashed" || mode === "crashed" || mode === "holding";
    if (closing && targetX100) {
      const goal = msFor(targetX100);
      if (!f.tween || f.tween.target !== targetX100 || f.tween.mode !== mode) {
        const alreadyThere = f.tween?.target === targetX100 && f.arrivedAt !== null; // «en espera» → confirmado
        // sin dibujo previo (p. ej. al recargar) o con movimiento reducido se muestra directamente el punto final
        const jump = reduced || (f.ms === 0 && !f.tween);
        const from = jump || alreadyThere ? goal : f.ms;
        const distance = Math.abs(goal - from);
        f.tween = { from, to: goal, start: now0, duration: jump || alreadyThere ? 0 : Math.min(1_600, Math.max(750, distance * 2.4)), target: targetX100, mode };
        f.arrivedAt = null;
      }
    } else f.tween = null;

    const backdrop = (w: number, h: number, ratio: number) => {
      const key = `${w}x${h}x${ratio}`;
      if (sky.current?.key === key) return sky.current;
      const image = document.createElement("canvas");
      image.width = Math.round(w * ratio);
      image.height = Math.round(h * ratio);
      const ctx = image.getContext("2d");
      if (ctx) {
        ctx.scale(ratio, ratio);
        const base = ctx.createLinearGradient(0, 0, 0, h);
        base.addColorStop(0, "#050a14");
        base.addColorStop(0.62, "#0a1a28");
        base.addColorStop(1, "#11202b");
        ctx.fillStyle = base;
        ctx.fillRect(0, 0, w, h);
        const horizon = ctx.createRadialGradient(w * 0.18, h * 1.12, 0, w * 0.18, h * 1.12, w * 0.75);
        horizon.addColorStop(0, "rgba(31,157,110,0.34)");
        horizon.addColorStop(1, "rgba(31,157,110,0)");
        ctx.fillStyle = horizon;
        ctx.fillRect(0, 0, w, h);
        const glow = ctx.createRadialGradient(w * 0.82, h * 0.08, 0, w * 0.82, h * 0.08, w * 0.6);
        glow.addColorStop(0, "rgba(214,178,102,0.17)");
        glow.addColorStop(1, "rgba(214,178,102,0)");
        ctx.fillStyle = glow;
        ctx.fillRect(0, 0, w, h);
      }
      const stars = document.createElement("canvas"); // capa repetible, la única que se desplaza
      stars.width = image.width;
      stars.height = image.height;
      const starCtx = stars.getContext("2d");
      if (starCtx) {
        starCtx.scale(ratio, ratio);
        for (let i = 0; i < 90; i++) {
          // estrellas en posiciones fijas calculadas (sin azar)
          const x = (i * 97.31 + ((i * i) % 53) * 11) % w;
          const y = (i * 53.77 + ((i * 7) % 31) * 9) % (h * 0.78);
          starCtx.fillStyle = `rgba(234,249,255,${0.14 + (i % 5) * 0.07})`;
          starCtx.fillRect(x, y, i % 11 === 0 ? 2 : 1, i % 11 === 0 ? 2 : 1);
        }
      }
      if (ctx) {
        ctx.fillStyle = "rgba(255,255,255,0.025)"; // siluetas lejanas
        ctx.beginPath();
        ctx.moveTo(0, h);
        for (let x = 0; x <= w + 40; x += 40) ctx.lineTo(x, h - 34 - 16 * Math.abs(Math.sin(x / 91)) - 8 * Math.abs(Math.sin(x / 37)));
        ctx.lineTo(w, h);
        ctx.fill();
      }
      sky.current = { key, image, stars };
      return sky.current;
    };

    const draw = (now: number) => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return false;
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      if (el.width !== Math.round(w * ratio) || el.height !== Math.round(h * ratio)) {
        el.width = Math.round(w * ratio);
        el.height = Math.round(h * ratio);
      }
      const ctx = el.getContext("2d");
      if (!ctx) return false;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

      // ------------------------------------------------------------ posición dibujada
      let value = 100;
      let progress = 1;
      if (mode === "flying") {
        f.ms = Math.max(f.ms, live.current.clock()); // nunca retrocede en vuelo aunque el reloj se recalibre
        value = curveAt(f.ms);
      } else if (f.tween) {
        const t = f.tween;
        progress = t.duration ? Math.min(1, (now - t.start) / t.duration) : 1;
        f.ms = t.from + (t.to - t.from) * ease(progress);
        value = progress >= 1 ? t.target : t.to >= t.from ? Math.min(t.target, curveAt(f.ms)) : Math.max(t.target, curveAt(f.ms));
        if (progress >= 1 && f.arrivedAt === null) {
          f.arrivedAt = now;
          live.current.onArrive(roundKey);
        }
      } else f.ms = 0;
      live.current.onValue(value);

      const flown = f.ms;
      const exact = f.tween && progress >= 1 ? f.tween.target / 100 : Math.pow(1.003, flown / 50);
      const xMax = Math.max(8_000, flown / HEAD_X);
      const yMax = Math.max(2, 1 + (exact - 1) / HEAD_Y);
      const left = PLOT.left;
      const right = w - PLOT.right;
      const top = w < 460 ? PLOT.topNarrow : PLOT.top;
      const bottom = h - PLOT.bottom;
      const px = (ms: number) => left + (ms / xMax) * (right - left);
      const py = (m: number) => bottom - ((m - 1) / (yMax - 1)) * (bottom - top);

      // ------------------------------------------------------------ cielo y ejes
      ctx.clearRect(0, 0, w, h);
      const layers = backdrop(w, h, ratio);
      const drift = reduced ? 0 : (flown * 0.006) % w; // paralaje suave mientras avanza
      ctx.drawImage(layers.image, 0, 0, w, h);
      ctx.drawImage(layers.stars, -drift, 0, w, h);
      if (drift) ctx.drawImage(layers.stars, w - drift, 0, w, h);

      ctx.font = "600 11px ui-sans-serif, system-ui, sans-serif";
      ctx.lineWidth = 1;
      const stepY = [0.25, 0.5, 1, 2, 5, 10, 25, 50, 100, 250, 500].find((s) => (yMax - 1) / s <= 4.5) ?? 500;
      for (let m = 1; m <= yMax + 1e-9; m += stepY) {
        ctx.strokeStyle = "rgba(180,210,230,0.09)";
        ctx.beginPath();
        ctx.moveTo(left, py(m));
        ctx.lineTo(right, py(m));
        ctx.stroke();
        ctx.fillStyle = "#93a6b9";
        ctx.textAlign = "right";
        ctx.fillText(`${Number(m.toFixed(2))}×`, left - 6, py(m) + 4);
      }
      const stepX = [2, 4, 5, 10, 20, 30, 60].find((s) => xMax / 1000 / s <= 5) ?? 60;
      ctx.fillStyle = "#93a6b9";
      for (let s = 0; s * 1000 <= xMax; s += stepX) {
        ctx.textAlign = s === 0 ? "left" : "center";
        ctx.fillText(`${s}s`, px(s * 1000), h - 8);
      }
      ctx.strokeStyle = "rgba(180,210,230,0.28)";
      ctx.beginPath();
      ctx.moveTo(left, top - 8);
      ctx.lineTo(left, bottom);
      ctx.lineTo(right + 6, bottom);
      ctx.stroke();

      // ------------------------------------------------------------ trayectoria
      const done = f.tween !== null && progress >= 1;
      const tone: PlaneTone = f.tween?.mode === "cashed" && done ? "cashed" : f.tween?.mode === "crashed" && done ? "crashed" : mode === "cashed" ? "cashed" : "flight";
      const color = tone === "cashed" ? "#3fe0a5" : tone === "crashed" ? "#ff6f6f" : "#f0d696";
      const tipX = px(flown);
      const tipY = py(exact);
      if (flown > 0) {
        const points: [number, number][] = [];
        for (let i = 0; i < 80; i++) {
          const ms = (flown * i) / 80;
          points.push([px(ms), py(Math.min(exact, Math.pow(1.003, ms / 50)))]);
        }
        points.push([tipX, tipY]);
        const trace = () => {
          ctx.beginPath();
          points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        };
        for (const [offset, alpha] of [[0, 0.1], [0.45, 0.07]] as const) {
          // relleno en dos capas translúcidas (sin degradados nuevos en cada cuadro)
          trace();
          ctx.lineTo(tipX, bottom - (bottom - tipY) * offset);
          ctx.lineTo(left, bottom);
          ctx.closePath();
          ctx.globalAlpha = alpha;
          ctx.fillStyle = color;
          ctx.fill();
        }
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        for (const [width, alpha, paint] of [[12, 0.14, color], [6, 0.35, color], [3, 1, color], [1.1, 0.85, "#f4feff"]] as const) {
          trace();
          ctx.globalAlpha = alpha;
          ctx.lineWidth = width;
          ctx.strokeStyle = paint;
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }

      // ------------------------------------------------------------ avión
      const length = Math.max(58, Math.min(96, w * 0.13));
      const back = flown > 0 ? Math.max(0, flown - xMax * 0.05) : 0;
      const slope = flown > 0 ? Math.atan2(tipY - py(Math.pow(1.003, back / 50)), Math.max(1, tipX - px(back))) : 0;
      let angle = Math.max(-0.62, Math.min(0, slope));
      let planeX = tipX;
      let planeY = tipY;
      const sinceArrival = f.arrivedAt === null ? 0 : now - f.arrivedAt;
      if (mode === "parked" || mode === "countdown") {
        planeX = left + length * 0.55;
        planeY = bottom - length * PLANE_RATIO * 0.42 + (reduced ? 0 : Math.sin(now / 420) * 1.4);
        angle = 0;
        if (mode === "countdown") {
          ctx.strokeStyle = "rgba(255,217,140,0.9)"; // barra de despegue
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.moveTo(left + 4, bottom - 2);
          ctx.lineTo(left + 4 + length * 1.4 * live.current.countdown(), bottom - 2);
          ctx.stroke();
        }
      } else if (tone === "crashed") {
        // el avión NO desaparece: pierde altura, inclina el morro y queda a la vista en el punto de la caída
        const k = reduced ? 1 : ease(Math.min(1, sinceArrival / 700));
        angle = angle + (0.42 - angle) * k;
        planeY = tipY + 6 * k;
      } else if (!done && !reduced) planeY += Math.sin(now / 170) * 1.2;

      const inFlight = mode === "flying" || (f.tween !== null && !done);
      if (inFlight && flown > 0) {
        const flicker = reduced ? 0 : Math.sin(now / 46) * 3 + Math.sin(now / 23) * 1.5;
        ctx.save();
        ctx.translate(planeX, planeY);
        ctx.rotate(angle);
        const tail = -length * 0.47;
        for (const [size, paint, alpha] of [[1, "#b8913f", 0.55], [0.68, "#ffd08a", 0.85], [0.36, "#fff6e4", 1]] as const) {
          ctx.globalAlpha = alpha;
          ctx.fillStyle = paint;
          ctx.beginPath();
          ctx.moveTo(tail, -4 * size);
          ctx.lineTo(tail - (length * 0.42 + flicker) * size, 1);
          ctx.lineTo(tail, 5 * size);
          ctx.fill();
        }
        ctx.restore();
        ctx.globalAlpha = 1;
      }
      ctx.save();
      ctx.translate(planeX, planeY);
      ctx.rotate(angle);
      ctx.drawImage(planeSprite(length, tone), -length / 2, -(length * PLANE_RATIO) / 2, length, length * PLANE_RATIO);
      ctx.restore();

      // ------------------------------------------------------------ marca del punto confirmado
      if (done && f.tween && (tone === "cashed" || tone === "crashed")) {
        const pulse = reduced ? 1 : Math.min(1, sinceArrival / 900);
        if (pulse < 1) {
          ctx.strokeStyle = color;
          ctx.globalAlpha = 1 - pulse;
          ctx.lineWidth = 3;
          for (const r of [14 + pulse * 34, 6 + pulse * 20]) {
            ctx.beginPath();
            ctx.arc(tipX, tipY, r, 0, Math.PI * 2);
            ctx.stroke();
          }
          ctx.globalAlpha = 1;
        }
        if (tone === "crashed") {
          for (let i = 1; i <= 4; i++) {
            ctx.fillStyle = `rgba(190,180,185,${0.26 - i * 0.045})`; // humo quieto
            ctx.beginPath();
            ctx.arc(planeX - length * (0.34 + i * 0.17), planeY - i * 7, 4 + i * 2.2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
        ctx.setLineDash([4, 5]);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(left, tipY);
        ctx.lineTo(tipX - length * 0.6, tipY);
        ctx.moveTo(tipX, tipY + length * 0.34);
        ctx.lineTo(tipX, bottom);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(tipX, bottom, 4, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        const label = `${tone === "cashed" ? "Retiraste" : "Cayó"} en ${(f.tween.target / 100).toFixed(2)}×`;
        ctx.font = "700 12px ui-sans-serif, system-ui, sans-serif";
        const width = ctx.measureText(label).width + 18;
        const lx = Math.max(left + 4, Math.min(right - width, tipX - width / 2));
        const ly = Math.min(bottom - 28, tipY + length * 0.42);
        ctx.fillStyle = "rgba(5,10,16,0.92)";
        ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.roundRect(lx, ly, width, 22, 11);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#f4feff";
        ctx.textAlign = "center";
        ctx.fillText(label, lx + width / 2, ly + 15);
      }

      if (ghost.current) {
        const age = (now - ghost.current.start) / 650;
        if (age >= 1) ghost.current = null;
        else {
          ctx.globalAlpha = 1 - age;
          ctx.drawImage(ghost.current.image, 0, 0, w, h);
          ctx.globalAlpha = 1;
        }
      }

      const d = el.dataset;
      d.state = f.tween ? (done ? f.tween.mode : "landing") : mode;
      d.value = String(value);
      d.plane = `${planeX.toFixed(1)},${planeY.toFixed(1)},${length.toFixed(1)},${angle.toFixed(3)}`;
      d.scale = `${xMax.toFixed(1)},${yMax.toFixed(5)},${left},${right},${top},${bottom}`;

      // ¿queda algo por animar?
      return mode === "flying" || mode === "countdown" || mode === "parked" || ghost.current !== null || (f.tween !== null && (!done || sinceArrival < 950));
    };

    let frame = 0;
    let timer = 0;
    let stopped = false;
    if (reduced) {
      // sin animaciones: la información se actualiza cuatro veces por segundo
      draw(performance.now());
      if (mode === "flying" || mode === "countdown") timer = window.setInterval(() => draw(performance.now()), 250);
    } else {
      const loop = () => {
        if (stopped) return;
        if (draw(performance.now())) frame = requestAnimationFrame(loop);
      };
      loop();
    }
    // pestaña oculta: al llegar la hora el estado final queda aplicado aunque no haya cuadros
    const settle = f.tween ? window.setTimeout(() => draw(performance.now()), f.tween.duration + 120) : 0;
    const observer = new ResizeObserver(() => draw(performance.now()));
    observer.observe(el);
    return () => {
      stopped = true;
      cancelAnimationFrame(frame);
      window.clearInterval(timer);
      window.clearTimeout(settle);
      observer.disconnect();
    };
  }, [roundKey, mode, targetX100, reduced]);

  return <canvas ref={canvas} className="cr-canvas" data-testid="curve" role="img" aria-label="Vuelo del avión según el multiplicador" />;
}
