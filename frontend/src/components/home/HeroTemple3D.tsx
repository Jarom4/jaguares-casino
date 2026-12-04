"use client";

/**
 * Portada: pirámide maya de noche en 3D (three.js).
 *
 * La PRIMERA vez de cada visita hay una entrada de cine (~8 s, con «Saltar intro» y Esc): la cámara llega desde la selva
 * y se acerca entre los braseros hasta el pie de la escalinata mientras la niebla se abre, las antorchas se
 * encienden en cadena hacia la cima y, al iluminarse el santuario, entran el título y los botones. Las demás veces,
 * la entrada corta: la cámara sube desde el pie de la escalinata hasta un plano general; las antorchas de la escalera
 * se encienden de abajo arriba y el santuario de la cima se ilumina con un haz de luz dorada. Después la cámara respira
 * despacio y sigue un poco al ratón; las brasas suben y la selva se recorta contra el cielo.
 * A los lados parpadean luciérnagas y corre una neblina baja y fría.
 * La luna recorta el borde de la pirámide; las llamas se mecen con un núcleo claro; la puerta del santuario es un
 * portal dorado (sombreador con rayos y ondas) del que salen rayos de luz y una niebla que baja por la escalinata.
 * Sonido (si la persona lo activó): tambores mientras la cámara se acerca, un «fuush» por antorcha y un acorde con
 * campanas al abrirse el portal; luego queda el ambiente de selva nocturna (grillos, viento, fuego y un búho).
 *
 * Ligero a propósito: dibuja a ≤30 cuadros por segundo, a resolución moderada, solo mientras se ve (fuera de pantalla o
 * con la pestaña oculta se detiene) y no arranca hasta tener texturas y sombreadores listos (sin tirones).
 * Sin WebGL o con «reducir movimiento» no se monta y queda el fondo pintado en CSS.
 */
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import piedra from "@/assets/templo/piedra.webp";
import friso from "@/assets/templo/friso.webp";
import { flameTexture, glowTexture } from "@/components/fx/Temple3D";
import { sTempleDrum, sTempleReveal, sTorchIgnite } from "@/lib/sound";

