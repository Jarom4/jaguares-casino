/**
 * Sonidos del casino sintetizados en el navegador (Web Audio, sin archivos): fichas, cartas, ruleta, dados, monedas y
 * el murmullo del salón. El audio solo arranca después de que la persona toca la pantalla (regla de los navegadores)
 * y se puede silenciar o bajar desde el control de volumen. Los sonidos acompañan lo que ya pasó; nunca anuncian
 * como premio algo que no lo es.
 */
type Snd = {
  ctx: AudioContext;
  master: GainNode;
  sfx: GainNode;
  amb: GainNode;
  noise: AudioBuffer;
  ambOn: boolean;
};

const KEY_VOL = "vc_volumen";
const KEY_MUTE = "vc_silencio";
let S: Snd | null = null;
let volume = 0.6;
let muted = false;
const listeners = new Set<() => void>();

function readPrefs() {
  try {
    const v = Number(localStorage.getItem(KEY_VOL));
    if (localStorage.getItem(KEY_VOL) !== null && Number.isFinite(v)) volume = Math.min(1, Math.max(0, v));
    muted = localStorage.getItem(KEY_MUTE) === "1";
  } catch {
    /* sin almacenamiento: valores por defecto */
  }
}
if (typeof window !== "undefined") readPrefs();

export function getSound() {
  return { volume, muted, ready: !!S };
}
export function onSoundChange(f: () => void) {
  listeners.add(f);
  return () => listeners.delete(f);
}
function emit() {
  listeners.forEach((f) => f());
}
function apply() {
  if (!S) return;
  S.master.gain.setTargetAtTime(muted ? 0 : volume, S.ctx.currentTime, 0.05);
}
export function setVolume(v: number) {
  volume = Math.min(1, Math.max(0, v));
  if (volume > 0) muted = false;
  try {
    localStorage.setItem(KEY_VOL, String(volume));
    localStorage.setItem(KEY_MUTE, muted ? "1" : "0");
  } catch {
    /* nada */
  }
  apply();
  emit();
}
export function setMuted(m: boolean) {
  muted = m;
  try {
    localStorage.setItem(KEY_MUTE, m ? "1" : "0");
  } catch {
    /* nada */
  }
  apply();
  emit();
}

/** Se llama en el primer toque: crea el contexto de audio y arranca el ambiente. */
export function unlockSound() {
  if (S) {
    if (S.ctx.state === "suspended") void S.ctx.resume();
    return;
  }
  const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AC) return;
  const ctx = new AC();
  const master = ctx.createGain();
  master.gain.value = muted ? 0 : volume;
  // compresor suave: une todo y evita picos molestos
  const comp = ctx.createDynamicsCompressor();
  comp.threshold.value = -18;
  comp.ratio.value = 3;
  master.connect(comp).connect(ctx.destination);
  const sfx = ctx.createGain();
  sfx.gain.value = 0.9;
  sfx.connect(master);
  const amb = ctx.createGain();
  amb.gain.value = 0;
  amb.connect(master);
  const noise = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
  const d = noise.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  S = { ctx, master, sfx, amb, noise, ambOn: false };
  startAmbience();
  emit();
}

// ------------------------------------------------------------------ escenas de ambiente
/** Ambiente de fondo: el salón del casino (mesas), la selva de noche (portada) o ninguno. */
export type SoundScene = "salon" | "templo" | "none";
let scene: SoundScene = "salon";
let ambStop: (() => void)[] = [];

function stopAmbience() {
  ambStop.forEach((f) => {
    try {
      f();
    } catch {
      /* ya detenido */
    }
  });
  ambStop = [];
  if (S) S.ambOn = false;
}

/** Cambia el ambiente de fondo (si el audio ya está activo, se cambia al momento). */
export function setSoundScene(next: SoundScene) {
  if (next === scene) return;
  scene = next;
  if (!S) return;
  stopAmbience();
  startAmbience();
}

// ------------------------------------------------------------------ bloques de síntesis
function noiseBurst(t: number, dur: number, f: number, q: number, gain: number, fEnd?: number, type: BiquadFilterType = "bandpass") {
  if (!S) return;
  const { ctx } = S;
  const src = ctx.createBufferSource();
  src.buffer = S.noise;
  src.playbackRate.value = 0.8 + Math.random() * 0.4;
  const bp = ctx.createBiquadFilter();
  bp.type = type;
  bp.frequency.setValueAtTime(f, t);
  if (fEnd) bp.frequency.exponentialRampToValueAtTime(fEnd, t + dur);
  bp.Q.value = q;
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(gain, t + Math.min(0.008, dur / 4));
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  src.connect(bp).connect(g).connect(S.sfx);
  src.start(t, Math.random() * 1.5, dur + 0.05);
}

