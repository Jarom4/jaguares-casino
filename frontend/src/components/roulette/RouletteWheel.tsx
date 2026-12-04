"use client";

import { useCallback, useEffect, useRef } from "react";
import { WHEEL_ORDER, colorOf } from "@/lib/roulette";
import { Wheel3D, type WheelView } from "@/components/roulette/Wheel3D";

/**
 * Rueda europea en 3D dibujada en un lienzo (proyección en perspectiva propia, sin librerías ni estilos en línea).
 * SOLO presenta el número que YA decidió el servidor: `spin.number` fija dónde termina la bola. La trayectoria es
 * determinista (sin Math.random) y la animación nunca cambia el resultado.
 */

export type Spin = { id: string; number: number } | null;

const TAU = Math.PI * 2;
const STEP = TAU / WHEEL_ORDER.length;
export const SPIN_MS = 5200;

const SIZE_W = 720;
const SIZE_H = 520;
const CAM = 1500; // distancia de la cámara
const TILT = 0.92; // inclinación de la mesa respecto a la cámara (radianes)
const R = 318;

type P = { x: number; y: number; s: number };
/** Punto del mundo (radio, ángulo, altura) -> pantalla. Ángulo 0 = arriba (al fondo); crece en sentido horario. */
function project(r: number, a: number, h = 0): P {
  const wx = r * Math.sin(a);
  const wy = -r * Math.cos(a); // negativo = al fondo
  const y = wy * Math.cos(TILT) - h * Math.sin(TILT);
  const depth = wy * Math.sin(TILT) + h * Math.cos(TILT);
  const s = CAM / (CAM - depth);
  return { x: SIZE_W / 2 + wx * s, y: SIZE_H / 2 + 6 + y * s, s };
}

function ringPath(ctx: CanvasRenderingContext2D, r: number, h: number, steps = 120) {
  for (let i = 0; i <= steps; i++) {
    const p = project(r, (i / steps) * TAU, h);
    if (i === 0) ctx.moveTo(p.x, p.y);
    else ctx.lineTo(p.x, p.y);
  }
}

function disc(ctx: CanvasRenderingContext2D, r: number, h: number, fill: string | CanvasGradient) {
  ctx.beginPath();
  ringPath(ctx, r, h);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
}

/** Corona entre dos radios (cada uno a su altura): permite superficies inclinadas. */
function band(ctx: CanvasRenderingContext2D, r1: number, h1: number, r2: number, h2: number, fill: string | CanvasGradient) {
  ctx.beginPath();
  ringPath(ctx, r1, h1);
  for (let i = 120; i >= 0; i--) {
    const p = project(r2, (i / 120) * TAU, h2);
    ctx.lineTo(p.x, p.y);
  }
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill("evenodd");
}

function sector(ctx: CanvasRenderingContext2D, a0: number, a1: number, r1: number, h1: number, r2: number, h2: number, fill: string) {
  ctx.beginPath();
  for (let i = 0; i <= 4; i++) {
    const p = project(r1, a0 + ((a1 - a0) * i) / 4, h1);
    if (i === 0) ctx.moveTo(p.x, p.y);
    else ctx.lineTo(p.x, p.y);
  }
  for (let i = 4; i >= 0; i--) {
    const p = project(r2, a0 + ((a1 - a0) * i) / 4, h2);
    ctx.lineTo(p.x, p.y);
  }
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
}

function metal(ctx: CanvasRenderingContext2D, a: string, b: string, c: string): CanvasGradient {
  const g = ctx.createLinearGradient(SIZE_W * 0.18, SIZE_H * 0.1, SIZE_W * 0.82, SIZE_H * 0.92);
  g.addColorStop(0, a);
  g.addColorStop(0.45, b);
  g.addColorStop(0.62, c);
  g.addColorStop(1, a);
  return g;
}

const POCKET_FILL = { red: "#b3202c", black: "#121419", green: "#0e8a54" } as const;

const NUM_OUT = R - 70;
const NUM_IN = R - 112;
const POCKET_IN = R - 150;

