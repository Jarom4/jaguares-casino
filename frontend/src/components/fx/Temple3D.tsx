"use client";

/**
 * Templo jaguar en 3D (three.js): fondo vivo de cada sala de juego y la ENTRADA a ella.
 *
 * Al abrir un juego la cámara camina por un pasillo de piedra con antorchas y friso de oro, las losas de la puerta se
 * deslizan y entra a la cámara del templo (pirámide escalonada, braseros, columnas, brasas que suben). Mientras dura
 * la entrada la mesa espera oculta (`data-entering` en .games-stage) y aparece al cruzar la puerta. Un toque o una
 * tecla la saltan. La primera vez por sesión es completa (~3.4 s); las siguientes, corta (~1.6 s).
 * Sin WebGL o con «reducir movimiento» no se monta: queda el fondo de piedra en CSS y la mesa al instante.
 */
import { useEffect, useRef } from "react";
import * as THREE from "three";
import { fx3d } from "@/lib/fx3d";
import piedra from "@/assets/templo/piedra.webp";
import friso from "@/assets/templo/friso.webp";
import { sStoneDoor } from "@/lib/sound";
import { fxRand } from "@/lib/fxRandom";

const ACCENT: Record<string, number> = {
  blackjack: 0xffb347,
  ruleta: 0xff5a3c,
  baccarat: 0xc89bff,
  poker: 0xffc46b,
  crash: 0xff7a3a,
};

export function flameTexture() {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 128;
  const g = c.getContext("2d")!;
  const gr = g.createRadialGradient(32, 92, 2, 32, 80, 60);
  gr.addColorStop(0, "rgba(255,250,220,1)");
  gr.addColorStop(0.18, "rgba(255,200,90,0.95)");
  gr.addColorStop(0.45, "rgba(255,110,30,0.55)");
  gr.addColorStop(1, "rgba(255,60,10,0)");
  g.fillStyle = gr;
  g.beginPath();
  g.moveTo(32, 2);
  g.bezierCurveTo(52, 50, 62, 80, 50, 108);
  g.quadraticCurveTo(32, 126, 14, 108);
  g.bezierCurveTo(2, 80, 12, 50, 32, 2);
  g.fill();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export function glowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0, "rgba(255,255,255,1)");
  gr.addColorStop(0.25, "rgba(255,255,255,0.45)");
  gr.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = gr;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

const smooth = (a: number, b: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);

