"use client";

/**
 * Motor de efectos de los juegos (JavaScript + canvas). Vive encima de la página, no recibe clics y no toca la lógica
 * ni los importes: solo OBSERVA lo que el juego ya muestra y lo celebra.
 *  - Resultado ganador (`result-banner` con victoria real): fuente de monedas y fichas con gravedad y giro 3D,
 *    confeti, chispas y onda expansiva; el premio grande añade cañones desde las esquinas y un destello.
 *  - Resultado perdedor: el cartel tiembla un poco (CSS), sin burlas. Empate: solo una onda suave.
 *    Fiel al veredicto honesto: recuperar menos de lo apostado NO se celebra.
 *  - Saldo: al subir o bajar aparece el «+N»/«−N» flotando y el número se ilumina.
 *  - Cartas nuevas: estela de chispas al caer en la mesa. Botones y fichas: chispazo donde tocas.
 * Con «reducir movimiento» no hace nada.
 */
import { useEffect, useRef } from "react";
import { sCardFlip, sCardSlide, sCardSnap, sChip, sClick, sDiceRoll, sLose, sPush, sWheel, sWin } from "@/lib/sound";
import { fxRand } from "@/lib/fxRandom";

type Kind = "coin" | "chip" | "confetti" | "spark" | "ring" | "text" | "fly";
type P = {
  k: Kind; x: number; y: number; vx: number; vy: number; g: number; life: number; age: number;
  size: number; rot: number; vr: number; flip: number; vf: number; color: string; text?: string; drag: number;
  sx?: number; sy?: number; tx?: number; ty?: number; landed?: boolean;
};

const CHIP_COLORS = ["#a3182c", "#0e93ac", "#3b8f57", "#7a49c4", "#c0702f", "#262b34"];
const CONFETTI = ["#f0d696", "#d6b266", "#fff6d8", "#a3182c", "#3fe0a5", "#e0a74b"];
const rnd = (a: number, b: number) => a + fxRand() * (b - a);
const pick = <T,>(a: T[]) => a[Math.floor(fxRand() * a.length)];

function coinSprite(): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const gr = g.createRadialGradient(24, 20, 4, 32, 32, 31);
  gr.addColorStop(0, "#fff6d8");
  gr.addColorStop(0.45, "#e6c46e");
  gr.addColorStop(1, "#8a6526");
  g.fillStyle = gr;
  g.beginPath(); g.arc(32, 32, 30, 0, Math.PI * 2); g.fill();
  g.strokeStyle = "#7a5a1e"; g.lineWidth = 2; g.stroke();
  g.strokeStyle = "rgba(255,246,216,.8)"; g.lineWidth = 2;
  g.beginPath(); g.arc(32, 32, 23, 0, Math.PI * 2); g.stroke();
  g.fillStyle = "#7a5a1e"; g.font = "bold 28px Georgia, serif"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText("J", 32, 34);
  return c;
}

function chipSprite(color: string): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  g.fillStyle = color; g.beginPath(); g.arc(32, 32, 30, 0, Math.PI * 2); g.fill();
  g.strokeStyle = "#fff"; g.lineWidth = 7; g.setLineDash([9, 8.7]);
  g.beginPath(); g.arc(32, 32, 26, 0, Math.PI * 2); g.stroke();
  g.setLineDash([]); g.lineWidth = 1.5; g.strokeStyle = "rgba(255,255,255,.7)";
  g.beginPath(); g.arc(32, 32, 17, 0, Math.PI * 2); g.stroke();
  g.fillStyle = "rgba(255,255,255,.18)"; g.beginPath(); g.arc(26, 24, 12, 0, Math.PI * 2); g.fill();
  return c;
}

