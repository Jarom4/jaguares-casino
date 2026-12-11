"use client";

/**
 * Mesa de Blackjack en 3D (three.js): paño con textura, luz cenital con sombras suaves, cartas con anverso y reverso
 * reales, fichas de arcilla apiladas, zapato y bandeja de descarte.
 *
 * NO decide nada: la mesa HTML sigue existiendo (accesible y probada) y esta escena la REFLEJA. Cada carta 3D se
 * coloca exactamente donde está su carta HTML (que queda invisible), así que todo lo que muestra viene del servidor:
 *  - carta nueva → sale del zapato, viaja en arco y se voltea en el aire hasta su lugar;
 *  - carta tapada del crupier → se levanta y se voltea cuando el servidor la revela;
 *  - mano ganadora → brillo dorado; perdedora → se apaga; fin de ronda → las cartas van al descarte;
 *  - fichas → caen una a una al apostar; si se pierden se van hacia el crupier, si se cobran llegan desde él.
 * Sin WebGL o con «reducir movimiento» no se monta y queda la mesa normal.
 *
 * `kind="baccarat"`: la misma mesa para Punto Banco. La tercera carta va atravesada, el lado ganador brilla (en empate
 * nadie se apaga) y las cartas se revelan «apretadas», como en un salón real: se levanta una esquina despacio y luego
 * se voltea. El valor ya lo decidió el servidor; el apretón es solo la forma de mostrarlo.
 */
import { useEffect, useRef } from "react";
import * as THREE from "three";
import { splitChips } from "@/components/cards/Chips";
import { markGameBusy } from "@/lib/fx3d";
import { sChip } from "@/lib/sound";
import { fxRand } from "@/lib/fxRandom";

// ------------------------------------------------------------------ texturas dibujadas con canvas
const CW = 256;
const CH = 358;
const RED = "#b3122e";
const INK = "#16161a";

function roundRect(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

function suitPath(g: CanvasRenderingContext2D, suit: string, x: number, y: number, s: number) {
  g.save();
  g.translate(x, y);
  g.scale(s / 100, s / 100);
  g.beginPath();
  if (suit === "H") {
    g.moveTo(0, 38);
    g.bezierCurveTo(-60, -5, -48, -55, -24, -50);
    g.bezierCurveTo(-8, -47, 0, -32, 0, -24);
    g.bezierCurveTo(0, -32, 8, -47, 24, -50);
    g.bezierCurveTo(48, -55, 60, -5, 0, 38);
  } else if (suit === "D") {
    g.moveTo(0, -50);
    g.quadraticCurveTo(22, -20, 38, 0);
    g.quadraticCurveTo(22, 20, 0, 50);
    g.quadraticCurveTo(-22, 20, -38, 0);
    g.quadraticCurveTo(-22, -20, 0, -50);
  } else if (suit === "S") {
    g.moveTo(0, -50);
    g.bezierCurveTo(-10, -30, -58, -5, -40, 18);
    g.bezierCurveTo(-28, 33, -8, 26, -4, 14);
    g.quadraticCurveTo(-6, 36, -18, 48);
    g.lineTo(18, 48);
    g.quadraticCurveTo(6, 36, 4, 14);
    g.bezierCurveTo(8, 26, 28, 33, 40, 18);
    g.bezierCurveTo(58, -5, 10, -30, 0, -50);
  } else {
    g.arc(0, -24, 20, 0, Math.PI * 2);
    g.moveTo(-6, 8);
    g.arc(-24, 8, 20, 0, Math.PI * 2);
    g.moveTo(44, 8);
    g.arc(24, 8, 20, 0, Math.PI * 2);
    g.moveTo(-4, 4);
    g.quadraticCurveTo(-6, 36, -18, 48);
    g.lineTo(18, 48);
    g.quadraticCurveTo(6, 36, 4, 4);
  }
  g.fill();
  g.restore();
}

function cardBase(): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement("canvas");
  c.width = CW;
  c.height = CH;
  const g = c.getContext("2d")!;
  roundRect(g, 2, 2, CW - 4, CH - 4, 18);
  g.save();
  g.clip();
  const gr = g.createLinearGradient(0, 0, CW, CH);
  gr.addColorStop(0, "#fffdf6");
  gr.addColorStop(1, "#f1ece0");
  g.fillStyle = gr;
  g.fillRect(0, 0, CW, CH);
  g.restore();
  roundRect(g, 2.5, 2.5, CW - 5, CH - 5, 18);
  g.strokeStyle = "rgba(0,0,0,.18)";
  g.lineWidth = 2;
  g.stroke();
  return [c, g];
}