function tone(t: number, freq: number, dur: number, gain: number, type: OscillatorType = "sine", freqEnd?: number, dest?: AudioNode) {
  if (!S) return;
  const { ctx } = S;
  const o = ctx.createOscillator();
  o.type = type;
  o.frequency.setValueAtTime(freq, t);
  if (freqEnd) o.frequency.exponentialRampToValueAtTime(freqEnd, t + dur);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(gain, t + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  o.connect(g).connect(dest ?? S.sfx);
  o.start(t);
  o.stop(t + dur + 0.05);
}

const now = (delay = 0) => (S ? S.ctx.currentTime + delay : 0);

// ------------------------------------------------------------------ sonidos del juego
/** Ficha de arcilla contra otra: «clac» seco con un brillo corto. */
export function sChip(count = 1, delay = 0) {
  if (!S) return;
  for (let i = 0; i < count; i++) {
    const t = now(delay + i * (0.045 + Math.random() * 0.03));
    noiseBurst(t, 0.05, 3200 + Math.random() * 1500, 5, 0.5);
    tone(t, 2300 + Math.random() * 600, 0.05, 0.08, "triangle");
    noiseBurst(t + 0.012, 0.035, 5200, 8, 0.18);
  }
}
/** Carta deslizándose sobre el paño. */
export function sCardSlide(delay = 0) {
  if (!S) return;
  noiseBurst(now(delay), 0.16, 1400, 1.2, 0.32, 4200);
}
/** Carta asentándose o volteándose: chasquido corto de cartulina. */
export function sCardSnap(delay = 0) {
  if (!S) return;
  const t = now(delay);
  noiseBurst(t, 0.045, 2600, 2, 0.45);
  tone(t, 180, 0.06, 0.12, "sine", 90);
}
export function sCardFlip(delay = 0) {
  if (!S) return;
  const t = now(delay);
  noiseBurst(t, 0.08, 1800, 1.5, 0.28, 3600);
  noiseBurst(t + 0.07, 0.04, 3000, 3, 0.4);
}
/** Botón: clic suave y elegante. */
export function sClick() {
  if (!S) return;
  const t = now();
  tone(t, 1200, 0.04, 0.06, "triangle", 900);
  noiseBurst(t, 0.02, 4000, 3, 0.08);
}
/** Ruleta: la bola corre por el canal (zumbido que baja) y al final rebota entre los diamantes. */
export function sWheel(dur = 4) {
  if (!S) return;
  const { ctx } = S;
  const t = now();
  const src = ctx.createBufferSource();
  src.buffer = S.noise;
  src.loop = true;
  const bp = ctx.createBiquadFilter();
  bp.type = "bandpass";
  bp.Q.value = 6;
  bp.frequency.setValueAtTime(2200, t);
  bp.frequency.exponentialRampToValueAtTime(500, t + dur);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(0.22, t + 0.3);
  g.gain.setValueAtTime(0.22, t + dur * 0.7);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  src.connect(bp).connect(g).connect(S.sfx);
  src.start(t);
  src.stop(t + dur + 0.1);
  for (let i = 0; i < 7; i++) {
    const tt = dur * 0.72 + i * (0.09 + i * 0.035);
    noiseBurst(t + tt, 0.04, 2800, 6, 0.35 * (1 - i / 9));
    tone(t + tt, 1900, 0.04, 0.05, "triangle");
  }
}
/** Dados: traqueteo en la mano y golpes al caer sobre el paño. */
export function sDiceRoll() {
  if (!S) return;
  for (let i = 0; i < 6; i++) {
    const t = now(i * 0.05 + Math.random() * 0.02);
    noiseBurst(t, 0.03, 1800 + Math.random() * 800, 4, 0.25);
  }
}
export function sDiceLand() {
  if (!S) return;
  [0, 0.11, 0.19, 0.25].forEach((d, i) => {
    const t = now(d);
    tone(t, 140 - i * 10, 0.09, 0.35 / (i + 1), "sine", 70);
    noiseBurst(t, 0.05, 900, 2, 0.3 / (i + 1));
  });
}
/** Lluvia de monedas: campanitas metálicas que caen. */
export function sCoins(n = 14, delay = 0) {
  if (!S) return;
  for (let i = 0; i < n; i++) {
    const t = now(delay + i * 0.05 + Math.random() * 0.04);
    const f = 2600 + Math.random() * 2200;
    tone(t, f, 0.18, 0.05, "sine");
    tone(t, f * 2.76, 0.1, 0.02, "sine");
    noiseBurst(t, 0.03, 6000, 6, 0.1);
  }
}
/** Victoria: arpegio brillante de campanas (más largo y alto si el premio es grande) y monedas. */
export function sWin(big = false) {
  if (!S) return;
  const notes = big ? [523.25, 659.25, 783.99, 1046.5, 1318.5, 1568] : [523.25, 659.25, 783.99, 1046.5];
  notes.forEach((f, i) => {
    const t = now(i * 0.085);
    tone(t, f, 0.6, 0.12, "triangle");
    tone(t, f * 2, 0.35, 0.04, "sine");
  });
  const t = now(notes.length * 0.085);
  [1046.5, 1318.5, 1568].forEach((f) => tone(t, f, big ? 1.4 : 0.9, 0.07, "sine"));
  sCoins(big ? 30 : 14, 0.15);
}
/** Empate: dos notas neutras. */
export function sPush() {
  if (!S) return;
  tone(now(), 440, 0.25, 0.07, "triangle");
  tone(now(0.12), 440, 0.3, 0.06, "triangle");
}
/** Pérdida: golpe grave y discreto (sin burla). */
export function sLose() {
  if (!S) return;
  tone(now(), 196, 0.35, 0.1, "triangle", 147);
  tone(now(0.02), 98, 0.4, 0.12, "sine", 70);
}

// ------------------------------------------------------------------ ambiente del salón
function startAmbience() {
  if (!S || S.ambOn || scene === "none") return;
  if (scene === "templo") {
    startJungle();
    return;
  }
  S.ambOn = true;
  const { ctx } = S;
  // murmullo: ruido marrón filtrado con un leve vaivén (gente hablando a lo lejos)
  const src = ctx.createBufferSource();
  src.buffer = S.noise;
  src.loop = true;
  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass";
  lp.frequency.value = 520;
  const bp = ctx.createBiquadFilter();
  bp.type = "peaking";
  bp.frequency.value = 300;
  bp.gain.value = 6;
  const lfo = ctx.createOscillator();
  lfo.frequency.value = 0.13;
  const lfoG = ctx.createGain();
  lfoG.gain.value = 120;
  lfo.connect(lfoG).connect(lp.frequency);
  const g = ctx.createGain();
  g.gain.value = 0.12;
  src.connect(lp).connect(bp).connect(g).connect(S.amb);
  src.start();
  lfo.start();
  ambStop.push(() => src.stop(), () => lfo.stop(), () => g.disconnect());
  S.amb.gain.setTargetAtTime(0.5, ctx.currentTime, 1.5);
  // campanitas lejanas de máquinas y fichas en otras mesas, de vez en cuando
  let alive = true;
  ambStop.push(() => { alive = false; });
  const scheduleChime = () => {
    if (!S || !alive) return;
    const wait = 3500 + Math.random() * 6000;
    window.setTimeout(() => {
      if (!S || !alive) return;
      if (!document.hidden) {
        const t = S.ctx.currentTime;
        if (Math.random() < 0.5) {
          const base = [784, 988, 1175, 1319][Math.floor(Math.random() * 4)];
          for (let i = 0; i < 3; i++) tone(t + i * 0.09, base * (1 + i * 0.25), 0.4, 0.012, "sine", undefined, S.amb);
        } else {
          for (let i = 0; i < 4; i++) {
            const tt = t + i * 0.06;
            const src2 = S.ctx.createBufferSource();
            src2.buffer = S.noise;
            const f = S.ctx.createBiquadFilter();
            f.type = "bandpass";
            f.frequency.value = 3500;
            f.Q.value = 5;
            const gg = S.ctx.createGain();
            gg.gain.setValueAtTime(0.0001, tt);
            gg.gain.exponentialRampToValueAtTime(0.05, tt + 0.005);
            gg.gain.exponentialRampToValueAtTime(0.0001, tt + 0.05);
            src2.connect(f).connect(gg).connect(S.amb);
            src2.start(tt, Math.random(), 0.08);
          }
        }
      }
      scheduleChime();
    }, wait);
  };
  scheduleChime();
}

/** Puerta de piedra del templo: arrastre grave de losa que se desliza y golpe sordo al abrir del todo. */
export function sStoneDoor(dur = 0.9) {
  if (!S) return;
  const t = now();
  noiseBurst(t, dur, 180, 0.7, 0.55, 90, "lowpass");
  noiseBurst(t + 0.05, dur * 0.9, 420, 1.2, 0.22, 160);
  tone(t, 55, dur, 0.18, "sine", 42);
  tone(t + dur, 70, 0.35, 0.4, "sine", 38);
  noiseBurst(t + dur, 0.3, 140, 0.8, 0.5, 60, "lowpass");
}

/** Dado de acetato golpeando la pared o el paño: «toc» seco y hueco; `strength` de 0 a 1. */
export function sDieKnock(strength = 1) {
  if (!S) return;
  const t = now();
  const s = Math.max(0.05, Math.min(1, strength));
  noiseBurst(t, 0.035, 2600 + Math.random() * 900, 5, 0.55 * s);
  tone(t, 820 + Math.random() * 200, 0.05, 0.12 * s, "triangle", 520);
  tone(t, 130, 0.09, 0.3 * s, "sine", 70);
}

// ------------------------------------------------------------------ portada: selva de noche y entrada al templo
/** Bucle de ruido filtrado conectado al ambiente; devuelve su ganancia. */
function ambLoop(type: BiquadFilterType, freq: number, q: number, gain: number): { g: GainNode; f: BiquadFilterNode } | null {
  if (!S) return null;
  const { ctx } = S;
  const src = ctx.createBufferSource();
  src.buffer = S.noise;
  src.loop = true;
  src.playbackRate.value = 0.9 + Math.random() * 0.2;
  const f = ctx.createBiquadFilter();
  f.type = type;
  f.frequency.value = freq;
  f.Q.value = q;
  const g = ctx.createGain();
  g.gain.value = gain;
  src.connect(f).connect(g).connect(S.amb);
  src.start(0, Math.random() * 1.5);
  ambStop.push(() => src.stop(), () => g.disconnect());
  return { g, f };
}

/** Oscilador lento que mueve un parámetro (vaivén). */
function wobble(param: AudioParam, rate: number, depth: number) {
  if (!S) return;
  const o = S.ctx.createOscillator();
  o.frequency.value = rate;
  const d = S.ctx.createGain();
  d.gain.value = depth;
  o.connect(d).connect(param);
  o.start();
  ambStop.push(() => o.stop());
}

/** Selva de noche: grillos que pulsan, viento entre los árboles, el crujir de las antorchas y un búho a lo lejos. */
function startJungle() {
  if (!S) return;
  S.ambOn = true;
  const { ctx } = S;
  // grillos: ruido muy agudo «troceado» por dos vaivenes (el canto y sus pausas)
  for (const [freq, chirp, pause, gain] of [[4700, 23, 0.7, 0.09], [5400, 29, 0.43, 0.06]] as const) {
    const c = ambLoop("bandpass", freq, 16, 0);
    if (!c) return;
    const gate = ctx.createGain();
    gate.gain.value = 0.5;
    c.g.disconnect();
    c.g.connect(gate).connect(S.amb);
    c.g.gain.value = gain / 2;
    wobble(c.g.gain, chirp, gain / 2);
    wobble(gate.gain, pause, 0.5);
    ambStop.push(() => gate.disconnect());
  }
  // viento: ruido grave con un vaivén muy lento
  const w = ambLoop("lowpass", 420, 0.6, 0.11);
  if (w) wobble(w.f.frequency, 0.06, 170);
  S.amb.gain.cancelScheduledValues(ctx.currentTime);
  S.amb.gain.setTargetAtTime(0.42, ctx.currentTime, 1.2);
  // crujir del fuego y, de vez en cuando, un búho
  let alive = true;
  ambStop.push(() => { alive = false; });
  const crackle = () => {
    if (!S || !alive) return;
    window.setTimeout(() => {
      if (!S || !alive) return;
      if (!document.hidden) {
        const t = S.ctx.currentTime;
        const n = 1 + Math.floor(Math.random() * 3);
        for (let i = 0; i < n; i++) ambTick(t + i * (0.02 + Math.random() * 0.05), 2200 + Math.random() * 3000, 0.018 + Math.random() * 0.03);
      }
      crackle();
    }, 90 + Math.random() * 420);
  };
  crackle();
  const owl = () => {
    if (!S || !alive) return;
    window.setTimeout(() => {
      if (!S || !alive) return;
      if (!document.hidden) {
        const t = S.ctx.currentTime;
        tone(t, 415, 0.32, 0.028, "sine", 372, S.amb);
        tone(t + 0.46, 405, 0.5, 0.032, "sine", 360, S.amb);
      }
      owl();
    }, 9000 + Math.random() * 12000);
  };
  owl();
}

/** Chasquido corto en el ambiente (brasa que truena). */
function ambTick(t: number, freq: number, gain: number) {
  if (!S) return;
  const src = S.ctx.createBufferSource();
  src.buffer = S.noise;
  const f = S.ctx.createBiquadFilter();
  f.type = "bandpass";
  f.frequency.value = freq;
  f.Q.value = 3;
  const g = S.ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(gain, t + 0.003);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 0.03 + Math.random() * 0.03);
  src.connect(f).connect(g).connect(S.amb);
  src.start(t, Math.random() * 1.5, 0.08);
}