export function GameFx() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const coin = coinSprite();
    const chips = Object.fromEntries(CHIP_COLORS.map((c) => [c, chipSprite(c)]));
    const parts: P[] = [];
    let raf = 0;
    let last = 0;
    let flash = 0;
    let W = 0;
    let H = 0;

    const resize = () => {
      const d = Math.min(window.devicePixelRatio || 1, 2);
      W = window.innerWidth; H = window.innerHeight;
      canvas.width = W * d; canvas.height = H * d;
      ctx.setTransform(d, 0, 0, d, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const add = (p: Partial<P> & { k: Kind; x: number; y: number }) => {
      if (parts.length > 900) return;
      parts.push({ vx: 0, vy: 0, g: 0, life: 1, age: 0, size: 10, rot: 0, vr: 0, flip: 0, vf: 0, color: "#fff", drag: 0, ...p });
      if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); }
    };

    const tick = (now: number) => {
      const dt = Math.max(0, Math.min((now - last) / 1000, 0.05)); // la marca de rAF puede ser anterior a «last»
      last = now;
      ctx.clearRect(0, 0, W, H);
      if (flash > 0) {
        ctx.fillStyle = `rgba(255,236,190,${flash * 0.22})`;
        ctx.fillRect(0, 0, W, H);
        flash = Math.max(0, flash - dt * 2.5);
      }
      for (let i = parts.length - 1; i >= 0; i--) {
        const p = parts[i];
        p.age += dt;
        if (p.age >= p.life || p.y > H + 80) { parts.splice(i, 1); continue; }
        if (p.k === "fly") {
          const u = Math.min(1, p.age / p.life);
          const e = 1 - (1 - u) ** 3;
          const sx = p.sx!, sy = p.sy!, tx = p.tx!, ty = p.ty!;
          const cx = (sx + tx) / 2, cy = Math.min(sy, ty) - 140 - Math.abs(tx - sx) * 0.15;
          p.x = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * tx;
          p.y = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * ty;
          p.flip += p.vf * dt * (1 - e);
          if (u >= 1 && !p.landed) { p.landed = true; sChip(1); ring(tx, ty, 50, "rgba(255,240,210,.7)"); sparks(tx, ty, 6, "rgba(255,240,210,.8)", 120); }
          if (u >= 1) { p.age = p.life + 0.6; }
          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.scale(Math.max(0.15, Math.abs(Math.cos(p.flip))), 0.55 + 0.45 * Math.abs(Math.cos(p.flip)));
          const sz = p.size * (1 - 0.35 * e);
          ctx.drawImage(chips[p.color], -sz / 2, -sz / 2, sz, sz);
          ctx.restore();
          continue;
        }
        p.vy += p.g * dt;
        p.vx *= 1 - p.drag * dt; p.vy *= 1 - p.drag * dt * 0.4;
        p.x += p.vx * dt; p.y += p.vy * dt;
        p.rot += p.vr * dt; p.flip += p.vf * dt;
        const t = p.age / p.life;
        const fade = t > 0.75 ? 1 - (t - 0.75) / 0.25 : 1;
        ctx.save();
        ctx.globalAlpha = fade;
        ctx.translate(p.x, p.y);
        if (p.k === "coin" || p.k === "chip") {
          ctx.rotate(p.rot);
          ctx.scale(Math.max(0.08, Math.abs(Math.cos(p.flip))), 1);
          const img = p.k === "coin" ? coin : chips[p.color];
          ctx.drawImage(img, -p.size / 2, -p.size / 2, p.size, p.size);
        } else if (p.k === "confetti") {
          ctx.rotate(p.rot);
          ctx.scale(1, Math.cos(p.flip));
          ctx.fillStyle = p.color;
          ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
        } else if (p.k === "spark") {
          ctx.globalCompositeOperation = "lighter";
          const r = p.size * (1 - t * 0.6);
          const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
          gr.addColorStop(0, "rgba(255,250,230,1)");
          gr.addColorStop(0.35, p.color);
          gr.addColorStop(1, "rgba(0,0,0,0)");
          ctx.fillStyle = gr;
          ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
        } else if (p.k === "ring") {
          ctx.strokeStyle = p.color;
          ctx.lineWidth = 3 * (1 - t) + 0.5;
          ctx.beginPath(); ctx.arc(0, 0, p.size * (0.2 + t * 1.2), 0, Math.PI * 2); ctx.stroke();
        } else if (p.k === "text" && p.text) {
          ctx.font = `800 ${p.size}px ui-sans-serif, system-ui, sans-serif`;
          ctx.textAlign = "center";
          ctx.lineWidth = 4; ctx.strokeStyle = "rgba(0,0,0,.65)"; ctx.strokeText(p.text, 0, 0);
          ctx.fillStyle = p.color; ctx.fillText(p.text, 0, 0);
        }
        ctx.restore();
      }
      raf = parts.length || flash > 0 ? requestAnimationFrame(tick) : 0;
      if (!raf) ctx.clearRect(0, 0, W, H);
    };

    // ---------------------------------------------------------------- efectos
    const sparks = (x: number, y: number, n: number, color = "rgba(240,214,150,.9)", speed = 260) => {
      for (let i = 0; i < n; i++) {
        const a = rnd(0, Math.PI * 2), s = rnd(speed * 0.3, speed);
        add({ k: "spark", x, y, vx: Math.cos(a) * s, vy: Math.sin(a) * s, g: 220, drag: 2.4, life: rnd(0.35, 0.8), size: rnd(3, 7), color });
      }
    };
    const ring = (x: number, y: number, size: number, color = "rgba(240,214,150,.85)") =>
      add({ k: "ring", x, y, life: 0.7, size, color });

    const fountain = (x: number, y: number, scale: number) => {
      const n = Math.round(46 * scale);
      for (let i = 0; i < n; i++) {
        const isCoin = fxRand() < 0.55;
        const a = rnd(-Math.PI * 0.9, -Math.PI * 0.1);
        const s = rnd(420, 900) * Math.min(1.25, 0.85 + scale * 0.15);
        add({
          k: isCoin ? "coin" : "chip", x: x + rnd(-40, 40), y,
          vx: Math.cos(a) * s * 0.7, vy: Math.sin(a) * s, g: 1500, drag: 0.25, life: rnd(1.8, 2.8),
          size: rnd(20, 34), rot: rnd(0, 6), vr: rnd(-6, 6), flip: rnd(0, 6), vf: rnd(6, 16), color: pick(CHIP_COLORS),
        });
      }
      for (let i = 0; i < Math.round(70 * scale); i++) {
        const a = rnd(-Math.PI, 0), s = rnd(300, 800);
        add({
          k: "confetti", x, y, vx: Math.cos(a) * s, vy: Math.sin(a) * s - 200, g: 520, drag: 1.6, life: rnd(2.2, 3.4),
          size: rnd(7, 12), rot: rnd(0, 6), vr: rnd(-9, 9), flip: rnd(0, 6), vf: rnd(8, 18), color: pick(CONFETTI),
        });
      }
      sparks(x, y, Math.round(30 * scale), "rgba(240,214,150,.9)", 420);
      ring(x, y, 160 * scale);
    };

    const cannons = () => {
      for (const side of [-1, 1]) {
        const x = side < 0 ? 0 : W, y = H;
        for (let i = 0; i < 60; i++) {
          const a = side < 0 ? rnd(-1.35, -0.75) : rnd(-Math.PI + 0.75, -Math.PI + 1.35);
          const s = rnd(700, 1250);
          const c = fxRand() < 0.4;
          add({
            k: c ? "coin" : "confetti", x, y, vx: Math.cos(a) * s, vy: Math.sin(a) * s, g: c ? 1300 : 600, drag: c ? 0.2 : 1.4,
            life: rnd(2.4, 3.6), size: c ? rnd(22, 32) : rnd(8, 13), rot: rnd(0, 6), vr: rnd(-8, 8), flip: rnd(0, 6),
            vf: rnd(6, 16), color: pick(CONFETTI),
          });
        }
      }
      flash = 1;
    };

    const center = (el: Element) => {
      const r = el.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, r };
    };

    // ---------------------------------------------------------------- resultados
    const seenBanner = new WeakMap<Element, string>();
    const onBanner = (el: Element) => {
      const outcome = el.getAttribute("data-outcome") ?? "";
      const tone = el.getAttribute("data-tone") ?? "";
      const key = `${outcome}|${tone}|${el.className}|${el.textContent}`;
      if (seenBanner.get(el) === key) return;
      seenBanner.set(el, key);
      const text = el.textContent ?? "";
      const win = el.classList.contains("result-win") || outcome === "win" || outcome === "blackjack" || tone === "win" || tone === "big";
      const lose = el.classList.contains("result-lose") || outcome === "lose" || tone === "lose" || tone === "partial";
      const big = tone === "big" || /premio grande|blackjack/i.test(text);
      const { x, y, r } = center(el);
      if (r.width === 0) return;
      if (win) {
        setTimeout(() => {
          fountain(x, r.top, big ? 2 : 1);
          sWin(big);
          if (big) cannons();
        }, 120);
      } else if (lose) {
        el.classList.remove("fx-shake");
        void (el as HTMLElement).offsetWidth;
        el.classList.add("fx-shake");
        sLose();
      } else {
        ring(x, y, 120, "rgba(205,197,180,.6)");
        sPush();
      }
    };

    // ---------------------------------------------------------------- saldo
    const lastBal = new WeakMap<Element, number>();
    const onBalance = (el: Element) => {
      const v = Number((el.textContent ?? "").replace(/[^\d-]/g, ""));
      if (!Number.isFinite(v)) return;
      const prev = lastBal.get(el);
      lastBal.set(el, v);
      if (prev === undefined || prev === v) return;
      const d = v - prev;
      const { x, r } = center(el);
      add({
        k: "text", x, y: r.top + 4, vy: -55, life: 1.6, size: 22, drag: 0.6,
        text: `${d > 0 ? "+" : "−"}${Math.abs(d).toLocaleString("es-MX")}`, color: d > 0 ? "#3fe0a5" : "#ff8f8f",
      });
      if (d > 0) sparks(x, r.top + r.height / 2, 14, "rgba(63,224,165,.9)", 200);
      el.classList.remove("fx-up", "fx-down");
      void (el as HTMLElement).offsetWidth;
      el.classList.add(d > 0 ? "fx-up" : "fx-down");
    };

    // ---------------------------------------------------------------- cartas
    const seenCards = new WeakSet<Element>();
    const onCard = (el: Element) => {
      if (seenCards.has(el)) return;
      seenCards.add(el);
      sCardSlide();
      sCardSnap(0.42);
      setTimeout(() => {
        const { x, y, r } = center(el);
        if (r.width === 0) return;
        sparks(x, y + r.height * 0.4, 8, "rgba(255,246,216,.85)", 140);
      }, 420);
    };

    // ---------------------------------------------------------------- ruleta y dados
    const wheelState = new WeakMap<Element, string>();
    const onWheel = (el: Element) => {
      const v = el.getAttribute("data-spinning") ?? "";
      const prev = wheelState.get(el);
      wheelState.set(el, v);
      if (v === "true" && prev !== "true") sWheel(4.6);
      if (prev === "true" && v === "false") {
        const { x, y, r } = center(el);
        ring(x, y, r.width * 0.55);
        sparks(x, y, 26, "rgba(240,214,150,.9)", 360);
      }
    };
    const diceState = new WeakMap<Element, string>();
    const onDice = (el: Element) => {
      const v = el.getAttribute("data-state") ?? "";
      const prev = diceState.get(el);
      diceState.set(el, v);
      if (v === "pending" && prev !== "pending") sDiceRoll();
      if (v === "landing" && prev !== "landing") {
        // los golpes de cada dado los suena la escena 3D; aquí solo el destello cuando quedan quietos
        setTimeout(() => {
          const { x, r } = center(el);
          if (r.width === 0) return;
          sparks(x, r.top + r.height * 0.7, 22, "rgba(255,246,216,.85)", 300);
          ring(x, r.top + r.height * 0.7, r.width * 0.35);
        }, 2150);
      }
    };

    const upState = new WeakMap<Element, string>();
    const onFlip = (el: Element) => {
      const v = el.getAttribute("data-up") ?? "";
      const prev = upState.get(el);
      upState.set(el, v);
      if (prev === "false" && v === "true") sCardFlip();
    };

    const scan = (root: ParentNode) => {
      root.querySelectorAll?.(".pcard[data-up]").forEach(onFlip);
      root.querySelectorAll?.(".rl-wheel[data-spinning]").forEach(onWheel);
      root.querySelectorAll?.("[data-state]").forEach(onDice);
      root.querySelectorAll?.('[data-testid="result-banner"]').forEach(onBanner);
      root.querySelectorAll?.('[data-testid="balance"]').forEach(onBalance);
      root.querySelectorAll?.('.pcard[data-new="true"]').forEach(onCard);
    };
    document.querySelectorAll('[data-testid="balance"]').forEach((el) => {
      const v = Number((el.textContent ?? "").replace(/[^\d-]/g, ""));
      if (Number.isFinite(v)) lastBal.set(el, v);
    });
    document.querySelectorAll(".pcard").forEach((el) => seenCards.add(el));
    let pending = 0;
    const mo = new MutationObserver(() => {
      if (pending) return;
      pending = requestAnimationFrame(() => { pending = 0; scan(document); });
    });
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["class", "data-outcome", "data-tone", "data-new", "data-spinning", "data-state", "data-up"] });

    // ---------------------------------------------------------------- fichas al apostar
    const stageTarget = (): { x: number; y: number } | null => {
      const el = document.querySelector(".casino-felt, .rl-wheel, .dice-table, .cr-canvas");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      if (r.width === 0) return null;
      const y = Math.min(Math.max(r.top + r.height * 0.6, 80), window.innerHeight - 80);
      return { x: r.left + r.width / 2, y };
    };
    const flyChips = (sx: number, sy: number, tx: number, ty: number, n: number, color?: string) => {
      for (let i = 0; i < n; i++) {
        setTimeout(() => add({
          k: "fly", x: sx, y: sy, sx: sx + rnd(-10, 10), sy, tx: tx + rnd(-26, 26), ty: ty + rnd(-14, 14),
          life: 0.62, size: rnd(30, 38), flip: rnd(0, 3), vf: rnd(14, 24), color: color ?? pick(CHIP_COLORS),
        }), i * 70);
      }
    };
    const BET = /apost|repart|lanzar|girar|jugar|despeg|nueva mano/i;

    // ---------------------------------------------------------------- toques
    const onDown = (e: PointerEvent) => {
      const t = (e.target as Element | null)?.closest?.("button, [role='radio'], [role='button'], [data-sel]");
      if (!t || (t as HTMLButtonElement).disabled) return;
      const chip = t.closest(".rl-chip-btn") as HTMLElement | null;
      const color = chip ? getComputedStyle(chip).getPropertyValue("--chip").trim() || "#d6b266" : "";
      sparks(e.clientX, e.clientY, chip ? 14 : 8, chip ? color : "rgba(240,214,150,.85)", chip ? 240 : 170);
      if (chip) sChip(2); else sClick();
      // apostar: las fichas salen de donde tocas y vuelan a la mesa
      const cell = (e.target as Element).closest?.("[data-sel]");
      if (cell) {
        const r = cell.getBoundingClientRect();
        const rack = document.querySelector('.rl-chip-btn[aria-checked="true"]') as HTMLElement | null;
        const rr = rack?.getBoundingClientRect();
        const col = rack ? getComputedStyle(rack).getPropertyValue("--chip").trim() : "";
        flyChips(rr ? rr.left + rr.width / 2 : e.clientX, rr ? rr.top + rr.height / 2 : e.clientY + 120, r.left + r.width / 2, r.top + r.height / 2, 1,
          CHIP_COLORS.includes(col) ? col : undefined);
      } else if (BET.test(t.textContent ?? "") || /^(deal|roll|spin|bet)$/.test(t.getAttribute("data-testid") ?? "")) {
        const to = stageTarget();
        if (to) flyChips(e.clientX, e.clientY, to.x, to.y, 4);
      }
      ring(e.clientX, e.clientY, chip ? 60 : 40);
    };
    window.addEventListener("pointerdown", onDown, { passive: true });

    return () => {
      mo.disconnect();
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointerdown", onDown);
      cancelAnimationFrame(raf);
      cancelAnimationFrame(pending);
    };
  }, []);

  return <canvas ref={ref} className="fx-canvas" aria-hidden="true" />;
}