const PIPS: Record<number, [number, number][]> = {
  2: [[0.5, 0.2], [0.5, 0.8]],
  3: [[0.5, 0.2], [0.5, 0.5], [0.5, 0.8]],
  4: [[0.3, 0.2], [0.7, 0.2], [0.3, 0.8], [0.7, 0.8]],
  5: [[0.3, 0.2], [0.7, 0.2], [0.5, 0.5], [0.3, 0.8], [0.7, 0.8]],
  6: [[0.3, 0.2], [0.7, 0.2], [0.3, 0.5], [0.7, 0.5], [0.3, 0.8], [0.7, 0.8]],
  7: [[0.3, 0.2], [0.7, 0.2], [0.5, 0.35], [0.3, 0.5], [0.7, 0.5], [0.3, 0.8], [0.7, 0.8]],
  8: [[0.3, 0.2], [0.7, 0.2], [0.5, 0.35], [0.3, 0.5], [0.7, 0.5], [0.5, 0.65], [0.3, 0.8], [0.7, 0.8]],
  9: [[0.3, 0.2], [0.7, 0.2], [0.3, 0.4], [0.7, 0.4], [0.5, 0.5], [0.3, 0.6], [0.7, 0.6], [0.3, 0.8], [0.7, 0.8]],
  10: [[0.3, 0.2], [0.7, 0.2], [0.5, 0.3], [0.3, 0.4], [0.7, 0.4], [0.3, 0.6], [0.7, 0.6], [0.5, 0.7], [0.3, 0.8], [0.7, 0.8]],
};

function faceCanvas(code: string): HTMLCanvasElement {
  const [c, g] = cardBase();
  const r = code[0] === "T" ? "10" : code[0];
  const suit = code[1];
  const col = suit === "H" || suit === "D" ? RED : INK;
  g.fillStyle = col;
  const corner = (rot: boolean) => {
    g.save();
    if (rot) {
      g.translate(CW, CH);
      g.rotate(Math.PI);
    }
    g.font = `700 ${r === "10" ? 40 : 46}px Georgia, "Times New Roman", serif`;
    g.textAlign = "center";
    g.fillText(r, 30, 54);
    suitPath(g, suit, 30, 80, 26);
    g.restore();
  };
  corner(false);
  corner(true);
  const n = Number(r);
  if (r === "A") {
    suitPath(g, suit, CW / 2, CH / 2, suit === "S" ? 120 : 96);
    if (suit === "S") {
      g.strokeStyle = "rgba(0,0,0,.35)";
      g.lineWidth = 2;
      g.beginPath();
      g.arc(CW / 2, CH / 2, 78, 0, Math.PI * 2);
      g.stroke();
    }
  } else if (n >= 2 && n <= 10) {
    for (const [px, py] of PIPS[n]) {
      g.save();
      const x = 40 + px * (CW - 80);
      const y = 40 + py * (CH - 80);
      g.translate(x, y);
      if (py > 0.55) g.rotate(Math.PI);
      suitPath(g, suit, 0, 0, 44);
      g.restore();
    }
  } else {
    // figuras: marco dorado, fondo con rombos, letra grande y el palo
    const x0 = 52, y0 = 64, w = CW - 104, h = CH - 128;
    const fg = g.createLinearGradient(x0, y0, x0 + w, y0 + h);
    fg.addColorStop(0, "#f7ecd0");
    fg.addColorStop(1, "#e6d3a6");
    g.fillStyle = fg;
    g.fillRect(x0, y0, w, h);
    g.save();
    g.beginPath();
    g.rect(x0, y0, w, h);
    g.clip();
    g.strokeStyle = suit === "H" || suit === "D" ? "rgba(179,18,46,.18)" : "rgba(22,22,26,.16)";
    g.lineWidth = 2;
    for (let k = -h; k < w + h; k += 18) {
      g.beginPath(); g.moveTo(x0 + k, y0); g.lineTo(x0 + k + h, y0 + h); g.stroke();
      g.beginPath(); g.moveTo(x0 + k + h, y0); g.lineTo(x0 + k, y0 + h); g.stroke();
    }
    g.restore();
    g.strokeStyle = "#b08636";
    g.lineWidth = 4;
    g.strokeRect(x0, y0, w, h);
    g.strokeStyle = "#e6c983";
    g.lineWidth = 1.5;
    g.strokeRect(x0 + 6, y0 + 6, w - 12, h - 12);
    // corona (K), diadema (Q) o pluma (J)
    g.fillStyle = "#c99a3e";
    g.beginPath();
    const cx = CW / 2, cy = y0 + 44;
    if (r === "K") {
      g.moveTo(cx - 34, cy + 14); g.lineTo(cx - 34, cy - 8); g.lineTo(cx - 17, cy + 4); g.lineTo(cx, cy - 16);
      g.lineTo(cx + 17, cy + 4); g.lineTo(cx + 34, cy - 8); g.lineTo(cx + 34, cy + 14);
    } else if (r === "Q") {
      g.ellipse(cx, cy + 6, 32, 10, 0, Math.PI, 0);
      for (let k = -2; k <= 2; k++) g.moveTo(cx + k * 14 + 4, cy - 2), g.arc(cx + k * 14, cy - 2, 4, 0, Math.PI * 2);
    } else {
      g.moveTo(cx - 6, cy + 14); g.quadraticCurveTo(cx - 30, cy - 10, cx + 4, cy - 18); g.quadraticCurveTo(cx - 4, cy, cx + 6, cy + 14);
    }
    g.fill();
    g.fillStyle = col;
    g.font = `700 120px Georgia, "Times New Roman", serif`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(r, CW / 2, CH / 2 + 18);
    suitPath(g, suit, CW / 2, y0 + h - 30, 34);
  }
  return c;
}

