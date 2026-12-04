/**
 * Avión ORIGINAL de VOGEL CASINO para Crash (vista lateral, morro a la derecha). Se dibuja UNA vez en un lienzo aparte y
 * se reutiliza con `drawImage`: crear degradados en cada cuadro congela la animación en equipos modestos.
 */

export type PlaneTone = "flight" | "cashed" | "crashed";

/** Proporción del dibujo: 120 × 60 unidades; el punto de anclaje (el que sigue la trayectoria) es el centro. */
export const PLANE_RATIO = 0.5;

const cache = new Map<string, HTMLCanvasElement>();

const PAINT: Record<PlaneTone, { body: [string, string, string]; wing: [string, string]; accent: [string, string] }> = {
  flight: { body: ["#ffffff", "#dbe8f2", "#7d93a8"], wing: ["#7ef0ff", "#0c8ea8"], accent: ["#ffd9b8", "#b8662c"] },
  cashed: { body: ["#ffffff", "#d9fbea", "#5fae8c"], wing: ["#a6ffd8", "#119a6c"], accent: ["#fff0bd", "#c98a1f"] },
  crashed: { body: ["#ffe9e4", "#e6aaa0", "#7a3f3a"], wing: ["#ff9c8a", "#9a2f24"], accent: ["#ffc2a0", "#8a3a16"] },
};

function shape(ctx: CanvasRenderingContext2D, points: string) {
  ctx.fill(new Path2D(points));
}

function linear(ctx: CanvasRenderingContext2D, y0: number, y1: number, colors: string[]) {
  const g = ctx.createLinearGradient(0, y0, 0, y1);
  colors.forEach((c, i) => g.addColorStop(i / (colors.length - 1), c));
  return g;
}

export function planeSprite(length: number, tone: PlaneTone): HTMLCanvasElement {
  const key = `${Math.round(length)}:${tone}`;
  const found = cache.get(key);
  if (found) return found;
  const scale = (length * 2) / 120; // al doble para que se vea nítido
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(120 * scale);
  canvas.height = Math.ceil(60 * scale);
  const ctx = canvas.getContext("2d");
  if (ctx) {
    const { body, wing, accent } = PAINT[tone];
    ctx.scale(scale, scale);
    ctx.lineJoin = "round";
    // ala del fondo
    ctx.fillStyle = wing[1];
    shape(ctx, "M58 27 44 8 54 7 78 27Z");
    // timón vertical con la V de la casa
    ctx.fillStyle = linear(ctx, 4, 32, [accent[0], accent[1]]);
    shape(ctx, "M12 31 6 7Q6 4 10 4L18 4 38 28Z");
    ctx.fillStyle = "#fff8ee";
    shape(ctx, "M12.5 10h3.4l2.7 8 2.7-8h3.2l-4.4 12h-3Z");
    // fuselaje
    ctx.fillStyle = linear(ctx, 20, 44, body);
    shape(ctx, "M8 28Q30 22 66 22Q98 22 112 31Q117 35 108 38Q90 44 58 43Q30 42 10 34Q5 31 8 28Z");
    // franja y panza
    ctx.fillStyle = wing[1];
    shape(ctx, "M14 33Q45 37 78 36Q98 35 113 32.5L110 37Q92 42 58 41Q32 40 14 33Z");
    // cabina
    ctx.fillStyle = linear(ctx, 23, 31, ["#eaffff", "#d6b266", "#075f74"]);
    shape(ctx, "M88 24.5Q101 25 108 31L92 31Q88 30 88 24.5Z");
    // ventanillas
    ctx.fillStyle = "#16313c";
    for (let i = 0; i < 6; i++) {
      ctx.beginPath();
      ctx.arc(42 + i * 7.4, 29, 1.9, 0, Math.PI * 2);
      ctx.fill();
    }
    // estabilizador de cola
    ctx.fillStyle = wing[1];
    shape(ctx, "M18 33 3 43 14 44 34 36Z");
    // ala principal
    ctx.fillStyle = linear(ctx, 34, 58, [wing[0], wing[1]]);
    shape(ctx, "M52 34 28 55Q27 57 30 57L41 56 80 36Z");
    ctx.strokeStyle = "rgba(255,255,255,0.7)";
    ctx.lineWidth = 1;
    ctx.stroke(new Path2D("M52 34 29 55"));
    // motor
    ctx.fillStyle = linear(ctx, 42, 52, [accent[0], accent[1]]);
    shape(ctx, "M50 43h17q5 0 5 4.5t-5 4.5H50q-3 0-3-4.5t3-4.5Z");
    ctx.fillStyle = "#1a1f26";
    ctx.beginPath();
    ctx.ellipse(71, 47.5, 1.8, 3.6, 0, 0, Math.PI * 2);
    ctx.fill();
    // brillo superior
    ctx.strokeStyle = "rgba(255,255,255,0.9)";
    ctx.lineWidth = 1.4;
    ctx.stroke(new Path2D("M22 27Q45 24 68 24Q86 24 96 27"));
  }
  cache.set(key, canvas);
  return canvas;
}