/** Capa fija: sombra, canto, aro de madera y pista (no giran). */
function drawBase(ctx: CanvasRenderingContext2D) {

  // sombra proyectada sobre la mesa
  const shadow = ctx.createRadialGradient(SIZE_W / 2, SIZE_H / 2 + 70, 60, SIZE_W / 2, SIZE_H / 2 + 70, 360);
  shadow.addColorStop(0, "rgba(0,0,0,0.65)");
  shadow.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = shadow;
  ctx.fillRect(0, 0, SIZE_W, SIZE_H);

  // canto del tazón (espesor visible)
  for (let h = -46; h < 20; h += 2) disc(ctx, R, h, h < -30 ? "#150c07" : "#241309");
  // aro exterior de madera y cobre
  disc(ctx, R, 22, metal(ctx, "#2a160b", "#6a3a1d", "#3b2010"));
  band(ctx, R - 2, 22, R - 9, 25, metal(ctx, "#7a4a28", "#f2bd92", "#8c5530"));
  // pista de la bola (cóncava)
  band(ctx, R - 24, 24, R - 62, 4, metal(ctx, "#120b07", "#3d2414", "#1b100a"));
  band(ctx, R - 62, 4, R - 70, 8, metal(ctx, "#6d7985", "#eef6fb", "#7c8894"));
  // deflectores metálicos de la pista (fijos)
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * TAU + STEP;
    sector(ctx, a - 0.012, a + 0.012, R - 34, 22, R - 52, 12, "#d9e3ea");
  }

}

/** Parte que gira: casillas, separadores y números. */
function drawRing(ctx: CanvasRenderingContext2D, rotation: number, highlight: number | null) {
  WHEEL_ORDER.forEach((n, i) => {
    const mid = rotation + i * STEP;
    const a0 = mid - STEP / 2;
    const a1 = mid + STEP / 2;
    const color = colorOf(n);
    sector(ctx, a0, a1, NUM_OUT, 9, NUM_IN, 4, POCKET_FILL[color]);
    // casillas donde descansa la bola (hundidas)
    sector(ctx, a0, a1, NUM_IN, 4, POCKET_IN, -9, color === "red" ? "#6d131b" : color === "black" ? "#08090c" : "#085434");
    if (highlight === n) sector(ctx, a0, a1, NUM_OUT, 10, NUM_IN, 5, "rgba(240,214,150,0.55)");
  });
  // separadores entre casillas
  ctx.strokeStyle = "#cfd9e1";
  ctx.lineWidth = 1.4;
  for (let i = 0; i < WHEEL_ORDER.length; i++) {
    const a = rotation + i * STEP + STEP / 2;
    const p0 = project(NUM_OUT, a, 11);
    const p1 = project(NUM_IN, a, 7);
    const p2 = project(POCKET_IN, a, -4);
    ctx.beginPath();
    ctx.moveTo(p0.x, p0.y);
    ctx.lineTo(p1.x, p1.y);
    ctx.lineTo(p2.x, p2.y);
    ctx.stroke();
  }
  // números, orientados hacia el centro y con la perspectiva de la mesa
  WHEEL_ORDER.forEach((n, i) => {
    const a = rotation + i * STEP;
    const mid = (NUM_OUT + NUM_IN) / 2;
    const c = project(mid, a, 8);
    const t = project(mid, a + 0.03, 8);
    const u = project(mid + 10, a, 8.5);
    const ux = (t.x - c.x) / (mid * 0.03);
    const uy = (t.y - c.y) / (mid * 0.03);
    const vx = (c.x - u.x) / 10;
    const vy = (c.y - u.y) / 10;
    ctx.save();
    ctx.setTransform(ctx.getTransform().multiply(new DOMMatrix([ux, uy, vx, vy, c.x, c.y])));
    ctx.fillStyle = "#ffffff";
    ctx.font = "700 19px ui-sans-serif, system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(n), 0, 0);
    ctx.restore();
  });
  band(ctx, NUM_OUT + 2, 11, NUM_OUT - 3, 11, metal(ctx, "#8c5530", "#f2bd92", "#8c5530"));
  band(ctx, POCKET_IN + 3, -6, POCKET_IN - 4, -4, metal(ctx, "#8c5530", "#f2bd92", "#8c5530"));

}

