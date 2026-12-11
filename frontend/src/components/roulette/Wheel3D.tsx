"use client";

/**
 * Rueda de ruleta en 3D real (three.js): tazón de madera lacada, pista pulida, casillas hundidas con separadores de
 * cromo, cono central y torreta de metal que reflejan la sala, bola de marfil con sombra.
 *
 * NO decide nada. Cada cuadro lee `view` (rotación de la rueda, posición de la bola y número ganador), que calcula
 * RouletteWheel con la MISMA trayectoria determinista de siempre a partir del número que ya mandó el servidor.
 * Sin WebGL o con «reducir movimiento» no se monta y queda la rueda dibujada en 2D.
 */
import { useEffect, useRef, type MutableRefObject } from "react";
import * as THREE from "three";
import { markGameBusy } from "@/lib/fx3d";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { WHEEL_ORDER, colorOf } from "@/lib/roulette";
import { fxRand } from "@/lib/fxRandom";

export type WheelView = { rotation: number; ball: { r: number; angle: number; h: number } | null; highlight: number | null };

const TAU = Math.PI * 2;
const STEP = TAU / WHEEL_ORDER.length;
const U = 0.01; // unidades del dibujo 2D -> metros de la escena
const SEG = 148;

const NUM_OUT = 2.48;
const NUM_IN = 2.06;
const POCKET_IN = 1.68;

/** En LatheGeometry el ángulo φ va de +z hacia +x; en la rueda 2D el ángulo a va del fondo (−z) hacia +x. */
const phiOf = (a: number) => Math.PI - a;

function lathe(points: [number, number][], segments = SEG, phiStart = 0, phiLength = TAU) {
  return new THREE.LatheGeometry(points.map(([r, h]) => new THREE.Vector2(r, h)), segments, phiStart, phiLength);
}

/** Tira de textura para un torno: columna u = φ/2π. `paint` recibe el centro de cada casilla en píxeles. */
function stripTexture(height: number, paint: (g: CanvasRenderingContext2D, cx: number, w: number, n: number) => void) {
  const W = 4096;
  const c = document.createElement("canvas");
  c.width = W;
  c.height = height;
  const g = c.getContext("2d")!;
  const w = W / WHEEL_ORDER.length;
  WHEEL_ORDER.forEach((n, i) => {
    const u = (((phiOf(i * STEP) / TAU) % 1) + 1) % 1;
    for (const shift of [-W, 0, W]) paint(g, u * W + shift, w, n);
  });
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = THREE.RepeatWrapping;
  return t;
}

const FILL = { red: "#b3202c", black: "#121419", green: "#0e8a54" } as const;
const DEEP = { red: "#6d131b", black: "#08090c", green: "#085434" } as const;