/** Tambor ceremonial: golpe grave de cuero; `strength` de 0 a 1. */
export function sTempleDrum(strength = 1) {
  if (!S) return;
  const t = now();
  const s = Math.max(0.1, Math.min(1, strength));
  tone(t, 98, 0.7, 0.55 * s, "sine", 46);
  tone(t, 196, 0.12, 0.12 * s, "triangle", 120);
  noiseBurst(t, 0.16, 220, 0.8, 0.4 * s, 90, "lowpass");
  noiseBurst(t, 0.035, 1100, 1.4, 0.1 * s);
}

/** Antorcha que se enciende: soplido de fuego que sube, chisporroteo y un golpe sordo; `pitch` sube en la escalera. */
export function sTorchIgnite(strength = 1, pitch = 1) {
  if (!S) return;
  const { ctx } = S;
  const t = now();
  const s = Math.max(0.05, Math.min(1, strength));
  const src = ctx.createBufferSource();
  src.buffer = S.noise;
  const f = ctx.createBiquadFilter();
  f.type = "bandpass";
  f.Q.value = 0.9;
  f.frequency.setValueAtTime(260 * pitch, t);
  f.frequency.exponentialRampToValueAtTime(1500 * pitch, t + 0.35);
  f.frequency.exponentialRampToValueAtTime(700 * pitch, t + 0.7);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(0.32 * s, t + 0.12);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 0.75);
  src.connect(f).connect(g).connect(S.sfx);
  src.start(t, Math.random() * 1.2, 0.85);
  tone(t, 62, 0.3, 0.22 * s, "sine", 40);
  for (let i = 0; i < 4; i++) noiseBurst(t + 0.15 + Math.random() * 0.4, 0.03, 2500 + Math.random() * 2500, 3, 0.06 * s);
}