/** Capa fija: cono central (simétrico, se ve igual en cualquier giro). */
function drawCone(ctx: CanvasRenderingContext2D) {
  const cone = [
    [POCKET_IN - 4, -4],
    [120, 10],
    [78, 24],
    [42, 34],
  ] as const;
  for (let i = 0; i < cone.length - 1; i++) {
    band(ctx, cone[i][0], cone[i][1], cone[i + 1][0], cone[i + 1][1], i % 2 === 0 ? metal(ctx, "#1c1009", "#5c3318", "#22130a") : metal(ctx, "#2b180c", "#7a4522", "#2b180c"));
  }
  disc(ctx, 42, 34, metal(ctx, "#6a3d20", "#f2bd92", "#7a4a28"));
}

/** Torreta con sus brazos (gira). */
function drawTurret(ctx: CanvasRenderingContext2D, rotation: number) {
  for (let k = 0; k < 4; k++) {
    const a = rotation + (k * TAU) / 4;
    const from = project(12, a, 62);
    const to = project(92, a, 40);
    ctx.lineCap = "round";
    ctx.strokeStyle = "#9aa8b4";
    ctx.lineWidth = 8;
    ctx.beginPath();
    ctx.moveTo(from.x, from.y);
    ctx.lineTo(to.x, to.y);
    ctx.stroke();
    ctx.fillStyle = "#eef6fb";
    ctx.beginPath();
    ctx.arc(to.x, to.y, 8 * to.s, 0, TAU);
    ctx.fill();
  }
  for (let h = 34; h <= 66; h += 2) disc(ctx, 22 - (h - 34) * 0.38, h, metal(ctx, "#59636d", "#fbf8f1", "#6d7985"));
}

type Layers = { width: number; base: HTMLCanvasElement; cone: HTMLCanvasElement };

function buildLayers(width: number, height: number, dpr: number): Layers {
  const make = (paint: (c: CanvasRenderingContext2D) => void) => {
    const layer = document.createElement("canvas");
    layer.width = width;
    layer.height = height;
    const c = layer.getContext("2d")!;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    paint(c);
    return layer;
  };
  return { width, base: make(drawBase), cone: make(drawCone) };
}

function drawWheel(ctx: CanvasRenderingContext2D, layers: Layers, rotation: number, highlight: number | null) {
  ctx.clearRect(0, 0, SIZE_W, SIZE_H);
  ctx.drawImage(layers.base, 0, 0, SIZE_W, SIZE_H);
  drawRing(ctx, rotation, highlight);
  ctx.drawImage(layers.cone, 0, 0, SIZE_W, SIZE_H);
  drawTurret(ctx, rotation);
}

function drawBall(ctx: CanvasRenderingContext2D, r: number, angle: number, height: number) {
  const shadow = project(r + 3, angle + 0.012, height - 7);
  ctx.fillStyle = "rgba(0,0,0,0.45)";
  ctx.beginPath();
  ctx.ellipse(shadow.x, shadow.y + 3, 11 * shadow.s, 7 * shadow.s, 0, 0, TAU);
  ctx.fill();
  const p = project(r, angle, height + 8);
  const radius = 11.5 * p.s;
  const g = ctx.createRadialGradient(p.x - radius * 0.35, p.y - radius * 0.45, radius * 0.1, p.x, p.y, radius);
  g.addColorStop(0, "#ffffff");
  g.addColorStop(0.55, "#e4e8ec");
  g.addColorStop(1, "#78838d");
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(p.x, p.y, radius, 0, TAU);
  ctx.fill();
}

const TRACK_R = R - 44;
const POCKET_R = R - 131;
const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