function backCanvas(): HTMLCanvasElement {
  const [c, g] = cardBase();
  roundRect(g, 14, 14, CW - 28, CH - 28, 10);
  g.save();
  g.clip();
  const bg = g.createLinearGradient(0, 0, CW, CH);
  bg.addColorStop(0, "#7d1a2e");
  bg.addColorStop(1, "#4a0c19");
  g.fillStyle = bg;
  g.fillRect(0, 0, CW, CH);
  g.strokeStyle = "rgba(230,201,131,.35)";
  g.lineWidth = 1.5;
  for (let k = -CH; k < CW + CH; k += 16) {
    g.beginPath(); g.moveTo(k, 0); g.lineTo(k + CH, CH); g.stroke();
    g.beginPath(); g.moveTo(k + CH, 0); g.lineTo(k, CH); g.stroke();
  }
  g.restore();
  g.strokeStyle = "#d6b266";
  g.lineWidth = 3;
  roundRect(g, 14, 14, CW - 28, CH - 28, 10);
  g.stroke();
  g.fillStyle = "#2a0710";
  g.beginPath();
  g.ellipse(CW / 2, CH / 2, 46, 58, 0, 0, Math.PI * 2);
  g.fill();
  g.strokeStyle = "#e6c983";
  g.lineWidth = 3;
  g.stroke();
  // emblema simétrico: se ve igual en cualquier orientación de la carta
  g.fillStyle = "#e6c983";
  suitPath(g, "D", CW / 2, CH / 2, 70);
  g.fillStyle = "#2a0710";
  suitPath(g, "D", CW / 2, CH / 2, 36);
  return c;
}

function feltCanvas(): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = 512;
  const g = c.getContext("2d")!;
  const img = g.createImageData(512, 512);
  for (let i = 0; i < img.data.length; i += 4) {
    const n = fxRand();
    const f = 0.9 + n * 0.16;
    img.data[i] = 14 * f;
    img.data[i + 1] = 92 * f;
    img.data[i + 2] = 70 * f;
    img.data[i + 3] = 255;
  }
  g.putImageData(img, 0, 0);
  // fibras
  g.globalAlpha = 0.05;
  for (let i = 0; i < 2500; i++) {
    g.strokeStyle = fxRand() < 0.5 ? "#fff" : "#000";
    const x = fxRand() * 512, y = fxRand() * 512, a = fxRand() * Math.PI;
    g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * 6, y + Math.sin(a) * 6); g.stroke();
  }
  return c;
}

const DENOM_COL: Record<number, [string, string]> = {
  5000: ["#262b34", "#12151a"],
  1000: ["#7a49c4", "#4a2a7e"],
  500: ["#c0702f", "#7d451a"],
  100: ["#0e93ac", "#075767"],
  20: ["#3b8f57", "#215634"],
};

function chipTop(denom: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const [top] = DENOM_COL[denom] ?? DENOM_COL[100];
  g.fillStyle = top;
  g.beginPath(); g.arc(64, 64, 64, 0, Math.PI * 2); g.fill();
  g.strokeStyle = "#fbf8f1";
  g.lineWidth = 12;
  g.setLineDash([15, 13]);
  g.beginPath(); g.arc(64, 64, 52, 0, Math.PI * 2); g.stroke();
  g.setLineDash([]);
  g.strokeStyle = "#e6c88a";
  g.lineWidth = 2.5;
  g.beginPath(); g.arc(64, 64, 34, 0, Math.PI * 2); g.stroke();
  g.fillStyle = "#fbf8f1";
  g.font = "800 26px system-ui, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(denom >= 1000 ? `${denom / 1000}K` : String(denom), 64, 66);
  return c;
}