/** El santuario se ilumina: retumbo hondo y un acorde cálido que crece despacio, con un brillo de campanas. */
export function sTempleReveal() {
  if (!S) return;
  const { ctx } = S;
  const t = now();
  tone(t, 55, 3.2, 0.5, "sine", 36);
  noiseBurst(t, 1.6, 160, 0.7, 0.35, 60, "lowpass");
  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass";
  lp.frequency.setValueAtTime(500, t);
  lp.frequency.linearRampToValueAtTime(2200, t + 2.5);
  const pad = ctx.createGain();
  pad.gain.setValueAtTime(0.0001, t);
  pad.gain.exponentialRampToValueAtTime(0.16, t + 1.8);
  pad.gain.setTargetAtTime(0.0001, t + 3.6, 1.1);
  lp.connect(pad).connect(S.sfx);
  for (const [freq, type] of [[110, "sine"], [164.81, "triangle"], [220, "sine"], [277.18, "triangle"], [329.63, "sine"], [440, "sine"]] as const) {
    for (const det of [-4, 4]) {
      const o = ctx.createOscillator();
      o.type = type;
      o.frequency.value = freq;
      o.detune.value = det;
      const og = ctx.createGain();
      og.gain.value = type === "triangle" ? 0.12 : 0.18;
      o.connect(og).connect(lp);
      o.start(t);
      o.stop(t + 8);
    }
  }
  [1318.5, 1760, 2093, 2637].forEach((fq, i) => tone(t + 1.1 + i * 0.28, fq, 2.2, 0.02, "sine"));
}