const smooth = (a: number, b: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

function skyTexture() {
  const c = document.createElement("canvas");
  c.width = 16;
  c.height = 512;
  const g = c.getContext("2d")!;
  const gr = g.createLinearGradient(0, 0, 0, 512);
  gr.addColorStop(0, "#04040c");
  gr.addColorStop(0.42, "#0d0b1d");
  gr.addColorStop(0.62, "#2a1424");
  gr.addColorStop(0.74, "#6a2a1c");
  gr.addColorStop(0.8, "#b4521e");
  gr.addColorStop(0.86, "#1a0d08");
  gr.addColorStop(1, "#050302");
  g.fillStyle = gr;
  g.fillRect(0, 0, 16, 512);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Siluetas de selva (copas de ceibas y ramones) en una franja que se repite alrededor. */
function jungleTexture(seed: number) {
  const c = document.createElement("canvas");
  c.width = 1024;
  c.height = 256;
  const g = c.getContext("2d")!;
  let r = seed;
  const rnd = () => ((r = (r * 16807) % 2147483647) / 2147483647);
  g.fillStyle = "#030202";
  g.beginPath();
  g.moveTo(0, 256);
  for (let x = 0; x <= 1024; x += 8) g.lineTo(x, 190 + Math.sin(x / 60 + seed) * 10 + rnd() * 14);
  g.lineTo(1024, 256);
  g.fill();
  for (let i = 0; i < 26; i++) {
    const x = rnd() * 1024;
    const h = 60 + rnd() * 120;
    const w = 30 + rnd() * 60;
    g.beginPath();
    g.moveTo(x - 3, 256);
    g.lineTo(x - 2, 256 - h);
    g.lineTo(x + 2, 256 - h);
    g.lineTo(x + 3, 256);
    g.fill();
    // copa: varias elipses
    for (let k = 0; k < 6; k++) {
      const ex = x + (rnd() - 0.5) * w;
      const ey = 256 - h + (rnd() - 0.5) * 22;
      const rx = w * (0.25 + rnd() * 0.3);
      const ry = 10 + rnd() * 16;
      const gr = g.createRadialGradient(ex - rx * 0.4, ey - ry * 0.6, 1, ex, ey, rx * 1.1);
      gr.addColorStop(0, "#0d1816"); // franja lejana: solo un recorte oscuro, apenas azulado arriba
      gr.addColorStop(0.5, "#070d0c");
      gr.addColorStop(1, "#040706");
      g.fillStyle = gr;
      g.beginPath();
      g.ellipse(ex, ey, rx, ry, 0, 0, Math.PI * 2);
      g.fill();
      g.fillStyle = "#030202";
    }
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = THREE.RepeatWrapping;
  return t;
}

const CINE_KEY = "vc-hero-cine";

export function HeroTemple3D() {
  const ref = useRef<HTMLCanvasElement>(null);
  const skipRef = useRef<() => void>(() => {});
  const [cine, setCine] = useState(false);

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
    // Entrada de cine solo la PRIMERA vez de cada visita (pestaña); al recargar, la entrada corta de siempre.
    let firstVisit = false;
    try {
      firstVisit = !sessionStorage.getItem(CINE_KEY);
      sessionStorage.setItem(CINE_KEY, "1");
    } catch {
      /* sin almacenamiento: entrada corta */
    }
    let cineOn = firstVisit;
    const endCine = () => {
      if (!cineOn) return;
      cineOn = false;
      host.classList.remove("hero-cine"); // el título y los botones entran ahora
      setCine(false);
    };
    if (cineOn) {
      host.classList.add("hero-cine");
      setCine(true);
    }
    const failsafe = window.setTimeout(() => { if (!started) endCine(); }, 3500); // si la escena no arranca, se ve el texto
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.25));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.5;

    const disposables: { dispose(): void }[] = [];
    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x1a0d0a, 0.018);
    const camera = new THREE.PerspectiveCamera(48, 1, 0.1, 400);

    // ---------------------------------------------------------------- texturas
    let texLoaded = 0;
    const onTex = () => { texLoaded++; };
    const loader = new THREE.TextureLoader();
    const stoneBase = loader.load(piedra.src, onTex, undefined, onTex);
    const friezeBase = loader.load(friso.src, onTex, undefined, onTex);
    stoneBase.colorSpace = friezeBase.colorSpace = THREE.SRGBColorSpace;
    disposables.push(stoneBase, friezeBase);
    const stoneTex = (rx: number, ry: number) => {
      const t = stoneBase.clone();
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(rx, ry);
      t.needsUpdate = true;
      disposables.push(t);
      return t;
    };
    const stoneMat = (rx: number, ry: number, color: number) => {
      const map = stoneTex(rx, ry);
      const m = new THREE.MeshStandardMaterial({ map, bumpMap: map, bumpScale: 1.6, roughness: 0.95, color });
      disposables.push(m);
      return m;
    };
    const flameT = flameTexture();
    const glowT = glowTexture();
    disposables.push(flameT, glowT);
    const box = (w: number, h: number, d: number, mat: THREE.Material) => {
      const geo = new THREE.BoxGeometry(w, h, d);
      disposables.push(geo);
      return new THREE.Mesh(geo, mat);
    };

    // ---------------------------------------------------------------- cielo, estrellas, luna, selva
    const skyT = skyTexture();
    disposables.push(skyT);
    const skyGeo = new THREE.SphereGeometry(200, 32, 16);
    const skyMat = new THREE.MeshBasicMaterial({ map: skyT, side: THREE.BackSide, fog: false, depthWrite: false });
    disposables.push(skyGeo, skyMat);
    scene.add(new THREE.Mesh(skyGeo, skyMat));

    const NS = 900;
    const sp = new Float32Array(NS * 3);
    for (let i = 0; i < NS; i++) {
      const th = Math.random() * Math.PI * 2;
      const ph = Math.random() * 0.48 * Math.PI; // solo arriba del horizonte
      sp[i * 3] = 180 * Math.cos(ph) * Math.sin(th);
      sp[i * 3 + 1] = 20 + 160 * Math.sin(ph);
      sp[i * 3 + 2] = -180 * Math.cos(ph) * Math.cos(th);
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute("position", new THREE.BufferAttribute(sp, 3));
    const starMat = new THREE.PointsMaterial({ map: glowT, color: 0xfff4dc, size: 1.4, transparent: true, depthWrite: false, fog: false, blending: THREE.AdditiveBlending });
    disposables.push(starGeo, starMat);
    scene.add(new THREE.Points(starGeo, starMat));

    const moonMat = new THREE.SpriteMaterial({ map: glowT, color: 0xffe9c4, fog: false, depthWrite: false, blending: THREE.AdditiveBlending });
    disposables.push(moonMat);
    const moon = new THREE.Sprite(moonMat);
    moon.scale.setScalar(26);
    moon.position.set(-62, 70, -150);
    scene.add(moon);
    const moonCoreMat = new THREE.SpriteMaterial({ map: glowT, color: 0xffffff, fog: false, depthWrite: false });
    disposables.push(moonCoreMat);
    const moonCore = new THREE.Sprite(moonCoreMat);
    moonCore.scale.setScalar(7);
    moonCore.position.copy(moon.position);
    scene.add(moonCore);

    for (const [radius, seed, y, h] of [[150, 7, 4, 34], [110, 31, 1, 26]] as const) {
      const jt = jungleTexture(seed);
      jt.repeat.set(3, 1);
      disposables.push(jt);
      const geo = new THREE.CylinderGeometry(radius, radius, h, 48, 1, true);
      const mat = new THREE.MeshBasicMaterial({ map: jt, transparent: true, alphaTest: 0.5, side: THREE.BackSide, fog: false, depthWrite: true });
      disposables.push(geo, mat);
      const ring = new THREE.Mesh(geo, mat);
      ring.position.y = y + h / 2 - 6;
      scene.add(ring);
    }

    // suelo
    const groundGeo = new THREE.PlaneGeometry(400, 400);
    const ground = new THREE.Mesh(groundGeo, stoneMat(60, 60, 0x3b3226));
    disposables.push(groundGeo);
    ground.rotation.x = -Math.PI / 2;
    scene.add(ground);

    // ---------------------------------------------------------------- luces
    scene.add(new THREE.HemisphereLight(0x6f7cc0, 0x3a1e0c, 1.2)); // luna fría arriba, tierra cálida abajo
    const moonLight = new THREE.DirectionalLight(0xa9bbff, 1.5);
    moonLight.position.set(-40, 60, -20);
    scene.add(moonLight);
    // contraluz de luna: marca el borde de cada cuerpo y de la escalinata contra el cielo
    const rimLight = new THREE.DirectionalLight(0x9fb6ff, 1.1);
    rimLight.position.set(-30, 34, -70);
    scene.add(rimLight);
    const sideFill = new THREE.DirectionalLight(0x8f9cd6, 0.45); // relleno frío desde la derecha: se leen los escalones
    sideFill.position.set(50, 20, 30);
    scene.add(sideFill);
    const warm = new THREE.PointLight(0xff8a3a, 0, 70, 1.4); // escalinata (sube al encender las antorchas)
    warm.position.set(0, 8, 16);
    scene.add(warm);
    const shrineLight = new THREE.PointLight(0xffc56a, 0, 40, 1.5);
    shrineLight.position.set(0, 26, 4);
    scene.add(shrineLight);

    // ---------------------------------------------------------------- pirámide escalonada
    const TIERS = 8;
    const TIER_H = 2.6;
    const BASE = 44;
    const STEP_IN = 2.4;
    const pyramid = new THREE.Group();
    for (let i = 0; i < TIERS; i++) {
      const w = BASE - i * STEP_IN * 2;
      const tier = box(w, TIER_H, w, stoneMat(w / 6, 0.6, i % 2 ? 0xa3937a : 0x968770));
      tier.position.y = TIER_H / 2 + i * TIER_H;
      pyramid.add(tier);
      // moldura (cornisa) que sobresale en cada cuerpo
      const lip = box(w + 0.5, 0.35, w + 0.5, stoneMat(w / 6, 0.1, 0x7f725e));
      lip.position.y = (i + 1) * TIER_H - 0.17;
      pyramid.add(lip);
    }
    const TOP = TIERS * TIER_H;
    // escalinata central: escalones en la cara frontal (+z), con alfardas a los lados
    const stairW = 8;
    const STEPS = 40;
    const stairMat = stoneMat(1.4, 0.15, 0xb4a487);
    const stairGeo = new THREE.BoxGeometry(stairW, TOP / STEPS + 0.02, 1.2);
    disposables.push(stairGeo);
    const stairs = new THREE.InstancedMesh(stairGeo, stairMat, STEPS);
    const m4 = new THREE.Matrix4();
    for (let k = 0; k < STEPS; k++) {
      const y = (k + 0.5) * (TOP / STEPS);
      const z = BASE / 2 + 1.2 - (k / STEPS) * (TIERS * STEP_IN) - 0.6;
      m4.makeTranslation(0, y, z);
      stairs.setMatrixAt(k, m4);
    }
    pyramid.add(stairs);
    const rampLen = Math.hypot(TOP, TIERS * STEP_IN + 1.2);
    for (const side of [-1, 1]) {
      const ramp = box(1.2, 1.1, rampLen, stoneMat(0.3, rampLen / 4, 0x8d7f69));
      ramp.position.set(side * (stairW / 2 + 0.6), TOP / 2 + 0.3, BASE / 2 + 0.6 - (TIERS * STEP_IN) / 2);
      ramp.rotation.x = Math.atan2(TOP, TIERS * STEP_IN + 1.2);
      pyramid.add(ramp);
    }

    // santuario en la cima: cuerpo, crestería y puerta encendida; friso de oro alrededor
    const shrine = new THREE.Group();
    shrine.position.y = TOP;
    const body = box(10, 5, 8, stoneMat(2, 1, 0xa89878));
    body.position.y = 2.5;
    shrine.add(body);
    const fT = friezeBase.clone();
    fT.wrapS = THREE.RepeatWrapping;
    fT.repeat.set(5, 1);
    fT.needsUpdate = true;
    disposables.push(fT);
    const goldMat = new THREE.MeshStandardMaterial({ map: fT, emissive: 0x6b4512, emissiveMap: fT, emissiveIntensity: 0.9, metalness: 0.7, roughness: 0.4 });
    disposables.push(goldMat);
    const band = box(10.3, 1, 8.3, goldMat);
    band.position.y = 4.2;
    shrine.add(band);
    const roof = box(8.4, 1.4, 6.6, stoneMat(1.6, 0.3, 0x8f8068));
    roof.position.y = 5.7;
    shrine.add(roof);
    const crest = box(6, 3.6, 0.8, stoneMat(1.2, 0.8, 0x9a8a70)); // crestería
    crest.position.set(0, 8.2, -1.2);
    shrine.add(crest);
    // puerta-portal: luz dorada viva (sombreador) con marco de piedra y dintel de oro
    const portalMat = new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uGlow: { value: 0 } },
      vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
      fragmentShader: `
        uniform float uTime; uniform float uGlow; varying vec2 vUv;
        void main(){
          vec2 p = vUv - vec2(0.5, 0.42);
          p.x *= 0.72;
          float r = length(p);
          float a = atan(p.y, p.x);
          float rays = 0.55 + 0.45 * sin(a * 9.0 + uTime * 1.3) * sin(a * 5.0 - uTime * 0.8);
          float core = smoothstep(0.62, 0.0, r);
          vec3 col = mix(vec3(1.0, 0.42, 0.08), vec3(1.0, 0.94, 0.74), core);
          col *= (0.5 + 0.5 * rays * (1.0 - core * 0.6));
          col += vec3(1.0, 0.82, 0.5) * 0.22 * sin(r * 30.0 - uTime * 3.2) * core;
          col *= 0.18 + 1.5 * uGlow;
          gl_FragColor = vec4(col, 1.0);
        }`,
      fog: false,
    });
    disposables.push(portalMat);
    const doorGeo = new THREE.PlaneGeometry(2.4, 3.4);
    disposables.push(doorGeo);
    const door = new THREE.Mesh(doorGeo, portalMat);
    door.position.set(0, 1.7, 4.02);
    shrine.add(door);
    for (const side of [-1, 1]) {
      const jamb = box(0.55, 3.9, 0.7, stoneMat(0.2, 0.6, 0xb3a283));
      jamb.position.set(side * 1.48, 1.95, 4.05);
      shrine.add(jamb);
    }
    const lintel = box(3.7, 0.6, 0.8, goldMat);
    lintel.position.set(0, 3.85, 4.08);
    shrine.add(lintel);
    // rayos de luz que salen del portal hacia la escalinata (planos aditivos con degradado)
    const rayT = (() => {
      const c = document.createElement("canvas");
      c.width = 64;
      c.height = 256;
      const g = c.getContext("2d")!;
      const v = g.createLinearGradient(0, 0, 0, 256);
      v.addColorStop(0, "rgba(255,214,140,1)");
      v.addColorStop(0.35, "rgba(255,170,80,0.45)");
      v.addColorStop(1, "rgba(255,140,60,0)");
      g.fillStyle = v;
      g.fillRect(0, 0, 64, 256);
      g.globalCompositeOperation = "destination-in";
      const h = g.createLinearGradient(0, 0, 64, 0);
      h.addColorStop(0, "rgba(0,0,0,0)");
      h.addColorStop(0.5, "rgba(0,0,0,1)");
      h.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = h;
      g.fillRect(0, 0, 64, 256);
      const t = new THREE.CanvasTexture(c);
      t.colorSpace = THREE.SRGBColorSpace;
      return t;
    })();
    disposables.push(rayT);
    const rayGeo = new THREE.PlaneGeometry(1, 1);
    rayGeo.translate(0, -0.5, 0); // el rayo nace en el portal y se alarga hacia fuera
    disposables.push(rayGeo);
    type Ray = { m: THREE.Mesh; mat: THREE.MeshBasicMaterial; seed: number };
    const rays: Ray[] = [];
    for (let i = 0; i < 7; i++) {
      const mat = new THREE.MeshBasicMaterial({ map: rayT, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide, fog: false });
      disposables.push(mat);
      const m = new THREE.Mesh(rayGeo, mat);
      m.position.set(0, 1.7, 4.1);
      m.scale.set(0.9 + Math.random() * 1.1, 11 + Math.random() * 6, 1);
      m.rotation.set(-Math.PI / 2 + 0.55 + (Math.random() - 0.5) * 0.35, 0, ((i - 3) / 3) * 0.55);
      shrine.add(m);
      rays.push({ m, mat, seed: Math.random() * 10 });
    }
    // haz de luz que sale de la puerta hacia el cielo
    const beamGeo = new THREE.CylinderGeometry(0.6, 3.2, 60, 24, 1, true);
    const beamMat = new THREE.MeshBasicMaterial({ color: 0xffc66b, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide, fog: false });
    disposables.push(beamGeo, beamMat);
    const beam = new THREE.Mesh(beamGeo, beamMat);
    beam.position.set(0, 36, 0.5);
    shrine.add(beam);
    pyramid.add(shrine);
    scene.add(pyramid);

    // ---------------------------------------------------------------- antorchas de la escalinata
    const flameMat = new THREE.SpriteMaterial({ map: flameT, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, fog: false }); // el fuego no se apaga con la niebla
    const haloMat = new THREE.SpriteMaterial({ map: glowT, color: 0xff8a3a, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.4 });
    disposables.push(flameMat, haloMat);
    type Torch = { fire: THREE.Sprite; halo: THREE.Sprite; core?: THREE.Sprite; bx: number; at: number; seed: number; size: number };
    const torches: Torch[] = [];
    // núcleo blanco-amarillo de cada llama (más caliente y más quieto que la llama de fuera)
    const addCore = (tc: Torch) => {
      const m = flameMat.clone();
      m.color.set(0xfff0c0);
      disposables.push(m);
      const core = new THREE.Sprite(m);
      core.position.copy(tc.fire.position);
      core.position.y -= tc.size * 0.12;
      scene.add(core);
      tc.core = core;
    };
    for (let i = 0; i < TIERS; i++) {
      for (const side of [-1, 1]) {
        const y = (i + 1) * TIER_H + 0.2;
        const z = BASE / 2 - i * STEP_IN + 0.4;
        const x = side * (stairW / 2 + 1.9);
        const post = box(0.35, 0.7, 0.35, stoneMat(0.2, 0.2, 0x5b4d3c));
        post.position.set(x, y + 0.15, z);
        scene.add(post);
        const size = 1.5;
        const fire = new THREE.Sprite(flameMat.clone());
        const halo = new THREE.Sprite(haloMat.clone());
        disposables.push(fire.material, halo.material);
        fire.position.set(x, y + 1.1, z);
        halo.position.set(x, y + 1, z);
        scene.add(fire, halo);
        const tc: Torch = { fire, halo, bx: x, at: 0.9 + i * 0.22, seed: Math.random() * 100, size };
        addCore(tc);
        torches.push(tc);
      }
    }
    // dos braseros grandes al pie
    for (const side of [-1, 1]) {
      const stand = box(1.6, 2.2, 1.6, stoneMat(0.4, 0.5, 0x6d5f4b));
      stand.position.set(side * 10, 1.1, BASE / 2 + 8);
      scene.add(stand);
      const fire = new THREE.Sprite(flameMat.clone());
      const halo = new THREE.Sprite(haloMat.clone());
      disposables.push(fire.material, halo.material);
      fire.position.set(side * 10, 3.6, BASE / 2 + 8);
      halo.position.set(side * 10, 3.4, BASE / 2 + 8);
      scene.add(fire, halo);
      const tc: Torch = { fire, halo, bx: side * 10, at: 0.55, seed: Math.random() * 100, size: 3.6 };
      addCore(tc);
      torches.push(tc);
    }

    // ---------------------------------------------------------------- brasas
    const N = 220;
    const pos = new Float32Array(N * 3);
    const vel = new Float32Array(N);
    const resetEmber = (i: number, anywhere: boolean) => {
      const t = torches[(Math.random() * torches.length) | 0];
      pos[i * 3] = t.fire.position.x + (Math.random() - 0.5) * 1.2;
      pos[i * 3 + 1] = anywhere ? t.fire.position.y + Math.random() * 14 : t.fire.position.y;
      pos[i * 3 + 2] = t.fire.position.z + (Math.random() - 0.5) * 1.2;
      vel[i] = 0.9 + Math.random() * 1.8;
    };
    for (let i = 0; i < N; i++) resetEmber(i, true);
    const emberGeo = new THREE.BufferGeometry();
    emberGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const emberMat = new THREE.PointsMaterial({ map: glowT, color: 0xffa04a, size: 0.35, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0 });
    disposables.push(emberGeo, emberMat);
    scene.add(new THREE.Points(emberGeo, emberMat));

    // ---------------------------------------------------------------- neblina dorada que baja del portal por la escalinata
    const mistFrom = new THREE.Vector3(0, TOP + 1.2, BASE / 2 - TIERS * STEP_IN + 1.5);
    const mistTo = new THREE.Vector3(0, 1.5, BASE / 2 + 5);
    type Mist = { s: THREE.Sprite; mat: THREE.SpriteMaterial; u: number; side: number; speed: number };
    const mists: Mist[] = [];
    for (let i = 0; i < 18; i++) {
      const mat = new THREE.SpriteMaterial({ map: glowT, color: 0xffb862, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false });
      disposables.push(mat);
      const s = new THREE.Sprite(mat);
      scene.add(s);
      mists.push({ s, mat, u: i / 18, side: (Math.random() - 0.5) * 2, speed: 0.045 + Math.random() * 0.03 });
    }

    // ---------------------------------------------------------------- noche en la selva
    let tr = 977;
    const trnd = () => ((tr = (tr * 16807) % 2147483647) / 2147483647);

    // luciérnagas: parpadean a los lados de la pirámide
    const NF = 110;
    const ffPos = new Float32Array(NF * 3);
    const ffCol = new Float32Array(NF * 3);
    const ffSeed = new Float32Array(NF);
    for (let i = 0; i < NF; i++) {
      const side = i % 2 ? 1 : -1;
      ffPos[i * 3] = side * (26 + trnd() * 45);
      ffPos[i * 3 + 1] = 0.8 + trnd() * 7;
      ffPos[i * 3 + 2] = -35 + trnd() * 75;
      ffSeed[i] = trnd() * 100;
    }
    const ffGeo = new THREE.BufferGeometry();
    ffGeo.setAttribute("position", new THREE.BufferAttribute(ffPos, 3));
    ffGeo.setAttribute("color", new THREE.BufferAttribute(ffCol, 3));
    const ffMat = new THREE.PointsMaterial({ map: glowT, size: 1.1, vertexColors: true, transparent: true, depthWrite: false, fog: false, blending: THREE.AdditiveBlending });
    disposables.push(ffGeo, ffMat);
    scene.add(new THREE.Points(ffGeo, ffMat));

    // neblina baja y fría a ras de suelo
    type GroundMist = { s: THREE.Sprite; mat: THREE.SpriteMaterial; x0: number; speed: number; seed: number };
    const groundMists: GroundMist[] = [];
    for (let i = 0; i < 12; i++) {
      const mat = new THREE.SpriteMaterial({ map: glowT, color: 0x7f93bf, transparent: true, opacity: 0, depthWrite: false, fog: false });
      disposables.push(mat);
      const s = new THREE.Sprite(mat);
      const side = i % 2 ? 1 : -1;
      const x0 = side * (30 + trnd() * 40);
      s.position.set(x0, 1.6, -40 + trnd() * 75);
      s.scale.set(34 + trnd() * 20, 7 + trnd() * 4, 1);
      scene.add(s);
      groundMists.push({ s, mat, x0, speed: 0.15 + trnd() * 0.25, seed: trnd() * 100 });
    }

    // ---------------------------------------------------------------- cámara y bucle
    const resize = () => {
      const w = host.clientWidth, h = host.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.fov = w / h < 0.9 ? 64 : 46; // teléfono: más abierto para que quepa la pirámide
      // en pantallas anchas la pirámide se corre a la derecha para no quedar detrás del texto
      if (w / h > 1.2) camera.setViewOffset(w, h, -w * 0.2, 0, w, h);
      else if (w / h < 0.9) camera.setViewOffset(w, h, 0, h * 0.2, w, h); // teléfono: pirámide en la mitad de arriba
      else camera.clearViewOffset();
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(host);
    resize();

    const mouse = new THREE.Vector2();
    const onMove = (e: PointerEvent) => mouse.set(e.clientX / window.innerWidth - 0.5, e.clientY / window.innerHeight - 0.5);
    window.addEventListener("pointermove", onMove, { passive: true });

    const camFrom = new THREE.Vector3(0, 2.2, BASE / 2 + 12);
    const camTo = new THREE.Vector3(14, 13, BASE / 2 + 46);
    const lookFrom = new THREE.Vector3(0, TOP + 4, 0);
    const lookTo = new THREE.Vector3(0, TOP * 0.55, 0);
    const look = new THREE.Vector3();
    const INTRO = 4.2;
    // Entrada de cine: de la selva al pie de la escalinata (APPROACH s) y luego la subida de siempre. El fuego se
    // corre SHIFT s para encenderse mientras la cámara llega; el texto entra al final.
    const APPROACH = cineOn ? 3.6 : 0;
    const SHIFT = cineOn ? 1.9 : 0;
    const TEXT_AT = APPROACH + 2.3;
    const END = APPROACH + INTRO;
    const approach = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-34, 5, 104),
      new THREE.Vector3(-18, 3.6, 76),
      new THREE.Vector3(-5, 2.6, 50),
      camFrom.clone(),
    ]);
    const lookStart = new THREE.Vector3(0, TOP * 0.45, 0);
    // sonido de la entrada de cine (solo suena si la persona ya activó el audio: el toque en «Entendido»)
    type Cue = { at: number; play: () => void; done: boolean };
    const cues: Cue[] = [];
    if (cineOn) {
      [0.35, 1.25, 2.0, 2.6, 3.1, 3.5].forEach((at, i) => cues.push({ at, play: () => sTempleDrum(0.45 + i * 0.11), done: false }));
      cues.push({ at: 0.55 + SHIFT, play: () => sTorchIgnite(1, 0.9), done: false });
      for (let i = 0; i < TIERS; i++) {
        cues.push({ at: 0.9 + i * 0.22 + SHIFT, play: () => sTorchIgnite(0.4, 1 + i * 0.09), done: false });
      }
      cues.push({ at: 2.6 + SHIFT, play: () => sTempleReveal(), done: false });
    }
    const FOG = 0.018;
    const notice = document.querySelector<HTMLDialogElement>("dialog.demo-notice");
    let t = 0;
    let last = 0;
    let lastDraw = 0;
    let started = false;
    let visible = true;
    let disposed = false;

    const tick = (now: number) => {
      if (!started || !visible) return;
      if (now - lastDraw < 32) return; // ≤30 cuadros por segundo: de sobra para fuego y cámara lenta
      lastDraw = now;
      // la entrada de cine sigue el reloj real aunque el equipo dibuje pocos cuadros (dura lo mismo en uno lento)
      const dt = Math.min(cineOn ? 0.25 : 0.05, last ? (now - last) / 1000 : 0.016);
      last = now;
      // mientras el aviso de «demo» esté abierto, la entrada de cine espera en su primer cuadro
      if (cineOn && notice?.open) {
        renderer.render(scene, camera);
        return;
      }
      t += dt;
      const k = smooth(0, INTRO, t - APPROACH);
      if (t < APPROACH) {
        // acercamiento: llega desde la selva, pasa entre los braseros y levanta la mirada hacia la cima
        const u = smooth(0, APPROACH, t);
        camera.position.copy(approach.getPoint(u));
        camera.position.y += Math.sin(t * 2.3) * 0.07; // leve paso de cámara en mano
        look.lerpVectors(lookStart, lookFrom, u * u);
        (scene.fog as THREE.FogExp2).density = FOG * (0.55 + 0.45 * u); // la niebla se abre al llegar
      } else {
        camera.position.lerpVectors(camFrom, camTo, k);
        look.lerpVectors(lookFrom, lookTo, k);
        (scene.fog as THREE.FogExp2).density = FOG;
      }
      // respiración y parallax después de la intro
      const s = t * 0.25;
      camera.position.x += (Math.sin(s) * 3 + mouse.x * 6) * k;
      camera.position.y += (Math.sin(s * 1.3) * 0.8 - mouse.y * 3) * k;
      camera.lookAt(look);
      const ffOn = smooth(0.3, 2.2, t);
      for (let i = 0; i < NF; i++) {
        const sd = ffSeed[i];
        const blink = Math.max(0, Math.sin(t * (0.8 + (sd % 1.3)) + sd)) ** 6 * ffOn;
        ffCol[i * 3] = 0.75 * blink;
        ffCol[i * 3 + 1] = blink;
        ffCol[i * 3 + 2] = 0.35 * blink;
        ffPos[i * 3] += Math.sin(t * 0.5 + sd) * 0.012;
        ffPos[i * 3 + 1] += Math.cos(t * 0.7 + sd * 2) * 0.008;
      }
      ffGeo.attributes.position.needsUpdate = true;
      ffGeo.attributes.color.needsUpdate = true;
      for (const gm of groundMists) {
        gm.s.position.x = gm.x0 + Math.sin(t * gm.speed * 0.5 + gm.seed) * 6;
        gm.mat.opacity = 0.11 * (0.7 + 0.3 * Math.sin(t * 0.3 + gm.seed));
      }
      if (cineOn && t >= TEXT_AT) endCine();
      // antorchas encendiéndose de abajo arriba
      let lit = 0;
      for (const tc of torches) {
        const on = smooth(tc.at + SHIFT, tc.at + SHIFT + 0.35, t);
        lit += on;
        const n = Math.sin(t * 11 + tc.seed) * 0.5 + Math.sin(t * 27 + tc.seed * 3) * 0.3;
        const lick = Math.sin(t * 6.3 + tc.seed) * 0.6 + Math.sin(t * 15.7 + tc.seed * 2) * 0.4; // la llama se mece
        tc.fire.position.x = tc.bx + lick * tc.size * 0.05;
        tc.fire.material.rotation = lick * 0.09;
        tc.fire.scale.set(tc.size * 0.55 * on * (1 + n * 0.06), tc.size * on * (1 + n * 0.14), 1);
        tc.halo.scale.setScalar(tc.size * 3.4 * on * (0.9 + n * 0.08));
        tc.halo.material.opacity = 0.4 * (0.85 + n * 0.15);
        if (tc.core) {
          tc.core.position.x = tc.bx + lick * tc.size * 0.02;
          tc.core.scale.set(tc.size * 0.26 * on, tc.size * 0.5 * on * (1 + n * 0.08), 1);
        }
      }
      warm.intensity = 420 * (lit / torches.length) * (0.92 + Math.sin(t * 9) * 0.05);
      // santuario y haz de luz al final
      const glow = smooth(2.6 + SHIFT, 3.8 + SHIFT, t);
      shrineLight.intensity = 380 * glow * (0.9 + Math.sin(t * 2.1) * 0.1);
      beamMat.opacity = 0.16 * glow * (0.85 + Math.sin(t * 1.7) * 0.15);
      portalMat.uniforms.uTime.value = t;
      portalMat.uniforms.uGlow.value = glow * (0.92 + Math.sin(t * 2.1) * 0.08);
      for (const r of rays) r.mat.opacity = 0.3 * glow * (0.55 + 0.45 * Math.sin(t * 0.9 + r.seed));
      for (const m of mists) {
        m.u += dt * m.speed;
        if (m.u > 1) {
          m.u -= 1;
          m.side = (Math.random() - 0.5) * 2;
        }
        m.s.position.lerpVectors(mistFrom, mistTo, m.u);
        m.s.position.x += m.side * (1 + m.u * 4) + Math.sin(t * 0.7 + m.side * 5) * 0.4;
        m.s.scale.setScalar(3 + m.u * 9);
        m.mat.opacity = 0.3 * glow * Math.sin(Math.PI * m.u);
      }
      for (const c of cues) {
        if (!c.done && t >= c.at) {
          c.done = true;
          if (t - c.at < 0.4) c.play(); // si se saltó la intro, no suenan de golpe
        }
      }
      emberMat.opacity = 0.9 * smooth(1 + SHIFT, 2.5 + SHIFT, t);
      for (let i = 0; i < N; i++) {
        pos[i * 3 + 1] += vel[i] * dt;
        pos[i * 3] += Math.sin(t * 1.3 + i) * 0.01;
        if (pos[i * 3 + 1] > 40) resetEmber(i, false);
      }
      emberGeo.attributes.position.needsUpdate = true;
      renderer.render(scene, camera);
    };

    void (async () => {
      const t0 = performance.now();
      while (texLoaded < 2 && performance.now() - t0 < 2000 && !disposed) await new Promise((r) => setTimeout(r, 30));
      try { await renderer.compileAsync(scene, camera); } catch { /* se compila al dibujar */ }
      if (disposed) return;
      camera.position.copy(cineOn ? approach.getPoint(0) : camFrom);
      camera.lookAt(cineOn ? lookStart : lookFrom);
      renderer.render(scene, camera);
      started = true;
      host.classList.add("hero3d-on");
    })();

    // «Saltar intro» (o Esc): todo al estado final de golpe
    skipRef.current = () => {
      t = Math.max(t, END);
      last = 0;
      endCine();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && cineOn && !notice?.open) skipRef.current(); };
    window.addEventListener("keydown", onKey);

    renderer.setAnimationLoop(tick);
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting && !document.hidden; last = 0; });
    io.observe(host);
    const vis = () => { visible = !document.hidden; last = 0; };
    document.addEventListener("visibilitychange", vis);

    return () => {
      disposed = true;
      window.clearTimeout(failsafe);
      window.removeEventListener("keydown", onKey);
      endCine();
      renderer.setAnimationLoop(null);
      io.disconnect();
      ro.disconnect();
      document.removeEventListener("visibilitychange", vis);
      window.removeEventListener("pointermove", onMove);
      host.classList.remove("hero3d-on");
      stairs.dispose();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
    };
  }, []);

  return (
    <>
      <canvas ref={ref} className="hero3d-canvas" aria-hidden="true" data-testid="hero-3d" />
      {cine && (
        <button type="button" className="hero-skip" onClick={() => skipRef.current()} data-testid="hero-skip">
          Saltar intro <span aria-hidden="true">›</span>
        </button>
      )}
    </>
  );
}