function chipSide(denom: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 16;
  const g = c.getContext("2d")!;
  const [, edge] = DENOM_COL[denom] ?? DENOM_COL[100];
  g.fillStyle = edge;
  g.fillRect(0, 0, 256, 16);
  g.fillStyle = "#fbf8f1";
  for (let k = 0; k < 8; k++) g.fillRect(k * 32 + 6, 0, 12, 16);
  return c;
}

// ------------------------------------------------------------------ componente
type CardObj = {
  el: Element;
  group: THREE.Group;
  face: THREE.MeshStandardMaterial;
  back: THREE.MeshStandardMaterial;
  code: string;
  up: boolean;
  anim: null | { kind: "deal" | "flip" | "squeeze" | "discard"; t0: number; dur: number; from: THREE.Vector3; to?: THREE.Vector3; flipFrom: number; flipTo: number };
  target: THREE.Vector3;
  scale: number;
  tilt: number;
  side: boolean; // atravesada (tercera carta de Baccarat)
};
type ChipObj = { el: Element; group: THREE.Group; amount: number; born: number; mode: string; t0: number; gone: boolean; target: THREE.Vector3; r: number };

export function Table3D({ kind = "blackjack" }: { kind?: "blackjack" | "baccarat" }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const host = canvas?.parentElement;
    if (!canvas || !host || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
    } catch {
      return;
    }
    host.classList.add("bj3d");
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 120);
    camera.position.set(0, 15, 9.5);
    camera.lookAt(0, 0, 0.8);

    // luces: cenital cálida con sombras, foco que hace el «charco» de luz sobre la mesa y relleno suave
    scene.add(new THREE.HemisphereLight(0xfff1d6, 0x0b2a20, 0.7));
    const key = new THREE.DirectionalLight(0xfff0d8, 2.2);
    key.position.set(-4, 14, 6);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    Object.assign(key.shadow.camera, { left: -14, right: 14, top: 14, bottom: -14, near: 1, far: 40 });
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.02;
    scene.add(key);
    const pool = new THREE.SpotLight(0xffd9a0, 380, 40, 0.8, 0.85, 2);
    pool.position.set(0, 14, 1.5);
    pool.target.position.set(0, 0, 0.5);
    scene.add(pool, pool.target);

    const textures: THREE.Texture[] = [];
    const tex = (cnv: HTMLCanvasElement, srgb = true) => {
      const t = new THREE.CanvasTexture(cnv);
      if (srgb) t.colorSpace = THREE.SRGBColorSpace;
      t.anisotropy = renderer.capabilities.getMaxAnisotropy();
      textures.push(t);
      return t;
    };

    // paño
    const feltT = tex(feltCanvas());
    feltT.wrapS = feltT.wrapT = THREE.RepeatWrapping;
    feltT.repeat.set(26, 26);
    const felt = new THREE.Mesh(
      new THREE.PlaneGeometry(80, 80),
      new THREE.MeshStandardMaterial({ map: feltT, roughness: 1, metalness: 0, bumpMap: feltT, bumpScale: 0.4 }),
    );
    felt.rotation.x = -Math.PI / 2;
    felt.receiveShadow = true;
    scene.add(felt);

    // zapato y descarte
    const wood = new THREE.MeshStandardMaterial({ color: 0x24110b, roughness: 0.45, metalness: 0.1 });
    const paper = new THREE.MeshStandardMaterial({ color: 0xf3eee2, roughness: 0.8 });
    const backT = tex(backCanvas());
    const backMat = new THREE.MeshStandardMaterial({ map: backT, roughness: 0.55, alphaTest: 0.5 });
    const shoe = new THREE.Group();
    const shoeBody = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.5, 1.75), wood);
    shoeBody.position.y = 0.25;
    const shoeDeck = new THREE.Mesh(new THREE.BoxGeometry(1.05, 0.42, 1.5), paper);
    shoeDeck.position.set(0, 0.36, -0.05);
    const shoeTop = new THREE.Mesh(new THREE.PlaneGeometry(1.0, 1.4), backMat);
    shoeTop.rotation.x = -Math.PI / 2;
    shoeTop.position.set(0, 0.575, -0.05);
    shoe.add(shoeBody, shoeDeck, shoeTop);
    shoe.traverse((o) => { o.castShadow = true; o.receiveShadow = true; });
    shoe.rotation.y = -0.35;
    scene.add(shoe);
    const tray = new THREE.Group();
    const trayBody = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.18, 1.6), wood);
    trayBody.position.y = 0.09;
    const trayDeck = new THREE.Mesh(new THREE.BoxGeometry(1.0, 0.12, 1.4), paper);
    trayDeck.position.y = 0.2;
    tray.add(trayBody, trayDeck);
    tray.traverse((o) => { o.castShadow = true; o.receiveShadow = true; });
    tray.rotation.y = 0.35;
    scene.add(tray);

    // ---------------------------------------------------------------- pantalla → mesa
    const ray = new THREE.Raycaster();
    const ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    const ndc = new THREE.Vector2();
    let cr = canvas.getBoundingClientRect();
    const toWorld = (px: number, py: number, out = new THREE.Vector3()) => {
      ndc.set(((px - cr.left) / cr.width) * 2 - 1, -((py - cr.top) / cr.height) * 2 + 1);
      ray.setFromCamera(ndc, camera);
      return ray.ray.intersectPlane(ground, out) ?? out.set(0, 0, 0);
    };
    const rectWorld = (el: Element) => {
      const r = el.getBoundingClientRect();
      const c = toWorld(r.left + r.width / 2, r.top + r.height / 2);
      const a = toWorld(r.left, r.top + r.height / 2);
      const b = toWorld(r.right, r.top + r.height / 2);
      return { c, w: a.distanceTo(b), visible: r.width > 0 };
    };
    const shoePos = new THREE.Vector3(5, 0, -3);
    const trayPos = new THREE.Vector3(-5, 0, -3);
    const dealerPos = new THREE.Vector3(0, 0, -4);

    const resize = () => {
      const w = host.clientWidth, h = host.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      // en pantallas altas (teléfono) se aleja un poco la cámara para ver toda la mesa
      camera.fov = w / h < 1 ? 40 : 30;
      camera.updateProjectionMatrix();
      cr = canvas.getBoundingClientRect();
      layoutProps();
    };
    const layoutProps = () => {
      const s = host.querySelector(".card-shoe");
      const d = host.querySelector(".discard-tray");
      const st = host.querySelector('[data-testid="status"]');
      if (s) { const r = rectWorld(s); shoePos.copy(r.c); shoe.position.copy(r.c); shoe.scale.setScalar(r.w / 1.4); }
      if (d) { const r = rectWorld(d); trayPos.copy(r.c); tray.position.copy(r.c); tray.scale.setScalar(r.w / 1.4); }
      if (st) dealerPos.copy(rectWorld(st).c);
    };
    const ro = new ResizeObserver(() => { resize(); busyUntil = performance.now() + 600; });
    ro.observe(host);
    resize();

    // ---------------------------------------------------------------- cartas
    const cardGeo = new THREE.PlaneGeometry(1, 1.4);
    const cards = new Map<Element, CardObj>();
    const faceCache = new Map<string, THREE.Texture>();
    const faceTex = (code: string) => {
      let t = faceCache.get(code);
      if (!t) { t = tex(faceCanvas(code)); faceCache.set(code, t); }
      return t;
    };
    const makeCard = (el: Element): CardObj => {
      const code = el.getAttribute("data-card") ?? "hidden";
      const up = el.getAttribute("data-up") === "true";
      const face = new THREE.MeshStandardMaterial({ map: code !== "hidden" ? faceTex(code) : backT, roughness: 0.5, alphaTest: 0.5 });
      const back = new THREE.MeshStandardMaterial({ map: backT, roughness: 0.55, alphaTest: 0.5 });
      const group = new THREE.Group();
      const f = new THREE.Mesh(cardGeo, face);
      f.rotation.x = -Math.PI / 2;
      f.position.y = 0.002;
      const b = new THREE.Mesh(cardGeo, back);
      b.rotation.x = Math.PI / 2;
      b.scale.x = -1;
      f.castShadow = b.castShadow = true;
      f.receiveShadow = true;
      group.add(f, b);
      scene.add(group);
      const side = el.getAttribute("data-sideways") === "true";
      return { el, group, face, back, code, up, anim: null, target: new THREE.Vector3(), scale: 1, tilt: (fxRand() - 0.5) * 0.06 + (side ? Math.PI / 2 : 0), side };
    };
    const ease = (u: number) => 1 - (1 - u) ** 3;

    // ---------------------------------------------------------------- fichas
    const chipGeoCache = new Map<number, THREE.CylinderGeometry>();
    const chipMats = new Map<number, THREE.Material[]>();
    const chipMat = (d: number) => {
      let m = chipMats.get(d);
      if (!m) {
        const side = tex(chipSide(d));
        side.wrapS = THREE.RepeatWrapping;
        side.repeat.set(2, 1);
        const top = tex(chipTop(d));
        m = [
          new THREE.MeshStandardMaterial({ map: side, roughness: 0.45 }),
          new THREE.MeshStandardMaterial({ map: top, roughness: 0.38 }),
          new THREE.MeshStandardMaterial({ map: top, roughness: 0.5 }),
        ];
        chipMats.set(d, m);
      }
      return m;
    };
    const chips = new Map<Element, ChipObj>();
    const makeChips = (el: Element, now: number): ChipObj => {
      const amount = Number((el.getAttribute("aria-label") ?? "").replace(/[^\d]/g, "")) || 100;
      const list = splitChips(amount);
      const group = new THREE.Group();
      const h = 0.11;
      list.forEach((d, i) => {
        let geo = chipGeoCache.get(1);
        if (!geo) { geo = new THREE.CylinderGeometry(0.5, 0.5, h, 40); chipGeoCache.set(1, geo); }
        const m = new THREE.Mesh(geo, chipMat(d));
        m.position.y = h / 2 + i * h;
        m.rotation.y = fxRand() * Math.PI * 2;
        m.castShadow = m.receiveShadow = true;
        m.userData.i = i;
        group.add(m);
      });
      scene.add(group);
      const mode = el.parentElement?.className ?? "";
      return { el, group, amount, born: now, mode, t0: now, gone: false, target: new THREE.Vector3(), r: 1 };
    };

    // ---------------------------------------------------------------- precalentado
    // La primera carta obligaba al navegador a preparar los sombreadores (~1 s congelado: al terminar ya se habían
    // repartido todas y aparecían de golpe). Se preparan aquí, durante la entrada al templo, con una carta y una ficha.
    // Se compila en paralelo (sin congelar la página) y solo cuando terminó la entrada, para no trabarla.
    let ready = false;
    let disposed = false;
    const warm = makeCard(document.createElement("div"));
    warm.face.map = faceTex("AS");
    warm.group.position.set(0, -0.3, 0);
    const wc = new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.5, 0.11, 40), chipMat(100));
    wc.castShadow = wc.receiveShadow = true;
    wc.position.set(0, -0.3, 0);
    scene.add(wc);
    const stage = host.closest(".games-stage");
    const entering = () => /^(true|pending)$/.test(stage?.getAttribute("data-entering") ?? "");
    const warmUp = async () => {
      for (let i = 0; i < 80 && entering() && !disposed; i++) await new Promise((r) => setTimeout(r, 100));
      if (disposed) return;
      try { await renderer.compileAsync(scene, camera); } catch { /* sin compilación en paralelo: se compila al dibujar */ }
      if (disposed) return;
      renderer.render(scene, camera);
      scene.remove(warm.group, wc);
      warm.face.dispose();
      warm.back.dispose();
      wc.geometry.dispose();
      ready = true;
      busyUntil = performance.now() + 600;
    };
    void warmUp();

    // ---------------------------------------------------------------- dibujo bajo demanda
    // Solo se dibuja cuando algo cambia (carta, ficha, resultado, tamaño) y un rato después; quieta no gasta nada.
    let busyUntil = performance.now() + 2500;
    const poke = () => { busyUntil = performance.now() + 1900; };
    const mo = new MutationObserver(poke);
    mo.observe(host, {
      subtree: true, childList: true, attributes: true,
      attributeFilter: ["data-card", "data-up", "data-outcome", "data-won", "data-phase", "class", "aria-label"],
    });

    // ---------------------------------------------------------------- bucle
    let lastLayout = 0;
    const firstScan = new Set<Element>(host.querySelectorAll(".pcard"));
    const tick = (now: number) => {
      if (!ready) return;
      if (now > busyUntil) {
        let moving = false;
        for (const c of cards.values()) if (c.anim) { moving = true; break; }
        if (!moving) return;
      }
      markGameBusy(now + 250);
      cr = canvas.getBoundingClientRect();
      if (now - lastLayout > 400) { layoutProps(); lastLayout = now; }

      // cartas
      const present = new Set<Element>();
      host.querySelectorAll(".pcard").forEach((el) => {
        present.add(el);
        let c = cards.get(el);
        const rw = rectWorld(el);
        // la carta atravesada ocupa en pantalla lo que mide de alto
        const w = el.getAttribute("data-sideways") === "true" ? rw.w / 1.4 : rw.w;
        if (!c) {
          c = makeCard(el);
          cards.set(el, c);
          c.scale = w;
          if (el.getAttribute("data-new") === "true" && !firstScan.has(el)) {
            // el juego pone las cartas iniciales todas juntas con su turno (data-slot): salen del zapato UNA POR UNA
            const slot = el.hasAttribute("data-slot") ? Number(el.getAttribute("data-slot")) || 0 : 0;
            c.anim = { kind: "deal", t0: now + slot * 500, dur: 520, from: shoePos.clone().setY(0.6), flipFrom: Math.PI, flipTo: c.up ? 0 : Math.PI };
            c.group.visible = slot === 0;
            c.group.position.copy(shoePos).setY(0.6);
            c.group.rotation.set(0, -0.35, Math.PI);
          } else {
            c.group.position.copy(rw.c);
            c.group.rotation.set(0, c.tilt, c.up ? 0 : Math.PI);
          }
        }
        const idx = Array.prototype.indexOf.call(el.parentElement?.children ?? [], el) as number;
        c.target.copy(rw.c).setY(0.004 + idx * 0.006);
        c.scale += (w - c.scale) * 0.3;
        c.group.scale.setScalar(c.scale);
        // la carta tapada se revela
        const up = el.getAttribute("data-up") === "true";
        const code = el.getAttribute("data-card") ?? "hidden";
        if (code !== c.code && code !== "hidden") { c.face.map = faceTex(code); c.face.needsUpdate = true; c.code = code; }
        if (up !== c.up) {
          c.up = up;
          const squeeze = kind === "baccarat" && up;
          if (!c.anim) c.anim = { kind: squeeze ? "squeeze" : "flip", t0: now, dur: squeeze ? 640 : 480, from: c.group.position.clone(), flipFrom: c.group.rotation.z, flipTo: up ? 0 : Math.PI };
        }
        // resultado de la mano
        let win: boolean, lose: boolean;
        const bacSide = el.closest(".bac-side");
        if (bacSide) {
          win = bacSide.getAttribute("data-won") === "true";
          lose = !win && !!host.querySelector('.bac-side[data-won="true"]'); // en empate nadie se apaga
        } else {
          const outcome = el.closest(".hand-spot")?.getAttribute("data-outcome") ?? "";
          win = outcome === "win" || outcome === "blackjack";
          lose = outcome === "lose" || outcome === "bust";
        }
        c.face.emissive.setRGB(1, 0.78, 0.35);
        c.face.emissiveIntensity = win ? 0.14 : 0;
        c.face.color.setScalar(lose ? 0.55 : 1);
      });
      for (const [el, c] of cards) {
        if (!present.has(el) && c.anim?.kind !== "discard") {
          c.anim = { kind: "discard", t0: now, dur: 620, from: c.group.position.clone(), to: trayPos.clone().setY(0.25), flipFrom: c.group.rotation.z, flipTo: Math.PI };
        }
        const a = c.anim;
        if (a && now < a.t0) {
          c.group.visible = false; // aún no le toca salir del zapato
          continue;
        }
        c.group.visible = true;
        if (a) {
          const u = Math.min(1, (now - a.t0) / a.dur);
          const e = ease(u);
          if (a.kind === "deal") {
            c.group.position.lerpVectors(a.from, c.target, e);
            c.group.position.y += Math.sin(Math.PI * u) * 0.9;
            c.group.rotation.y = -0.35 * (1 - e) + c.tilt * e;
            const fu = Math.min(1, Math.max(0, (u - 0.25) / 0.65));
            c.group.rotation.z = a.flipFrom + (a.flipTo - a.flipFrom) * ease(fu);
          } else if (a.kind === "squeeze") {
            // apretón: la esquina se levanta despacio (se asoma el anverso) y luego la carta se voltea de golpe
            c.group.position.lerp(c.target, 0.3);
            const peek = Math.min(1, u / 0.55);
            const turn = Math.max(0, (u - 0.55) / 0.45);
            const lift = 0.32 * Math.sin((Math.PI / 2) * peek) * (1 - turn);
            c.group.rotation.z = a.flipFrom + (a.flipTo - a.flipFrom) * (lift / Math.PI + (1 - lift / Math.PI) * ease(turn));
            c.group.rotation.x = 0.12 * Math.sin(Math.PI * peek) * (1 - turn);
            c.group.position.y = c.target.y + (0.12 * peek * (1 - turn) + Math.sin(Math.PI * turn) * 0.5) * c.scale;
            if (u >= 1) c.group.rotation.x = 0;
          } else if (a.kind === "flip") {
            c.group.position.lerp(c.target, 0.3);
            c.group.position.y = c.target.y + Math.sin(Math.PI * u) * 0.55 * c.scale;
            c.group.rotation.z = a.flipFrom + (a.flipTo - a.flipFrom) * e;
          } else {
            c.group.position.lerpVectors(a.from, a.to!, e);
            c.group.position.y += Math.sin(Math.PI * u) * 0.6;
            c.group.rotation.z = a.flipFrom + (a.flipTo - a.flipFrom) * e;
            c.group.rotation.y += 0.04;
          }
          if (u >= 1) {
            if (a.kind === "discard") {
              scene.remove(c.group);
              c.face.dispose();
              c.back.dispose();
              cards.delete(el);
              continue;
            }
            c.anim = null;
          }
        } else {
          c.group.position.lerp(c.target, 0.25);
          c.group.rotation.y += (c.tilt - c.group.rotation.y) * 0.2;
          c.group.rotation.z = c.up ? 0 : Math.PI;
          c.group.rotation.x = 0;
        }
      }

      // Baccarat: mientras una carta se «aprieta», el marcador de ese lado espera a que se vea la carta
      if (kind === "baccarat") {
        const peeking = new Set<Element>();
        for (const c of cards.values()) if (c.anim?.kind === "squeeze") { const sd = c.el.closest(".bac-side"); if (sd) peeking.add(sd); }
        host.querySelectorAll(".bac-side").forEach((sd) => {
          const v = peeking.has(sd) ? "true" : "false";
          if (sd.getAttribute("data-peek") !== v) sd.setAttribute("data-peek", v);
        });
      }

      // fichas
      const seenChips = new Set<Element>();
      host.querySelectorAll(".chip-stack").forEach((el) => {
        seenChips.add(el);
        let k = chips.get(el);
        if (!k) { k = makeChips(el, firstScan.size && now < 400 ? -9999 : now); chips.set(el, k); }
        const rw = rectWorld(el);
        k.target.copy(rw.c);
        k.r = rw.w * (kind === "baccarat" ? 0.8 : 0.55); // en Baccarat la pila HTML es chica: en 3D se ve como ficha real
        const mode = el.parentElement?.className ?? "";
        if (mode !== k.mode) { k.mode = mode; k.t0 = now; }
      });
      for (const [el, k] of chips) {
        const age = now - k.born;
        const u = (now - k.t0) / 1000;
        k.group.scale.setScalar(k.r);
        let pos = k.target;
        if (/chip-paid/.test(k.mode)) {
          const e = ease(Math.min(1, Math.max(0, (u - 0.15) / 0.7)));
          pos = dealerPos.clone().lerp(k.target, e);
        } else if (/chip-lost/.test(k.mode)) {
          const e = ease(Math.min(1, Math.max(0, (u - 0.5) / 0.8)));
          pos = k.target.clone().lerp(dealerPos, e);
          if (e >= 1) k.group.visible = false;
        }
        k.group.position.lerp(pos, 0.35);
        // caen una a una al aparecer
        k.group.children.forEach((m) => {
          const i = m.userData.i as number;
          const t = (age - i * 70) / 260;
          const base = 0.055 + i * 0.11;
          if (t < 0) { m.visible = false; return; }
          if (!m.userData.landed && t >= 1) { m.userData.landed = true; if (age < 4000) sChip(1); }
          m.visible = true;
          const e = Math.min(1, t);
          m.position.y = base + (1 - e) * (1 - e) * 2.2;
        });
        if (!seenChips.has(el)) { scene.remove(k.group); chips.delete(el); }
      }

      renderer.render(scene, camera);
    };
    renderer.setAnimationLoop(tick);
    const vis = () => renderer.setAnimationLoop(document.hidden ? null : tick);
    document.addEventListener("visibilitychange", vis);

    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", vis);
      renderer.setAnimationLoop(null);
      ro.disconnect();
      mo.disconnect();
      host.classList.remove("bj3d");
      host.querySelectorAll("[data-peek]").forEach((sd) => sd.removeAttribute("data-peek"));
      textures.forEach((t) => t.dispose());
      scene.traverse((o) => {
        if (o instanceof THREE.Mesh) {
          o.geometry.dispose();
          (Array.isArray(o.material) ? o.material : [o.material]).forEach((m: THREE.Material) => m.dispose());
        }
      });
      renderer.dispose();
    };
  }, [kind]);

  return <canvas ref={ref} className="bj3d-canvas" aria-hidden="true" data-testid="bj-3d" />;
}