function woodTexture() {
  const c = document.createElement("canvas");
  c.width = 1024;
  c.height = 64;
  const g = c.getContext("2d")!;
  g.fillStyle = "#4a2410";
  g.fillRect(0, 0, 1024, 64);
  for (let i = 0; i < 260; i++) {
    const x = fxRand() * 1024;
    g.fillStyle = `rgba(${fxRand() < 0.5 ? "20,8,2" : "120,62,28"},${0.12 + fxRand() * 0.25})`;
    g.fillRect(x, 0, 1 + fxRand() * 6, 64);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = THREE.RepeatWrapping;
  return t;
}

export function Wheel3D({ view }: { view: MutableRefObject<WheelView> }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const host = canvas?.parentElement;
    if (!canvas || !host || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    } catch {
      return;
    }
    host.classList.add("rl3d");
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setClearColor(0x000000, 0);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;

    const scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(renderer);
    const room = new RoomEnvironment();
    const envMap = pmrem.fromScene(room, 0.04).texture;
    scene.environment = envMap;
    scene.environmentIntensity = 0.55;

    // cámara a 16 m y más desde arriba (50°) que la rueda 2D (37°): los números se ven menos aplastados
    const camera = new THREE.PerspectiveCamera(20, 720 / 520, 0.5, 60);
    const elev = (50 * Math.PI) / 180;
    camera.position.set(0, 16.2 * Math.sin(elev), 16.2 * Math.cos(elev)); // un poco más lejos: con este ángulo cabe el borde
    camera.lookAt(0, -0.08, 0);

    scene.add(new THREE.HemisphereLight(0xfff1d6, 0x1a0d06, 0.5));
    const key = new THREE.DirectionalLight(0xfff0d8, 2.4);
    key.position.set(-3.5, 10, 4);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    Object.assign(key.shadow.camera, { left: -4.5, right: 4.5, top: 4.5, bottom: -4.5, near: 1, far: 25 });
    key.shadow.bias = -0.0003;
    key.shadow.normalBias = 0.015;
    key.shadow.radius = 4;
    scene.add(key);
    const pool = new THREE.SpotLight(0xffd9a0, 120, 30, 0.55, 0.8, 2);
    pool.position.set(1.5, 11, 2.5);
    scene.add(pool, pool.target);

    // sombra suave sobre la mesa (el fondo de la página se ve a través)
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(20, 20), new THREE.ShadowMaterial({ opacity: 0.55 }));
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.47;
    ground.receiveShadow = true;
    scene.add(ground);

    // ---------------------------------------------------------------- materiales
    const woodT = woodTexture();
    woodT.repeat.set(3, 1);
    const wood = new THREE.MeshPhysicalMaterial({ map: woodT, roughness: 0.32, clearcoat: 1, clearcoatRoughness: 0.08, side: THREE.DoubleSide });
    const darkWood = new THREE.MeshPhysicalMaterial({ color: 0x2a160b, roughness: 0.28, clearcoat: 1, clearcoatRoughness: 0.05, side: THREE.DoubleSide });
    const copper = new THREE.MeshStandardMaterial({ color: 0xe0a070, metalness: 1, roughness: 0.22, side: THREE.DoubleSide });
    const chrome = new THREE.MeshStandardMaterial({ color: 0xeef3f6, metalness: 1, roughness: 0.1, side: THREE.DoubleSide });

    const shadowed = (m: THREE.Mesh) => {
      m.castShadow = true;
      m.receiveShadow = true;
      return m;
    };

    // ---------------------------------------------------------------- tazón fijo
    const bowl = new THREE.Group();
    bowl.add(
      shadowed(new THREE.Mesh(lathe([[3.2, -0.46], [3.2, 0.22], [3.13, 0.25]]), wood)),
      shadowed(new THREE.Mesh(lathe([[3.13, 0.25], [3.07, 0.245], [2.96, 0.24]]), copper)),
      shadowed(new THREE.Mesh(lathe([[2.96, 0.24], [2.8, 0.17], [2.65, 0.09], [2.56, 0.04]]), darkWood)),
      shadowed(new THREE.Mesh(lathe([[2.56, 0.04], [2.5, 0.08], [2.49, 0.0], [1.0, -0.2]]), chrome)),
    );
    const bottom = new THREE.Mesh(new THREE.CircleGeometry(3.2, SEG), darkWood);
    bottom.rotation.x = Math.PI / 2;
    bottom.position.y = -0.46;
    bowl.add(shadowed(bottom));
    // deflectores (rombos de metal sobre la pista)
    const deflGeo = new THREE.BoxGeometry(0.06, 0.06, 0.22);
    for (let k = 0; k < 8; k++) {
      const a = (k / 8) * TAU + STEP;
      const m = shadowed(new THREE.Mesh(deflGeo, chrome));
      m.position.set(2.86 * Math.sin(a), 0.21, -2.86 * Math.cos(a));
      m.rotation.y = -a;
      m.rotation.x = -0.3;
      bowl.add(m);
    }
    scene.add(bowl);

    // ---------------------------------------------------------------- parte que gira
    const spinner = new THREE.Group();
    const numT = stripTexture(160, (g, cx, w, n) => {
      const color = colorOf(n);
      g.fillStyle = FILL[color];
      g.fillRect(cx - w / 2, 0, w, 160);
      g.save();
      g.translate(cx, 80);
      g.rotate(Math.PI); // la parte de arriba del número mira hacia afuera, como en una rueda real
      // números grandes, gruesos y con contorno oscuro para que se lean aunque la rueda gire o se vea inclinada
      g.font = `900 ${Math.round(w * (n >= 10 ? 0.74 : 0.9))}px ui-sans-serif, system-ui, sans-serif`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.lineJoin = "round";
      g.lineWidth = w * 0.09;
      g.strokeStyle = "rgba(0,0,0,0.85)";
      g.strokeText(String(n), 0, 4);
      g.fillStyle = "#ffffff";
      g.fillText(String(n), 0, 4);
      g.restore();
    });
    const pocketT = stripTexture(32, (g, cx, w, n) => {
      g.fillStyle = DEEP[colorOf(n)];
      g.fillRect(cx - w / 2, 0, w, 32);
    });
    spinner.add(
      shadowed(new THREE.Mesh(lathe([[NUM_OUT, 0.09], [NUM_IN, 0.04]]), new THREE.MeshPhysicalMaterial({ map: numT, roughness: 0.3, clearcoat: 0.8, side: THREE.DoubleSide }))),
      shadowed(new THREE.Mesh(lathe([[NUM_IN, 0.04], [POCKET_IN, -0.09]]), new THREE.MeshPhysicalMaterial({ map: pocketT, roughness: 0.45, clearcoat: 0.5, side: THREE.DoubleSide }))),
      shadowed(new THREE.Mesh(lathe([[NUM_OUT + 0.03, 0.11], [NUM_OUT - 0.02, 0.115], [NUM_OUT - 0.04, 0.09]]), copper)),
      // cono central
      shadowed(new THREE.Mesh(lathe([[POCKET_IN, -0.09], [POCKET_IN - 0.02, -0.03], [1.2, 0.1], [0.78, 0.24], [0.44, 0.34]]), wood)),
      shadowed(new THREE.Mesh(lathe([[0.44, 0.34], [0.42, 0.36], [0, 0.37]]), copper)),
      // torreta
      shadowed(new THREE.Mesh(lathe([[0.22, 0.36], [0.2, 0.42], [0.12, 0.5], [0.09, 0.62], [0.11, 0.66], [0.06, 0.7], [0, 0.71]], 48), chrome)),
    );
    // separadores entre casillas
    const fretGeo = new THREE.BoxGeometry(NUM_IN - POCKET_IN + 0.02, 0.06, 0.016);
    for (let i = 0; i < WHEEL_ORDER.length; i++) {
      const a = i * STEP + STEP / 2;
      const rMid = (NUM_IN + POCKET_IN) / 2;
      const m = shadowed(new THREE.Mesh(fretGeo, chrome));
      m.position.set(rMid * Math.sin(a), 0.0, -rMid * Math.cos(a));
      m.rotation.y = Math.PI / 2 - a;
      m.rotateZ(0.33);
      spinner.add(m);
    }
    // brazos de la torreta
    const armGeo = new THREE.CylinderGeometry(0.035, 0.04, 0.84, 16);
    const knobGeo = new THREE.SphereGeometry(0.075, 24, 16);
    for (let k = 0; k < 4; k++) {
      const a = (k * TAU) / 4;
      const from = new THREE.Vector3(0.12 * Math.sin(a), 0.62, -0.12 * Math.cos(a));
      const to = new THREE.Vector3(0.92 * Math.sin(a), 0.4, -0.92 * Math.cos(a));
      const arm = shadowed(new THREE.Mesh(armGeo, chrome));
      arm.position.copy(from).lerp(to, 0.5);
      arm.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), to.clone().sub(from).normalize());
      const knob = shadowed(new THREE.Mesh(knobGeo, chrome));
      knob.position.copy(to);
      spinner.add(arm, knob);
    }
    // brillo de la casilla ganadora
    const glowMat = new THREE.MeshBasicMaterial({ color: 0xf0d696, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
    let glow: THREE.Mesh | null = null;
    let glowFor: number | null = null;
    scene.add(spinner);

    // ---------------------------------------------------------------- bola
    const ball = new THREE.Mesh(
      new THREE.SphereGeometry(0.115, 40, 28),
      new THREE.MeshPhysicalMaterial({ color: 0xfbfaf4, roughness: 0.12, clearcoat: 1, clearcoatRoughness: 0.04 }),
    );
    ball.castShadow = true;
    scene.add(ball);

    // ---------------------------------------------------------------- tamaño y bucle
    const resize = () => {
      const w = host.clientWidth;
      const h = host.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(() => { resize(); dirtyUntil = performance.now() + 300; });
    ro.observe(host);
    resize();

    // solo se dibuja si la rueda, la bola o el brillo cambiaron (quieta no gasta nada)
    let sig = "";
    let dirtyUntil = performance.now() + 1500;
    // los sombreadores se compilan en paralelo: montar la rueda no congela la entrada al templo
    let ready = false;
    let disposed = false;
    renderer.compileAsync(scene, camera).catch(() => undefined).then(() => {
      if (disposed) return;
      ready = true;
      dirtyUntil = performance.now() + 600;
    });
    const tick = (now: number) => {
      if (!ready) return;
      const v = view.current;
      const key = `${v.rotation.toFixed(4)}|${v.ball ? `${v.ball.r.toFixed(3)},${v.ball.angle.toFixed(4)},${v.ball.h.toFixed(3)}` : "-"}|${v.highlight}`;
      if (key !== sig) { sig = key; dirtyUntil = now + 300; }
      if (now > dirtyUntil) return;
      markGameBusy(now + 250);
      spinner.rotation.y = -v.rotation;
      if (v.ball) {
        ball.visible = true;
        ball.position.set(v.ball.r * U * Math.sin(v.ball.angle), (v.ball.h + 8) * U, -v.ball.r * U * Math.cos(v.ball.angle));
        ball.rotation.x += 0.3;
      } else ball.visible = false;
      if (v.highlight !== glowFor) {
        if (glow) {
          spinner.remove(glow);
          glow.geometry.dispose();
          glow = null;
        }
        glowFor = v.highlight;
        if (glowFor !== null) {
          const a = WHEEL_ORDER.indexOf(glowFor) * STEP;
          glow = new THREE.Mesh(lathe([[NUM_OUT, 0.1], [POCKET_IN, -0.08]], 6, phiOf(a) - STEP / 2, STEP), glowMat);
          spinner.add(glow);
        }
      }
      glowMat.opacity = glowFor === null ? 0 : 0.7;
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
      host.classList.remove("rl3d");
      scene.traverse((o) => {
        if (o instanceof THREE.Mesh) {
          o.geometry.dispose();
          const mats = Array.isArray(o.material) ? o.material : [o.material];
          mats.forEach((m: THREE.Material & { map?: THREE.Texture | null }) => {
            m.map?.dispose();
            m.dispose();
          });
        }
      });
      envMap.dispose();
      pmrem.dispose();
      room.dispose();
      renderer.dispose();
    };
  }, [view]);

  return <canvas ref={ref} className="rl3d-canvas" aria-hidden="true" data-testid="wheel-3d" />;
}