export function Temple3D({ game }: { game: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const stage = canvas?.closest(".games-stage") as HTMLElement | null;
    const noEntry = () => stage?.setAttribute("data-entering", "false");
    if (!canvas || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return noEntry();
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
    } catch {
      return noEntry();
    }
    canvas.parentElement?.classList.add("gb-3d");
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1)); // pantalla completa: más resolución trababa la entrada
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.35;

    const accent = new THREE.Color(ACCENT[game] ?? 0xffb347);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x070504);
    scene.fog = new THREE.FogExp2(0x0b0705, 0.05);
    const camera = new THREE.PerspectiveCamera(62, 1, 0.1, 120);

    // ---------------------------------------------------------------- texturas y materiales
    const disposables: { dispose(): void }[] = [];
    const loader = new THREE.TextureLoader();
    let texLoaded = 0;
    const onTex = () => { texLoaded++; };
    const stoneBase = loader.load(piedra.src, onTex, undefined, onTex);
    const friezeBase = loader.load(friso.src, onTex, undefined, onTex);
    stoneBase.colorSpace = friezeBase.colorSpace = THREE.SRGBColorSpace;
    disposables.push(stoneBase, friezeBase);
    const aniso = renderer.capabilities.getMaxAnisotropy();
    const stoneTex = (rx: number, ry: number) => {
      const t = stoneBase.clone();
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(rx, ry);
      t.anisotropy = aniso;
      t.needsUpdate = true;
      disposables.push(t);
      return t;
    };
    const stoneMat = (rx: number, ry: number, color = 0xb8a88c) => {
      const map = stoneTex(rx, ry);
      const m = new THREE.MeshStandardMaterial({ map, bumpMap: map, bumpScale: 2.2, roughness: 0.92, color, side: THREE.DoubleSide });
      disposables.push(m);
      return m;
    };
    const friezeMat = (rx: number) => {
      const t = friezeBase.clone();
      t.wrapS = THREE.RepeatWrapping;
      t.repeat.set(rx, 1);
      t.anisotropy = aniso;
      t.needsUpdate = true;
      disposables.push(t);
      const m = new THREE.MeshStandardMaterial({ map: t, roughness: 0.45, metalness: 0.55, emissive: 0x3a2508, emissiveMap: t, emissiveIntensity: 0.6, side: THREE.DoubleSide });
      disposables.push(m);
      return m;
    };
    const flameT = flameTexture();
    const glowT = glowTexture();
    disposables.push(flameT, glowT);
    const plane = (w: number, h: number, mat: THREE.Material) => {
      const geo = new THREE.PlaneGeometry(w, h);
      disposables.push(geo);
      return new THREE.Mesh(geo, mat);
    };
    const box = (w: number, h: number, d: number, mat: THREE.Material) => {
      const geo = new THREE.BoxGeometry(w, h, d);
      disposables.push(geo);
      return new THREE.Mesh(geo, mat);
    };

    scene.add(new THREE.HemisphereLight(0x6a5238, 0x0a0604, 0.6));

    // ---------------------------------------------------------------- pasillo (z de +4 a −24)
    const L = 28, zc = -10, HW = 2, WH = 3;
    const floor = plane(HW * 2, L, stoneMat(2, 14, 0x9a8a70));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(0, 0, zc);
    scene.add(floor);
    for (const side of [-1, 1]) {
      const wall = plane(L, WH, stoneMat(14, 1.5));
      wall.rotation.y = side * -Math.PI / 2;
      wall.position.set(side * HW, WH / 2, zc);
      scene.add(wall);
      const band = plane(L, 0.36, friezeMat(L / (0.36 * 8)));
      band.rotation.y = side * -Math.PI / 2;
      band.position.set(side * (HW - 0.01), 2.55, zc);
      scene.add(band);
      // bóveda maya (arco falso): dos losas inclinadas que casi se tocan arriba
      const dir = new THREE.Vector3(-side * 1.65, 1.8, 0).normalize();
      const xAxis = new THREE.Vector3(0, 0, side < 0 ? -1 : 1);
      const vault = plane(L, 2.44, stoneMat(14, 1.2, 0x8c7c64));
      vault.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(xAxis, dir, xAxis.clone().cross(dir)));
      vault.position.set(side * 1.175, WH + 0.9, zc);
      scene.add(vault);
    }
    const cap = plane(0.72, L, stoneMat(0.4, 14, 0x6a5c48));
    cap.rotation.x = Math.PI / 2;
    cap.position.set(0, 4.8, zc);
    scene.add(cap);

    // antorchas
    type Flame = { sprite: THREE.Sprite; light?: THREE.PointLight; base: number; seed: number };
    const flames: Flame[] = [];
    const flameMatBase = new THREE.SpriteMaterial({ map: flameT, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true });
    const glowMatBase = new THREE.SpriteMaterial({ map: glowT, color: 0xff8a3a, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.35 });
    disposables.push(flameMatBase, glowMatBase);
    const darkStone = new THREE.MeshStandardMaterial({ color: 0x2a2219, roughness: 0.8, metalness: 0.2 });
    const goldMat = new THREE.MeshStandardMaterial({ color: 0xd9a441, roughness: 0.3, metalness: 1 });
    disposables.push(darkStone, goldMat);
    const addFire = (x: number, y: number, z: number, size: number, light: boolean, intensity = 14, dist = 10) => {
      const s = new THREE.Sprite(flameMatBase);
      s.scale.set(size * 0.55, size, 1);
      s.position.set(x, y + size * 0.4, z);
      const halo = new THREE.Sprite(glowMatBase);
      halo.scale.setScalar(size * 3.2);
      halo.position.set(x, y + size * 0.35, z);
      scene.add(s, halo);
      const f: Flame = { sprite: s, base: size, seed: fxRand() * 100 };
      if (light) {
        f.light = new THREE.PointLight(0xff8a3a, intensity, dist, 1.6);
        f.light.position.set(x, y + size * 0.6, z);
        scene.add(f.light);
      }
      flames.push(f);
    };
    [2, -2, -6, -10, -14, -18].forEach((z, i) => {
      const side = i % 2 === 0 ? -1 : 1;
      const x = side * (HW - 0.16);
      const bracket = box(0.14, 0.4, 0.14, darkStone);
      bracket.position.set(x, 1.9, z);
      const bowl = box(0.3, 0.1, 0.3, goldMat);
      bowl.position.set(x, 2.12, z);
      scene.add(bracket, bowl);
      addFire(x, 2.15, z, 0.5, i < 4);
    });

    // ---------------------------------------------------------------- puerta (z = −24) con dos losas que se deslizan
    const GZ = -24;
    const wallShape = new THREE.Shape();
    wallShape.moveTo(-14, 0);
    wallShape.lineTo(14, 0);
    wallShape.lineTo(14, 14);
    wallShape.lineTo(-14, 14);
    wallShape.lineTo(-14, 0);
    const door = new THREE.Path();
    door.moveTo(-1.1, 0);
    door.lineTo(-1.1, 2.5);
    door.lineTo(-0.45, 3.5);
    door.lineTo(0.45, 3.5);
    door.lineTo(1.1, 2.5);
    door.lineTo(1.1, 0);
    door.lineTo(-1.1, 0);
    wallShape.holes.push(door);
    const gateGeo = new THREE.ShapeGeometry(wallShape);
    disposables.push(gateGeo);
    const gateMat = stoneMat(0.33, 0.33, 0xa8987c);
    const gate = new THREE.Mesh(gateGeo, gateMat);
    gate.position.z = GZ;
    scene.add(gate);
    const lintel = plane(3.2, 0.42, friezeMat(3.2 / (0.42 * 8)));
    lintel.position.set(0, 3.85, GZ + 0.02);
    scene.add(lintel);
    // máscaras de jade a los lados de la puerta
    const jade = new THREE.MeshStandardMaterial({ color: 0x1fa37c, roughness: 0.25, metalness: 0.1, emissive: 0x0a5a40, emissiveIntensity: 0.8 });
    disposables.push(jade);
    for (const side of [-1, 1]) {
      const m = box(0.5, 0.7, 0.12, jade);
      m.position.set(side * 1.6, 2.6, GZ + 0.07);
      scene.add(m);
    }
    const slabMat = stoneMat(0.5, 1, 0x8f7f66);
    const slabs = [-1, 1].map((side) => {
      const s = box(1.12, 3.6, 0.22, slabMat);
      s.position.set(side * 0.56, 1.8, GZ - 0.16);
      scene.add(s);
      return { mesh: s, side };
    });
    const seam = plane(0.04, 3.4, new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false }));
    seam.position.set(0, 1.7, GZ - 0.03);
    disposables.push(seam.material as THREE.Material);
    scene.add(seam);

    // ---------------------------------------------------------------- cámara del templo (z de −24 a −56)
    const C0 = GZ - 0.3, CL = 32, CW = 26, CH = 13;
    const czc = C0 - CL / 2;
    const cfloor = plane(CW, CL, stoneMat(9, 11, 0x8a7a62));
    cfloor.rotation.x = -Math.PI / 2;
    cfloor.position.set(0, 0, czc);
    scene.add(cfloor);
    for (const side of [-1, 1]) {
      const w = plane(CL, CH, stoneMat(11, 4.4));
      w.rotation.y = side * -Math.PI / 2;
      w.position.set(side * CW / 2, CH / 2, czc);
      scene.add(w);
      for (const h of [3.2, 7.5]) {
        const b = plane(CL, 0.6, friezeMat(CL / (0.6 * 8)));
        b.rotation.y = side * -Math.PI / 2;
        b.position.set(side * (CW / 2 - 0.02), h, czc);
        scene.add(b);
      }
    }
    const back = plane(CW, CH, stoneMat(9, 4.4));
    back.position.set(0, CH / 2, C0 - CL);
    scene.add(back);
    const ceil = plane(CW, CL, stoneMat(9, 11, 0x4a3f31));
    ceil.rotation.x = Math.PI / 2;
    ceil.position.set(0, CH, czc);
    scene.add(ceil);
    const inner = new THREE.Mesh(gateGeo, gateMat);
    inner.position.z = GZ - 0.3;
    inner.rotation.y = Math.PI;
    scene.add(inner);

    // pirámide escalonada al fondo, con escalinata y templo arriba
    const PZ = -47;
    const pyrMat = stoneMat(3, 0.6, 0xb09c7c);
    [[9, 6.6], [7.4, 5.4], [5.8, 4.2], [4.2, 3]].forEach(([w, d], i) => {
      const step = box(w, 1.1, d, pyrMat);
      step.position.set(0, 0.55 + i * 1.1, PZ);
      scene.add(step);
      const trim = box(w + 0.04, 0.16, d + 0.04, goldMat);
      trim.position.set(0, 1.1 + i * 1.1, PZ);
      scene.add(trim);
    });
    for (let i = 0; i < 9; i++) {
      const st = box(1.7, 0.49, 0.5, pyrMat);
      st.position.set(0, 0.245 + i * 0.49, PZ + 3.3 - i * 0.37);
      scene.add(st);
    }
    const shrine = box(2.6, 1.8, 2.2, stoneMat(1, 0.7, 0x9a876a));
    shrine.position.set(0, 4.4 + 0.9, PZ);
    scene.add(shrine);
    const shrineDoor = plane(0.9, 1.2, new THREE.MeshBasicMaterial({ color: accent }));
    shrineDoor.position.set(0, 4.4 + 0.65, PZ + 1.11);
    disposables.push(shrineDoor.material as THREE.Material);
    scene.add(shrineDoor);
    const crest = plane(3, 0.5, friezeMat(3 / 4));
    crest.position.set(0, 4.4 + 2.05, PZ + 1.12);
    scene.add(crest);
    // orbe del juego: brilla con el color de la sala y gira un anillo de oro
    const orbMat = new THREE.MeshStandardMaterial({ color: accent, emissive: accent, emissiveIntensity: 2.2, roughness: 0.2 });
    disposables.push(orbMat);
    const orbGeo = new THREE.IcosahedronGeometry(0.55, 4);
    const ringGeo = new THREE.TorusGeometry(1.05, 0.05, 12, 80);
    disposables.push(orbGeo, ringGeo);
    const orb = new THREE.Mesh(orbGeo, orbMat);
    orb.position.set(0, 7.9, PZ);
    const ring = new THREE.Mesh(ringGeo, goldMat);
    ring.position.copy(orb.position);
    const ring2 = new THREE.Mesh(ringGeo, goldMat);
    ring2.position.copy(orb.position);
    ring2.scale.setScalar(1.35);
    const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowT, color: accent, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.85 }));
    halo.scale.setScalar(6);
    halo.position.copy(orb.position);
    scene.add(orb, ring, ring2, halo);
    const orbLight = new THREE.PointLight(accent, 60, 34, 1.4);
    orbLight.position.set(0, 7.6, PZ + 2);
    scene.add(orbLight);

    // columnas con friso y braseros
    const colMat = stoneMat(1, 3, 0xa89478);
    for (const x of [-7, 7]) {
      for (const z of [-30, -39]) {
        const col = box(1.2, CH, 1.2, colMat);
        col.position.set(x, CH / 2, z);
        const band = box(1.24, 0.5, 1.24, friezeMat(1));
        band.position.set(x, 3.4, z);
        scene.add(col, band);
      }
    }
    for (const x of [-3.8, 3.8]) {
      const stand = box(0.5, 1.2, 0.5, darkStone);
      stand.position.set(x, 0.6, -34);
      const bowl = box(1.1, 0.25, 1.1, goldMat);
      bowl.position.set(x, 1.3, -34);
      scene.add(stand, bowl);
      addFire(x, 1.35, -34, 1.5, true, 26, 16);
    }

    // brasas que suben de los braseros y flotan en la sala
    const N = 260;
    const pos = new Float32Array(N * 3);
    const vel = new Float32Array(N);
    const resetEmber = (i: number, anywhere: boolean) => {
      const fromFire = fxRand() < 0.6;
      const x = fromFire ? (fxRand() < 0.5 ? -3.8 : 3.8) + (fxRand() - 0.5) * 0.8 : (fxRand() - 0.5) * 20;
      pos[i * 3] = x;
      pos[i * 3 + 1] = anywhere ? fxRand() * 10 : fromFire ? 1.6 : 0.2;
      pos[i * 3 + 2] = fromFire ? -34 + (fxRand() - 0.5) * 0.8 : -26 - fxRand() * 26;
      vel[i] = 0.4 + fxRand() * 1.1;
    };
    for (let i = 0; i < N; i++) resetEmber(i, true);
    const embersGeo = new THREE.BufferGeometry();
    embersGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const embersMat = new THREE.PointsMaterial({ map: glowT, color: 0xffa04a, size: 0.12, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false });
    disposables.push(embersGeo, embersMat);
    const embers = new THREE.Points(embersGeo, embersMat);
    scene.add(embers);

    // ---------------------------------------------------------------- recorrido de la cámara
    const path = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0, 1.6, 3.5),
      new THREE.Vector3(0.15, 1.62, -5),
      new THREE.Vector3(-0.1, 1.66, -13),
      new THREE.Vector3(0, 1.72, -20.5),
      new THREE.Vector3(0, 1.95, -25.5),
      new THREE.Vector3(0, 2.5, -29.5),
    ]);
    const finalLook = new THREE.Vector3(0, 4.6, PZ);
    let short = false;
    try {
      const seenKey = `vc_templo_${game}`;
      short = sessionStorage.getItem(seenKey) === "1";
      sessionStorage.setItem(seenKey, "1");
    } catch {
      /* sin almacenamiento: entrada completa */
    }
    const U0 = short ? 0.6 : 0;
    const DUR = short ? 1700 : 3600;
    // La entrada avanza con el tiempo DIBUJADO (cada cuadro cuenta como máximo 34 ms): si la máquina se atora, la cámara
    // va más lenta en vez de dar saltos. Y no arranca hasta tener texturas y sombreadores listos.
    let elapsed = 0;
    let started = false;
    let entering = !document.hidden;
    let doorSound = false;
    if (entering) stage?.setAttribute("data-entering", "true");
    // Siempre termina en "false": si la pestaña estaba en segundo plano (o el templo tarda) la sala quedaba en "pending"
    // con sus animaciones en pausa, y la rueda de la ruleta (que entra con una animación) nunca aparecía.
    const reveal = () => stage?.setAttribute("data-entering", "false");
    if (!entering) reveal();
    const failsafe = window.setTimeout(reveal, 8000);
    const skip = () => {
      if (!entering) return;
      elapsed = DUR;
    };
    window.addEventListener("pointerdown", skip, { passive: true });
    window.addEventListener("keydown", skip);

    const mouse = new THREE.Vector2();
    const onMove = (e: PointerEvent) => mouse.set(e.clientX / window.innerWidth - 0.5, e.clientY / window.innerHeight - 0.5);
    window.addEventListener("pointermove", onMove, { passive: true });

    const resize = () => {
      const w = window.innerWidth, h = window.innerHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.fov = w / h < 0.8 ? 74 : 62;
      camera.updateProjectionMatrix();
    };
    window.addEventListener("resize", resize);
    resize();

    const look = new THREE.Vector3();
    const ahead = new THREE.Vector3();
    let last = performance.now();
    // Ya dentro de la sala el templo es solo fondo: se dibuja a ~12 cuadros por segundo y a menos resolución, para que
    // el juego (que va encima) tenga toda la máquina para él.
    let ambient = false;
    let lastDraw = 0;
    const tick = (now: number) => {
      if (!started) return;
      if (elapsed > DUR + 1200) {
        if (!ambient) {
          ambient = true;
          renderer.setPixelRatio(0.6);
          resize();
        }
        if (now - lastDraw < 80 || now < fx3d.gameBusyUntil) return;
      }
      lastDraw = now;
      const dt = Math.max(0, Math.min(0.1, (now - last) / 1000));
      last = now;
      elapsed += Math.min(dt * 1000, 34);
      const k = Math.min(1, elapsed / DUR);
      const u = Math.min(1, Math.max(0, U0 + (1 - U0) * easeInOut(k))); // getPointAt falla si se pasa de 1 por redondeo
      path.getPointAt(u, camera.position);
      // pasos: leve balanceo al caminar, que se apaga al llegar
      const walk = (1 - smooth(0.85, 1, u)) * (k < 1 ? 1 : 0);
      camera.position.y += Math.sin(now / 150) * 0.025 * walk;
      camera.position.x += Math.sin(now / 300) * 0.02 * walk;
      path.getPointAt(Math.min(1, u + 0.06), ahead);
      ahead.y = 1.7;
      look.copy(ahead).lerp(finalLook, smooth(0.7, 1, u));
      if (k >= 1) {
        // ya dentro: respiración lenta de la cámara y parallax con el ratón
        const s = now / 1000;
        camera.position.x += Math.sin(s * 0.25) * 0.35 + mouse.x * 0.8;
        camera.position.y += Math.sin(s * 0.33) * 0.12 - mouse.y * 0.4;
      }
      camera.lookAt(look);

      // puerta: se abre cuando la cámara se acerca
      const open = smooth(-14.5, -20.5, camera.position.z);
      if (open > 0.02 && !doorSound) {
        doorSound = true;
        if (entering) sStoneDoor(short ? 0.6 : 0.9);
      }
      slabs.forEach(({ mesh, side }) => {
        mesh.position.x = side * (0.56 + open * 1.25);
        mesh.position.y = 1.8 + Math.sin(open * Math.PI) * 0.03 * Math.sin(now / 30);
      });
      (seam.material as THREE.MeshBasicMaterial).opacity = (1 - open) * (0.6 + 0.3 * Math.sin(now / 90));
      if (entering && u > 0.9) {
        entering = false;
        reveal();
      }

      // fuego vivo
      for (const f of flames) {
        const n = Math.sin(now / 90 + f.seed) * 0.5 + Math.sin(now / 37 + f.seed * 3) * 0.3 + Math.sin(now / 211 + f.seed) * 0.2;
        f.sprite.scale.set(f.base * (0.52 + n * 0.05), f.base * (1 + n * 0.12), 1);
        if (f.light) f.light.intensity = (f.base > 1 ? 26 : 14) * (0.85 + n * 0.18);
      }
      const s = now / 1000;
      orb.rotation.y = s * 0.6;
      ring.rotation.set(Math.PI / 2 + Math.sin(s * 0.7) * 0.4, s * 0.9, 0);
      ring2.rotation.set(Math.sin(s * 0.5) * 0.5, 0, s * 0.6);
      orbLight.intensity = 55 + Math.sin(s * 2.2) * 10;
      orb.position.y = 7.9 + Math.sin(s * 1.2) * 0.15;
      halo.position.y = ring.position.y = ring2.position.y = orb.position.y;
      for (let i = 0; i < N; i++) {
        pos[i * 3 + 1] += vel[i] * dt;
        pos[i * 3] += Math.sin(s * 1.3 + i) * 0.004;
        if (pos[i * 3 + 1] > 11) resetEmber(i, false);
      }
      embersGeo.attributes.position.needsUpdate = true;
      renderer.render(scene, camera);
    };
    let disposed = false;
    let guard = 0;
    const start = () => {
      if (disposed || started) return;
      started = true;
      last = performance.now();
      // la mesa nunca se queda escondida (por ejemplo si la pestaña pasa a segundo plano a media entrada)
      guard = window.setTimeout(reveal, DUR * 2 + 800);
    };
    void (async () => {
      const t = performance.now();
      while (texLoaded < 2 && performance.now() - t < 1500 && !disposed) await new Promise((r) => setTimeout(r, 30));
      try { await renderer.compileAsync(scene, camera); } catch { /* se compila al dibujar */ }
      if (disposed) return;
      path.getPointAt(U0, camera.position);
      camera.lookAt(0, 1.7, camera.position.z - 6);
      renderer.render(scene, camera); // sube las texturas antes de que empiece a moverse
      start();
    })();
    window.setTimeout(start, 3500); // si algo tarda demasiado, arranca igual
    renderer.setAnimationLoop(tick);
    const vis = () => {
      if (document.hidden) renderer.setAnimationLoop(null);
      else {
        last = performance.now();
        renderer.setAnimationLoop(tick);
      }
    };
    document.addEventListener("visibilitychange", vis);
    return () => {
      window.clearTimeout(failsafe);
      disposed = true;
      window.clearTimeout(guard);
      reveal();
      document.removeEventListener("visibilitychange", vis);
      window.removeEventListener("pointerdown", skip);
      window.removeEventListener("keydown", skip);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("resize", resize);
      renderer.setAnimationLoop(null);
      canvas.parentElement?.classList.remove("gb-3d");
      scene.traverse((o) => {
        if (o instanceof THREE.Sprite) o.material.dispose();
      });
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
    };
  }, [game]);

  return <canvas ref={ref} className="gb-canvas" aria-hidden="true" data-testid="temple-3d" />;
}