/** Estado de la rueda y la bola en el instante t (0..1) del giro que termina con `number`. */
export function frame(t: number, startRotation: number, number: number) {
  const index = WHEEL_ORDER.indexOf(number);
  const rotation = startRotation + easeOut(t) * (TAU * 2.25);
  const relative = index * STEP - (1 - easeOut(Math.min(1, t / 0.9))) * TAU * 8; // la bola gira en sentido contrario
  let r = TRACK_R;
  let h = 17;
  if (t > 0.52) {
    const k = Math.min(1, (t - 0.52) / 0.4);
    r = TRACK_R + (POCKET_R - TRACK_R) * easeOut(k);
    const bounce = Math.abs(Math.sin(k * Math.PI * 4)) * Math.pow(1 - k, 1.6); // rebotes que se apagan
    h = 17 + (-3 - 17) * k + bounce * 34;
    r += bounce * 14;
  }
  return { rotation, angle: rotation + relative, r, h };
}

export function RouletteWheel({ spin, reduced, onDone }: { spin: Spin; reduced: boolean; onDone: (id: string) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const rotationRef = useRef(0);
  const layersRef = useRef<Layers | null>(null);
  const ballRef = useRef<{ number: number } | null>(null);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;
  // lo que muestra la rueda 3D (si hay WebGL): la misma rotación y bola que la 2D
  const view = useRef<WheelView>({ rotation: 0, ball: null, highlight: null });
  const is3d = () => !!ref.current?.parentElement?.classList.contains("rl3d");

  const context = useCallback(() => {
    const canvas = ref.current;
    if (!canvas) return null;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== SIZE_W * dpr) {
      canvas.width = SIZE_W * dpr;
      canvas.height = SIZE_H * dpr;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (layersRef.current?.width !== canvas.width) layersRef.current = buildLayers(canvas.width, canvas.height, dpr);
    return { ctx, layers: layersRef.current };
  }, []);

  const rest = useCallback(
    (number: number | null) => {
      view.current = {
        rotation: rotationRef.current,
        ball: number === null ? null : { r: POCKET_R, angle: rotationRef.current + WHEEL_ORDER.indexOf(number) * STEP, h: -3 },
        highlight: number,
      };
      const target = is3d() ? null : context();
      if (target) {
        const { ctx, layers } = target;
        drawWheel(ctx, layers, rotationRef.current, number);
        if (number !== null) drawBall(ctx, POCKET_R, rotationRef.current + WHEEL_ORDER.indexOf(number) * STEP, -3);
      }
      ref.current?.setAttribute("data-ball", number === null ? "" : String(number));
    },
    [context],
  );

  useEffect(() => {
    if (!spin) {
      rest(ballRef.current?.number ?? null);
      return;
    }
    const start = rotationRef.current % TAU;
    ballRef.current = { number: spin.number };
    const finish = () => {
      rotationRef.current = frame(1, start, spin.number).rotation;
      rest(spin.number);
      ref.current?.setAttribute("data-spinning", "false");
      doneRef.current(spin.id);
    };
    if (reduced) {
      finish();
      return;
    }
    let raf = 0;
    let finished = false;
    const t0 = performance.now();
    ref.current?.setAttribute("data-spinning", "true");
    ref.current?.setAttribute("data-ball", "");
    const end = () => {
      if (finished) return;
      finished = true;
      cancelAnimationFrame(raf);
      finish();
    };
    const tick = (now: number) => {
      const t = Math.min(1, (now - t0) / SPIN_MS);
      if (t >= 1) return end();
      const f = frame(t, start, spin.number);
      rotationRef.current = f.rotation;
      view.current = { rotation: f.rotation, ball: { r: f.r, angle: f.angle, h: f.h }, highlight: null };
      const target = is3d() ? null : context();
      if (target) {
        drawWheel(target.ctx, target.layers, f.rotation, null);
        drawBall(target.ctx, f.r, f.angle, f.h);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    const guard = window.setTimeout(end, SPIN_MS + 600); // pestaña en segundo plano: el resultado nunca se queda esperando
    return () => {
      finished = true;
      cancelAnimationFrame(raf);
      window.clearTimeout(guard);
    };
  }, [spin, reduced, rest, context]);

  return (
    <div className="rl-wheel-wrap">
      <canvas
        ref={ref}
        className="rl-wheel"
        width={SIZE_W}
        height={SIZE_H}
        role="img"
        aria-label="Rueda de ruleta europea con un solo cero"
        data-testid="wheel"
      />
      <Wheel3D view={view} />
    </div>
  );
}
